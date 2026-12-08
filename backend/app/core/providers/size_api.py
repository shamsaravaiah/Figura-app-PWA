"""Client for the Figura sizing API, v9 contract.

Contract: Figura-Labs/tailor-swift ``docs/api-integration.md``. Auth is the
``x-api-key`` header; charts are sent inline with each ``/recommend`` call.
Every failure surfaces as :class:`SizeApiError` with one ``code``, so callers
decide what the shopper sees without knowing HTTP.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import BusyError
from app.core.redis_client import get_redis

logger = logging.getLogger(__name__)

CIRCUIT_KEY = "figura:sizeapi:circuit"
BUCKET_PREFIX = "figura:sizeapi:bucket"

# The frontend gives up on photo validation at 45 s (frontend/src/api/index.js:99).
MEASURE_TIMEOUT_S = 30.0
RECOMMEND_TIMEOUT_S = 10.0

# API error codes the callers act on; any other failure is "unavailable".
_KNOWN_ERRORS = frozenset({"no_person_detected", "invalid_image", "image_too_large", "session_not_found"})

_STUB_BODY = {
    "height_cm": 176.0,
    "chest_girth_cm": 98.0,
    "waist_girth_cm": 82.0,
    "hip_girth_cm": 100.0,
    "shoulder_length_cm": 45.0,
    "arm_length_cm": 62.0,
    "leg_length_cm": 81.0,
    "neck_girth_cm": 38.0,
}


class SizeApiError(Exception):
    """A size-API call that gave no usable answer; ``code`` says why."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


async def _pick_key() -> str:
    settings = get_settings()
    keys = settings.size_api_key_list or ["stub"]
    redis = await get_redis()
    # Simple round-robin via Redis incr
    idx = await redis.incr("figura:sizeapi:rr")
    key = keys[idx % len(keys)]
    bucket = f"{BUCKET_PREFIX}:{key}"
    count = await redis.incr(bucket)
    if count == 1:
        await redis.expire(bucket, 60)
    if count > 120:
        raise BusyError(
            "size_api_busy",
            "Size recommendations are busy right now, try again shortly",
            retry_after=30,
        )
    return key


def _unavailable(path: str, detail: str) -> SizeApiError:
    logger.warning("size API %s unavailable: %s", path, detail)
    return SizeApiError("unavailable", detail)


async def _post(
    path: str,
    body: dict[str, Any],
    timeout: float,
    transport: httpx.AsyncBaseTransport | None,
) -> dict[str, Any]:
    """POST one call; return the JSON of a 200 or raise SizeApiError."""
    settings = get_settings()
    if await _circuit_open():
        raise _unavailable(path, "circuit open")
    try:
        key = await _pick_key()
    except BusyError as exc:
        raise _unavailable(path, "rate bucket full") from exc
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            r = await client.post(
                f"{settings.size_api_base_url.rstrip('/')}{path}",
                headers={"x-api-key": key},
                json=body,
            )
    except httpx.HTTPError as exc:
        await _trip_circuit()
        raise _unavailable(path, f"{type(exc).__name__}") from exc
    if r.status_code == 200:
        return r.json()
    try:
        error = r.json().get("error")
    except ValueError:
        error = None
    if error in _KNOWN_ERRORS:
        raise SizeApiError(error)
    if r.status_code >= 500:
        await _trip_circuit()
    raise _unavailable(path, f"HTTP {r.status_code} {error or ''}".strip())


async def measure(
    image_b64: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> dict[str, Any]:
    """Measure a full-body photo. The app never asks sex, so it sends "unknown"."""
    if get_settings().size_api_stub:
        return {
            "session_id": "stub-session",
            "measurements": {k: {"mu": v, "sigma": 2.0} for k, v in _STUB_BODY.items()},
            "low_confidence": False,
        }
    return await _post(
        "/measure", {"image_b64": image_b64, "sex": "unknown"}, MEASURE_TIMEOUT_S, transport
    )


async def recommend(
    *,
    session_id: str | None,
    measurements: dict[str, float] | None,
    charts: dict[str, dict[str, Any]],
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, dict[str, Any]]:
    """Recommend a size per inline chart; returns ``results`` keyed by chart name."""
    if get_settings().size_api_stub:
        out: dict[str, dict[str, Any]] = {}
        for name, chart in charts.items():
            first = next(iter(chart), None)
            out[name] = {
                "size": first,
                "confidence": 0.8,
                "sizes": {s: {"verdict": "good", "direction": None} for s in chart},
            }
        return out
    body: dict[str, Any] = {"charts": charts}
    if session_id is not None:
        body["session_id"] = session_id
    if measurements is not None:
        body["measurements"] = measurements
    data = await _post("/recommend", body, RECOMMEND_TIMEOUT_S, transport)
    return data.get("results") or {}


async def health() -> bool:
    settings = get_settings()
    if settings.size_api_stub:
        return True
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{settings.size_api_base_url.rstrip('/')}/health")
            return r.status_code == 200
    except Exception:
        return False


async def _circuit_open() -> bool:
    redis = await get_redis()
    return bool(await redis.exists(CIRCUIT_KEY))


async def _trip_circuit() -> None:
    redis = await get_redis()
    await redis.set(CIRCUIT_KEY, "1", ex=60)
