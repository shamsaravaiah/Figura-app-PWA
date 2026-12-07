"""Catalog HTTP routes under /v1."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query

from app.core.auth import AuthUser, DbSession
from app.modules.catalog import service
from app.modules.catalog.schemas import CatalogItemOut, CatalogSearchResponse

router = APIRouter(prefix="/v1", tags=["catalog"])


@router.get("/catalog/items/{item_id}", response_model=CatalogItemOut)
async def get_catalog_item(
    item_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> CatalogItemOut:
    return await service.get_item(session, item_id, user_id=user.id)


@router.get("/catalog/search", response_model=CatalogSearchResponse)
async def search_catalog(
    session: DbSession,
    user: AuthUser,
    q: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
) -> CatalogSearchResponse:
    return await service.search(session, q=q, cursor=cursor, limit=limit)
