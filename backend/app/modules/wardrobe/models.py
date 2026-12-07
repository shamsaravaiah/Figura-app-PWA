"""Wardrobe ORM models (schema: wardrobe)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, Date, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import new_id


class Garment(Base, TimestampMixin):
    __tablename__ = "garments"
    __table_args__ = {"schema": "wardrobe"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    owner_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    # upload | link | catalog_copy | ootd
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="upload")
    source_ref: Mapped[str | None] = mapped_column(String(320), nullable=True)
    image_asset_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    cutout_asset_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    # pending | processing | ready | needs_review | archived
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    subcategory: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    primary_color: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    formality: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    seasons: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    occasions: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    tags: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    favourite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    wear_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_worn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # pipeline bookkeeping for idempotent stages
    pipeline_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gender_target: Mapped[str | None] = mapped_column(String(16), nullable=True)


class WearLog(Base, TimestampMixin):
    __tablename__ = "wear_log"
    __table_args__ = {"schema": "wardrobe"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    garment_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True, index=True
    )
    outfit_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True, index=True
    )
    worn_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
