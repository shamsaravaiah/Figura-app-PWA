"""Profile ORM models (schema: profile)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin


class Profile(Base, TimestampMixin):
    __tablename__ = "profiles"
    __table_args__ = {"schema": "profile"}

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    gender_identity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    catalog_pref: Mapped[str | None] = mapped_column(String(32), nullable=True)  # menswear|womenswear|both
    birth_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    body_shape: Mapped[str | None] = mapped_column(String(64), nullable=True)
    skin_tone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    undertone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hair_colour: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fit_pref: Mapped[str | None] = mapped_column(String(32), nullable=True)  # slim|regular|relaxed
    usual_size_tops: Mapped[str | None] = mapped_column(String(32), nullable=True)
    usual_size_bottoms: Mapped[str | None] = mapped_column(String(32), nullable=True)
    usual_size_shoes: Mapped[str | None] = mapped_column(String(32), nullable=True)
    budget: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="SEK")
    occupation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    dress_code: Mapped[str | None] = mapped_column(String(120), nullable=True)
    climate_sensitivity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    second_hand_interest: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    sizing_body_model: Mapped[str | None] = mapped_column(String(16), nullable=True)  # male|female
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class StylePreference(Base, TimestampMixin):
    __tablename__ = "style_preferences"
    __table_args__ = {"schema": "profile"}

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    styles: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    brands: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    colors_love: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    colors_avoid: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    patterns_avoid: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    occasions: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    materials_avoid: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    answered_questions: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class TasteVector(Base):
    __tablename__ = "taste_vectors"
    __table_args__ = {"schema": "profile"}
    __mapper_args__ = {"eager_defaults": True}  # see TimestampMixin in app/core/db.py

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    vector: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    signal_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
