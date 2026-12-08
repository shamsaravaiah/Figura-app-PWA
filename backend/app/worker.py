"""figura-worker entrypoint — consumes queues and dispatches job handlers."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.queue import QUEUES, get_queue
from app.core.redis_client import get_redis
from app.core.types import JobKind

logger = logging.getLogger("figura.worker")


async def process_message(message: dict[str, Any]) -> None:
    job_id = UUID(message["job_id"])
    kind = message.get("kind") or ""

    if kind in (
        JobKind.TAGGING.value,
        JobKind.MEDIA.value,
        JobKind.CATALOG_TAG.value,
        "tagging",
        "media",
        "catalog_tag",
    ):
        from app.workers.tagging import process_tagging_job

        await process_tagging_job(job_id)
        return

    if kind in (JobKind.TASTE.value, "taste"):
        from app.workers.taste_vector import process_taste_job

        await process_taste_job(job_id)
        return

    if kind in (JobKind.INGEST.value, "ingest"):
        from app.workers.ingest import handle_ingest_message

        await handle_ingest_message(message)
        return

    if kind in (JobKind.SIZING.value, "sizing"):
        # Photos are measured when validated (issue #5); a queued job from before is dropped.
        logger.warning("sizing jobs are retired; dropping %s", job_id)
        return

    if kind in (JobKind.TRYON.value, "tryon"):
        from app.workers.tryon import process_tryon_job

        await process_tryon_job(job_id)
        return

    if kind in (JobKind.PRIVACY.value, "privacy"):
        from app.workers.privacy import process_privacy_job

        await process_privacy_job(job_id)
        return

    if kind in (JobKind.NOTIFY.value, "notify"):
        from app.workers.notify import process_notify_job

        await process_notify_job(job_id)
        return

    # Fallback: try tagging if kind missing but job_id present
    logger.warning("Unknown job kind %r for %s — attempting tagging", kind, job_id)
    from app.workers.tagging import process_tagging_job

    await process_tagging_job(job_id)


async def consume_queue(queue_name: str, *, worker_id: int = 0) -> None:
    queue = get_queue()
    logger.info("Consuming queue %s (worker=%s)", queue_name, worker_id)
    while True:
        try:
            msg = await queue.consume(queue_name, timeout=5)  # type: ignore[misc]
            if msg:
                try:
                    await process_message(msg)
                except Exception:
                    logger.exception("Failed processing message on %s: %s", queue_name, msg)
            else:
                await asyncio.sleep(0.1)
        except Exception:
            logger.exception("Consumer error on %s", queue_name)
            await asyncio.sleep(1)


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.debug)
    await get_redis()
    logger.info("figura-worker starting (service_bus=%s)", settings.use_service_bus)
    # Ingest is latency-sensitive for paste-link UX — run several consumers.
    tasks: list[asyncio.Task[None]] = []
    for q in QUEUES:
        n = 4 if q == "ingest" else 1
        for i in range(n):
            tasks.append(asyncio.create_task(consume_queue(q, worker_id=i)))
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
