"""Wardrobe HTTP routes under /v1."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query

from app.core.auth import AuthUser, DbSession
from app.modules.wardrobe import service
from app.modules.wardrobe.schemas import (
    TagsPatch,
    WardrobeInsights,
    WardrobeItemCreate,
    WardrobeItemOut,
    WardrobeItemPatch,
    WardrobeListResponse,
    WearLogOut,
    WornRequest,
)

router = APIRouter(prefix="/v1", tags=["wardrobe"])

SortKey = Literal["recent", "most_worn", "least_worn", "name"]


@router.get("/wardrobe/items", response_model=WardrobeListResponse)
async def list_items(
    session: DbSession,
    user: AuthUser,
    category: str | None = None,
    primary_color: str | None = None,
    season: str | None = None,
    occasion: str | None = None,
    status: str | None = None,
    favourite: bool | None = None,
    include_archived: bool = False,
    q: str | None = Query(default=None, description="Full-text filter"),
    sort: SortKey = "recent",
    cursor: str | None = None,
    limit: int = Query(default=40, ge=1, le=100),
) -> WardrobeListResponse:
    return await service.list_items(
        session,
        user.id,
        category=category,
        primary_color=primary_color,
        season=season,
        occasion=occasion,
        status=status,
        favourite=favourite,
        include_archived=include_archived,
        q=q,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )


@router.post("/wardrobe/items", response_model=list[WardrobeItemOut], status_code=201)
async def create_items(
    body: WardrobeItemCreate,
    session: DbSession,
    user: AuthUser,
) -> list[WardrobeItemOut]:
    return await service.create_items(session, user.id, body)


@router.get("/wardrobe/items/{garment_id}", response_model=WardrobeItemOut)
async def get_item(
    garment_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> WardrobeItemOut:
    return await service.get_item(session, user.id, garment_id)


@router.patch("/wardrobe/items/{garment_id}", response_model=WardrobeItemOut)
async def patch_item(
    garment_id: UUID,
    body: WardrobeItemPatch,
    session: DbSession,
    user: AuthUser,
) -> WardrobeItemOut:
    return await service.patch_item(session, user.id, garment_id, body)


@router.delete("/wardrobe/items/{garment_id}", status_code=204)
async def delete_item(
    garment_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> None:
    await service.delete_item(session, user.id, garment_id)


@router.patch("/wardrobe/items/{garment_id}/tags", response_model=WardrobeItemOut)
async def patch_tags(
    garment_id: UUID,
    body: TagsPatch,
    session: DbSession,
    user: AuthUser,
) -> WardrobeItemOut:
    return await service.patch_tags(session, user.id, garment_id, body)


@router.post("/wardrobe/items/{garment_id}/worn", response_model=WearLogOut)
async def mark_worn(
    garment_id: UUID,
    body: WornRequest,
    session: DbSession,
    user: AuthUser,
) -> WearLogOut:
    return await service.mark_worn(session, user.id, garment_id, body)


@router.get("/wardrobe/insights", response_model=WardrobeInsights)
async def get_insights(session: DbSession, user: AuthUser) -> WardrobeInsights:
    return await service.insights(session, user.id)
