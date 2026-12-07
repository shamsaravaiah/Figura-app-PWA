"""Ingest persistence helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.ingest.models import IngestJob, LinkItem, RecentlyViewed

CACHE_DAYS = 7
RECENT_CAP = 200
RECENT_TTL_DAYS = 90


async def get_link_by_canonical(session: AsyncSession, canonical_url: str) -> LinkItem | None:
    stmt = select(LinkItem).where(LinkItem.canonical_url == canonical_url)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_cached_link(session: AsyncSession, canonical_url: str) -> LinkItem | None:
    item = await get_link_by_canonical(session, canonical_url)
    if item is None or item.fetched_at is None:
        return None
    fetched = item.fetched_at
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - fetched > timedelta(days=CACHE_DAYS):
        return None
    if item.status != "ready":
        return None
    return item


async def create_link_item(
    session: AsyncSession,
    *,
    canonical_url: str,
    status: str = "pending",
) -> LinkItem:
    existing = await get_link_by_canonical(session, canonical_url)
    if existing is not None:
        return existing
    item = LinkItem(id=new_id(), canonical_url=canonical_url, status=status)
    session.add(item)
    await session.flush()
    return item


async def update_link_item(
    session: AsyncSession,
    item: LinkItem,
    fields: dict[str, Any],
) -> LinkItem:
    for key, value in fields.items():
        if hasattr(item, key):
            setattr(item, key, value)
    await session.flush()
    return item


async def get_link_item(session: AsyncSession, item_id: UUID) -> LinkItem | None:
    return await session.get(LinkItem, item_id)


async def create_ingest_job(
    session: AsyncSession,
    *,
    user_id: UUID,
    url: str,
    canonical_url: str | None,
) -> IngestJob:
    job = IngestJob(
        id=new_id(),
        user_id=user_id,
        url=url,
        canonical_url=canonical_url,
        status="queued",
    )
    session.add(job)
    await session.flush()
    return job


async def get_ingest_job(session: AsyncSession, job_id: UUID) -> IngestJob | None:
    return await session.get(IngestJob, job_id)


async def update_ingest_job(
    session: AsyncSession,
    job: IngestJob,
    *,
    status: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    link_item_id: UUID | None = None,
    core_job_id: UUID | None = None,
) -> IngestJob:
    if status is not None:
        job.status = status
    if error_code is not None:
        job.error_code = error_code
    if error_message is not None:
        job.error_message = error_message
    if link_item_id is not None:
        job.link_item_id = link_item_id
    if core_job_id is not None:
        job.core_job_id = core_job_id
    await session.flush()
    return job


async def upsert_recently_viewed(
    session: AsyncSession,
    *,
    user_id: UUID,
    garment_source: str,
    garment_id: UUID,
) -> RecentlyViewed:
    stmt = select(RecentlyViewed).where(
        RecentlyViewed.user_id == user_id,
        RecentlyViewed.garment_source == garment_source,
        RecentlyViewed.garment_id == garment_id,
    )
    result = await session.execute(stmt)
    row = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if row is None:
        row = RecentlyViewed(
            id=new_id(),
            user_id=user_id,
            garment_source=garment_source,
            garment_id=garment_id,
            viewed_at=now,
        )
        session.add(row)
    else:
        row.viewed_at = now
    await session.flush()
    await _trim_recent(session, user_id)
    return row


async def _trim_recent(session: AsyncSession, user_id: UUID) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(days=RECENT_TTL_DAYS)
    await session.execute(
        delete(RecentlyViewed).where(
            RecentlyViewed.user_id == user_id,
            RecentlyViewed.viewed_at < cutoff,
        )
    )
    stmt = (
        select(RecentlyViewed)
        .where(RecentlyViewed.user_id == user_id)
        .order_by(RecentlyViewed.viewed_at.desc())
    )
    result = await session.execute(stmt)
    rows = list(result.scalars().all())
    for extra in rows[RECENT_CAP:]:
        await session.delete(extra)
    await session.flush()


async def list_recently_viewed(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 50,
) -> list[RecentlyViewed]:
    stmt = (
        select(RecentlyViewed)
        .where(RecentlyViewed.user_id == user_id)
        .order_by(RecentlyViewed.viewed_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def delete_recently_viewed(
    session: AsyncSession,
    *,
    user_id: UUID,
    garment_source: str,
    garment_id: UUID,
) -> bool:
    stmt = select(RecentlyViewed).where(
        RecentlyViewed.user_id == user_id,
        RecentlyViewed.garment_source == garment_source,
        RecentlyViewed.garment_id == garment_id,
    )
    result = await session.execute(stmt)
    row = result.scalar_one_or_none()
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    return True
