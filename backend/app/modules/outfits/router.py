"""Outfits HTTP routes under /v1."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.core.auth import AuthUser, DbSession
from app.modules.outfits import service
from app.modules.outfits.schemas import (
    OutfitCreate,
    OutfitListResponse,
    OutfitOut,
    OutfitPatch,
    WornResponse,
)

router = APIRouter(prefix="/v1", tags=["outfits"])


@router.get("/outfits", response_model=OutfitListResponse)
async def list_outfits(
    session: DbSession,
    user: AuthUser,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
) -> OutfitListResponse:
    return await service.list_outfits(session, user.id, cursor=cursor, limit=limit)


@router.post("/outfits", response_model=OutfitOut)
async def create_outfit(
    body: OutfitCreate,
    session: DbSession,
    user: AuthUser,
) -> OutfitOut:
    return await service.create_outfit(session, user.id, body)


@router.get("/outfits/{outfit_id}", response_model=OutfitOut)
async def get_outfit(
    outfit_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> OutfitOut:
    return await service.get_outfit(session, user.id, outfit_id)


@router.patch("/outfits/{outfit_id}", response_model=OutfitOut)
async def patch_outfit(
    outfit_id: UUID,
    body: OutfitPatch,
    session: DbSession,
    user: AuthUser,
) -> OutfitOut:
    return await service.patch_outfit(session, user.id, outfit_id, body)


@router.delete("/outfits/{outfit_id}", status_code=204)
async def delete_outfit(
    outfit_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> Response:
    await service.delete_outfit(session, user.id, outfit_id)
    return Response(status_code=204)


@router.post("/outfits/{outfit_id}/worn", response_model=WornResponse)
async def wear_outfit(
    outfit_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> WornResponse:
    return await service.mark_worn(session, user.id, outfit_id)
