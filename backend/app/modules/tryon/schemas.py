"""Try-on request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.types import GarmentRef

Decision = Literal["pending", "saved", "discarded"]
SessionStatus = Literal["queued", "running", "succeeded", "failed"]


class PersonPhotoCreate(BaseModel):
    media_asset_id: UUID
    remember: bool = False


class PersonPhotoOut(BaseModel):
    id: UUID
    asset_id: UUID
    remember: bool
    read_url: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class TryOnSessionCreate(BaseModel):
    person_photo_id: UUID
    garment_refs: list[str] = Field(..., min_length=1, max_length=3)
    sample_count: int = Field(default=1, ge=1, le=4)


class TryOnSessionAccepted(BaseModel):
    session_id: UUID
    job_id: UUID
    queue_position: int
    status: SessionStatus = "queued"


class TryOnResultOut(BaseModel):
    id: UUID
    session_id: UUID
    asset_id: UUID
    decision: Decision
    outfit_id: UUID | None = None
    decided_at: datetime | None = None
    expires_at: datetime | None = None
    read_url: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class TryOnSessionOut(BaseModel):
    id: UUID
    person_photo_id: UUID
    garment_refs: list[Any]
    region: str | None = None
    status: SessionStatus
    queue_position: int | None = None
    job_id: UUID | None = None
    error_code: str | None = None
    sample_count: int = 1
    results: list[TryOnResultOut] = Field(default_factory=list)
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class SaveResultRequest(BaseModel):
    outfit_id: UUID | None = None


class TryOnHistoryResponse(BaseModel):
    items: list[TryOnResultOut]


def parse_garment_refs(values: list[str]) -> list[GarmentRef]:
    return [GarmentRef.parse(v) for v in values]
