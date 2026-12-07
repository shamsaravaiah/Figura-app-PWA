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


async def list_measurements(
    session: AsyncSession,
    user_id: UUID,
) -> list[BodyMeasurement]:
    stmt = (
        select(BodyMeasurement)
        .where(
            BodyMeasurement.user_id == user_id,
            BodyMeasurement.status != "deleted",
        )
        .order_by(BodyMeasurement.measured_at.desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_measurement(
    session: AsyncSession,
    measurement_id: UUID,
) -> BodyMeasurement | None:
    return await session.get(BodyMeasurement, measurement_id)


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


async def soft_delete_measurements(session: AsyncSession, user_id: UUID) -> int:
    rows = await list_measurements(session, user_id)
    for row in rows:
        row.status = "deleted"
        row.measurements = {}
        row.sizeapi_session_id = ""
    await session.flush()
    return len(rows)


async def hard_delete_measurements(session: AsyncSession, user_id: UUID) -> None:
    await session.execute(
        delete(SizeRecommendation).where(SizeRecommendation.user_id == user_id)
    )
    await session.execute(delete(BodyMeasurement).where(BodyMeasurement.user_id == user_id))
    await session.flush()


async def upsert_recommendation(
    session: AsyncSession,
    *,
    user_id: UUID,
    measurement_id: UUID,
    size_chart_id: UUID | None,
    sizeapi_category: str,
    garment_source: str,
    garment_id: UUID,
    size: str,
    confidence: float | None,
    alternatives: list[Any] | None,
    fit_notes: str | None,
    return_risk: str | None,
    raw: dict[str, Any] | None,
) -> SizeRecommendation:
    stmt = (
        select(SizeRecommendation)
        .where(
            SizeRecommendation.user_id == user_id,
            SizeRecommendation.measurement_id == measurement_id,
            SizeRecommendation.sizeapi_category == sizeapi_category,
            SizeRecommendation.garment_source == garment_source,
            SizeRecommendation.garment_id == garment_id,
        )
        .limit(1)
    )
    result = await session.execute(stmt)
    existing = result.scalar_one_or_none()
    if existing is not None:
        existing.size = size
        existing.confidence = confidence
        existing.alternatives = alternatives
        existing.fit_notes = fit_notes
        existing.return_risk = return_risk
        existing.raw = raw
        existing.size_chart_id = size_chart_id
        await session.flush()
        return existing

    row = SizeRecommendation(
        id=new_id(),
        user_id=user_id,
        measurement_id=measurement_id,
        size_chart_id=size_chart_id,
        sizeapi_category=sizeapi_category,
        garment_source=garment_source,
        garment_id=garment_id,
        size=size,
        confidence=confidence,
        alternatives=alternatives,
        fit_notes=fit_notes,
        return_risk=return_risk,
        raw=raw,
    )
    session.add(row)
    await session.flush()
    return row
