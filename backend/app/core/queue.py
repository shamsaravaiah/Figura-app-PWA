"""Queue abstraction: Azure Service Bus or Redis lists for local."""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

from app.core.config import get_settings
from app.core.redis_client import get_redis
from app.core.types import QueueName

logger = logging.getLogger(__name__)

QUEUES: tuple[QueueName, ...] = (
    "tagging",
    "ingest",
    "tryon",
    "sizing",
    "privacy",
    "notify",
)


class QueuePublisher(Protocol):
    async def publish(self, queue: QueueName, message: dict[str, Any]) -> None: ...


class RedisQueue:
    def __init__(self, prefix: str = "figura") -> None:
        self.prefix = prefix

    def _key(self, queue: QueueName) -> str:
        return f"{self.prefix}:queue:{queue}"

    async def publish(self, queue: QueueName, message: dict[str, Any]) -> None:
        redis = await get_redis()
        await redis.rpush(self._key(queue), json.dumps(message))

    async def consume(self, queue: QueueName, timeout: int = 5) -> dict[str, Any] | None:
        redis = await get_redis()
        try:
            item = await redis.blpop(self._key(queue), timeout=timeout)
        except Exception as exc:
            # Proxied Redis (e.g. ACA TCP ingress) can surface idle BLPOP as timeout.
            name = exc.__class__.__name__
            if name == "TimeoutError" or isinstance(exc, TimeoutError):
                return None
            raise
        if not item:
            return None
        _, raw = item
        return json.loads(raw)

    async def depth(self, queue: QueueName) -> int:
        redis = await get_redis()
        return int(await redis.llen(self._key(queue)))


class ServiceBusQueue:
    def __init__(self, connection_string: str, prefix: str = "figura") -> None:
        self.connection_string = connection_string
        self.prefix = prefix
        self._client = None

    def _name(self, queue: QueueName) -> str:
        return f"{self.prefix}-{queue}"

    async def _get_client(self):
        if self._client is None:
            from azure.servicebus.aio import ServiceBusClient

            self._client = ServiceBusClient.from_connection_string(self.connection_string)
        return self._client

    async def publish(self, queue: QueueName, message: dict[str, Any]) -> None:
        from azure.servicebus import ServiceBusMessage

        client = await self._get_client()
        sender = client.get_queue_sender(self._name(queue))
        async with sender:
            await sender.send_messages(ServiceBusMessage(json.dumps(message)))

    async def consume(self, queue: QueueName, timeout: int = 5) -> dict[str, Any] | None:
        client = await self._get_client()
        receiver = client.get_queue_receiver(self._name(queue), max_wait_time=timeout)
        async with receiver:
            messages = await receiver.receive_messages(max_message_count=1, max_wait_time=timeout)
            if not messages:
                return None
            msg = messages[0]
            body = json.loads(str(msg))
            await receiver.complete_message(msg)
            return body

    async def depth(self, queue: QueueName) -> int:
        # Service Bus depth requires management API; return -1 as unknown
        return -1

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None


_queue: RedisQueue | ServiceBusQueue | None = None


def get_queue() -> RedisQueue | ServiceBusQueue:
    global _queue
    if _queue is None:
        settings = get_settings()
        if settings.use_service_bus:
            logger.info("Using Azure Service Bus queues")
            _queue = ServiceBusQueue(
                settings.service_bus_connection_string, settings.queue_prefix
            )
        else:
            logger.info("Using Redis list queues")
            _queue = RedisQueue(settings.queue_prefix)
    return _queue


async def close_queue() -> None:
    global _queue
    if isinstance(_queue, ServiceBusQueue):
        await _queue.close()
    _queue = None
