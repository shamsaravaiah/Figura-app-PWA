"""Sizing public service — measure a photo, recommend sizes."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core import blob
from app.core.errors import AppError
from app.core.providers import size_api
from app.core.providers.size_api import SizeApiError
from app.core.redis_client import get_redis
from app.core.types import GarmentRef, GarmentSource
from app.modules.consent import service as consent_service
from app.modules.media import service as media_service
from app.modules.sizing import repo
from app.modules.sizing.fit_logic import profile_from_api
from app.modules.sizing.schemas import SizeRecommendOut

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


# Longest edge sent to /measure; larger photos only cost upload time.
MAX_EDGE = 1600


def _downsize_jpeg(raw: bytes, max_edge: int = MAX_EDGE) -> bytes:
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    scale = min(1.0, max_edge / float(max(w, h)))
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85, optimize=True)
    return buf.getvalue()


async def measure_photo(session: AsyncSession, user_id: UUID, asset_id: UUID) -> dict[str, int]:
    """Measure an uploaded body photo and keep a ready BodyMeasurement.

    Returns the profile fields (whole cm). Raises SizeApiError: "unavailable" when
    the blob cannot be read or the API cannot answer, "invalid_image" when the
    bytes are not an image, and the API's own photo errors as they come.
    """
    asset = await media_service.get_asset(session, asset_id, owner_id=user_id, require_owner=True)
    try:
        raw = await blob.download_bytes(asset.container, asset.blob_path)
    except Exception as exc:
        logger.warning("photo %s: blob download failed: %s", asset_id, type(exc).__name__)
        raise SizeApiError("unavailable", "blob download failed") from exc
    try:
        jpeg = _downsize_jpeg(raw)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise SizeApiError("invalid_image", "not a readable image") from exc
    result = await size_api.measure(base64.b64encode(jpeg).decode())
    row = await repo.create_pending_measurement(
        session, user_id=user_id, sex_model="unknown", source_asset_id=asset_id
    )
    await repo.finalize_measurement(
        session,
        row,
        sizeapi_session_id=str(result["session_id"]),
        measurements=result.get("measurements") or {},
        low_confidence=bool(result.get("low_confidence")),
        status="ready",
    )
    return profile_from_api(result.get("measurements") or {})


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
