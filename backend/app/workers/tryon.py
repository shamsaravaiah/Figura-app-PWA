"""Try-on worker — Bria/Vertex/stub generate, store result, SSE, admission release."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

from app.core import blob
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.jobs import get_job, set_job_status
from app.core.providers import tryon as tryon_provider
from app.core.sse import publish_event
from app.core.types import JobStatus
from app.modules.media import service as media_service
from app.modules.tryon import service as tryon_service

logger = logging.getLogger(__name__)


async def process_tryon_job(job_id: UUID) -> None:
    user_id_str: str | None = None
    async with SessionLocal() as session:
        job = None
        for attempt in range(3):
            job = await get_job(session, job_id)
            if job is not None:
                break
            await asyncio.sleep(0.2 * (attempt + 1))
        if job is None:
            logger.error("tryon job missing %s", job_id)
            return

        payload: dict[str, Any] = job.payload or {}
        session_id = UUID(payload["session_id"])
        person_photo_id = UUID(payload["person_photo_id"])
        garment_refs: list[str] = list(payload.get("garment_refs") or [])
        sample_count = int(payload.get("sample_count") or 1)
        user_id = job.user_id
        user_id_str = str(user_id) if user_id else None

        await set_job_status(session, job, JobStatus.RUNNING, progress=5)
        await session.commit()

        tryon_session = await tryon_service.load_session(session, session_id)
        if tryon_session is None:
            await set_job_status(
                session, job, JobStatus.FAILED, error="session_not_found", progress=100
            )
            await session.commit()
            return

        photo = await tryon_service.load_person_photo(session, person_photo_id)
        region: str | None = None

        try:
            region = await tryon_provider.pick_region()
            await tryon_service.mark_session_running(session, tryon_session, region)
            await session.commit()

            if photo is None:
                raise RuntimeError("person_photo_missing")

            person_asset = await media_service.get_asset(
                session, photo.asset_id, require_owner=False
            )
            person_bytes = await blob.download_bytes(
                person_asset.container, person_asset.blob_path
            )

            product_images: list[bytes] = []
            garment_labels: list[str] = []
            garment_roles: list[str] = []
            settings = get_settings()
            for ref_key in garment_refs[:3]:
                try:
                    product_images.append(
                        await tryon_service.resolve_garment_cutout_bytes(session, ref_key)
                    )
                except Exception:
                    if settings.tryon_stub:
                        # Seeded catalog items often have /assets URLs, not blob cutouts.
                        logger.warning(
                            "missing cutout for %s — using person image (tryon stub)",
                            ref_key,
                        )
                        product_images.append(person_bytes)
                    else:
                        raise
                label = await tryon_service.garment_label_for_instruction(session, ref_key)
                if label:
                    garment_labels.append(label)
                else:
                    garment_labels.append("garment")
                role = await tryon_service.garment_role_for_instruction(session, ref_key)
                garment_roles.append(role or "")

            await set_job_status(session, job, JobStatus.RUNNING, progress=30)
            await session.commit()

            provider = tryon_provider.get_tryon_provider()
            use_instruction = getattr(provider, "name", "") == "bria"
            instruction = (
                tryon_provider.build_bria_instruction(
                    garment_labels, roles=garment_roles
                )
                if use_instruction
                else None
            )
            current_person = person_bytes
            final_images: list[bytes] = []

            # Bria: full outfit in one call. FASHN/Vertex: chain one garment at a time.
            if tryon_provider.prefers_one_shot(provider) or len(product_images) <= 1:
                cat = (
                    tryon_provider.fashn_category_from_role(garment_roles[0])
                    if garment_roles
                    else "auto"
                )
                final_images = await provider.generate(
                    person_image=current_person,
                    product_images=product_images or [current_person],
                    region=region,
                    sample_count=sample_count,
                    instruction=instruction,
                    category=cat,
                )
            else:
                for idx, product in enumerate(product_images):
                    sc = sample_count if idx == len(product_images) - 1 else 1
                    step_labels = garment_labels[idx : idx + 1]
                    step_roles = garment_roles[idx : idx + 1]
                    step_instruction = (
                        tryon_provider.build_bria_instruction(
                            step_labels, roles=step_roles
                        )
                        if use_instruction
                        else None
                    )
                    outs = await provider.generate(
                        person_image=current_person,
                        product_images=[product],
                        region=region,
                        sample_count=sc,
                        instruction=step_instruction,
                        category=tryon_provider.fashn_category_from_role(
                            step_roles[0] if step_roles else None
                        ),
                    )
                    current_person = outs[0] if outs else current_person
                    if idx == len(product_images) - 1:
                        final_images = outs
                if not final_images:
                    final_images = [current_person]

            await set_job_status(session, job, JobStatus.RUNNING, progress=80)
            await session.commit()

            result_ids: list[str] = []
            for image_bytes in final_images:
                result = await tryon_service.store_result(
                    session,
                    tryon_session_id=session_id,
                    user_id=user_id or tryon_session.user_id,
                    image_bytes=image_bytes,
                )
                result_ids.append(str(result.id))

            await tryon_service.mark_session_done(
                session, tryon_session, status="succeeded"
            )
            await set_job_status(
                session,
                job,
                JobStatus.SUCCEEDED,
                progress=100,
                result={"session_id": str(session_id), "result_ids": result_ids},
            )
            await session.commit()

            if user_id is not None:
                await publish_event(
                    user_id,
                    "tryon.ready",
                    {
                        "job_id": str(job_id),
                        "session_id": str(session_id),
                        "result_ids": result_ids,
                        "region": region,
                    },
                )

            await tryon_service.maybe_cleanup_ephemeral_photo(session, photo)
            await session.commit()
        except Exception as exc:
            err_code = getattr(exc, "code", None) or "tryon_failed"
            if not isinstance(err_code, str):
                err_code = "tryon_failed"
            err_msg = str(getattr(exc, "message", None) or exc)[:1000]
            logger.exception("tryon job %s failed: %s", job_id, err_msg)
            try:
                await tryon_service.mark_session_done(
                    session,
                    tryon_session,
                    status="failed",
                    error_code=err_code,
                )
            except Exception:
                pass
            job = await get_job(session, job_id)
            if job is not None:
                await set_job_status(
                    session,
                    job,
                    JobStatus.FAILED,
                    progress=100,
                    error=err_msg,
                )
            await session.commit()
            if user_id is not None:
                await publish_event(
                    user_id,
                    "tryon.failed",
                    {"job_id": str(job_id), "session_id": str(session_id)},
                )
        finally:
            if user_id_str:
                try:
                    await tryon_provider.admission_release(user_id_str)
                except Exception:
                    logger.exception("admission_release failed for %s", user_id_str)
