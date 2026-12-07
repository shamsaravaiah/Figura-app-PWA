"""Try-on HTTP routes under /v1."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response

from app.core.auth import AuthUser, DbSession
from app.modules.tryon import service
from app.modules.tryon.schemas import (
    PersonPhotoCreate,
    PersonPhotoOut,
    SaveResultRequest,
    TryOnHistoryResponse,
    TryOnResultOut,
    TryOnSessionAccepted,
    TryOnSessionCreate,
    TryOnSessionOut,
)

router = APIRouter(prefix="/v1", tags=["tryon"])


@router.post("/tryon/person-photos", response_model=PersonPhotoOut)
async def post_person_photo(
    body: PersonPhotoCreate,
    session: DbSession,
    user: AuthUser,
) -> PersonPhotoOut:
    return await service.create_person_photo(session, user.id, body)


@router.delete("/tryon/person-photos/{photo_id}", status_code=204)
async def delete_person_photo(
    photo_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> Response:
    await service.delete_person_photo(session, user.id, photo_id)
    return Response(status_code=204)


@router.post("/tryon/sessions", response_model=TryOnSessionAccepted, status_code=202)
async def post_session(
    body: TryOnSessionCreate,
    session: DbSession,
    user: AuthUser,
) -> TryOnSessionAccepted:
    return await service.start_session(session, user.id, body)


@router.get("/tryon/sessions/{session_id}", response_model=TryOnSessionOut)
async def get_session(
    session_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> TryOnSessionOut:
    return await service.get_session(session, user.id, session_id)


@router.post("/tryon/results/{result_id}/save", response_model=TryOnResultOut)
async def save_result(
    result_id: UUID,
    session: DbSession,
    user: AuthUser,
    body: SaveResultRequest | None = None,
) -> TryOnResultOut:
    return await service.save_result(session, user.id, result_id, body)


@router.post("/tryon/results/{result_id}/discard", status_code=204)
async def discard_result(
    result_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> Response:
    await service.discard_result(session, user.id, result_id)
    return Response(status_code=204)


@router.get("/tryon/history", response_model=TryOnHistoryResponse)
async def get_history(
    session: DbSession,
    user: AuthUser,
) -> TryOnHistoryResponse:
    return await service.history(session, user.id)
