"""Admin request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.catalog.schemas import CatalogImportRequest, CatalogImportResult

DegradationLevel = Literal["normal", "busy", "heavy", "protect"]


class FeatureFlagOut(BaseModel):
    name: str
    value: str
    description: str | None = None


class FeatureFlagListResponse(BaseModel):
    items: list[FeatureFlagOut]
    degradation_level: DegradationLevel = "normal"


class FeatureFlagPut(BaseModel):
    value: str
    description: str | None = None


class AdminStats(BaseModel):
    users: int = 0
    active_users: int = 0
    garments: int = 0
    catalog_items: int = 0
    outfits: int = 0
    jobs_queued: int = 0
    jobs_failed: int = 0
    tryon_sessions: int = 0
    degradation_level: DegradationLevel = "normal"


class JobOut(BaseModel):
    id: UUID
    user_id: UUID | None = None
    kind: str
    status: str
    progress: int = 0
    error: str | None = None
    attempts: int = 0
    created_at: datetime | None = None
    completed_at: datetime | None = None
    result: dict[str, Any] | None = None

    model_config = {"from_attributes": True}


class JobListResponse(BaseModel):
    items: list[JobOut]


class JobRetryResponse(BaseModel):
    id: UUID
    status: str


class CatalogReprocessRequest(BaseModel):
    item_ids: list[UUID] = Field(default_factory=list)
    all_untagged: bool = False


class CatalogReprocessResult(BaseModel):
    queued: int


class DisableUserResponse(BaseModel):
    id: UUID
    status: str


# Re-export for router convenience
__all__ = [
    "AdminStats",
    "CatalogImportRequest",
    "CatalogImportResult",
    "CatalogReprocessRequest",
    "CatalogReprocessResult",
    "DegradationLevel",
    "DisableUserResponse",
    "FeatureFlagListResponse",
    "FeatureFlagOut",
    "FeatureFlagPut",
    "JobListResponse",
    "JobOut",
    "JobRetryResponse",
]
