"""Consent HTTP routes under /v1."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request

from app.core.auth import AuthUser, DbSession
from app.modules.consent import service
from app.modules.consent.schemas import (
    ConsentActionRequest,
    ConsentActionResponse,
    ConsentDocumentsResponse,
    ConsentsListResponse,
)

router = APIRouter(prefix="/v1", tags=["consent"])

PurposePath = Literal[
    "terms",
    "privacy",
    "personalisation",
    "body_photo",
    "tryon",
    "notifications",
    "calendar",
]


@router.get("/consents", response_model=ConsentsListResponse)
async def get_consents(session: DbSession, user: AuthUser) -> ConsentsListResponse:
    return await service.list_consents(session, user.id)


@router.get("/consents/documents", response_model=ConsentDocumentsResponse)
async def get_consent_documents(session: DbSession) -> ConsentDocumentsResponse:
    return await service.list_documents(session)


@router.post("/consents/{purpose}", response_model=ConsentActionResponse)
async def post_consent(
    purpose: PurposePath,
    body: ConsentActionRequest,
    request: Request,
    session: DbSession,
    user: AuthUser,
) -> ConsentActionResponse:
    client_ip = request.client.host if request.client else None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        client_ip = forwarded.split(",")[0].strip()
    return await service.record_action(
        session,
        user_id=user.id,
        purpose=purpose,
        action=body.action,
        method=body.method,
        ip=client_ip,
        user_agent=request.headers.get("user-agent"),
    )
