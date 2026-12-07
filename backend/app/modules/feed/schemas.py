"""Feed request/response schemas."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

FeedEventType = Literal[
    "impression",
    "open",
    "like",
    "dislike",
    "save",
    "skip",
    "tryon",
    "size_check",
    "add_to_outfit",
]

STRONG_EVENTS = frozenset({"like", "save", "tryon"})


class FeedItemOut(BaseModel):
    id: UUID
    ref: str
    name: str | None = None
    brand: str | None = None
    price: float | None = None
    currency: str | None = None
    image_url: str | None = None
    gender_target: str | None = None
    category: str | None = None
    subcategory: str | None = None
    primary_color: str | None = None
    score: float | None = None
    reason: str | None = None


class FeedResponse(BaseModel):
    items: list[FeedItemOut]
    next_cursor: str | None = None
    cached: bool = False


class FeedEventIn(BaseModel):
    garment_ref: str = Field(..., description="source:uuid e.g. catalog:<uuid>")
    event: FeedEventType
    context: dict[str, Any] | None = None


class FeedEventsRequest(BaseModel):
    events: list[FeedEventIn] = Field(..., min_length=1, max_length=100)


class FeedEventsResponse(BaseModel):
    accepted: int
    taste_recompute_queued: bool = False
