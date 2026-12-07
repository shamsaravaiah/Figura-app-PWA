"""Outfits public service — CRUD + worn."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFound
from app.core.pagination import decode_cursor, uuid_cursor
from app.core.types import GarmentRef
from app.modules.outfits import repo
from app.modules.outfits.schemas import (
    OutfitCreate,
    OutfitItemIn,
    OutfitItemOut,
    OutfitListResponse,
    OutfitOut,
    OutfitPatch,
    WornResponse,
)

logger = logging.getLogger(__name__)

VALID_SLOTS = {"top", "bottom", "outerwear", "shoes", "bag", "accessory"}


def _parse_item(item: OutfitItemIn) -> dict[str, Any]:
    try:
        ref = GarmentRef.parse(item.garment_ref)
    except Exception as exc:
        raise AppError(
            code="invalid_garment_ref",
            message=f"Invalid garment_ref: {item.garment_ref}",
            status_code=400,
        ) from exc
    if item.slot not in VALID_SLOTS:
        raise AppError(code="invalid_slot", message=f"Unknown slot: {item.slot}")
    layout: dict[str, Any] | None
    if item.layout is None:
        layout = None
    elif hasattr(item.layout, "model_dump"):
        layout = item.layout.model_dump(exclude_none=True)  # type: ignore[union-attr]
    else:
        layout = dict(item.layout)  # type: ignore[arg-type]
    return {
        "garment_source": ref.source.value,
        "garment_id": ref.id,
        "slot": item.slot,
        "position": item.position,
        "layout": layout or None,
    }


def _item_out(row: Any) -> OutfitItemOut:
    return OutfitItemOut(
        id=row.id,
        garment_ref=f"{row.garment_source}:{row.garment_id}",
        garment_source=row.garment_source,
        garment_id=row.garment_id,
        slot=row.slot,
        position=row.position,
        layout=row.layout,
    )


async def _compose(session: AsyncSession, outfit: Any) -> OutfitOut:
    items = await repo.list_items(session, outfit.id)
    return OutfitOut(
        id=outfit.id,
        name=outfit.name,
        occasion=outfit.occasion,
        season=outfit.season,
        notes=outfit.notes,
        cover_asset_id=outfit.cover_asset_id,
        created_by=outfit.created_by,  # type: ignore[arg-type]
        last_worn_at=outfit.last_worn_at,
        items=[_item_out(i) for i in items],
        created_at=outfit.created_at,
        updated_at=outfit.updated_at,
    )


async def create_outfit(
    session: AsyncSession,
    user_id: UUID,
    body: OutfitCreate,
) -> OutfitOut:
    outfit = await repo.create_outfit(
        session,
        user_id=user_id,
        name=body.name,
        occasion=body.occasion,
        season=body.season,
        notes=body.notes,
        cover_asset_id=body.cover_asset_id,
        created_by=body.created_by,
    )
    if body.items:
        parsed = [_parse_item(i) for i in body.items]
        await repo.replace_items(session, outfit.id, parsed)
    return await _compose(session, outfit)


async def list_outfits(
    session: AsyncSession,
    user_id: UUID,
    *,
    cursor: str | None = None,
    limit: int = 20,
) -> OutfitListResponse:
    after_id = None
    payload = decode_cursor(cursor)
    if payload and "id" in payload:
        after_id = UUID(payload["id"])
    rows = await repo.list_outfits(session, user_id, limit=limit + 1, after_id=after_id)
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [await _compose(session, r) for r in rows]
    next_cursor = uuid_cursor(rows[-1].id) if has_more and rows else None
    return OutfitListResponse(items=items, next_cursor=next_cursor)


async def get_outfit(
    session: AsyncSession,
    user_id: UUID,
    outfit_id: UUID,
) -> OutfitOut:
    outfit = await repo.get_owned_outfit(session, outfit_id, user_id)
    if outfit is None:
        raise NotFound(message="Outfit not found")
    return await _compose(session, outfit)


async def patch_outfit(
    session: AsyncSession,
    user_id: UUID,
    outfit_id: UUID,
    body: OutfitPatch,
) -> OutfitOut:
    outfit = await repo.get_owned_outfit(session, outfit_id, user_id)
    if outfit is None:
        raise NotFound(message="Outfit not found")
    fields = body.model_dump(exclude_unset=True, exclude={"items"})
    if fields:
        await repo.update_outfit_fields(session, outfit, fields)
    if body.items is not None:
        parsed = [_parse_item(i) for i in body.items]
        await repo.replace_items(session, outfit.id, parsed)
    return await _compose(session, outfit)


async def delete_outfit(
    session: AsyncSession,
    user_id: UUID,
    outfit_id: UUID,
) -> None:
    outfit = await repo.get_owned_outfit(session, outfit_id, user_id)
    if outfit is None:
        raise NotFound(message="Outfit not found")
    await repo.soft_delete_outfit(session, outfit)


async def mark_worn(
    session: AsyncSession,
    user_id: UUID,
    outfit_id: UUID,
) -> WornResponse:
    outfit = await repo.get_owned_outfit(session, outfit_id, user_id)
    if outfit is None:
        raise NotFound(message="Outfit not found")
    worn_on = datetime.now(timezone.utc)
    await repo.mark_worn(session, outfit, worn_on)

    # Best-effort wardrobe wear log for each closet item
    try:
        from app.modules.wardrobe import service as wardrobe_service

        items = await repo.list_items(session, outfit.id)
        record = getattr(wardrobe_service, "record_wear", None) or getattr(
            wardrobe_service, "mark_worn", None
        )
        if record is not None:
            for item in items:
                if item.garment_source == "closet":
                    try:
                        await record(session, user_id, item.garment_id, worn_on=worn_on)
                    except Exception:
                        logger.debug("wardrobe wear skip", exc_info=True)
        record_outfit = getattr(wardrobe_service, "record_outfit_wear", None)
        if record_outfit is not None:
            await record_outfit(session, user_id, outfit_id, worn_on=worn_on)
    except Exception:
        logger.debug("wardrobe wear integration unavailable", exc_info=True)

    return WornResponse(outfit_id=outfit_id, worn_on=worn_on)
