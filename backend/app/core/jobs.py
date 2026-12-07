"""Core jobs table + enqueue helpers."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, Integer, String, Text, event, select
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import new_id
from app.core.queue import get_queue
from app.core.types import JobKind, JobStatus, QueueName

logger = logging.getLogger(__name__)

# session.info key: messages to publish only after a successful commit
_OUTBOX_KEY = "figura_queue_outbox"


class Job(Base, TimestampMixin):
    __tablename__ = "jobs"
    __table_args__ = {"schema": "core"}

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    kind: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default=JobStatus.QUEUED.value, index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


KIND_TO_QUEUE: dict[str, QueueName] = {
    JobKind.TAGGING.value: "tagging",
    JobKind.MEDIA.value: "tagging",
    JobKind.CATALOG_TAG.value: "tagging",
    JobKind.TASTE.value: "tagging",
    JobKind.INGEST.value: "ingest",
    JobKind.TRYON.value: "tryon",
    JobKind.SIZING.value: "sizing",
    JobKind.PRIVACY.value: "privacy",
    JobKind.NOTIFY.value: "notify",
}


async def enqueue_job(
    session: AsyncSession,
    *,
    kind: JobKind | str,
    user_id: UUID | None,
    payload: dict[str, Any],
) -> Job:
    kind_str = kind.value if isinstance(kind, JobKind) else kind
    job = Job(
        id=new_id(),
        user_id=user_id,
        kind=kind_str,
        status=JobStatus.QUEUED.value,
        payload=payload,
    )
    session.add(job)
    await session.flush()

    # Defer Redis publish until after commit so workers never race uncommitted rows.
    queue_name = KIND_TO_QUEUE.get(kind_str, "tagging")
    message = {
        "job_id": str(job.id),
        "kind": kind_str,
        "user_id": str(user_id) if user_id else None,
        # Workers still load Job.payload from DB; include a copy so handlers
        # that expect fields on the wire (e.g. ingest_job_id) keep working.
        "payload": payload,
    }
    pending: list[tuple[QueueName, dict[str, Any]]] = session.info.setdefault(_OUTBOX_KEY, [])
    pending.append((queue_name, message))
    return job


async def _publish_outbox(pending: list[tuple[QueueName, dict[str, Any]]]) -> None:
    queue = get_queue()
    for queue_name, message in pending:
        try:
            await queue.publish(queue_name, message)
        except Exception:
            logger.exception("failed to publish deferred job %s", message.get("job_id"))


@event.listens_for(Session, "after_commit")
def _flush_queue_outbox_after_commit(session: Session) -> None:
    pending = session.info.pop(_OUTBOX_KEY, None)
    if not pending:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.error("queue outbox dropped (%s msgs); no running event loop", len(pending))
        return
    loop.create_task(_publish_outbox(pending))


@event.listens_for(Session, "after_rollback")
def _clear_queue_outbox_after_rollback(session: Session) -> None:
    session.info.pop(_OUTBOX_KEY, None)


async def get_job(session: AsyncSession, job_id: UUID) -> Job | None:
    return await session.get(Job, job_id)


async def set_job_status(
    session: AsyncSession,
    job: Job,
    status: JobStatus,
    *,
    progress: int | None = None,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> Job:
    job.status = status.value
    if progress is not None:
        job.progress = progress
    if result is not None:
        job.result = result
    if error is not None:
        job.error = error
    if status in (JobStatus.SUCCEEDED, JobStatus.FAILED):
        job.completed_at = datetime.utcnow().replace(tzinfo=None)
        # use server time via func if needed
        job.completed_at = datetime.now().astimezone()
    job.attempts = (job.attempts or 0) + (1 if status == JobStatus.RUNNING else 0)
    await session.flush()
    return job


async def list_jobs(
    session: AsyncSession,
    *,
    status: str | None = None,
    limit: int = 50,
) -> list[Job]:
    stmt = select(Job).order_by(Job.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(Job.status == status)
    result = await session.execute(stmt)
    return list(result.scalars().all())
