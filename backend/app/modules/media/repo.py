"""Media persistence helpers."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.media.models import MediaAsset


async def create_asset(
    session: AsyncSession,
    *,
    owner_id: UUID | None,
    kind: str,
    container: str,
    blob_path: str,
    content_type: str | None = None,
    width: int | None = None,
    height: int | None = None,
    sha256: str | None = None,
    expires_at: datetime | None = None,
    asset_id: UUID | None = None,
) -> MediaAsset:
    asset = MediaAsset(
        id=asset_id or new_id(),
        owner_id=owner_id,
        kind=kind,
        container=container,
        blob_path=blob_path,
        content_type=content_type,
        width=width,
        height=height,
        sha256=sha256,
        expires_at=expires_at,
    )
    session.add(asset)
    await session.flush()
    return asset


async def get_asset(session: AsyncSession, asset_id: UUID) -> MediaAsset | None:
    return await session.get(MediaAsset, asset_id)


async def get_owned_asset(
    session: AsyncSession,
    asset_id: UUID,
    owner_id: UUID,
) -> MediaAsset | None:
    stmt = select(MediaAsset).where(
        MediaAsset.id == asset_id,
        MediaAsset.owner_id == owner_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def update_asset_meta(
    session: AsyncSession,
    asset: MediaAsset,
    *,
    width: int | None = None,
    height: int | None = None,
    sha256: str | None = None,
    content_type: str | None = None,
    blob_path: str | None = None,
    container: str | None = None,
) -> MediaAsset:
    if width is not None:
        asset.width = width
    if height is not None:
        asset.height = height
    if sha256 is not None:
        asset.sha256 = sha256
    if content_type is not None:
        asset.content_type = content_type
    if blob_path is not None:
        asset.blob_path = blob_path
    if container is not None:
        asset.container = container
    await session.flush()
    return asset


async def delete_asset(session: AsyncSession, asset: MediaAsset) -> None:
    await session.delete(asset)
    await session.flush()


async def list_assets_by_ids(
    session: AsyncSession,
    asset_ids: list[UUID],
) -> list[MediaAsset]:
    if not asset_ids:
        return []
    stmt = select(MediaAsset).where(MediaAsset.id.in_(asset_ids))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_assets_for_owner(
    session: AsyncSession,
    owner_id: UUID,
) -> list[MediaAsset]:
    stmt = select(MediaAsset).where(MediaAsset.owner_id == owner_id)
    result = await session.execute(stmt)
    return list(result.scalars().all())
