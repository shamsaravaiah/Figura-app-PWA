"""Notifications HTTP routes under /v1/notifications."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.core.auth import AuthUser, DbSession
from app.modules.notifications import service
from app.modules.notifications.schemas import (
    MarkReadRequest,
    MarkReadResponse,
    NotificationListResponse,
    PushSubscriptionCreate,
    PushSubscriptionOut,
)

router = APIRouter(prefix="/v1/notifications", tags=["notifications"])


@router.post("/subscriptions", response_model=PushSubscriptionOut)
async def post_subscription(
    body: PushSubscriptionCreate,
    session: DbSession,
    user: AuthUser,
) -> PushSubscriptionOut:
    return await service.subscribe(session, user.id, body)


@router.delete("/subscriptions", status_code=204)
async def delete_subscription(
    session: DbSession,
    user: AuthUser,
    subscription_id: UUID | None = Query(default=None),
    endpoint: str | None = Query(default=None),
) -> Response:
    await service.unsubscribe(
        session, user.id, subscription_id=subscription_id, endpoint=endpoint
    )
    return Response(status_code=204)


@router.get("", response_model=NotificationListResponse)
async def get_notifications(
    session: DbSession,
    user: AuthUser,
    cursor: str | None = None,
    limit: int = Query(default=40, ge=1, le=100),
) -> NotificationListResponse:
    return await service.list_notifications(
        session, user.id, cursor=cursor, limit=limit
    )


@router.post("/read", response_model=MarkReadResponse)
async def post_read(
    body: MarkReadRequest,
    session: DbSession,
    user: AuthUser,
) -> MarkReadResponse:
    return await service.mark_read(session, user.id, body)
