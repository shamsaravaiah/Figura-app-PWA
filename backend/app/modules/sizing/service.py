"""Sizing public service — measure jobs + recommendations."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFound
from app.core.jobs import enqueue_job
from app.core.providers import size_api
from app.core.redis_client import get_redis
from app.core.types import GarmentRef, GarmentSource, JobKind
from app.modules.consent import service as consent_service
from app.modules.media import service as media_service
from app.modules.profile import service as profile_service
from app.modules.profile.schemas import ProfilePatch
from app.modules.sizing import repo
from app.modules.sizing.schemas import (
    MeasureAccepted,
    MeasureRequest,
    MeasurementOut,
    MeasurementsListResponse,
    SizeRecommendOut,
)

logger = logging.getLogger(__name__)

REC_CACHE_TTL = 60 * 60 * 6  # 6 hours
GENERIC_CHART: dict[str, Any] = {
    "size_system": "alpha",
    "basis": "body",
    "sizes": {
        "XS": {"chest_girth_cm": 84, "waist_girth_cm": 68, "hip_girth_cm": 90},
        "S": {"chest_girth_cm": 90, "waist_girth_cm": 74, "hip_girth_cm": 96},
        "M": {"chest_girth_cm": 96, "waist_girth_cm": 80, "hip_girth_cm": 102},
        "L": {"chest_girth_cm": 102, "waist_girth_cm": 86, "hip_girth_cm": 108},
        "XL": {"chest_girth_cm": 110, "waist_girth_cm": 94, "hip_girth_cm": 116},
    },
}


def _chart_sha1(chart: dict[str, Any]) -> str:
    payload = json.dumps(chart, sort_keys=True, default=str)
    return hashlib.sha1(payload.encode()).hexdigest()


def category_id_for_chart(prefix: str, chart: dict[str, Any]) -> str:
    return f"{prefix}-{_chart_sha1(chart)}"


async def enqueue_measure(
    session: AsyncSession,
    user_id: UUID,
    body: MeasureRequest,
) -> MeasureAccepted:
    await consent_service.require(session, user_id, "body_photo")

    sex_model = body.sex_model
    if sex_model is None:
        profile = await profile_service.get_profile(session, user_id)
        sex_model = profile.sizing_body_model
    if sex_model is None:
        raise AppError(
            code="sizing_body_model_required",
            message="Provide sex_model (male|female) or set sizing_body_model on profile",
            status_code=400,
        )

    asset = await media_service.get_asset(
        session, body.media_asset_id, owner_id=user_id, require_owner=True
    )
    if asset.kind != "body":
        raise AppError(
            code="invalid_media_kind",
            message="media_asset_id must be a body photo asset",
            status_code=400,
        )

    if body.sex_model:
        await profile_service.patch_profile(
            session,
            user_id,
            ProfilePatch(sizing_body_model=sex_model),
        )

    measurement = await repo.create_pending_measurement(
        session,
        user_id=user_id,
        sex_model=sex_model,
        source_asset_id=asset.id,
    )
    job = await enqueue_job(
        session,
        kind=JobKind.SIZING,
        user_id=user_id,
        payload={
            "measurement_id": str(measurement.id),
            "media_asset_id": str(asset.id),
            "sex_model": sex_model,
        },
    )
    return MeasureAccepted(job_id=job.id)


async def list_measurements(
    session: AsyncSession,
    user_id: UUID,
) -> MeasurementsListResponse:
    rows = await repo.list_measurements(session, user_id)
    return MeasurementsListResponse(
        items=[MeasurementOut.model_validate(r) for r in rows if r.status != "deleted"]
    )


async def delete_measurements(session: AsyncSession, user_id: UUID) -> dict[str, int]:
    count = await repo.soft_delete_measurements(session, user_id)
    redis = await get_redis()
    # Best-effort cache bust for this user's recommendations
    cursor = 0
    pattern = f"figura:sizing:rec:{user_id}:*"
    while True:
        cursor, keys = await redis.scan(cursor=cursor, match=pattern, count=100)
        if keys:
            await redis.delete(*keys)
        if cursor == 0:
            break
    return {"deleted": count}


async def _load_garment_bundle(
    session: AsyncSession,
    ref: GarmentRef,
) -> dict[str, Any]:
    """Resolve garment metadata + optional size chart via sibling module services."""
    if ref.source == GarmentSource.CLOSET:
        from app.modules.wardrobe import service as wardrobe_service

        data = await wardrobe_service.get_garment_ref(session, ref.id)
        return {"prefix": "gen", **data}
    if ref.source == GarmentSource.CATALOG:
        from app.modules.catalog import service as catalog_service

        data = await catalog_service.get_garment_ref(session, ref.id)
        return {"prefix": "cat", **data}
    if ref.source == GarmentSource.LINK:
        from app.modules.ingest import service as ingest_service

        data = await ingest_service.get_garment_ref(session, ref.id)
        return {"prefix": "lnk", **data}
    raise AppError(code="invalid_garment_ref", message=f"Unknown source: {ref.source}")


async def _resolve_chart(
    session: AsyncSession,
    ref: GarmentRef,
    *,
    sex_model: str,
) -> tuple[str, dict[str, Any], UUID | None]:
    """
    Returns (sizeapi_category_id, chart_dict, local_size_chart_id).
    Registers the chart with Size API when needed.
    """
    bundle = await _load_garment_bundle(session, ref)
    chart = bundle.get("size_chart") or bundle.get("chart")
    size_chart_id = bundle.get("size_chart_id")
    subcategory = (
        bundle.get("subcategory")
        or (bundle.get("tags") or {}).get("subcategory")
        or "tops"
    )
    prefix = bundle.get("prefix") or "gen"

    if chart and isinstance(chart, dict) and chart.get("sizes"):
        if prefix == "gen":
            category = f"gen-{sex_model}-{subcategory}"
        else:
            category = category_id_for_chart(str(prefix), chart)
    else:
        chart = dict(GENERIC_CHART)
        category = f"gen-{sex_model}-{subcategory}"
        size_chart_id = None

    # Prefer module-level registration helpers when available
    registered = False
    if ref.source == GarmentSource.CATALOG:
        try:
            from app.modules.catalog import service as catalog_service

            ensure = getattr(catalog_service, "ensure_size_chart_registered", None)
            if ensure is not None and size_chart_id is not None:
                await ensure(session, size_chart_id)
                registered = True
            elif ensure is not None and chart is not None:
                out = await ensure(session, chart=chart, category_id=category)
                if isinstance(out, dict):
                    category = out.get("sizeapi_category", category)
                    size_chart_id = out.get("id", size_chart_id)
                registered = True
        except Exception:
            logger.debug("catalog ensure_size_chart_registered skipped", exc_info=True)

    if not registered:
        await size_api.register_chart(category, chart)

    return category, chart, size_chart_id if isinstance(size_chart_id, UUID) else None


async def recommend(
    session: AsyncSession,
    user_id: UUID,
    garment_ref: str,
) -> SizeRecommendOut:
    await consent_service.require(session, user_id, "body_photo")

    try:
        ref = GarmentRef.parse(garment_ref)
    except Exception as exc:
        raise AppError(
            code="invalid_garment_ref",
            message="garment_ref must be source:uuid (closet|link|catalog)",
            status_code=400,
        ) from exc

    measurement = await repo.get_latest_measurement(session, user_id)
    if measurement is None:
        raise AppError(
            code="measurement_required",
            message="Measure your body first via POST /v1/sizing/measure",
            status_code=400,
        )

    category, _chart, size_chart_id = await _resolve_chart(
        session, ref, sex_model=measurement.sex_model
    )

    cache_key = f"figura:sizing:rec:{user_id}:{measurement.id}:{category}:{ref.key()}"
    redis = await get_redis()
    cached = await redis.get(cache_key)
    if cached:
        data = json.loads(cached)
        data["cached"] = True
        return SizeRecommendOut.model_validate(data)

    try:
        raw = await size_api.recommend(measurement.sizeapi_session_id, category)
    except Exception:
        raise

    if isinstance(raw, dict) and raw.get("error") == "session_not_found":
        raise AppError(
            code="session_expired",
            message="Size session expired — please re-upload a body photo",
            status_code=409,
        )

    size = str(raw.get("size") or raw.get("recommended_size") or "M")
    confidence = raw.get("confidence")
    alternatives = list(raw.get("alternatives") or [])
    fit_notes = raw.get("fit_notes")
    return_risk = raw.get("return_risk")

    await repo.upsert_recommendation(
        session,
        user_id=user_id,
        measurement_id=measurement.id,
        size_chart_id=size_chart_id,
        sizeapi_category=category,
        garment_source=ref.source.value,
        garment_id=ref.id,
        size=size,
        confidence=float(confidence) if confidence is not None else None,
        alternatives=alternatives,
        fit_notes=fit_notes,
        return_risk=return_risk,
        raw=raw if isinstance(raw, dict) else None,
    )

    out = SizeRecommendOut(
        size=size,
        confidence=float(confidence) if confidence is not None else None,
        alternatives=[str(a) for a in alternatives],
        fit_notes=fit_notes,
        return_risk=return_risk,
        sizeapi_category=category,
        measurement_id=measurement.id,
        garment_ref=ref.key(),
        cached=False,
    )
    await redis.set(cache_key, out.model_dump_json(), ex=REC_CACHE_TTL)
    return out


# ---- worker helpers (called from app.workers.sizing) ----


async def apply_measure_result(
    session: AsyncSession,
    measurement_id: UUID,
    *,
    sizeapi_session_id: str,
    measurements: dict[str, Any],
    low_confidence: bool,
    error_code: str | None = None,
    notes: str | None = None,
) -> Any:
    row = await repo.get_measurement(session, measurement_id)
    if row is None:
        raise NotFound(message="Measurement not found")
    status = "failed" if error_code else "ready"
    return await repo.finalize_measurement(
        session,
        row,
        sizeapi_session_id=sizeapi_session_id,
        measurements=measurements,
        low_confidence=low_confidence,
        status=status,
        error_code=error_code,
        notes=notes,
    )


async def get_measurement_for_worker(
    session: AsyncSession,
    measurement_id: UUID,
) -> Any:
    return await repo.get_measurement(session, measurement_id)
