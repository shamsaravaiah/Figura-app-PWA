"""Feed ORM models (schema: feed)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id


class FeedEvent(Base):
    __tablename__ = "feed_events"
    __table_args__ = {"schema": "feed"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    # closet | link | catalog
    garment_source: Mapped[str] = mapped_column(String(16), nullable=False)
    garment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    # impression | open | like | dislike | save | skip | tryon | size_check | add_to_outfit
    event: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class FeedImpression(Base):
    __tablename__ = "feed_impressions"
    __table_args__ = {"schema": "feed"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    garment_source: Mapped[str] = mapped_column(String(16), nullable=False, default="catalog")
    garment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    feed_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
