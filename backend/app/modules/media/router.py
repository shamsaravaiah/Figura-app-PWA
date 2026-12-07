"""Media HTTP routes under /v1."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from app.core.auth import AuthUser, DbSession
from app.modules.media import service
from app.modules.media.schemas import MediaAssetOut, MediaUploadRequest, MediaUploadResponse

router = APIRouter(prefix="/v1", tags=["media"])


@router.post("/media/uploads", response_model=MediaUploadResponse)
async def create_uploads(
    body: MediaUploadRequest,
    session: DbSession,
    user: AuthUser,
) -> MediaUploadResponse:
    return await service.create_upload_slots(session, user.id, body)


@router.get("/media/{asset_id}", response_model=MediaAssetOut)
async def get_media(
    asset_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> MediaAssetOut:
    return await service.get_read_url(session, asset_id, user.id)
