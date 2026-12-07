"""Try-on persistence helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.tryon.models import PersonPhoto, TryOnResult, TryOnSession


async def create_person_photo(
    session: AsyncSession,
    *,
    user_id: UUID,
    asset_id: UUID,
    remember: bool,
) -> PersonPhoto:
    row = PersonPhoto(
        id=new_id(),
        user_id=user_id,
        asset_id=asset_id,
        remember=remember,
    )
    session.add(row)
    await session.flush()
    return row


async def get_person_photo(
    session: AsyncSession,
    photo_id: UUID,
) -> PersonPhoto | None:
    return await session.get(PersonPhoto, photo_id)


async def get_owned_person_photo(
    session: AsyncSession,
    photo_id: UUID,
    user_id: UUID,
) -> PersonPhoto | None:
    stmt = select(PersonPhoto).where(
        PersonPhoto.id == photo_id,
        PersonPhoto.user_id == user_id,
        PersonPhoto.deleted_at.is_(None),
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def soft_delete_person_photo(session: AsyncSession, photo: PersonPhoto) -> None:
    photo.deleted_at = datetime.now(timezone.utc)
    await session.flush()


async def create_session(
    session: AsyncSession,
    *,
    user_id: UUID,
    person_photo_id: UUID,
    garment_refs: list[dict[str, Any]],
    queue_position: int,
    sample_count: int = 1,
) -> TryOnSession:
    row = TryOnSession(
        id=new_id(),
        user_id=user_id,
        person_photo_id=person_photo_id,
        garment_refs=garment_refs,
        status="queued",
        queue_position=queue_position,
        sample_count=sample_count,
    )
    session.add(row)
    await session.flush()
    return row


async def get_session(session: AsyncSession, session_id: UUID) -> TryOnSession | None:
    return await session.get(TryOnSession, session_id)


async def get_owned_session(
    session: AsyncSession,
    session_id: UUID,
    user_id: UUID,
) -> TryOnSession | None:
    stmt = select(TryOnSession).where(
        TryOnSession.id == session_id,
        TryOnSession.user_id == user_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def set_session_job(
    session: AsyncSession,
    row: TryOnSession,
    job_id: UUID,
) -> TryOnSession:
    row.job_id = job_id
    await session.flush()
    return row


async def update_session(
    session: AsyncSession,
    row: TryOnSession,
    *,
    status: str | None = None,
    region: str | None = None,
    error_code: str | None = None,
    queue_position: int | None = None,
) -> TryOnSession:
    if status is not None:
        row.status = status
    if region is not None:
        row.region = region
    if error_code is not None:
        row.error_code = error_code
    if queue_position is not None:
        row.queue_position = queue_position
    await session.flush()
    return row


async def create_result(
    session: AsyncSession,
    *,
    tryon_session_id: UUID,
    user_id: UUID,
    asset_id: UUID,
) -> TryOnResult:
    row = TryOnResult(
        id=new_id(),
        session_id=tryon_session_id,
        user_id=user_id,
        asset_id=asset_id,
        decision="pending",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    session.add(row)
    await session.flush()
    return row


async def get_result(session: AsyncSession, result_id: UUID) -> TryOnResult | None:
    return await session.get(TryOnResult, result_id)


async def get_owned_result(
    session: AsyncSession,
    result_id: UUID,
    user_id: UUID,
) -> TryOnResult | None:
    stmt = select(TryOnResult).where(
        TryOnResult.id == result_id,
        TryOnResult.user_id == user_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_results_for_session(
    session: AsyncSession,
    tryon_session_id: UUID,
) -> list[TryOnResult]:
    stmt = (
        select(TryOnResult)
        .where(TryOnResult.session_id == tryon_session_id)
        .order_by(TryOnResult.created_at.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_saved_history(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 50,
) -> list[TryOnResult]:
    stmt = (
        select(TryOnResult)
        .where(TryOnResult.user_id == user_id, TryOnResult.decision == "saved")
        .order_by(TryOnResult.decided_at.desc().nullslast(), TryOnResult.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def set_decision(
    session: AsyncSession,
    row: TryOnResult,
    decision: str,
    *,
    outfit_id: UUID | None = None,
) -> TryOnResult:
    row.decision = decision
    row.decided_at = datetime.now(timezone.utc)
    if outfit_id is not None:
        row.outfit_id = outfit_id
    if decision == "saved":
        row.expires_at = None
    await session.flush()
    return row
