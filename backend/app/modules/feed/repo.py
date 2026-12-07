"""Feed persistence helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.feed.models import FeedEvent, FeedImpression


async def insert_events(
    session: AsyncSession,
    *,
    user_id: UUID,
    events: list[dict[str, Any]],
) -> int:
    count = 0
    for ev in events:
        row = FeedEvent(
            id=new_id(),
            user_id=user_id,
            garment_source=ev["garment_source"],
            garment_id=ev["garment_id"],
            event=ev["event"],
            context=ev.get("context"),
        )
        session.add(row)
        count += 1
        if ev["event"] == "impression":
            session.add(
                FeedImpression(
                    id=new_id(),
                    user_id=user_id,
                    garment_source=ev["garment_source"],
                    garment_id=ev["garment_id"],
                    position=(ev.get("context") or {}).get("position"),
                    feed_batch_id=(ev.get("context") or {}).get("feed_batch_id"),
                )
            )
    await session.flush()
    return count


async def disliked_or_hidden_ids(
    session: AsyncSession,
    user_id: UUID,
) -> set[UUID]:
    stmt = (
        select(FeedEvent.garment_id)
        .where(FeedEvent.user_id == user_id)
        .where(FeedEvent.event.in_(["dislike", "hide"]))
        .where(FeedEvent.garment_source == "catalog")
    )
    result = await session.execute(stmt)
    return set(result.scalars().all())


async def shown_in_last_hours(
    session: AsyncSession,
    user_id: UUID,
    *,
    hours: int = 48,
) -> set[UUID]:
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    stmt = (
        select(FeedImpression.garment_id)
        .where(FeedImpression.user_id == user_id)
        .where(FeedImpression.garment_source == "catalog")
        .where(FeedImpression.created_at >= since)
    )
    result = await session.execute(stmt)
    return set(result.scalars().all())


async def trending_ids(
    session: AsyncSession,
    *,
    hours: int = 24,
    limit: int = 50,
) -> list[UUID]:
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    stmt = (
        select(FeedEvent.garment_id, func.count().label("cnt"))
        .where(FeedEvent.garment_source == "catalog")
        .where(FeedEvent.event.in_(["like", "save", "tryon"]))
        .where(FeedEvent.created_at >= since)
        .group_by(FeedEvent.garment_id)
        .order_by(func.count().desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return [row[0] for row in result.all()]
