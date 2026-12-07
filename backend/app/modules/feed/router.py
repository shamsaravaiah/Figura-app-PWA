"""Feed HTTP routes under /v1."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.core.auth import AuthUser, DbSession
from app.modules.feed import service
from app.modules.feed.schemas import FeedEventsRequest, FeedEventsResponse, FeedResponse

router = APIRouter(prefix="/v1", tags=["feed"])


@router.get("/feed", response_model=FeedResponse)
async def get_feed(
    session: DbSession,
    user: AuthUser,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
) -> FeedResponse:
    return await service.get_feed(session, user.id, cursor=cursor, limit=limit)


@router.post("/feed/events", response_model=FeedEventsResponse)
async def post_feed_events(
    body: FeedEventsRequest,
    session: DbSession,
    user: AuthUser,
) -> FeedEventsResponse:
    return await service.post_events(session, user.id, body)
