"""Notifications request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class PushSubscriptionKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscriptionCreate(BaseModel):
    endpoint: str
    keys: PushSubscriptionKeys
    user_agent: str | None = None


class PushSubscriptionOut(BaseModel):
    id: UUID
    endpoint: str
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class NotificationOut(BaseModel):
    id: UUID
    kind: str
    title: str
    body: str | None = None
    data: dict[str, Any] | None = None
    read_at: datetime | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class NotificationListResponse(BaseModel):
    items: list[NotificationOut]
    next_cursor: str | None = None
    unread_count: int = 0


class MarkReadRequest(BaseModel):
    ids: list[UUID] = Field(default_factory=list)
    all: bool = False


class MarkReadResponse(BaseModel):
    marked: int


class NotifyRequest(BaseModel):
    """Internal/worker payload shape (also used by service.notify_user)."""

    kind: str
    title: str
    body: str | None = None
    data: dict[str, Any] | None = None
    push: bool = True
