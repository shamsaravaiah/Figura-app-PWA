"""Sizing ORM models (schema: sizing)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Float, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import new_id


class BodyMeasurement(Base, TimestampMixin):
    __tablename__ = "body_measurements"
    __table_args__ = {"schema": "sizing"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    sizeapi_session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    sex_model: Mapped[str] = mapped_column(String(16), nullable=False)  # male|female
    measurements: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    low_confidence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_asset_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ready")
    # ready | pending | failed | deleted
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class SizeRecommendation(Base, TimestampMixin):
    __tablename__ = "size_recommendations"
    __table_args__ = {"schema": "sizing"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    measurement_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    size_chart_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    sizeapi_category: Mapped[str] = mapped_column(String(128), nullable=False)
    garment_source: Mapped[str] = mapped_column(String(16), nullable=False)
    garment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    size: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    alternatives: Mapped[list[Any] | None] = mapped_column(JSONB, nullable=True)
    fit_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    return_risk: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
