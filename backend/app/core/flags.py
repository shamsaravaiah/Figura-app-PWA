"""Feature flags — Redis cache with DB (admin.feature_flags) fallback."""

from __future__ import annotations

import logging
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis_client import get_redis

logger = logging.getLogger(__name__)

DegradationLevel = Literal["normal", "busy", "heavy", "protect"]
DEGRADATION_LEVELS: tuple[DegradationLevel, ...] = ("normal", "busy", "heavy", "protect")

REDIS_FLAG_PREFIX = "figura:flag:"
DEGRADATION_FLAG = "degradation_level"
DEFAULT_FLAGS: dict[str, str] = {
    DEGRADATION_FLAG: "normal",
    "tryon_enabled": "true",
    "stylist_enabled": "true",
    "feed_enabled": "true",
    "ingest_enabled": "true",
}


def _redis_key(name: str) -> str:
    return f"{REDIS_FLAG_PREFIX}{name}"


async def get_flag(
    name: str,
    *,
    session: AsyncSession | None = None,
    default: str | None = None,
) -> str | None:
    """Read flag from Redis, then DB, then defaults."""
    try:
        redis = await get_redis()
        cached = await redis.get(_redis_key(name))
        if cached is not None:
            return cached
    except Exception:
        logger.debug("flags redis get failed", exc_info=True)

    if session is not None:
        try:
            from app.modules.admin.models import FeatureFlag

            result = await session.execute(
                select(FeatureFlag).where(FeatureFlag.name == name)
            )
            row = result.scalar_one_or_none()
            if row is not None:
                try:
                    redis = await get_redis()
                    await redis.set(_redis_key(name), row.value)
                except Exception:
                    pass
                return row.value
        except Exception:
            logger.debug("flags db get failed", exc_info=True)

    if default is not None:
        return default
    return DEFAULT_FLAGS.get(name)


async def set_flag(
    session: AsyncSession,
    name: str,
    value: str,
    *,
    description: str | None = None,
) -> dict[str, Any]:
    """Upsert flag in DB and mirror to Redis."""
    from app.modules.admin import repo as admin_repo

    if name == DEGRADATION_FLAG and value not in DEGRADATION_LEVELS:
        raise ValueError(
            f"degradation_level must be one of {', '.join(DEGRADATION_LEVELS)}"
        )

    row = await admin_repo.upsert_flag(
        session, name=name, value=value, description=description
    )
    try:
        redis = await get_redis()
        await redis.set(_redis_key(name), value)
    except Exception:
        logger.warning("failed to mirror flag %s to redis", name, exc_info=True)

    return {"name": row.name, "value": row.value, "description": row.description}


async def get_degradation_level(session: AsyncSession | None = None) -> DegradationLevel:
    raw = await get_flag(DEGRADATION_FLAG, session=session, default="normal") or "normal"
    if raw not in DEGRADATION_LEVELS:
        return "normal"
    return raw  # type: ignore[return-value]


async def list_flags(session: AsyncSession) -> list[dict[str, Any]]:
    from app.modules.admin import repo as admin_repo

    rows = await admin_repo.list_flags(session)
    known = {r.name: r for r in rows}
    out: list[dict[str, Any]] = []
    for name, default in DEFAULT_FLAGS.items():
        if name in known:
            row = known[name]
            out.append(
                {
                    "name": row.name,
                    "value": row.value,
                    "description": row.description,
                }
            )
        else:
            live = await get_flag(name, session=session, default=default)
            out.append({"name": name, "value": live, "description": None})
    for name, row in known.items():
        if name not in DEFAULT_FLAGS:
            out.append(
                {
                    "name": row.name,
                    "value": row.value,
                    "description": row.description,
                }
            )
    return out
