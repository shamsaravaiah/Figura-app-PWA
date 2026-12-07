"""Try-on public service."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import blob
from app.core.errors import AppError, BusyError, Forbidden, NotFound
from app.core.jobs import enqueue_job
from app.core.providers import tryon as tryon_provider
from app.core.types import GarmentRef, JobKind
from app.modules.consent import service as consent_service
from app.modules.media import service as media_service
from app.modules.tryon import repo
from app.modules.tryon.schemas import (
    PersonPhotoCreate,
    PersonPhotoOut,
    SaveResultRequest,
    TryOnHistoryResponse,
    TryOnResultOut,
    TryOnSessionAccepted,
    TryOnSessionCreate,
    TryOnSessionOut,
    parse_garment_refs,
)

logger = logging.getLogger(__name__)


def _result_out(row: Any, *, include_url: bool = True) -> TryOnResultOut:
    read_url = None
    if include_url:
        # URL filled by caller when asset known; leave None here
        pass
    return TryOnResultOut(
        id=row.id,
        session_id=row.session_id,
        asset_id=row.asset_id,
        decision=row.decision,  # type: ignore[arg-type]
        outfit_id=row.outfit_id,
        decided_at=row.decided_at,
        expires_at=row.expires_at,
        read_url=read_url,
        created_at=getattr(row, "created_at", None),
    )


async def _result_with_url(session: AsyncSession, row: Any) -> TryOnResultOut:
    out = _result_out(row)
    try:
        asset = await media_service.get_asset(session, row.asset_id, require_owner=False)
        out.read_url = media_service.signed_url_for_asset(asset)
    except Exception:
        out.read_url = None
    return out


async def create_person_photo(
    session: AsyncSession,
    user_id: UUID,
    body: PersonPhotoCreate,
) -> PersonPhotoOut:
    await consent_service.require(session, user_id, "tryon")
    asset = await media_service.get_asset(
        session, body.media_asset_id, owner_id=user_id, require_owner=True
    )
    if asset.kind not in {"tryon_person", "body"}:
        raise AppError(
            code="invalid_media_kind",
            message="media_asset_id must be a tryon_person (or body) asset",
            status_code=400,
        )
    row = await repo.create_person_photo(
        session,
        user_id=user_id,
        asset_id=asset.id,
        remember=body.remember,
    )
    return PersonPhotoOut(
        id=row.id,
        asset_id=row.asset_id,
        remember=row.remember,
        read_url=media_service.signed_url_for_asset(asset),
        created_at=row.created_at,
    )


async def delete_person_photo(
    session: AsyncSession,
    user_id: UUID,
    photo_id: UUID,
) -> None:
    await consent_service.require(session, user_id, "tryon")
    photo = await repo.get_owned_person_photo(session, photo_id, user_id)
    if photo is None:
        raise NotFound(message="Person photo not found")
    await repo.soft_delete_person_photo(session, photo)
    if not photo.remember:
        try:
            await media_service.delete_asset_and_blob(
                session, photo.asset_id, owner_id=user_id
            )
        except Exception:
            logger.exception("Failed deleting person photo blob %s", photo.asset_id)


async def start_session(
    session: AsyncSession,
    user_id: UUID,
    body: TryOnSessionCreate,
) -> TryOnSessionAccepted:
    await consent_service.require(session, user_id, "tryon")

    photo = await repo.get_owned_person_photo(session, body.person_photo_id, user_id)
    if photo is None:
        raise NotFound(message="Person photo not found")

    try:
        refs = parse_garment_refs(body.garment_refs)
    except Exception as exc:
        raise AppError(
            code="invalid_garment_ref",
            message="garment_refs must be source:uuid strings",
            status_code=400,
        ) from exc

    accepted, queue_position, retry_after = await tryon_provider.admission_check(
        str(user_id)
    )
    if not accepted:
        raise BusyError(
            "tryon_busy",
            "Lots of people are trying things on right now, try again shortly",
            retry_after=retry_after or 60,
        )

    tryon_session = await repo.create_session(
        session,
        user_id=user_id,
        person_photo_id=photo.id,
        garment_refs=[{"source": r.source.value, "id": str(r.id)} for r in refs],
        queue_position=queue_position,
        sample_count=body.sample_count,
    )
    job = await enqueue_job(
        session,
        kind=JobKind.TRYON,
        user_id=user_id,
        payload={
            "session_id": str(tryon_session.id),
            "person_photo_id": str(photo.id),
            "garment_refs": [r.key() for r in refs],
            "sample_count": body.sample_count,
        },
    )
    await repo.set_session_job(session, tryon_session, job.id)
    return TryOnSessionAccepted(
        session_id=tryon_session.id,
        job_id=job.id,
        queue_position=queue_position,
        status="queued",
    )


async def get_session(
    session: AsyncSession,
    user_id: UUID,
    session_id: UUID,
) -> TryOnSessionOut:
    row = await repo.get_owned_session(session, session_id, user_id)
    if row is None:
        raise NotFound(message="Try-on session not found")
    results = await repo.list_results_for_session(session, row.id)
    out_results = [await _result_with_url(session, r) for r in results]
    return TryOnSessionOut(
        id=row.id,
        person_photo_id=row.person_photo_id,
        garment_refs=row.garment_refs,
        region=row.region,
        status=row.status,  # type: ignore[arg-type]
        queue_position=row.queue_position,
        job_id=row.job_id,
        error_code=row.error_code,
        sample_count=row.sample_count,
        results=out_results,
        created_at=row.created_at,
    )


async def save_result(
    session: AsyncSession,
    user_id: UUID,
    result_id: UUID,
    body: SaveResultRequest | None = None,
) -> TryOnResultOut:
    await consent_service.require(session, user_id, "tryon")
    row = await repo.get_owned_result(session, result_id, user_id)
    if row is None:
        raise NotFound(message="Try-on result not found")
    if row.decision == "discarded":
        raise AppError(code="already_discarded", message="Result was discarded", status_code=409)
    outfit_id = body.outfit_id if body else None
    await repo.set_decision(session, row, "saved", outfit_id=outfit_id)
    return await _result_with_url(session, row)


async def discard_result(
    session: AsyncSession,
    user_id: UUID,
    result_id: UUID,
) -> None:
    await consent_service.require(session, user_id, "tryon")
    row = await repo.get_owned_result(session, result_id, user_id)
    if row is None:
        raise NotFound(message="Try-on result not found")
    await repo.set_decision(session, row, "discarded")
    try:
        await media_service.delete_asset_and_blob(session, row.asset_id, owner_id=user_id)
    except Forbidden:
        await media_service.delete_asset_and_blob(session, row.asset_id)
    except Exception:
        logger.exception("Failed deleting tryon result blob %s", row.asset_id)


async def history(
    session: AsyncSession,
    user_id: UUID,
) -> TryOnHistoryResponse:
    rows = await repo.list_saved_history(session, user_id)
    items = [await _result_with_url(session, r) for r in rows]
    return TryOnHistoryResponse(items=items)


# ---- helpers used by workers ----


async def load_session(session: AsyncSession, session_id: UUID) -> Any:
    return await repo.get_session(session, session_id)


async def load_person_photo(session: AsyncSession, photo_id: UUID) -> Any:
    return await repo.get_person_photo(session, photo_id)


async def mark_session_running(
    session: AsyncSession, tryon_session: Any, region: str
) -> Any:
    return await repo.update_session(
        session, tryon_session, status="running", region=region
    )


async def mark_session_done(
    session: AsyncSession,
    tryon_session: Any,
    *,
    status: str,
    error_code: str | None = None,
) -> Any:
    return await repo.update_session(
        session, tryon_session, status=status, error_code=error_code
    )


async def store_result(
    session: AsyncSession,
    *,
    tryon_session_id: UUID,
    user_id: UUID,
    image_bytes: bytes,
    content_type: str = "image/jpeg",
) -> Any:
    from app.core.ids import new_id

    asset_id = new_id()
    path = blob.blob_path(user_id, asset_id, "result.jpg")
    await blob.upload_bytes("tryon-results", path, image_bytes, content_type=content_type)
    await media_service.register_internal_asset(
        session,
        owner_id=user_id,
        kind="tryon_result",
        container="tryon-results",
        blob_path=path,
        content_type=content_type,
        asset_id=asset_id,
    )
    return await repo.create_result(
        session,
        tryon_session_id=tryon_session_id,
        user_id=user_id,
        asset_id=asset_id,
    )


async def resolve_garment_cutout_bytes(
    session: AsyncSession,
    ref_key: str,
) -> bytes:
    """Prefer cutout/image blob; fall back to public catalog image_url for VTO providers."""
    ref = GarmentRef.parse(ref_key)
    bundle = await _get_garment_ref_bundle(session, ref)
    cutout_id = bundle.get("cutout_asset_id") or bundle.get("image_asset_id")
    if cutout_id is not None:
        if isinstance(cutout_id, str):
            cutout_id = UUID(cutout_id)
        asset = await media_service.get_asset(session, cutout_id, require_owner=False)
        return await blob.download_bytes(asset.container, asset.blob_path)

    image_url = bundle.get("image_url") or bundle.get("cutout_url")
    if isinstance(image_url, str) and image_url.strip():
        return await _download_garment_image_url(image_url.strip())

    raise AppError(code="missing_cutout", message=f"No cutout for {ref_key}")


async def garment_label_for_instruction(
    session: AsyncSession,
    ref_key: str,
) -> str | None:
    """Short label used in Bria B2 instruction field."""
    try:
        ref = GarmentRef.parse(ref_key)
        bundle = await _get_garment_ref_bundle(session, ref)
    except Exception:
        return None
    name = bundle.get("name")
    brand = bundle.get("brand")
    if isinstance(name, str) and name.strip():
        if isinstance(brand, str) and brand.strip():
            return f"{brand.strip()} {name.strip()}"
        return name.strip()
    if isinstance(brand, str) and brand.strip():
        return brand.strip()
    return None


async def garment_role_for_instruction(
    session: AsyncSession,
    ref_key: str,
) -> str | None:
    """Frontend/catalog role hint for Bria replacement instructions."""
    try:
        ref = GarmentRef.parse(ref_key)
        bundle = await _get_garment_ref_bundle(session, ref)
    except Exception:
        return None
    from app.modules.bff.mappers import role_from_tags_and_category

    tags = bundle.get("tags") if isinstance(bundle.get("tags"), dict) else {}
    return role_from_tags_and_category(
        tags=tags,
        category=bundle.get("category"),
        name=bundle.get("name"),
    )


async def _download_garment_image_url(image_url: str) -> bytes:
    import httpx

    from app.core.config import get_settings
    from app.modules.ingest.ssrf import assert_safe_url

    url = image_url.strip()
    # Relative /assets paths are served by the SPA — resolve against public API URL when set.
    if url.startswith("/"):
        base = (get_settings().public_api_url or "").rstrip("/")
        if not base:
            raise AppError(
                code="missing_garment_image",
                message="Garment image is a relative path and cannot be fetched for try-on",
                status_code=400,
            )
        url = f"{base}{url}"
    assert_safe_url(url)
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.content
    if not data:
        raise AppError(code="missing_garment_image", message="Empty garment image download")
    return data


async def _get_garment_ref_bundle(session: AsyncSession, ref: GarmentRef) -> dict[str, Any]:
    if ref.source.value == "closet":
        from app.modules.wardrobe import service as wardrobe_service

        raw = await wardrobe_service.get_garment_ref(session, ref.id)
    elif ref.source.value == "catalog":
        from app.modules.catalog import service as catalog_service

        raw = await catalog_service.get_garment_ref(session, ref.id)
    elif ref.source.value == "link":
        from app.modules.ingest import service as ingest_service

        raw = await ingest_service.get_garment_ref(session, ref.id)
    else:
        raise AppError(code="invalid_garment_ref", message=f"Unknown source {ref.source}")
    return _as_bundle_dict(raw)


def _as_bundle_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if hasattr(raw, "model_dump"):
        return raw.model_dump()
    if hasattr(raw, "dict"):
        return raw.dict()
    raise AppError(code="invalid_garment_ref", message="Unexpected garment bundle type")


async def maybe_cleanup_ephemeral_photo(
    session: AsyncSession,
    photo: Any,
) -> None:
    if photo is None or photo.remember or photo.deleted_at is not None:
        return
    await repo.soft_delete_person_photo(session, photo)
    try:
        await media_service.delete_asset_and_blob(session, photo.asset_id)
    except Exception:
        logger.exception("ephemeral person photo cleanup failed")
