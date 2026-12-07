"""Sizing HTTP routes under /v1."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response

from app.core.auth import AuthUser, DbSession
from app.modules.sizing import service
from app.modules.sizing.schemas import (
    MeasureAccepted,
    MeasureRequest,
    MeasurementsListResponse,
    SizeRecommendOut,
)

router = APIRouter(prefix="/v1", tags=["sizing"])


@router.post("/sizing/measure", response_model=MeasureAccepted, status_code=202)
async def post_measure(
    body: MeasureRequest,
    session: DbSession,
    user: AuthUser,
) -> MeasureAccepted:
    return await service.enqueue_measure(session, user.id, body)


@router.get("/sizing/measurements", response_model=MeasurementsListResponse)
async def get_measurements(
    session: DbSession,
    user: AuthUser,
) -> MeasurementsListResponse:
    return await service.list_measurements(session, user.id)


@router.delete("/sizing/measurements", status_code=204)
async def delete_measurements(
    session: DbSession,
    user: AuthUser,
) -> Response:
    await service.delete_measurements(session, user.id)
    return Response(status_code=204)


@router.get("/sizing/recommend", response_model=SizeRecommendOut)
async def get_recommend(
    session: DbSession,
    user: AuthUser,
    garment_ref: str = Query(..., description="source:uuid e.g. catalog:<uuid>"),
) -> SizeRecommendOut:
    return await service.recommend(session, user.id, garment_ref)
