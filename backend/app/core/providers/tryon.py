from __future__ import annotations

import base64
import logging
import re
from typing import Any, Protocol

import httpx

from app.core.config import get_settings
from app.core.redis_client import get_redis

logger = logging.getLogger(__name__)

_DATA_URL_RE = re.compile(r"^data:image/[^;]+;base64,(.+)$", re.IGNORECASE | re.DOTALL)


class TryOnProvider(Protocol):
    name: str

    async def generate(
        self,
        *,
        person_image: bytes,
        product_images: list[bytes],
        region: str | None = None,
        sample_count: int = 1,
        instruction: str | None = None,
    ) -> list[bytes]: ...


class StubTryOnProvider:
    name = "stub"

    async def generate(
        self,
        *,
        person_image: bytes,
        product_images: list[bytes],
        region: str | None = None,
        sample_count: int = 1,
        instruction: str | None = None,
    ) -> list[bytes]:
        return [person_image for _ in range(sample_count)]


class BriaTryOnProvider:
    """Bria Virtual Try-On (bakeoff B2 with optional styling instruction)."""

    name = "bria"

    async def generate(
        self,
        *,
        person_image: bytes,
        product_images: list[bytes],
        region: str | None = None,
        sample_count: int = 1,
        instruction: str | None = None,
    ) -> list[bytes]:
        settings = get_settings()
        token = (settings.bria_api_token or "").strip()
        if not token:
            raise RuntimeError("BRIA_API_TOKEN is required when TRYON_PROVIDER=bria")

        garments = [p for p in product_images if p][:3]
        if not garments:
            raise RuntimeError("Bria try-on requires at least one garment image")

        endpoint = (settings.bria_vto_endpoint or "").strip().rstrip("/")
        payload: dict[str, Any] = {
            "person_image": _to_bria_image(person_image),
            "garment_images": [_to_bria_image(g) for g in garments],
            "sync": True,
            "output_type": "png",
        }
        if settings.bria_vto_use_instruction and instruction:
            payload["instruction"] = instruction.strip()

        async with httpx.AsyncClient(timeout=180.0) as client:
            r = await client.post(
                endpoint,
                headers={
                    "api_token": token,
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            if r.status_code >= 400:
                logger.error(
                    "Bria VTO failed status=%s body=%s",
                    r.status_code,
                    r.text[:800],
                )
            r.raise_for_status()
            data = r.json()

        image_bytes = await _extract_bria_result_image(data)
        if image_bytes is None:
            raise RuntimeError("Bria VTO response did not include an image")
        # Bria returns one image per call; repeat only if caller asks for samples.
        return [image_bytes for _ in range(max(1, sample_count))]


class VertexTryOnProvider:
    name = "vertex"

    async def generate(
        self,
        *,
        person_image: bytes,
        product_images: list[bytes],
        region: str | None = None,
        sample_count: int = 1,
        instruction: str | None = None,
    ) -> list[bytes]:
        settings = get_settings()
        region = region or settings.vertex_location_list[0]
        try:
            from google.auth import default
            from google.auth.transport.requests import Request
        except ImportError as exc:
            raise RuntimeError(
                "google-auth required for Vertex try-on; set TRYON_PROVIDER=bria or TRYON_STUB=true"
            ) from exc

        credentials, _ = default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        credentials.refresh(Request())
        endpoint = (
            f"https://{region}-aiplatform.googleapis.com/v1/projects/"
            f"{settings.vertex_project_id}/locations/{region}/publishers/google/"
            f"models/virtual-try-on-001:predict"
        )
        instances: dict[str, Any] = {
            "personImage": {
                "bytesBase64Encoded": base64.b64encode(person_image).decode()
            },
            "productImages": [
                {"bytesBase64Encoded": base64.b64encode(p).decode()} for p in product_images
            ],
        }
        payload = {
            "instances": [instances],
            "parameters": {
                "sampleCount": sample_count,
                "baseSteps": 32,
                "personGeneration": "allow_adult",
                "addWatermark": True,
            },
        }
        async with httpx.AsyncClient(timeout=180.0) as client:
            r = await client.post(
                endpoint,
                headers={"Authorization": f"Bearer {credentials.token}"},
                json=payload,
            )
            r.raise_for_status()
            data = r.json()
        results = []
        for pred in data.get("predictions", []):
            b64 = pred.get("bytesBase64Encoded")
            if b64:
                results.append(base64.b64decode(b64))
        return results or [person_image]


def get_tryon_provider() -> TryOnProvider:
    settings = get_settings()
    if settings.tryon_stub:
        return StubTryOnProvider()
    provider = (settings.tryon_provider or "bria").strip().lower()
    if provider == "bria":
        return BriaTryOnProvider()
    if provider == "vertex":
        return VertexTryOnProvider()
    raise RuntimeError(f"Unknown TRYON_PROVIDER={provider!r} (use bria|vertex)")


def prefers_one_shot(provider: TryOnProvider) -> bool:
    """Bria bakeoff: send full outfit in one call instead of stacking edits."""
    return getattr(provider, "name", "") == "bria"


def build_bria_instruction(
    garment_labels: list[str],
    *,
    roles: list[str] | None = None,
) -> str | None:
    """Bria VTO works best with replacement language (esp. bottoms/jeans)."""
    labels = [x.strip() for x in garment_labels if x and x.strip()]
    if not labels:
        return None
    roles = [str(r or "").lower() for r in (roles or [])]
    parts: list[str] = []
    for i, label in enumerate(labels[:4]):
        role = roles[i] if i < len(roles) else ""
        low = f"{label} {role}".lower()
        if any(k in low for k in ("jean", "trouser", "pant", "chino", "short", "skirt", "bottom")):
            parts.append(f"They wear the {label} instead of their current bottoms.")
        elif any(k in low for k in ("shoe", "boot", "sneaker", "loafer", "footwear")):
            parts.append(f"They wear the {label} instead of their current shoes.")
        elif any(k in low for k in ("coat", "jacket", "parka", "blazer", "outer")):
            parts.append(f"They wear the {label} as their outer layer.")
        elif any(k in low for k in ("dress", "jumpsuit", "one_piece", "one-piece")):
            parts.append(f"They wear the {label} as a one-piece outfit.")
        else:
            parts.append(f"They wear the {label} instead of their current top.")
    if len(parts) == 1:
        return parts[0]
    return " ".join(parts) + " Keep the person, pose, and background natural."


async def pick_region() -> str:
    settings = get_settings()
    locations = settings.vertex_location_list
    if not locations:
        return "bria"
    # Bria is global; keep Redis load counters for Vertex compatibility.
    if (settings.tryon_provider or "bria").strip().lower() == "bria" and not settings.tryon_stub:
        return "bria"
    redis = await get_redis()
    best = locations[0]
    best_load = 10**9
    for loc in locations:
        load = int(await redis.get(f"figura:tryon:load:{loc}") or 0)
        if load < best_load:
            best_load = load
            best = loc
    await redis.incr(f"figura:tryon:load:{best}")
    await redis.expire(f"figura:tryon:load:{best}", 60)
    return best


async def admission_check(user_id: str) -> tuple[bool, int, int]:
    """Returns (accepted, queue_position, retry_after)."""
    settings = get_settings()
    redis = await get_redis()
    user_key = f"figura:tryon:user:{user_id}"
    global_key = "figura:tryon:global"
    user_inflight = int(await redis.get(user_key) or 0)
    if user_inflight >= 2:
        return False, 0, 60
    global_count = int(await redis.get(global_key) or 0)
    if global_count >= settings.tryon_global_ceiling:
        eta = max(60, (global_count - settings.tryon_global_ceiling + 1) * 15)
        return False, global_count, eta
    pipe = redis.pipeline()
    pipe.incr(user_key)
    pipe.expire(user_key, 600)
    pipe.incr(global_key)
    pipe.expire(global_key, 600)
    results = await pipe.execute()
    return True, int(results[2]), 0


async def admission_release(user_id: str) -> None:
    redis = await get_redis()
    user_key = f"figura:tryon:user:{user_id}"
    global_key = "figura:tryon:global"
    pipe = redis.pipeline()
    pipe.decr(user_key)
    pipe.decr(global_key)
    await pipe.execute()


def _to_bria_image(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decode_image_payload(value: str) -> bytes | None:
    raw = value.strip()
    match = _DATA_URL_RE.match(raw)
    if match:
        raw = match.group(1)
    try:
        return base64.b64decode(raw, validate=False)
    except Exception:
        return None


async def _extract_bria_result_image(data: Any) -> bytes | None:
    """Parse sync Bria response: result.image_url or nested base64."""
    if not isinstance(data, dict):
        return None

    candidates: list[Any] = []
    result = data.get("result")
    if isinstance(result, dict):
        candidates.extend(
            [
                result.get("image_url"),
                result.get("imageUrl"),
                result.get("image"),
                result.get("bytesBase64Encoded"),
            ]
        )
    candidates.extend(
        [
            data.get("image_url"),
            data.get("imageUrl"),
            data.get("result_url"),
            data.get("url"),
        ]
    )

    for value in candidates:
        if not isinstance(value, str) or not value.strip():
            continue
        text = value.strip()
        if text.startswith("http://") or text.startswith("https://"):
            async with httpx.AsyncClient(timeout=60.0) as client:
                r = await client.get(text)
                r.raise_for_status()
                return r.content
        decoded = _decode_image_payload(text)
        if decoded and len(decoded) > 32:
            return decoded
    return None
