"""Privacy worker — GDPR export zip or full erase."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from app.core.db import SessionLocal
from app.core.jobs import get_job, set_job_status
from app.core.types import JobStatus
from app.modules.privacy import repo as privacy_repo
from app.modules.privacy import service as privacy_service

logger = logging.getLogger(__name__)


async def process_privacy_job(job_id: UUID) -> None:
    async with SessionLocal() as session:
        job = await get_job(session, job_id)
        if job is None:
            logger.error("privacy job missing %s", job_id)
            return

        payload: dict[str, Any] = job.payload or {}
        action = str(payload.get("action") or "export")
        user_id = job.user_id
        if user_id is None and payload.get("user_id"):
            user_id = UUID(str(payload["user_id"]))
        if user_id is None:
            await set_job_status(
                session, job, JobStatus.FAILED, error="missing_user_id", progress=100
            )
            await session.commit()
            return

        request_id_raw = payload.get("request_id")
        request_id = UUID(str(request_id_raw)) if request_id_raw else None

        await set_job_status(session, job, JobStatus.RUNNING, progress=5)
        await session.commit()

        try:
            if action == "erase":
                result = await privacy_service.run_erase(session, user_id=user_id)
                if request_id is not None:
                    row = await privacy_repo.get_request(session, request_id)
                    if row is not None:
                        await privacy_repo.update_request(
                            session, row, status="completed", result=result
                        )
            else:
                if request_id is None:
                    # Create a request record if identity delete_me didn't
                    row = await privacy_repo.create_request(
                        session, user_id=user_id, action="export", job_id=job_id
                    )
                    request_id = row.id
                result = await privacy_service.run_export(
                    session, user_id=user_id, request_id=request_id
                )

            await set_job_status(
                session,
                job,
                JobStatus.SUCCEEDED,
                progress=100,
                result=result if isinstance(result, dict) else {"ok": True},
            )
            await session.commit()
        except Exception as exc:
            logger.exception("privacy job %s failed: %s", job_id, exc)
            if request_id is not None:
                try:
                    row = await privacy_repo.get_request(session, request_id)
                    if row is not None:
                        await privacy_repo.update_request(
                            session,
                            row,
                            status="failed",
                            error=str(exc)[:1000],
                        )
                except Exception:
                    pass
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


async def handle_privacy_message(message: dict[str, Any]) -> None:
    job_id = message.get("job_id")
    if not job_id:
        logger.error("privacy message missing job_id: %s", message)
        return
    await process_privacy_job(UUID(str(job_id)))
