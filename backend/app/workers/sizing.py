"""Sizing worker — measure body photo via Size API, store, delete blob."""

from __future__ import annotations

import base64
import io
import logging
from typing import Any
from uuid import UUID

from PIL import Image, ImageOps

from app.core import blob
from app.core.db import SessionLocal
from app.core.jobs import get_job, set_job_status
from app.core.providers import size_api
from app.core.sse import publish_event
from app.core.types import JobStatus
from app.modules.media import service as media_service
from app.modules.sizing import service as sizing_service

logger = logging.getLogger(__name__)

MAX_EDGE = 1600


def _downsize_jpeg(raw: bytes, max_edge: int = MAX_EDGE) -> bytes:
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    elif img.mode == "L":
        img = img.convert("RGB")
    w, h = img.size
    scale = min(1.0, max_edge / float(max(w, h)))
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85, optimize=True)
    return buf.getvalue()


async def process_sizing_job(job_id: UUID) -> None:
    async with SessionLocal() as session:
        job = await get_job(session, job_id)
        if job is None:
            logger.error("sizing job missing %s", job_id)
            return
        payload: dict[str, Any] = job.payload or {}
        measurement_id = UUID(payload["measurement_id"])
        media_asset_id = UUID(payload["media_asset_id"])
        sex_model = payload.get("sex_model") or "female"
        user_id = job.user_id

        await set_job_status(session, job, JobStatus.RUNNING, progress=5)
        await session.commit()

        asset = None
        try:
            asset = await media_service.get_asset(
                session, media_asset_id, require_owner=False
            )
            raw = await blob.download_bytes(asset.container, asset.blob_path)
            await set_job_status(session, job, JobStatus.RUNNING, progress=25)
            await session.commit()

            jpeg = _downsize_jpeg(raw)
            b64 = base64.b64encode(jpeg).decode("ascii")
            await set_job_status(session, job, JobStatus.RUNNING, progress=40)
            await session.commit()

            result = await size_api.measure(b64, sex_model)
            session_id = str(result.get("session_id") or "")
            measurements = result.get("measurements") or {}
            low_confidence = bool(result.get("low_confidence"))
            error_code = None
            notes = None
            if result.get("error") == "no_person_detected" or not measurements:
                error_code = result.get("error") or "no_person_detected"
                notes = "Please upload a clearer head-to-toe photo"
            elif low_confidence:
                notes = "Low confidence — a better head-to-toe photo may improve results"

            row = await sizing_service.apply_measure_result(
                session,
                measurement_id,
                sizeapi_session_id=session_id,
                measurements=measurements,
                low_confidence=low_confidence,
                error_code=error_code,
                notes=notes,
            )
            await set_job_status(
                session,
                job,
                JobStatus.SUCCEEDED if error_code is None else JobStatus.FAILED,
                progress=100,
                result={
                    "measurement_id": str(row.id),
                    "low_confidence": low_confidence,
                    "error_code": error_code,
                },
                error=error_code,
            )
            await session.commit()

            if user_id is not None:
                await publish_event(
                    user_id,
                    "sizing.ready",
                    {
                        "job_id": str(job_id),
                        "measurement_id": str(measurement_id),
                        "low_confidence": low_confidence,
                        "error_code": error_code,
                    },
                )
        except Exception as exc:
            logger.exception("sizing job %s failed: %s", job_id, exc)
            try:
                await sizing_service.apply_measure_result(
                    session,
                    measurement_id,
                    sizeapi_session_id="",
                    measurements={},
                    low_confidence=True,
                    error_code="measure_failed",
                    notes=str(exc)[:500],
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
                    error=str(exc)[:1000],
                )
            await session.commit()
            if user_id is not None:
                await publish_event(
                    user_id,
                    "sizing.failed",
                    {"job_id": str(job_id), "measurement_id": str(measurement_id)},
                )
        finally:
            # Always delete body photo blob (success or failure)
            try:
                await media_service.delete_asset_and_blob(session, media_asset_id)
                await session.commit()
            except Exception:
                logger.exception("failed deleting body photo %s", media_asset_id)
                try:
                    if asset is not None:
                        await blob.delete_blob(asset.container, asset.blob_path)
                except Exception:
                    pass
