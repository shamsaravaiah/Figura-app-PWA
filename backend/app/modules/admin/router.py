"""Admin HTTP routes under /v1/admin — AdminUser only."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query

from app.core.auth import AdminUser, DbSession
from app.modules.admin import service
from app.modules.admin.schemas import (
    AdminStats,
    CatalogImportRequest,
    CatalogImportResult,
    CatalogReprocessRequest,
    CatalogReprocessResult,
    DisableUserResponse,
    FeatureFlagListResponse,
    FeatureFlagOut,
    FeatureFlagPut,
    JobListResponse,
    JobRetryResponse,
)

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.post("/catalog/import", response_model=CatalogImportResult)
async def post_catalog_import(
    session: DbSession,
    _admin: AdminUser,
    body: CatalogImportRequest | None = None,
) -> CatalogImportResult:
    return await service.import_catalog(session, body)


@router.post("/catalog/reprocess", response_model=CatalogReprocessResult)
async def post_catalog_reprocess(
    body: CatalogReprocessRequest,
    session: DbSession,
    _admin: AdminUser,
) -> CatalogReprocessResult:
    return await service.reprocess_catalog(session, body)


@router.get("/stats", response_model=AdminStats)
async def get_stats(session: DbSession, _admin: AdminUser) -> AdminStats:
    return await service.stats(session)


@router.get("/flags", response_model=FeatureFlagListResponse)
async def get_flags(session: DbSession, _admin: AdminUser) -> FeatureFlagListResponse:
    return await service.get_flags(session)


@router.put("/flags/{name}", response_model=FeatureFlagOut)
async def put_flag(
    name: str,
    body: FeatureFlagPut,
    session: DbSession,
    _admin: AdminUser,
) -> FeatureFlagOut:
    return await service.put_flag(session, name, body)


@router.get("/jobs", response_model=JobListResponse)
async def get_jobs(
    session: DbSession,
    _admin: AdminUser,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> JobListResponse:
    return await service.list_admin_jobs(session, status=status, limit=limit)


@router.post("/jobs/{job_id}/retry", response_model=JobRetryResponse)
async def post_job_retry(
    job_id: UUID,
    session: DbSession,
    _admin: AdminUser,
) -> JobRetryResponse:
    return await service.retry_job(session, job_id)


@router.post("/users/{user_id}/disable", response_model=DisableUserResponse)
async def post_disable_user(
    user_id: UUID,
    session: DbSession,
    _admin: AdminUser,
) -> DisableUserResponse:
    return await service.disable_user(session, user_id)
