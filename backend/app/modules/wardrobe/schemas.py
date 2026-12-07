"""Wardrobe request/response schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.wardrobe.tags import GarmentTags

GarmentSource = Literal["upload", "link", "catalog_copy", "ootd"]
GarmentStatus = Literal["pending", "processing", "ready", "needs_review", "archived"]
SortKey = Literal["recent", "most_worn", "least_worn", "name"]


class WardrobeItemCreate(BaseModel):
    """Register one or more uploaded media assets as wardrobe garments."""

    image_asset_ids: list[UUID] = Field(..., min_length=1, max_length=20)
    source: GarmentSource = "upload"
    source_ref: str | None = None
    name: str | None = None
    brand: str | None = None


class WardrobeItemPatch(BaseModel):
    name: str | None = None
    brand: str | None = None
    favourite: bool | None = None
    archived: bool | None = None
    notes: str | None = None
    category: str | None = None
    subcategory: str | None = None
    primary_color: str | None = None
    formality: int | None = Field(default=None, ge=1, le=5)
    seasons: list[str] | None = None
    occasions: list[str] | None = None


class TagsPatch(BaseModel):
    """Partial tag edit; fields become source=user."""

    tags: dict[str, Any] = Field(..., min_length=1)


class WornRequest(BaseModel):
    worn_on: date | None = None
    note: str | None = None
    outfit_id: UUID | None = None


class WardrobeItemOut(BaseModel):
    id: UUID
    owner_id: UUID
    source: GarmentSource
    source_ref: str | None = None
    image_asset_id: UUID | None = None
    cutout_asset_id: UUID | None = None
    status: GarmentStatus
    name: str | None = None
    brand: str | None = None
    category: str | None = None
    subcategory: str | None = None
    primary_color: str | None = None
    formality: int | None = None
    seasons: list[str] | None = None
    occasions: list[str] | None = None
    tags: GarmentTags | dict[str, Any] | None = None
    favourite: bool = False
    wear_count: int = 0
    last_worn_at: datetime | None = None
    archived: bool = False
    notes: str | None = None
    image_url: str | None = None
    cutout_url: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    job_id: UUID | None = None

    model_config = {"from_attributes": True}


class WardrobeListResponse(BaseModel):
    items: list[WardrobeItemOut]
    next_cursor: str | None = None


class WearLogOut(BaseModel):
    id: UUID
    garment_id: UUID | None = None
    outfit_id: UUID | None = None
    worn_on: date
    note: str | None = None
    wear_count: int

    model_config = {"from_attributes": True}


class CategoryCount(BaseModel):
    category: str
    count: int


class ColorCount(BaseModel):
    color: str
    count: int


class ClosetGap(BaseModel):
    code: str
    message: str


class WardrobeInsights(BaseModel):
    total_items: int
    ready_items: int
    by_category: list[CategoryCount]
    by_color: list[ColorCount]
    favourites: int
    unworn_30d: int
    gaps: list[ClosetGap]
