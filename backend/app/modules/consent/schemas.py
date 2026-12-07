"""Consent request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

ConsentPurpose = Literal[
    "terms",
    "privacy",
    "personalisation",
    "body_photo",
    "tryon",
    "notifications",
    "calendar",
]

ConsentAction = Literal["granted", "withdrawn"]
ConsentMethod = Literal["onboarding", "settings", "in_flow"]


class ConsentActionRequest(BaseModel):
    action: ConsentAction
    method: ConsentMethod = "settings"


class ConsentDocumentOut(BaseModel):
    id: UUID
    purpose: ConsentPurpose
    version: int
    title: str
    text_url: str | None = None
    body: str | None = None
    published_at: datetime
    is_required: bool

    model_config = {"from_attributes": True}


class ConsentStateOut(BaseModel):
    purpose: ConsentPurpose
    action: ConsentAction | None = None
    document_version: int | None = None
    is_required: bool = False
    granted: bool = False
    recorded_at: datetime | None = None


class ConsentRecordOut(BaseModel):
    id: UUID
    purpose: ConsentPurpose
    document_version: int
    action: ConsentAction
    method: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ConsentsListResponse(BaseModel):
    items: list[ConsentStateOut]


class ConsentDocumentsResponse(BaseModel):
    items: list[ConsentDocumentOut]


class ConsentActionResponse(BaseModel):
    purpose: ConsentPurpose
    action: ConsentAction
    document_version: int
    created_at: datetime
