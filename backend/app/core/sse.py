"""Redis pub/sub fan-out for per-user SSE event streams."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from app.core.redis_client import get_redis

logger = logging.getLogger(__name__)


def channel_for(user_id: UUID) -> str:
    return f"figura:events:{user_id}"


async def publish_event(user_id: UUID, event_type: str, data: dict[str, Any]) -> None:
    redis = await get_redis()
    payload = json.dumps({"type": event_type, "data": data})
    await redis.publish(channel_for(user_id), payload)


async def subscribe_events(user_id: UUID) -> AsyncIterator[dict[str, Any]]:
    redis = await get_redis()
    pubsub = redis.pubsub()
    await pubsub.subscribe(channel_for(user_id))
    try:
        while True:
            message = await pubsub.get_message(
                ignore_subscribe_messages=True, timeout=1.0
            )
            if message and message.get("type") == "message":
                raw = message["data"]
                if isinstance(raw, bytes):
                    raw = raw.decode()
                yield json.loads(raw)
            else:
                await asyncio.sleep(0.05)
    finally:
        await pubsub.unsubscribe(channel_for(user_id))
        await pubsub.aclose()
