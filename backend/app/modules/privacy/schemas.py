"""Privacy request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

PrivacyAction = Literal["export", "erase"]
PrivacyStatus = Literal["queued", "running", "ready", "failed", "completed"]


class PrivacyRequestOut(BaseModel):
    id: UUID
    action: PrivacyAction
    status: PrivacyStatus
    job_id: UUID | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None

    model_config = {"from_attributes": True}


class PrivacyRequestListResponse(BaseModel):
    items: list[PrivacyRequestOut]


class ExportAccepted(BaseModel):
    request_id: UUID
    job_id: UUID
    status: PrivacyStatus = "queued"
