"""Catalog ORM models (schema: catalog)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import new_id


class CatalogItem(Base, TimestampMixin):
    __tablename__ = "catalog_items"
    __table_args__ = (
        UniqueConstraint("external_id", name="uq_catalog_items_external_id"),
        {"schema": "catalog"},
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="SEK")
    gender_target: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    in_stock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    sizes: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    product_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_asset_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    cutout_asset_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    # Indexed tag mirrors (same as wardrobe) for filters / feed
    category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    subcategory: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    primary_color: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    formality: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    seasons: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    occasions: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    tags: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    size_chart_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True, index=True
    )
    popularity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # pending | processing | ready | failed
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)


class SizeChart(Base, TimestampMixin):
    __tablename__ = "size_charts"
    __table_args__ = {"schema": "catalog"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    sizeapi_category: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    chart: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # catalog | link | generic
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="catalog")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    chart_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
