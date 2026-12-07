"""Media public service — signed uploads and read URLs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import blob
from app.core.errors import AppError, Forbidden, NotFound
from app.core.ids import new_id
from app.modules.media import repo
from app.modules.media.models import MediaAsset
from app.modules.media.schemas import (
    MediaAssetOut,
    MediaKind,
    MediaUploadRequest,
    MediaUploadResponse,
    MediaUploadSlot,
)

KIND_TO_CONTAINER: dict[str, str] = {
    "garment": "garments",
    "cutout": "garments-cutout",
    "ootd": "ootd",
    "body": "body-private",
    "tryon_person": "body-private",
    "tryon_result": "tryon-results",
    "export": "exports",
}

KIND_TO_FILENAME: dict[str, str] = {
    "garment": "original.webp",
    "cutout": "cutout.webp",
    "ootd": "ootd.webp",
    "body": "body.webp",
    "tryon_person": "person.webp",
    "tryon_result": "result.webp",
    "export": "export.bin",
}

# body-private / tryon person photos expire after 1 day per PRD
EPHEMERAL_KINDS = {"body", "tryon_person"}


def container_for_kind(kind: str) -> str:
    try:
        return KIND_TO_CONTAINER[kind]
    except KeyError as exc:
        raise ValueError(f"Unknown media kind: {kind}") from exc


def default_filename(kind: str) -> str:
    return KIND_TO_FILENAME.get(kind, "file.bin")


async def create_upload_slots(
    session: AsyncSession,
    owner_id: UUID,
    body: MediaUploadRequest,
) -> MediaUploadResponse:
    import asyncio

    try:
        await asyncio.wait_for(blob.ensure_containers(), timeout=5.0)
    except Exception as exc:
        raise AppError(
            code="storage_unavailable",
            message="Photo storage is temporarily unavailable. Try again in a moment.",
            status_code=503,
        ) from exc
    container = container_for_kind(body.kind)
    filename = default_filename(body.kind)
    expires_at: datetime | None = None
    if body.kind in EPHEMERAL_KINDS:
        expires_at = datetime.now(timezone.utc) + timedelta(days=1)

    slots: list[MediaUploadSlot] = []
    for _ in range(body.count):
        asset_id = new_id()
        path = blob.blob_path(owner_id, asset_id, filename)
        await repo.create_asset(
            session,
            asset_id=asset_id,
            owner_id=owner_id,
            kind=body.kind,
            container=container,
            blob_path=path,
            content_type="image/webp" if filename.endswith(".webp") else None,
            expires_at=expires_at,
        )
        upload_url = blob.signed_upload_url(container, path)
        slots.append(
            MediaUploadSlot(asset_id=asset_id, upload_url=upload_url, blob_path=path)
        )
    return MediaUploadResponse(uploads=slots)


async def get_asset(
    session: AsyncSession,
    asset_id: UUID,
    *,
    owner_id: UUID | None = None,
    require_owner: bool = True,
) -> MediaAsset:
    asset = await repo.get_asset(session, asset_id)
    if asset is None:
        raise NotFound(message="Media asset not found")
    if require_owner and owner_id is not None and asset.owner_id != owner_id:
        raise Forbidden(message="Not your media asset")
    return asset


async def get_read_url(
    session: AsyncSession,
    asset_id: UUID,
    owner_id: UUID,
) -> MediaAssetOut:
    asset = await get_asset(session, asset_id, owner_id=owner_id, require_owner=True)
    return _to_out(asset)


def signed_url_for_asset(asset: MediaAsset) -> str:
    return blob.signed_read_url(asset.container, asset.blob_path)


def _to_out(asset: MediaAsset) -> MediaAssetOut:
    return MediaAssetOut(
        id=asset.id,
        owner_id=asset.owner_id,
        kind=asset.kind,  # type: ignore[arg-type]
        container=asset.container,
        blob_path=asset.blob_path,
        width=asset.width,
        height=asset.height,
        sha256=asset.sha256,
        content_type=asset.content_type,
        expires_at=asset.expires_at,
        read_url=signed_url_for_asset(asset),
    )


async def register_internal_asset(
    session: AsyncSession,
    *,
    owner_id: UUID | None,
    kind: MediaKind | str,
    container: str | None = None,
    blob_path: str,
    content_type: str | None = None,
    width: int | None = None,
    height: int | None = None,
    sha256: str | None = None,
    expires_at: datetime | None = None,
    asset_id: UUID | None = None,
) -> MediaAsset:
    """Used by workers when writing derived assets (e.g. cutouts)."""
    kind_str = str(kind)
    return await repo.create_asset(
        session,
        asset_id=asset_id,
        owner_id=owner_id,
        kind=kind_str,
        container=container or container_for_kind(kind_str),
        blob_path=blob_path,
        content_type=content_type,
        width=width,
        height=height,
        sha256=sha256,
        expires_at=expires_at,
    )


async def update_meta(
    session: AsyncSession,
    asset_id: UUID,
    *,
    width: int | None = None,
    height: int | None = None,
    sha256: str | None = None,
    content_type: str | None = None,
    blob_path: str | None = None,
    container: str | None = None,
) -> MediaAsset:
    asset = await repo.get_asset(session, asset_id)
    if asset is None:
        raise NotFound(message="Media asset not found")
    return await repo.update_asset_meta(
        session,
        asset,
        width=width,
        height=height,
        sha256=sha256,
        content_type=content_type,
        blob_path=blob_path,
        container=container,
    )


async def delete_asset_and_blob(
    session: AsyncSession,
    asset_id: UUID,
    *,
    owner_id: UUID | None = None,
) -> None:
    asset = await repo.get_asset(session, asset_id)
    if asset is None:
        return
    if owner_id is not None and asset.owner_id != owner_id:
        raise Forbidden(message="Not your media asset")
    await blob.delete_blob(asset.container, asset.blob_path)
    await repo.delete_asset(session, asset)


async def list_for_owner(session: AsyncSession, owner_id: UUID) -> list[MediaAsset]:
    return await repo.list_assets_for_owner(session, owner_id)
