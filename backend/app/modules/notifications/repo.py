"""Notifications persistence helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.notifications.models import Notification, PushSubscription


async def upsert_subscription(
    session: AsyncSession,
    *,
    user_id: UUID,
    endpoint: str,
    p256dh: str,
    auth: str,
    user_agent: str | None = None,
) -> PushSubscription:
    stmt = select(PushSubscription).where(
        PushSubscription.user_id == user_id,
        PushSubscription.endpoint == endpoint,
    )
    result = await session.execute(stmt)
    row = result.scalar_one_or_none()
    if row is None:
        row = PushSubscription(
            id=new_id(),
            user_id=user_id,
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
            user_agent=user_agent,
        )
        session.add(row)
    else:
        row.p256dh = p256dh
        row.auth = auth
        if user_agent is not None:
            row.user_agent = user_agent
    await session.flush()
    return row


async def delete_subscription(
    session: AsyncSession,
    *,
    user_id: UUID,
    subscription_id: UUID | None = None,
    endpoint: str | None = None,
) -> bool:
    stmt = select(PushSubscription).where(PushSubscription.user_id == user_id)
    if subscription_id is not None:
        stmt = stmt.where(PushSubscription.id == subscription_id)
    elif endpoint is not None:
        stmt = stmt.where(PushSubscription.endpoint == endpoint)
    else:
        return False
    result = await session.execute(stmt)
    row = result.scalar_one_or_none()
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    return True


async def list_subscriptions(
    session: AsyncSession, user_id: UUID
) -> list[PushSubscription]:
    stmt = select(PushSubscription).where(PushSubscription.user_id == user_id)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def create_notification(
    session: AsyncSession,
    *,
    user_id: UUID,
    kind: str,
    title: str,
    body: str | None = None,
    data: dict[str, Any] | None = None,
) -> Notification:
    row = Notification(
        id=new_id(),
        user_id=user_id,
        kind=kind,
        title=title,
        body=body,
        data=data,
    )
    session.add(row)
    await session.flush()
    return row


async def list_notifications(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 40,
    after_id: UUID | None = None,
) -> list[Notification]:
    stmt = (
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    if after_id is not None:
        pivot = await session.get(Notification, after_id)
        if pivot is not None:
            stmt = (
                select(Notification)
                .where(
                    Notification.user_id == user_id,
                    Notification.created_at < pivot.created_at,
                )
                .order_by(Notification.created_at.desc())
                .limit(limit)
            )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def unread_count(session: AsyncSession, user_id: UUID) -> int:
    stmt = (
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
    )
    result = await session.execute(stmt)
    return int(result.scalar_one())


async def mark_read(
    session: AsyncSession,
    user_id: UUID,
    *,
    ids: list[UUID] | None = None,
    mark_all: bool = False,
) -> int:
    now = datetime.now(timezone.utc)
    if mark_all:
        result = await session.execute(
            update(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
            .values(read_at=now)
        )
        await session.flush()
        return int(result.rowcount or 0)
    if not ids:
        return 0
    result = await session.execute(
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.id.in_(ids),
            Notification.read_at.is_(None),
        )
        .values(read_at=now)
    )
    await session.flush()
    return int(result.rowcount or 0)
