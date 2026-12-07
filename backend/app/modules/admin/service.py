"""Admin public service — catalog, stats, flags, jobs, disable user."""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import flags as flags_core
from app.core.errors import AppError, NotFound
from app.core.jobs import enqueue_job, get_job, list_jobs
from app.core.queue import get_queue
from app.core.types import JobKind, JobStatus
from app.modules.admin.schemas import (
    AdminStats,
    CatalogReprocessRequest,
    CatalogReprocessResult,
    DisableUserResponse,
    FeatureFlagListResponse,
    FeatureFlagOut,
    FeatureFlagPut,
    JobListResponse,
    JobOut,
    JobRetryResponse,
)
from app.modules.catalog import service as catalog_service
from app.modules.catalog.schemas import CatalogImportRequest, CatalogImportResult
from app.modules.identity import service as identity_service

logger = logging.getLogger(__name__)


async def import_catalog(
    session: AsyncSession,
    body: CatalogImportRequest | None = None,
) -> CatalogImportResult:
    return await catalog_service.import_catalog(session, body)


async def reprocess_catalog(
    session: AsyncSession,
    body: CatalogReprocessRequest,
) -> CatalogReprocessResult:
    ids: list[UUID] = list(body.item_ids)
    if body.all_untagged:
        try:
            result = await session.execute(
                text(
                    "SELECT id FROM catalog.catalog_items "
                    "WHERE tags IS NULL OR tags = '{}'::jsonb "
                    "LIMIT 500"
                )
            )
            ids.extend(UUID(str(r[0])) for r in result.all())
        except Exception:
            logger.debug("reprocess all_untagged query failed", exc_info=True)

    # de-dupe
    seen: set[UUID] = set()
    unique: list[UUID] = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            unique.append(i)

    queued = 0
    for item_id in unique:
        item = await catalog_service.get_item(session, item_id)
        await enqueue_job(
            session,
            kind=JobKind.CATALOG_TAG,
            user_id=None,
            payload={
                "catalog_item_id": str(item.id),
                "image_url": item.image_url,
                "external_id": item.external_id,
            },
        )
        queued += 1
    return CatalogReprocessResult(queued=queued)


async def stats(session: AsyncSession) -> AdminStats:
    async def _count(sql: str) -> int:
        try:
            result = await session.execute(text(sql))
            return int(result.scalar_one() or 0)
        except Exception:
            logger.debug("stats query failed: %s", sql, exc_info=True)
            return 0

    degradation = await flags_core.get_degradation_level(session)
    return AdminStats(
        users=await _count("SELECT count(*) FROM identity.users"),
        active_users=await _count(
            "SELECT count(*) FROM identity.users WHERE status = 'active'"
        ),
        garments=await _count("SELECT count(*) FROM wardrobe.garments"),
        catalog_items=await _count("SELECT count(*) FROM catalog.catalog_items"),
        outfits=await _count(
            "SELECT count(*) FROM outfits.outfits WHERE deleted_at IS NULL"
        ),
        jobs_queued=await _count(
            "SELECT count(*) FROM core.jobs WHERE status = 'queued'"
        ),
        jobs_failed=await _count(
            "SELECT count(*) FROM core.jobs WHERE status = 'failed'"
        ),
        tryon_sessions=await _count("SELECT count(*) FROM tryon.tryon_sessions"),
        degradation_level=degradation,
    )


async def get_flags(session: AsyncSession) -> FeatureFlagListResponse:
    items = await flags_core.list_flags(session)
    degradation = await flags_core.get_degradation_level(session)
    return FeatureFlagListResponse(
        items=[FeatureFlagOut(**i) for i in items],
        degradation_level=degradation,
    )


async def put_flag(
    session: AsyncSession,
    name: str,
    body: FeatureFlagPut,
) -> FeatureFlagOut:
    try:
        data = await flags_core.set_flag(
            session, name, body.value, description=body.description
        )
    except ValueError as exc:
        raise AppError(code="invalid_flag", message=str(exc), status_code=400) from exc
    return FeatureFlagOut(**data)


async def list_admin_jobs(
    session: AsyncSession,
    *,
    status: str | None = None,
    limit: int = 50,
) -> JobListResponse:
    rows = await list_jobs(session, status=status, limit=limit)
    return JobListResponse(items=[JobOut.model_validate(r) for r in rows])


async def retry_job(session: AsyncSession, job_id: UUID) -> JobRetryResponse:
    job = await get_job(session, job_id)
    if job is None:
        raise NotFound(message="Job not found")
    if job.status not in {JobStatus.FAILED.value, JobStatus.SUCCEEDED.value}:
        raise AppError(
            code="job_not_retryable",
            message=f"Job status {job.status} cannot be retried",
            status_code=400,
        )

    job.status = JobStatus.QUEUED.value
    job.progress = 0
    job.error = None
    job.completed_at = None
    job.result = None
    await session.flush()

    from app.core.jobs import KIND_TO_QUEUE

    queue_name = KIND_TO_QUEUE.get(job.kind, "tagging")
    queue = get_queue()
    await queue.publish(
        queue_name,
        {
            "job_id": str(job.id),
            "kind": job.kind,
            "user_id": str(job.user_id) if job.user_id else None,
        },
    )
    return JobRetryResponse(id=job.id, status=job.status)


async def disable_user(session: AsyncSession, user_id: UUID) -> DisableUserResponse:
    user = await identity_service.disable_user(session, user_id)
    return DisableUserResponse(id=user.id, status=user.status)
