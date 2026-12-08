"""Sizing public service — measure a photo, recommend sizes."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core import blob
from app.core.errors import AppError, NotFound
from app.core.providers import size_api
from app.core.providers.size_api import SizeApiError
from app.core.redis_client import get_redis
from app.core.types import GarmentRef, GarmentSource
from app.modules.bff import state as bff_state
from app.modules.catalog import service as catalog_service
from app.modules.consent import service as consent_service
from app.modules.media import service as media_service
from app.modules.sizing import repo
from app.modules.sizing.fit_logic import (
    DEFAULT_SIZE_LABELS,
    SizeOutcome,
    chart_for_product,
    is_clothing,
    outcome_from_result,
    profile_from_api,
    typed_from_profile,
)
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


# ---- one recommend path (issue #5) ----

# The legacy photo-validate stub stored this instead of a real API session.
FAKE_SESSION_ID = "bff-photo-validate"
MAX_CHARTS = 20  # /recommend accepts at most 20 inline charts
OUTCOME_CACHE_TTL = 60 * 60


@dataclass(frozen=True)
class SizedProduct:
    """What sizing needs to know about a product, read once by ``sized_product``."""

    id: UUID
    category: str | None
    size_labels: list[str]
    own_chart: dict[str, Any] | None


async def sized_product(session: AsyncSession, catalog_item_id: UUID) -> SizedProduct | None:
    """A catalog item's sizing facts, its own chart included; None if it does not exist."""
    try:
        item = await catalog_service.get_item(session, catalog_item_id)
    except NotFound:
        return None
    own: dict[str, Any] | None = None
    if item.size_chart_id is not None:
        try:
            own = (await catalog_service.get_size_chart(session, item.size_chart_id)).chart
        except NotFound:
            logger.warning("item %s: size chart %s is missing", item.id, item.size_chart_id)
    return SizedProduct(
        id=item.id,
        category=item.category,
        size_labels=list(item.sizes or DEFAULT_SIZE_LABELS),
        own_chart=own,
    )


async def _photo_session(session: AsyncSession, user_id: UUID) -> str | None:
    """The user's latest real API session, or None (no photo, or only the legacy stub)."""
    row = await repo.get_latest_measurement(session, user_id)
    if row is None or not row.sizeapi_session_id or row.sizeapi_session_id == FAKE_SESSION_ID:
        return None
    return row.sizeapi_session_id


def _digest(value: object) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _cache_key(user_id: UUID, session_id: str | None, typed: dict[str, float], chart: dict[str, Any]) -> str:
    return f"figura:sizing:rec:{user_id}:{session_id or 'typed'}:{_digest(typed)}:{_digest(chart)}"


async def _ask_api(
    session_id: str | None, typed: dict[str, float], charts: dict[str, dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]] | None, str | None, str | None]:
    """One /recommend call with the session-expired rule.

    Returns (results, session actually used, failure reason). A session the API
    no longer knows is retried once without it when there are typed values.
    """
    try:
        results = await size_api.recommend(session_id=session_id, measurements=typed or None, charts=charts)
        return results, session_id, None
    except SizeApiError as exc:
        if exc.code != "session_not_found" or session_id is None:
            return None, session_id, "unavailable"
        if not typed:
            return None, session_id, "photo_expired"
    try:
        results = await size_api.recommend(session_id=None, measurements=typed, charts=charts)
        return results, None, None
    except SizeApiError:
        return None, None, "unavailable"


def _log_misses(user_id: UUID, outcomes: dict[UUID, SizeOutcome]) -> None:
    """One warning per call, listing every product left without a size by reason."""
    misses: dict[str, list[str]] = {}
    for pid, outcome in outcomes.items():
        if outcome.size is None:
            misses.setdefault(outcome.reason or "unknown", []).append(str(pid))
    if misses:
        logger.warning("no size for user %s: %s", user_id, misses)


async def recommend_many(
    session: AsyncSession, user_id: UUID, products: list[SizedProduct]
) -> dict[UUID, SizeOutcome]:
    """An outcome per product (the first 20): a size from the API, or why there is none."""
    products = products[:MAX_CHARTS]
    out: dict[UUID, SizeOutcome] = {}
    charts: dict[UUID, dict[str, Any]] = {}
    for p in products:
        chart = chart_for_product(p.own_chart, p.size_labels)
        if not is_clothing(p.category):
            out[p.id] = SizeOutcome(size=None, reason="not_clothing")
        elif chart is None:
            out[p.id] = SizeOutcome(size=None, reason="no_chart")
        else:
            charts[p.id] = chart
    if charts:
        out.update(await _outcomes_for_charts(session, user_id, charts))
    _log_misses(user_id, out)
    return out


async def _outcomes_for_charts(
    session: AsyncSession, user_id: UUID, charts: dict[UUID, dict[str, Any]]
) -> dict[UUID, SizeOutcome]:
    extra = await bff_state.get_me_extra(user_id)
    typed = typed_from_profile(extra.get("measurements"), extra.get("measurementsEdited"))
    session_id = await _photo_session(session, user_id)
    if session_id is None and not typed:
        return {pid: SizeOutcome(size=None, reason="no_body") for pid in charts}

    redis = await get_redis()
    out: dict[UUID, SizeOutcome] = {}
    misses: dict[UUID, dict[str, Any]] = {}
    for pid, chart in charts.items():
        cached = await redis.get(_cache_key(user_id, session_id, typed, chart))
        if cached:
            out[pid] = SizeOutcome(**json.loads(cached))
        else:
            misses[pid] = chart
    if not misses:
        return out

    results, used_session, failure = await _ask_api(
        session_id, typed, {str(pid): chart for pid, chart in misses.items()}
    )
    for pid, chart in misses.items():
        if failure is not None:
            out[pid] = SizeOutcome(size=None, reason=failure)
            continue
        outcome = outcome_from_result((results or {}).get(str(pid)) or {})
        if outcome.reason == "no_chart" and used_session is None:
            outcome = SizeOutcome(size=None, reason="no_body")  # typed values lack chest, waist and hips
        if outcome.size is not None:
            await redis.set(
                _cache_key(user_id, used_session, typed, chart),
                json.dumps(asdict(outcome)),
                ex=OUTCOME_CACHE_TTL,
            )
        out[pid] = outcome
    return out
