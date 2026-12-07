"""Recompute per-user taste vectors from feed signals or wardrobe embeddings."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionLocal
from app.core.jobs import get_job, set_job_status
from app.core.types import JobStatus
from app.modules.profile import repo as profile_repo
from app.modules.wardrobe import repo as wardrobe_repo

logger = logging.getLogger(__name__)

DIM = 1536

# Weights for feed event types when available
EVENT_WEIGHTS: dict[str, float] = {
    "like": 1.0,
    "save": 1.2,
    "tryon": 0.8,
    "click": 0.3,
    "view": 0.1,
    "dislike": -1.0,
    "hide": -0.8,
}


async def process_taste_job(job_id: UUID) -> None:
    async with SessionLocal() as session:
        try:
            job = await get_job(session, job_id)
            if job is None:
                return
            if job.status in {JobStatus.SUCCEEDED.value, JobStatus.FAILED.value}:
                return

            await set_job_status(session, job, JobStatus.RUNNING, progress=10)
            payload = job.payload or {}
            user_id = job.user_id or (
                UUID(payload["user_id"]) if payload.get("user_id") else None
            )
            if user_id is None:
                await set_job_status(
                    session, job, JobStatus.FAILED, error="missing_user_id"
                )
                await session.commit()
                return

            vector, signal_count, source = await recompute_taste(session, user_id)
            row = await profile_repo.get_or_create_taste_vector(session, user_id)
            if vector is not None:
                row.vector = vector
                row.signal_count = signal_count
                row.updated_at = datetime.now(timezone.utc)
                await session.flush()

            await set_job_status(
                session,
                job,
                JobStatus.SUCCEEDED,
                progress=100,
                result={
                    "user_id": str(user_id),
                    "signal_count": signal_count,
                    "source": source,
                    "has_vector": vector is not None,
                },
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            logger.exception("taste job %s failed: %s", job_id, exc)
            async with SessionLocal() as session:
                job = await get_job(session, job_id)
                if job is not None:
                    await set_job_status(
                        session, job, JobStatus.FAILED, error=str(exc)[:2000]
                    )
                    await session.commit()


async def recompute_taste(
    session: AsyncSession,
    user_id: UUID,
) -> tuple[list[float] | None, int, str]:
    """
    Prefer liked/saved feed events when feed module is available;
    otherwise average wardrobe garment embeddings.
    """
    feed_vector, feed_count = await _from_feed_events(session, user_id)
    if feed_vector is not None and feed_count > 0:
        return feed_vector, feed_count, "feed_events"

    wardrobe_vector, wardrobe_count = await _from_wardrobe(session, user_id)
    if wardrobe_vector is not None:
        return wardrobe_vector, wardrobe_count, "wardrobe_average"

    return None, 0, "empty"


async def _from_feed_events(
    session: AsyncSession,
    user_id: UUID,
) -> tuple[list[float] | None, int]:
    """Pull liked/saved (and weighted) signals if feed.feed_events exists."""
    try:
        from app.modules.feed.models import FeedEvent  # type: ignore
    except Exception:
        return None, 0

    try:
        stmt = (
            select(FeedEvent)
            .where(FeedEvent.user_id == user_id)
            .order_by(FeedEvent.created_at.desc())
            .limit(500)
        )
        result = await session.execute(stmt)
        events = list(result.scalars().all())
    except Exception as exc:
        logger.debug("feed events unavailable: %s", exc)
        return None, 0

    if not events:
        return None, 0

    weighted: list[tuple[list[float], float]] = []
    for idx, ev in enumerate(events):
        event_type = getattr(ev, "event", None) or getattr(ev, "event_type", None)
        if not event_type:
            continue
        weight = EVENT_WEIGHTS.get(str(event_type).lower())
        if weight is None:
            continue
        # recency boost: newer events weigh more
        recency = 1.0 + max(0.0, 1.0 - idx / 500.0)
        emb = await _resolve_event_embedding(session, ev)
        if emb is None:
            continue
        weighted.append((emb, weight * recency))

    if not weighted:
        return None, 0

    return _weighted_mean(weighted), len(weighted)


async def _resolve_event_embedding(
    session: AsyncSession,
    event: Any,
) -> list[float] | None:
    """Best-effort: context.embedding, or garment ref lookup in wardrobe/catalog."""
    ctx = getattr(event, "context", None) or {}
    if isinstance(ctx, dict) and ctx.get("embedding"):
        emb = ctx["embedding"]
        if isinstance(emb, list) and len(emb) == DIM:
            return [float(x) for x in emb]

    garment_ref = getattr(event, "garment_ref", None)
    source = None
    gid = None
    if isinstance(garment_ref, dict):
        source = garment_ref.get("source")
        raw_id = garment_ref.get("id")
        if raw_id:
            gid = UUID(str(raw_id))
    elif isinstance(garment_ref, str) and ":" in garment_ref:
        source, raw_id = garment_ref.split(":", 1)
        gid = UUID(raw_id)

    if gid is None:
        return None

    if source in {None, "closet", "upload"}:
        garment = await wardrobe_repo.get_garment(session, gid)
        if garment is not None and garment.embedding is not None:
            return list(garment.embedding)

    try:
        from app.modules.catalog import service as catalog_service  # type: ignore

        ref = await catalog_service.get_garment_ref(session, gid)
        if ref and ref.get("embedding"):
            return list(ref["embedding"])
    except Exception:
        pass

    return None


async def _from_wardrobe(
    session: AsyncSession,
    user_id: UUID,
) -> tuple[list[float] | None, int]:
    embeddings = await wardrobe_repo.list_embeddings_for_owner(session, user_id)
    if not embeddings:
        return None, 0
    return _mean(embeddings), len(embeddings)


def _mean(vectors: list[list[float]]) -> list[float]:
    acc = [0.0] * DIM
    n = 0
    for v in vectors:
        if len(v) != DIM:
            continue
        n += 1
        for i, x in enumerate(v):
            acc[i] += float(x)
    if n == 0:
        return [0.0] * DIM
    return [x / n for x in acc]


def _weighted_mean(items: list[tuple[list[float], float]]) -> list[float]:
    acc = [0.0] * DIM
    total_w = 0.0
    for vec, w in items:
        if len(vec) != DIM:
            continue
        total_w += abs(w)
        for i, x in enumerate(vec):
            acc[i] += float(x) * w
    if total_w == 0:
        return [0.0] * DIM
    # L2 normalise
    out = [x / total_w for x in acc]
    norm = sum(x * x for x in out) ** 0.5 or 1.0
    return [x / norm for x in out]


async def recompute_for_user(user_id: UUID) -> dict[str, Any]:
    """Convenience entry used by other workers after garment.ready batches."""
    async with SessionLocal() as session:
        vector, count, source = await recompute_taste(session, user_id)
        row = await profile_repo.get_or_create_taste_vector(session, user_id)
        if vector is not None:
            row.vector = vector
            row.signal_count = max(row.signal_count or 0, count)
            row.updated_at = datetime.now(timezone.utc)
        await session.commit()
        return {"user_id": str(user_id), "signal_count": count, "source": source}


async def handle_message(message: dict[str, Any]) -> None:
    job_id = message.get("job_id")
    if not job_id:
        user_id = message.get("user_id")
        if user_id:
            await recompute_for_user(UUID(user_id))
        return
    await process_taste_job(UUID(job_id))
