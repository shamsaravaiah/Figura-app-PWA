"""Consent public service."""

from __future__ import annotations

import hashlib
import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConsentRequired, NotFound
from app.modules.consent import repo
from app.modules.consent.schemas import (
    ConsentActionResponse,
    ConsentDocumentOut,
    ConsentDocumentsResponse,
    ConsentStateOut,
    ConsentsListResponse,
)

logger = logging.getLogger(__name__)

KNOWN_PURPOSES = frozenset(
    {
        "terms",
        "privacy",
        "personalisation",
        "body_photo",
        "tryon",
        "notifications",
        "calendar",
    }
)
REQUIRED_PURPOSES = frozenset({"terms", "privacy"})


def _hash_ip(ip: str | None) -> str | None:
    if not ip:
        return None
    return hashlib.sha256(ip.encode()).hexdigest()


async def ensure_documents(session: AsyncSession) -> None:
    await repo.ensure_seed_documents(session)


async def list_documents(session: AsyncSession) -> ConsentDocumentsResponse:
    await ensure_documents(session)
    docs = await repo.list_current_documents(session)
    return ConsentDocumentsResponse(
        items=[ConsentDocumentOut.model_validate(d) for d in docs],
    )


async def list_consents(session: AsyncSession, user_id: UUID) -> ConsentsListResponse:
    await ensure_documents(session)
    docs = await repo.list_current_documents(session)
    records = {r.purpose: r for r in await repo.list_latest_records(session, user_id)}
    items: list[ConsentStateOut] = []
    for doc in sorted(docs, key=lambda d: d.purpose):
        rec = records.get(doc.purpose)
        granted = rec is not None and rec.action == "granted"
        items.append(
            ConsentStateOut(
                purpose=doc.purpose,  # type: ignore[arg-type]
                action=rec.action if rec else None,  # type: ignore[arg-type]
                document_version=rec.document_version if rec else doc.version,
                is_required=doc.is_required,
                granted=granted,
                recorded_at=rec.created_at if rec else None,
            )
        )
    return ConsentsListResponse(items=items)


async def record_action(
    session: AsyncSession,
    *,
    user_id: UUID,
    purpose: str,
    action: str,
    method: str = "settings",
    ip: str | None = None,
    user_agent: str | None = None,
) -> ConsentActionResponse:
    if purpose not in KNOWN_PURPOSES:
        raise NotFound(code="unknown_purpose", message=f"Unknown consent purpose: {purpose}")
    if action not in {"granted", "withdrawn"}:
        raise AppError(code="invalid_action", message="action must be granted or withdrawn")

    await ensure_documents(session)
    doc = await repo.get_document(session, purpose)
    if doc is None:
        raise NotFound(message=f"No consent document for {purpose}")

    if action == "withdrawn" and purpose in REQUIRED_PURPOSES:
        raise AppError(
            code="required_consent",
            message=f"Cannot withdraw required consent: {purpose}",
            status_code=400,
        )

    row = await repo.append_record(
        session,
        user_id=user_id,
        purpose=purpose,
        document_version=doc.version,
        action=action,
        method=method,
        ip_hash=_hash_ip(ip),
        user_agent=(user_agent or "")[:512] or None,
    )

    if action == "withdrawn":
        logger.info("Consent withdrawn user=%s purpose=%s", user_id, purpose)
        # Downstream cleanup (measurements, try-on photos) is handled by privacy/workers.

    return ConsentActionResponse(
        purpose=purpose,  # type: ignore[arg-type]
        action=action,  # type: ignore[arg-type]
        document_version=row.document_version,
        created_at=row.created_at,
    )


async def is_granted(session: AsyncSession, user_id: UUID, purpose: str) -> bool:
    rec = await repo.get_latest_record(session, user_id, purpose)
    return rec is not None and rec.action == "granted"


async def require(session: AsyncSession, user_id: UUID, purpose: str) -> None:
    """Raise ConsentRequired if the latest record for purpose is not granted."""
    if purpose not in KNOWN_PURPOSES:
        raise AppError(code="unknown_purpose", message=f"Unknown consent purpose: {purpose}")
    if not await is_granted(session, user_id, purpose):
        raise ConsentRequired(purpose)
