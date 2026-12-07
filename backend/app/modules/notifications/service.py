"""Notifications public service — subscriptions, inbox, notify_user."""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import NotFound
from app.core.jobs import enqueue_job
from app.core.pagination import decode_cursor, uuid_cursor
from app.core.types import JobKind
from app.modules.notifications import repo
from app.modules.notifications.schemas import (
    MarkReadRequest,
    MarkReadResponse,
    NotificationListResponse,
    NotificationOut,
    PushSubscriptionCreate,
    PushSubscriptionOut,
)

logger = logging.getLogger(__name__)


async def subscribe(
    session: AsyncSession,
    user_id: UUID,
    body: PushSubscriptionCreate,
) -> PushSubscriptionOut:
    row = await repo.upsert_subscription(
        session,
        user_id=user_id,
        endpoint=body.endpoint,
        p256dh=body.keys.p256dh,
        auth=body.keys.auth,
        user_agent=body.user_agent,
    )
    return PushSubscriptionOut.model_validate(row)


async def unsubscribe(
    session: AsyncSession,
    user_id: UUID,
    *,
    subscription_id: UUID | None = None,
    endpoint: str | None = None,
) -> None:
    ok = await repo.delete_subscription(
        session,
        user_id=user_id,
        subscription_id=subscription_id,
        endpoint=endpoint,
    )
    if not ok:
        raise NotFound(message="Push subscription not found")


async def list_notifications(
    session: AsyncSession,
    user_id: UUID,
    *,
    cursor: str | None = None,
    limit: int = 40,
) -> NotificationListResponse:
    after_id = None
    payload = decode_cursor(cursor)
    if payload and "id" in payload:
        after_id = UUID(payload["id"])
    rows = await repo.list_notifications(
        session, user_id, limit=limit + 1, after_id=after_id
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = uuid_cursor(rows[-1].id) if has_more and rows else None
    unread = await repo.unread_count(session, user_id)
    return NotificationListResponse(
        items=[NotificationOut.model_validate(r) for r in rows],
        next_cursor=next_cursor,
        unread_count=unread,
    )


async def mark_read(
    session: AsyncSession,
    user_id: UUID,
    body: MarkReadRequest,
) -> MarkReadResponse:
    marked = await repo.mark_read(
        session, user_id, ids=body.ids, mark_all=body.all
    )
    return MarkReadResponse(marked=marked)


async def notify_user(
    session: AsyncSession,
    user_id: UUID,
    *,
    kind: str,
    title: str,
    body: str | None = None,
    data: dict[str, Any] | None = None,
    push: bool = True,
    enqueue: bool = True,
) -> NotificationOut:
    """
    Create an in-app notification. Optionally enqueue a notify job for web push.
    When enqueue=False (worker path), send web push inline if VAPID keys are set.
    """
    row = await repo.create_notification(
        session,
        user_id=user_id,
        kind=kind,
        title=title,
        body=body,
        data=data,
    )
    out = NotificationOut.model_validate(row)

    if push and enqueue:
        await enqueue_job(
            session,
            kind=JobKind.NOTIFY,
            user_id=user_id,
            payload={
                "notification_id": str(row.id),
                "kind": kind,
                "title": title,
                "body": body,
                "data": data or {},
            },
        )
    elif push and not enqueue:
        await send_web_push(
            session,
            user_id,
            title=title,
            body=body,
            data={"notification_id": str(row.id), "kind": kind, **(data or {})},
        )
    return out


async def send_web_push(
    session: AsyncSession,
    user_id: UUID,
    *,
    title: str,
    body: str | None = None,
    data: dict[str, Any] | None = None,
) -> int:
    settings = get_settings()
    if not settings.vapid_private_key or not settings.vapid_public_key:
        return 0

    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        logger.warning("pywebpush not installed; skipping web push")
        return 0

    subs = await repo.list_subscriptions(session, user_id)
    sent = 0
    payload = json.dumps(
        {"title": title, "body": body or "", "data": data or {}},
        default=str,
    )
    for sub in subs:
        try:
            webpush(
                subscription_info={
                    "endpoint": sub.endpoint,
                    "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                },
                data=payload,
                vapid_private_key=settings.vapid_private_key,
                vapid_claims={"sub": settings.vapid_subject},
            )
            sent += 1
        except WebPushException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            logger.info("web push failed for %s: %s", sub.id, exc)
            if status in {404, 410}:
                await repo.delete_subscription(
                    session, user_id=user_id, subscription_id=sub.id
                )
        except Exception:
            logger.exception("web push unexpected error for %s", sub.id)
    return sent


async def deliver_notification_job(
    session: AsyncSession,
    *,
    user_id: UUID,
    notification_id: UUID | None,
    title: str,
    body: str | None,
    data: dict[str, Any] | None,
    kind: str,
) -> int:
    """Worker entry: push an existing in-app notification via web push."""
    return await send_web_push(
        session,
        user_id,
        title=title,
        body=body,
        data={
            "notification_id": str(notification_id) if notification_id else None,
            "kind": kind,
            **(data or {}),
        },
    )
