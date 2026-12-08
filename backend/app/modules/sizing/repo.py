"""Sizing persistence helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.sizing.models import BodyMeasurement, SizeRecommendation


async def get_latest_measurement(
    session: AsyncSession,
    user_id: UUID,
) -> BodyMeasurement | None:
    stmt = (
        select(BodyMeasurement)
        .where(
            BodyMeasurement.user_id == user_id,
            BodyMeasurement.status == "ready",
        )
        .order_by(BodyMeasurement.measured_at.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()






async def create_pending_measurement(
    session: AsyncSession,
    *,
    user_id: UUID,
    sex_model: str,
    source_asset_id: UUID,
) -> BodyMeasurement:
    row = BodyMeasurement(
        id=new_id(),
        user_id=user_id,
        sizeapi_session_id="",
        sex_model=sex_model,
        measurements={},
        low_confidence=False,
        measured_at=datetime.now(timezone.utc),
        source_asset_id=source_asset_id,
        status="pending",
    )
    session.add(row)
    await session.flush()
    return row


async def finalize_measurement(
    session: AsyncSession,
    row: BodyMeasurement,
    *,
    sizeapi_session_id: str,
    measurements: dict[str, Any],
    low_confidence: bool,
    status: str = "ready",
    error_code: str | None = None,
    notes: str | None = None,
) -> BodyMeasurement:
    row.sizeapi_session_id = sizeapi_session_id
    row.measurements = measurements
    row.low_confidence = low_confidence
    row.measured_at = datetime.now(timezone.utc)
    row.status = status
    row.error_code = error_code
    row.notes = notes
    await session.flush()
    return row




async def hard_delete_measurements(session: AsyncSession, user_id: UUID) -> None:
    await session.execute(
        delete(SizeRecommendation).where(SizeRecommendation.user_id == user_id)
    )
    await session.execute(delete(BodyMeasurement).where(BodyMeasurement.user_id == user_id))
    await session.flush()
