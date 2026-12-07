"""Outfits persistence helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.outfits.models import Outfit, OutfitItem


async def create_outfit(
    session: AsyncSession,
    *,
    user_id: UUID,
    name: str | None,
    occasion: str | None,
    season: str | None,
    notes: str | None,
    cover_asset_id: UUID | None,
    created_by: str,
) -> Outfit:
    row = Outfit(
        id=new_id(),
        user_id=user_id,
        name=name,
        occasion=occasion,
        season=season,
        notes=notes,
        cover_asset_id=cover_asset_id,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()
    return row


async def replace_items(
    session: AsyncSession,
    outfit_id: UUID,
    items: list[dict[str, Any]],
) -> list[OutfitItem]:
    await session.execute(delete(OutfitItem).where(OutfitItem.outfit_id == outfit_id))
    rows: list[OutfitItem] = []
    for idx, item in enumerate(items):
        row = OutfitItem(
            id=new_id(),
            outfit_id=outfit_id,
            garment_source=item["garment_source"],
            garment_id=item["garment_id"],
            slot=item["slot"],
            position=item.get("position", idx),
            layout=item.get("layout"),
        )
        session.add(row)
        rows.append(row)
    await session.flush()
    return rows


async def get_outfit(session: AsyncSession, outfit_id: UUID) -> Outfit | None:
    return await session.get(Outfit, outfit_id)


async def get_owned_outfit(
    session: AsyncSession,
    outfit_id: UUID,
    user_id: UUID,
) -> Outfit | None:
    stmt = select(Outfit).where(
        Outfit.id == outfit_id,
        Outfit.user_id == user_id,
        Outfit.deleted_at.is_(None),
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_items(session: AsyncSession, outfit_id: UUID) -> list[OutfitItem]:
    stmt = (
        select(OutfitItem)
        .where(OutfitItem.outfit_id == outfit_id)
        .order_by(OutfitItem.position.asc(), OutfitItem.created_at.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_outfits(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 50,
    after_id: UUID | None = None,
) -> list[Outfit]:
    stmt = (
        select(Outfit)
        .where(Outfit.user_id == user_id, Outfit.deleted_at.is_(None))
        .order_by(Outfit.created_at.desc())
        .limit(limit)
    )
    if after_id is not None:
        # simple cursor: created_at of after_id
        pivot = await session.get(Outfit, after_id)
        if pivot is not None:
            stmt = (
                select(Outfit)
                .where(
                    Outfit.user_id == user_id,
                    Outfit.deleted_at.is_(None),
                    Outfit.created_at < pivot.created_at,
                )
                .order_by(Outfit.created_at.desc())
                .limit(limit)
            )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def update_outfit_fields(
    session: AsyncSession,
    outfit: Outfit,
    fields: dict[str, Any],
) -> Outfit:
    for key, value in fields.items():
        if hasattr(outfit, key) and value is not None:
            setattr(outfit, key, value)
    await session.flush()
    return outfit


async def soft_delete_outfit(session: AsyncSession, outfit: Outfit) -> None:
    outfit.deleted_at = datetime.now(timezone.utc)
    await session.flush()


async def mark_worn(
    session: AsyncSession,
    outfit: Outfit,
    worn_on: datetime | None = None,
) -> Outfit:
    outfit.last_worn_at = worn_on or datetime.now(timezone.utc)
    await session.flush()
    return outfit
