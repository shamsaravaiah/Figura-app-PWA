"""Privacy HTTP routes under /v1/privacy."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.auth import AuthUser, DbSession
from app.modules.privacy import service
from app.modules.privacy.schemas import ExportAccepted, PrivacyRequestListResponse

router = APIRouter(prefix="/v1/privacy", tags=["privacy"])


@router.post("/export", response_model=ExportAccepted, status_code=202)
async def post_export(session: DbSession, user: AuthUser) -> ExportAccepted:
    return await service.request_export(session, user.id)


@router.get("/requests", response_model=PrivacyRequestListResponse)
async def get_requests(
    session: DbSession, user: AuthUser
) -> PrivacyRequestListResponse:
    return await service.list_requests(session, user.id)
