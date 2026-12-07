from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class GarmentSource(StrEnum):
    CLOSET = "closet"
    LINK = "link"
    CATALOG = "catalog"


class GarmentRef(BaseModel):
    source: GarmentSource
    id: UUID

    def key(self) -> str:
        return f"{self.source.value}:{self.id}"

    @classmethod
    def parse(cls, value: str) -> "GarmentRef":
        source, raw_id = value.split(":", 1)
        return cls(source=GarmentSource(source), id=UUID(raw_id))


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class JobKind(StrEnum):
    TAGGING = "tagging"
    INGEST = "ingest"
    TRYON = "tryon"
    SIZING = "sizing"
    PRIVACY = "privacy"
    NOTIFY = "notify"
    TASTE = "taste"
    MEDIA = "media"
    CATALOG_TAG = "catalog_tag"


QueueName = Literal["tagging", "ingest", "tryon", "sizing", "privacy", "notify"]

BLOB_CONTAINERS = (
    "garments",
    "garments-cutout",
    "body-private",
    "tryon-results",
    "ootd",
    "exports",
)

OnboardingState = Literal[
    "new",
    "consents",
    "basics",
    "style",
    "fit",
    "complete",
]

Cursor = Annotated[str | None, Field(default=None)]
