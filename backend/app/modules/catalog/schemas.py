"""Catalog request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

GenderTarget = Literal["men", "women", "unisex"]
ChartSource = Literal["catalog", "link", "generic"]


class CatalogImportItem(BaseModel):
    """One product from Products API mapping or admin body override."""

    external_id: str
    name: str | None = None
    brand: str | None = None
    price: float | None = None
    currency: str = "SEK"
    gender_target: GenderTarget | str | None = None
    in_stock: bool = True
    sizes: list[str] = Field(default_factory=list)
    product_url: str | None = None
    image_url: str | None = None
    size_chart: dict[str, Any] | None = None
    popularity: float | None = None
    tags: dict[str, Any] | None = None


class CatalogImportRequest(BaseModel):
    """Admin import scope + optional manual items override."""

    hosts: list[str] | None = None
    prefix: str | None = None
    category: str | None = None
    category_id: int | None = None
    items: list[CatalogImportItem] = Field(default_factory=list)


class CatalogImportResult(BaseModel):
    upserted: int
    created: int
    updated: int
    tagging_queued: int
    source: Literal["products_api", "url", "body", "empty"]
    sites_ok: int = 0
    sites_failed: int = 0


class CatalogItemOut(BaseModel):
    id: UUID
    external_id: str
    name: str | None = None
    brand: str | None = None
    price: float | None = None
    currency: str = "SEK"
    gender_target: str | None = None
    in_stock: bool = True
    sizes: list[str] | None = None
    product_url: str | None = None
    image_url: str | None = None
    image_asset_id: UUID | None = None
    cutout_asset_id: UUID | None = None
    category: str | None = None
    subcategory: str | None = None
    primary_color: str | None = None
    formality: int | None = None
    seasons: list[str] | None = None
    occasions: list[str] | None = None
    tags: dict[str, Any] | None = None
    size_chart_id: UUID | None = None
    popularity: float = 0.0
    status: str = "pending"
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class CatalogSearchResponse(BaseModel):
    items: list[CatalogItemOut]
    next_cursor: str | None = None


class SizeChartIn(BaseModel):
    sizeapi_category: str
    chart: dict[str, Any]
    source: ChartSource = "catalog"
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class SizeChartOut(BaseModel):
    id: UUID
    sizeapi_category: str
    chart: dict[str, Any]
    source: ChartSource | str
    confidence: float | None = None
    chart_hash: str | None = None
    registered_at: datetime | None = None

    model_config = {"from_attributes": True}


class CatalogGarmentView(BaseModel):
    """Unified garment view for stylist / sizing / try-on."""

    ref: str
    source: Literal["catalog"] = "catalog"
    id: UUID
    name: str | None = None
    brand: str | None = None
    price: float | None = None
    currency: str | None = None
    gender_target: str | None = None
    sizes: list[str] | None = None
    product_url: str | None = None
    image_url: str | None = None
    image_asset_id: UUID | None = None
    cutout_asset_id: UUID | None = None
    tags: dict[str, Any] | None = None
    size_chart_id: UUID | None = None
    embedding: list[float] | None = None
