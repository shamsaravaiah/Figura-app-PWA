"""Ingest + recently-viewed HTTP routes under /v1."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response, status

from app.core.auth import AuthUser, DbSession
from app.modules.ingest import service
from app.modules.ingest.schemas import (
    IngestJobOut,
    IngestLinkRequest,
    IngestLinkResponse,
    RecentlyViewedResponse,
    SaveToWardrobeResponse,
)

router = APIRouter(prefix="/v1", tags=["ingest"])


@router.post(
    "/ingest/links",
    response_model=IngestLinkResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_ingest_link(
    body: IngestLinkRequest,
    session: DbSession,
    user: AuthUser,
    response: Response,
) -> IngestLinkResponse:
    result = await service.ingest_link(session, user.id, body.url)
    if result.cached:
        response.status_code = status.HTTP_200_OK
    return result


@router.get("/ingest/jobs/{job_id}", response_model=IngestJobOut)
async def get_ingest_job(
    job_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> IngestJobOut:
    return await service.get_job(session, user.id, job_id)


@router.get("/recently-viewed", response_model=RecentlyViewedResponse)
async def get_recently_viewed(
    session: DbSession,
    user: AuthUser,
) -> RecentlyViewedResponse:
    return await service.list_recently_viewed(session, user.id)


@router.delete("/recently-viewed/{ref:path}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_recently_viewed(
    ref: str,
    session: DbSession,
    user: AuthUser,
) -> Response:
    await service.delete_recently_viewed(session, user.id, ref)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/recently-viewed/{ref:path}/save-to-wardrobe",
    response_model=SaveToWardrobeResponse,
)
async def save_recently_viewed_to_wardrobe(
    ref: str,
    session: DbSession,
    user: AuthUser,
) -> SaveToWardrobeResponse:
    return await service.save_to_wardrobe(session, user.id, ref)
