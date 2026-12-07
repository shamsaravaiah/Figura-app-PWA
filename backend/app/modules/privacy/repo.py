"""Privacy persistence helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.privacy.models import PrivacyRequest


async def create_request(
    session: AsyncSession,
    *,
    user_id: UUID,
    action: str,
    job_id: UUID | None = None,
) -> PrivacyRequest:
    row = PrivacyRequest(
        id=new_id(),
        user_id=user_id,
        action=action,
        status="queued",
        job_id=job_id,
    )
    session.add(row)
    await session.flush()
    return row


async def get_request(session: AsyncSession, request_id: UUID) -> PrivacyRequest | None:
    return await session.get(PrivacyRequest, request_id)


async def get_owned_request(
    session: AsyncSession, request_id: UUID, user_id: UUID
) -> PrivacyRequest | None:
    stmt = select(PrivacyRequest).where(
        PrivacyRequest.id == request_id,
        PrivacyRequest.user_id == user_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_requests(
    session: AsyncSession, user_id: UUID, *, limit: int = 50
) -> list[PrivacyRequest]:
    stmt = (
        select(PrivacyRequest)
        .where(PrivacyRequest.user_id == user_id)
        .order_by(PrivacyRequest.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def update_request(
    session: AsyncSession,
    row: PrivacyRequest,
    *,
    status: str | None = None,
    job_id: UUID | None = None,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> PrivacyRequest:
    if status is not None:
        row.status = status
    if job_id is not None:
        row.job_id = job_id
    if result is not None:
        row.result = result
    if error is not None:
        row.error = error
    if status in {"ready", "failed", "completed"}:
        row.completed_at = datetime.now(timezone.utc)
    await session.flush()
    return row
