"""Outfits ORM models (schema: outfits)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import new_id


class Outfit(Base, TimestampMixin):
    __tablename__ = "outfits"
    __table_args__ = {"schema": "outfits"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    occasion: Mapped[str | None] = mapped_column(String(64), nullable=True)
    season: Mapped[str | None] = mapped_column(String(32), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_asset_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(32), nullable=False, default="user")
    # user | stylist | tryon
    last_worn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OutfitItem(Base, TimestampMixin):
    __tablename__ = "outfit_items"
    __table_args__ = {"schema": "outfits"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    outfit_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    garment_source: Mapped[str] = mapped_column(String(16), nullable=False)
    # closet | link | catalog
    garment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    slot: Mapped[str] = mapped_column(String(32), nullable=False)
    # top | bottom | outerwear | shoes | bag | accessory
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    layout: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # {x, y, scale, rotation, z}
