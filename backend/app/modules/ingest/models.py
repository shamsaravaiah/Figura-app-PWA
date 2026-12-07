"""Ingest ORM models (schema: ingest)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Float, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import new_id


class LinkItem(Base, TimestampMixin):
    __tablename__ = "link_items"
    __table_args__ = (
        UniqueConstraint("canonical_url", name="uq_link_items_canonical_url"),
        {"schema": "ingest"},
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    retailer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    sizes: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    images: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    materials: Mapped[str | None] = mapped_column(Text, nullable=True)
    colour_variants: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    image_asset_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    cutout_asset_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    tags: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    size_chart_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    # pending | processing | ready | failed
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IngestJob(Base, TimestampMixin):
    __tablename__ = "ingest_jobs"
    __table_args__ = {"schema": "ingest"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # queued | running | succeeded | failed
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    link_item_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    core_job_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)


class RecentlyViewed(Base):
    __tablename__ = "recently_viewed"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "garment_source", "garment_id", name="uq_recently_viewed_user_ref"
        ),
        {"schema": "ingest"},
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    # closet | link | catalog
    garment_source: Mapped[str] = mapped_column(String(16), nullable=False)
    garment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    viewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
