"""Sizing request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

SexModel = Literal["male", "female"]


class MeasureRequest(BaseModel):
    media_asset_id: UUID
    sex_model: SexModel | None = None


class MeasureAccepted(BaseModel):
    job_id: UUID
    status: Literal["queued"] = "queued"


class MeasurementOut(BaseModel):
    id: UUID
    sex_model: SexModel
    measurements: dict[str, Any]
    low_confidence: bool
    measured_at: datetime
    status: str
    error_code: str | None = None
    notes: str | None = None

    model_config = {"from_attributes": True}


class MeasurementsListResponse(BaseModel):
    items: list[MeasurementOut]


class SizeRecommendOut(BaseModel):
    size: str
    confidence: float | None = None
    alternatives: list[str] = Field(default_factory=list)
    fit_notes: str | None = None
    return_risk: str | None = None
    sizeapi_category: str
    measurement_id: UUID
    garment_ref: str
    cached: bool = False
