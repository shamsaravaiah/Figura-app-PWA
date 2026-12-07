"""Ingest request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class IngestLinkRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)


class IngestLinkResponse(BaseModel):
    job_id: UUID
    status: str
    cached: bool = False
    link_item_id: UUID | None = None


class IngestJobOut(BaseModel):
    id: UUID
    user_id: UUID
    url: str
    canonical_url: str | None = None
    status: str
    error_code: str | None = None
    error_message: str | None = None
    link_item_id: UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class LinkItemOut(BaseModel):
    id: UUID
    canonical_url: str
    retailer: str | None = None
    name: str | None = None
    brand: str | None = None
    price: float | None = None
    currency: str | None = None
    sizes: list[str] | None = None
    images: list[str] | None = None
    description: str | None = None
    image_asset_id: UUID | None = None
    cutout_asset_id: UUID | None = None
    tags: dict[str, Any] | None = None
    size_chart_id: UUID | None = None
    status: str
    fetched_at: datetime | None = None

    model_config = {"from_attributes": True}


class RecentlyViewedItem(BaseModel):
    ref: str
    source: Literal["closet", "link", "catalog"]
    id: UUID
    viewed_at: datetime
    name: str | None = None
    brand: str | None = None
    image_url: str | None = None
    status: str | None = None


class RecentlyViewedResponse(BaseModel):
    items: list[RecentlyViewedItem]


class SaveToWardrobeResponse(BaseModel):
    garment_id: UUID
    ref: str
