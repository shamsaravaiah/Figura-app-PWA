"""Lightweight Redis helpers for web BFF session state (likes, photo map)."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from app.core.redis_client import get_redis


def _likes_key(user_id: UUID) -> str:
    return f"figura:bff:likes:{user_id}"


def _photo_key(photo_id: str) -> str:
    return f"figura:bff:photo:{photo_id}"


def _me_extra_key(user_id: UUID) -> str:
    return f"figura:bff:me:{user_id}"


async def get_likes(user_id: UUID) -> list[str]:
    r = await get_redis()
    raw = await r.get(_likes_key(user_id))
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return list(data) if isinstance(data, list) else []
    except Exception:
        return []


async def set_likes(user_id: UUID, ids: list[str]) -> None:
    r = await get_redis()
    await r.set(_likes_key(user_id), json.dumps(sorted(set(ids))))


async def add_like(user_id: UUID, product_id: str) -> None:
    likes = await get_likes(user_id)
    if product_id not in likes:
        likes.append(product_id)
        await set_likes(user_id, likes)


async def remove_like(user_id: UUID, product_id: str) -> None:
    likes = await get_likes(user_id)
    await set_likes(user_id, [x for x in likes if x != product_id])


async def save_photo_binding(photo_id: str, payload: dict[str, Any]) -> None:
    r = await get_redis()
    await r.set(_photo_key(photo_id), json.dumps(payload, default=str), ex=60 * 60 * 24)


async def get_photo_binding(photo_id: str) -> dict[str, Any] | None:
    r = await get_redis()
    raw = await r.get(_photo_key(photo_id))
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


async def get_me_extra(user_id: UUID) -> dict[str, Any]:
    r = await get_redis()
    raw = await r.get(_me_extra_key(user_id))
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


async def unset_me_extra(user_id: UUID, keys: list[str]) -> dict[str, Any]:
    """Remove keys (patch_me_extra cannot: it skips None values)."""
    cur = await get_me_extra(user_id)
    for key in keys:
        cur.pop(key, None)
    r = await get_redis()
    await r.set(_me_extra_key(user_id), json.dumps(cur, default=str))
    return cur


async def patch_me_extra(user_id: UUID, patch: dict[str, Any]) -> dict[str, Any]:
    cur = await get_me_extra(user_id)
    cur.update({k: v for k, v in patch.items() if v is not None})
    r = await get_redis()
    await r.set(_me_extra_key(user_id), json.dumps(cur, default=str))
    return cur
