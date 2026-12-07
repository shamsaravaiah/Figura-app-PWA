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


async def measure(image_b64: str, sex_model: str) -> dict[str, Any]:
    settings = get_settings()
    if settings.size_api_stub:
        return {
            "session_id": "stub-session",
            "measurements": {
                "chest_girth_cm": {"mu": 98.0, "sigma": 2.0},
                "waist_girth_cm": {"mu": 82.0, "sigma": 2.0},
                "hip_girth_cm": {"mu": 100.0, "sigma": 2.0},
                "shoulder_length_cm": {"mu": 45.0, "sigma": 1.0},
                "inseam_cm": {"mu": 80.0, "sigma": 1.5},
                "sleeve_length_cm": {"mu": 64.0, "sigma": 1.5},
                "neck_girth_cm": {"mu": 38.0, "sigma": 1.0},
                "thigh_girth_cm": {"mu": 58.0, "sigma": 1.5},
            },
            "low_confidence": False,
        }
    if await _circuit_open():
        raise BusyError(
            "size_api_unavailable",
            "Size service is temporarily unavailable",
            retry_after=60,
        )
    key = await _pick_key()
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                f"{settings.size_api_base_url.rstrip('/')}/measure",
                headers={"Authorization": f"Bearer {key}"},
                json={"image_base64": image_b64, "sex_model": sex_model},
            )
            if r.status_code in (429, 503):
                await _trip_circuit()
                raise BusyError(
                    "size_api_busy",
                    "Size service is busy",
                    retry_after=int(r.headers.get("Retry-After", "30")),
                )
            r.raise_for_status()
            return r.json()
    except BusyError:
        raise
    except Exception as exc:
        logger.exception("Size API measure failed: %s", exc)
        await _trip_circuit()
        raise BusyError("size_api_unavailable", "Size service error", retry_after=60) from exc


async def recommend(session_id: str, category_id: str) -> dict[str, Any]:
    settings = get_settings()
    if settings.size_api_stub:
        return {
            "size": "M",
            "confidence": 0.82,
            "alternatives": ["S", "L"],
            "fit_notes": "True to size based on chest",
            "return_risk": "low",
        }
    if await _circuit_open():
        raise BusyError(
            "size_api_unavailable",
            "Size service is temporarily unavailable",
            retry_after=60,
        )
    key = await _pick_key()
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.post(
            f"{settings.size_api_base_url.rstrip('/')}/recommend",
            headers={"Authorization": f"Bearer {key}"},
            json={"session_id": session_id, "category_id": category_id},
        )
        if r.status_code in (429, 503):
            raise BusyError("size_api_busy", "Size service is busy", retry_after=30)
        r.raise_for_status()
        return r.json()


async def register_chart(category_id: str, chart: dict[str, Any]) -> None:
    settings = get_settings()
    if settings.size_api_stub:
        return
    key = await _pick_key()
    async with httpx.AsyncClient(timeout=10.0) as client:
        await client.post(
            f"{settings.size_api_base_url.rstrip('/')}/charts",
            headers={"Authorization": f"Bearer {key}"},
            json={"category_id": category_id, "chart": chart},
        )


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
