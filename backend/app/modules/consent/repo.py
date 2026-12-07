"""Consent persistence helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.consent.models import ConsentDocument, ConsentRecord


async def list_current_documents(session: AsyncSession) -> list[ConsentDocument]:
    """Latest version per purpose."""
    stmt = select(ConsentDocument).order_by(ConsentDocument.purpose, ConsentDocument.version.desc())
    result = await session.execute(stmt)
    docs = list(result.scalars().all())
    latest: dict[str, ConsentDocument] = {}
    for doc in docs:
        if doc.purpose not in latest:
            latest[doc.purpose] = doc
    return list(latest.values())


async def get_document(
    session: AsyncSession,
    purpose: str,
    version: int | None = None,
) -> ConsentDocument | None:
    if version is not None:
        stmt = select(ConsentDocument).where(
            ConsentDocument.purpose == purpose,
            ConsentDocument.version == version,
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()
    stmt = (
        select(ConsentDocument)
        .where(ConsentDocument.purpose == purpose)
        .order_by(ConsentDocument.version.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_all_documents(session: AsyncSession) -> list[ConsentDocument]:
    stmt = select(ConsentDocument).order_by(ConsentDocument.purpose, ConsentDocument.version.desc())
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_latest_record(
    session: AsyncSession,
    user_id: UUID,
    purpose: str,
) -> ConsentRecord | None:
    stmt = (
        select(ConsentRecord)
        .where(ConsentRecord.user_id == user_id, ConsentRecord.purpose == purpose)
        .order_by(ConsentRecord.created_at.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_latest_records(session: AsyncSession, user_id: UUID) -> list[ConsentRecord]:
    stmt = (
        select(ConsentRecord)
        .where(ConsentRecord.user_id == user_id)
        .order_by(ConsentRecord.purpose, ConsentRecord.created_at.desc())
    )
    result = await session.execute(stmt)
    rows = list(result.scalars().all())
    latest: dict[str, ConsentRecord] = {}
    for row in rows:
        if row.purpose not in latest:
            latest[row.purpose] = row
    return list(latest.values())


async def append_record(
    session: AsyncSession,
    *,
    user_id: UUID,
    purpose: str,
    document_version: int,
    action: str,
    method: str = "settings",
    ip_hash: str | None = None,
    user_agent: str | None = None,
) -> ConsentRecord:
    row = ConsentRecord(
        id=new_id(),
        user_id=user_id,
        purpose=purpose,
        document_version=document_version,
        action=action,
        method=method,
        ip_hash=ip_hash,
        user_agent=user_agent,
        created_at=datetime.now(timezone.utc),
    )
    session.add(row)
    await session.flush()
    return row


async def ensure_seed_documents(session: AsyncSession) -> list[ConsentDocument]:
    """Idempotently seed v1 documents for all known purposes."""
    seeds = [
        ("terms", "Terms of Service", True, "By using Figura you agree to these terms."),
        ("privacy", "Privacy Policy", True, "How Figura collects and processes your data."),
        (
            "personalisation",
            "Personalisation",
            False,
            "Allow Figura to personalise feed and recommendations.",
        ),
        (
            "body_photo",
            "Body-photo processing",
            False,
            "Process body photos for sizing measurements.",
        ),
        ("tryon", "Virtual try-on", False, "Process person photos for virtual try-on."),
        ("notifications", "Notifications", False, "Send push and email notifications."),
        ("calendar", "Calendar access", False, "Read calendar events for outfit planning."),
    ]
    created: list[ConsentDocument] = []
    now = datetime.now(timezone.utc)
    for purpose, title, required, body in seeds:
        existing = await get_document(session, purpose, version=1)
        if existing is not None:
            created.append(existing)
            continue
        doc = ConsentDocument(
            id=new_id(),
            purpose=purpose,
            version=1,
            title=title,
            text_url=f"/legal/{purpose}/v1",
            body=body,
            published_at=now,
            is_required=required,
        )
        session.add(doc)
        created.append(doc)
    await session.flush()
    return created
