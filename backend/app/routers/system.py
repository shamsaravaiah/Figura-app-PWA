from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sse_starlette.sse import EventSourceResponse

from app.core.auth import AuthUser
from app.core.db import SessionLocal, engine
from app.core.jobs import get_job
from app.core.queue import QUEUES, get_queue
from app.core.redis_client import get_redis
from app.core.sse import subscribe_events
from app.core.errors import NotFound

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@router.get("/ready")
async def ready() -> JSONResponse:
    checks: dict[str, bool] = {"db": False, "redis": False, "queue": True}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["db"] = True
    except Exception:
        checks["db"] = False
    try:
        redis = await get_redis()
        checks["redis"] = (await redis.ping()) is True
    except Exception:
        checks["redis"] = False
    ok = all(checks.values())
    return JSONResponse(
        status_code=200 if ok else 503,
        content={"status": "ready" if ok else "not_ready", "checks": checks},
    )


@router.get("/v1/jobs/{job_id}")
async def job_status(job_id: UUID, user: AuthUser) -> dict:
    async with SessionLocal() as session:
        job = await get_job(session, job_id)
        if not job or (job.user_id and job.user_id != user.id and not user.is_admin):
            raise NotFound("job_not_found", "Job not found")
        return {
            "id": str(job.id),
            "kind": job.kind,
            "status": job.status,
            "progress": job.progress,
            "result": job.result,
            "error": job.error,
            "attempts": job.attempts,
        }


@router.get("/v1/events")
async def events(user: AuthUser) -> EventSourceResponse:
    async def gen():
        async for event in subscribe_events(user.id):
            yield {
                "event": event.get("type", "message"),
                "data": json.dumps(event.get("data", {})),
            }

    return EventSourceResponse(gen())


@router.get("/v1/admin/queue-depths")
async def queue_depths(user: AuthUser) -> dict:
    if not user.is_admin:
        return {"depths": {}}
    queue = get_queue()
    depths = {}
    for q in QUEUES:
        try:
            depths[q] = await queue.depth(q)  # type: ignore[attr-defined]
        except Exception:
            depths[q] = -1
    return {"depths": depths}
