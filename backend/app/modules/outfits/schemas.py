"""Outfits request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

OutfitSlot = Literal["top", "bottom", "outerwear", "shoes", "bag", "accessory"]
CreatedBy = Literal["user", "stylist", "tryon"]


class ItemLayout(BaseModel):
    x: float | None = None
    y: float | None = None
    scale: float | None = None
    rotation: float | None = None
    z: int | None = None


class OutfitItemIn(BaseModel):
    garment_ref: str = Field(..., description="source:uuid")
    slot: OutfitSlot
    position: int = 0
    layout: ItemLayout | dict[str, Any] | None = None


class OutfitItemOut(BaseModel):
    id: UUID
    garment_ref: str
    garment_source: str
    garment_id: UUID
    slot: OutfitSlot
    position: int
    layout: dict[str, Any] | None = None

    model_config = {"from_attributes": True}


class OutfitCreate(BaseModel):
    name: str | None = None
    occasion: str | None = None
    season: str | None = None
    notes: str | None = None
    cover_asset_id: UUID | None = None
    created_by: CreatedBy = "user"
    items: list[OutfitItemIn] = Field(default_factory=list)


class OutfitPatch(BaseModel):
    name: str | None = None
    occasion: str | None = None
    season: str | None = None
    notes: str | None = None
    cover_asset_id: UUID | None = None
    items: list[OutfitItemIn] | None = None


class OutfitOut(BaseModel):
    id: UUID
    name: str | None = None
    occasion: str | None = None
    season: str | None = None
    notes: str | None = None
    cover_asset_id: UUID | None = None
    created_by: CreatedBy
    last_worn_at: datetime | None = None
    items: list[OutfitItemOut] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class OutfitListResponse(BaseModel):
    items: list[OutfitOut]
    next_cursor: str | None = None


class WornResponse(BaseModel):
    outfit_id: UUID
    worn_on: datetime
