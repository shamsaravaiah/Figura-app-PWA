"""Redis sliding-window rate limiter."""

from __future__ import annotations

import time
from uuid import UUID

from app.core.errors import AppError
from app.core.redis_client import get_redis


async def check_rate_limit(
    key: str,
    *,
    limit: int,
    window_seconds: int,
) -> None:
    redis = await get_redis()
    now = time.time()
    window_key = f"figura:rl:{key}"
    pipe = redis.pipeline()
    pipe.zremrangebyscore(window_key, 0, now - window_seconds)
    pipe.zadd(window_key, {str(now): now})
    pipe.zcard(window_key)
    pipe.expire(window_key, window_seconds + 1)
    results = await pipe.execute()
    count = int(results[2])
    if count > limit:
        raise AppError(
            code="rate_limited",
            message="Too many requests",
            status_code=429,
            retry_after=window_seconds,
        )


async def rate_limit_user(user_id: UUID, route: str, limit: int, window: int) -> None:
    await check_rate_limit(f"user:{user_id}:{route}", limit=limit, window_seconds=window)


async def rate_limit_ip(ip: str, route: str, limit: int, window: int) -> None:
    await check_rate_limit(f"ip:{ip}:{route}", limit=limit, window_seconds=window)
