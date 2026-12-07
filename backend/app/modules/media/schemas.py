"""Media request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

MediaKind = Literal[
    "garment",
    "cutout",
    "ootd",
    "body",
    "tryon_person",
    "tryon_result",
    "export",
]


class MediaUploadRequest(BaseModel):
    count: int = Field(default=1, ge=1, le=20)
    kind: MediaKind = "garment"


class MediaUploadSlot(BaseModel):
    asset_id: UUID
    upload_url: str
    blob_path: str


class MediaUploadResponse(BaseModel):
    uploads: list[MediaUploadSlot]


class MediaAssetOut(BaseModel):
    id: UUID
    owner_id: UUID | None = None
    kind: MediaKind
    container: str
    blob_path: str
    width: int | None = None
    height: int | None = None
    sha256: str | None = None
    content_type: str | None = None
    expires_at: datetime | None = None
    read_url: str

    model_config = {"from_attributes": True}
