"""Feed public service — ranked feed + batched events."""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.jobs import enqueue_job
from app.core.types import GarmentRef, JobKind
from app.modules.feed import ranking, repo
from app.modules.feed.schemas import (
    STRONG_EVENTS,
    FeedEventsRequest,
    FeedEventsResponse,
    FeedResponse,
)

logger = logging.getLogger(__name__)


async def get_feed(
    session: AsyncSession,
    user_id: UUID,
    *,
    cursor: str | None = None,
    limit: int = 20,
) -> FeedResponse:
    items, next_cursor, cached = await ranking.page_feed(
        session,
        user_id,
        cursor=cursor,
        limit=min(max(limit, 1), 50),
    )
    return FeedResponse(items=items, next_cursor=next_cursor, cached=cached)


async def post_events(
    session: AsyncSession,
    user_id: UUID,
    body: FeedEventsRequest,
) -> FeedEventsResponse:
    parsed: list[dict] = []
    strong = False
    for ev in body.events:
        try:
            ref = GarmentRef.parse(ev.garment_ref)
        except Exception as exc:
            raise AppError(
                code="invalid_garment_ref",
                message=f"Invalid garment_ref: {ev.garment_ref}",
                status_code=400,
            ) from exc
        parsed.append(
            {
                "garment_source": ref.source.value,
                "garment_id": ref.id,
                "event": ev.event,
                "context": ev.context,
            }
        )
        if ev.event in STRONG_EVENTS:
            strong = True

    accepted = await repo.insert_events(session, user_id=user_id, events=parsed)

    taste_queued = False
    if strong:
        await ranking.invalidate_feed_cache(user_id)
        await enqueue_job(
            session,
            kind=JobKind.TASTE,
            user_id=user_id,
            payload={"reason": "strong_feed_events", "event_count": accepted},
        )
        taste_queued = True

    return FeedEventsResponse(accepted=accepted, taste_recompute_queued=taste_queued)
