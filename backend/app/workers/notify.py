"""Notify worker — deliver web push for queued notify jobs."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from app.core.db import SessionLocal
from app.core.jobs import get_job, set_job_status
from app.core.types import JobStatus
from app.modules.notifications import service as notifications_service

logger = logging.getLogger(__name__)


async def process_notify_job(job_id: UUID) -> None:
    async with SessionLocal() as session:
        job = await get_job(session, job_id)
        if job is None:
            logger.error("notify job missing %s", job_id)
            return

        payload: dict[str, Any] = job.payload or {}
        user_id = job.user_id
        if user_id is None and payload.get("user_id"):
            user_id = UUID(str(payload["user_id"]))
        if user_id is None:
            await set_job_status(
                session, job, JobStatus.FAILED, error="missing_user_id", progress=100
            )
            await session.commit()
            return

        await set_job_status(session, job, JobStatus.RUNNING, progress=10)
        await session.commit()

        try:
            notification_id = payload.get("notification_id")
            sent = await notifications_service.deliver_notification_job(
                session,
                user_id=user_id,
                notification_id=UUID(notification_id) if notification_id else None,
                title=str(payload.get("title") or "Figura"),
                body=payload.get("body"),
                data=payload.get("data") if isinstance(payload.get("data"), dict) else {},
                kind=str(payload.get("kind") or "generic"),
            )
            await set_job_status(
                session,
                job,
                JobStatus.SUCCEEDED,
                progress=100,
                result={"pushed": sent},
            )
            await session.commit()
        except Exception as exc:
            logger.exception("notify job %s failed: %s", job_id, exc)
            job = await get_job(session, job_id)
            if job is not None:
                await set_job_status(
                    session,
                    job,
                    JobStatus.FAILED,
                    progress=100,
                    error=str(exc)[:1000],
                )
            await session.commit()


async def handle_notify_message(message: dict[str, Any]) -> None:
    job_id = message.get("job_id")
    if not job_id:
        logger.error("notify message missing job_id: %s", message)
        return
    await process_notify_job(UUID(str(job_id)))
