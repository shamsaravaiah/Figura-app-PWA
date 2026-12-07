"""Identity request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.types import OnboardingState


class OAuthRequest(BaseModel):
    id_token: str = Field(..., min_length=1)


class OtpStartRequest(BaseModel):
    channel: Literal["email", "phone"]
    identifier: str = Field(..., min_length=3, max_length=320)


class OtpStartResponse(BaseModel):
    ok: bool = True
    channel: Literal["email", "phone"]
    identifier: str
    expires_in_seconds: int = 600


class OtpVerifyRequest(BaseModel):
    channel: Literal["email", "phone"]
    identifier: str = Field(..., min_length=3, max_length=320)
    code: str = Field(..., min_length=4, max_length=12)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: "UserOut"


class UserOut(BaseModel):
    id: UUID
    email: str | None = None
    phone: str | None = None
    display_name: str | None = None
    role: Literal["user", "admin"]
    onboarding_state: OnboardingState
    status: Literal["active", "disabled", "erasing", "erased"]
    last_seen_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MeResponse(UserOut):
    pass


class DeleteMeResponse(BaseModel):
    status: Literal["erasing"]
    message: str = "Account erasure queued"


class MessageResponse(BaseModel):
    ok: bool = True


# Rebuild forward refs
TokenResponse.model_rebuild()
