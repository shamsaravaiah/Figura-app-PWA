"""Catalog persistence helpers."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import Select, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.pagination import decode_cursor, uuid_cursor
from app.modules.catalog.models import CatalogItem, SizeChart


async def get_item(session: AsyncSession, item_id: UUID) -> CatalogItem | None:
    return await session.get(CatalogItem, item_id)


async def get_by_external_id(session: AsyncSession, external_id: str) -> CatalogItem | None:
    stmt = select(CatalogItem).where(CatalogItem.external_id == external_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def upsert_item(
    session: AsyncSession,
    *,
    external_id: str,
    fields: dict[str, Any],
) -> tuple[CatalogItem, bool]:
    """Insert or update by external_id. Returns (item, created)."""
    existing = await get_by_external_id(session, external_id)
    if existing is None:
        item = CatalogItem(id=new_id(), external_id=external_id, **fields)
        session.add(item)
        await session.flush()
        return item, True

    changed = False
    for key, value in fields.items():
        if value is None:
            continue
        if getattr(existing, key, None) != value:
            setattr(existing, key, value)
            changed = True
    if changed:
        await session.flush()
    return existing, False


async def search_items(
    session: AsyncSession,
    *,
    q: str | None = None,
    gender_target: str | None = None,
    in_stock: bool | None = True,
    cursor: str | None = None,
    limit: int = 20,
) -> tuple[list[CatalogItem], str | None]:
    stmt: Select[tuple[CatalogItem]] = select(CatalogItem).order_by(
        CatalogItem.created_at.desc(), CatalogItem.id.desc()
    )
    if in_stock is not None:
        stmt = stmt.where(CatalogItem.in_stock.is_(in_stock))
    if gender_target and gender_target != "both":
        # menswear → men|unisex, womenswear → women|unisex
        if gender_target in {"menswear", "men"}:
            stmt = stmt.where(CatalogItem.gender_target.in_(["men", "unisex"]))
        elif gender_target in {"womenswear", "women"}:
            stmt = stmt.where(CatalogItem.gender_target.in_(["women", "unisex"]))
        else:
            stmt = stmt.where(CatalogItem.gender_target == gender_target)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                CatalogItem.name.ilike(pattern),
                CatalogItem.brand.ilike(pattern),
                CatalogItem.category.ilike(pattern),
                CatalogItem.subcategory.ilike(pattern),
                CatalogItem.primary_color.ilike(pattern),
            )
        )

    decoded = decode_cursor(cursor)
    if decoded and decoded.get("id"):
        cursor_id = UUID(str(decoded["id"]))
        cursor_created = decoded.get("created_at")
        if cursor_created:
            from datetime import datetime

            created_at = datetime.fromisoformat(cursor_created)
            stmt = stmt.where(
                (CatalogItem.created_at < created_at)
                | (
                    (CatalogItem.created_at == created_at)
                    & (CatalogItem.id < cursor_id)
                )
            )
        else:
            stmt = stmt.where(CatalogItem.id < cursor_id)

    stmt = stmt.limit(limit + 1)
    result = await session.execute(stmt)
    rows = list(result.scalars().all())
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        next_cursor = uuid_cursor(
            last.id,
            created_at=last.created_at.isoformat() if last.created_at else None,
        )
    return rows, next_cursor


async def list_in_stock(
    session: AsyncSession,
    *,
    gender_targets: list[str] | None = None,
    exclude_ids: set[UUID] | None = None,
    limit: int = 500,
) -> list[CatalogItem]:
    stmt = select(CatalogItem).where(CatalogItem.in_stock.is_(True))
    if gender_targets:
        stmt = stmt.where(CatalogItem.gender_target.in_(gender_targets))
    if exclude_ids:
        stmt = stmt.where(CatalogItem.id.notin_(list(exclude_ids)))
    stmt = stmt.order_by(CatalogItem.popularity.desc(), CatalogItem.created_at.desc()).limit(
        limit
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_by_ids(session: AsyncSession, ids: list[UUID]) -> list[CatalogItem]:
    if not ids:
        return []
    stmt = select(CatalogItem).where(CatalogItem.id.in_(ids))
    result = await session.execute(stmt)
    by_id = {row.id: row for row in result.scalars().all()}
    return [by_id[i] for i in ids if i in by_id]


async def nearest_by_embedding(
    session: AsyncSession,
    vector: list[float],
    *,
    gender_targets: list[str] | None = None,
    exclude_ids: set[UUID] | None = None,
    limit: int = 250,
) -> list[tuple[CatalogItem, float]]:
    """Cosine distance via pgvector; returns (item, similarity 0-1)."""
    if not vector:
        return []
    distance = CatalogItem.embedding.cosine_distance(vector)
    stmt = (
        select(CatalogItem, distance.label("distance"))
        .where(CatalogItem.embedding.is_not(None))
        .where(CatalogItem.in_stock.is_(True))
        .order_by(distance)
        .limit(limit)
    )
    if gender_targets:
        stmt = stmt.where(CatalogItem.gender_target.in_(gender_targets))
    if exclude_ids:
        stmt = stmt.where(CatalogItem.id.notin_(list(exclude_ids)))
    try:
        result = await session.execute(stmt)
    except Exception:
        return []
    out: list[tuple[CatalogItem, float]] = []
    for row in result.all():
        item, dist = row[0], float(row[1])
        # cosine_distance in [0,2] → similarity ≈ 1 - dist/2 clipped
        sim = max(0.0, min(1.0, 1.0 - dist / 2.0))
        out.append((item, sim))
    return out


async def get_size_chart(session: AsyncSession, chart_id: UUID) -> SizeChart | None:
    return await session.get(SizeChart, chart_id)


async def get_size_chart_by_category(
    session: AsyncSession, sizeapi_category: str
) -> SizeChart | None:
    stmt = select(SizeChart).where(SizeChart.sizeapi_category == sizeapi_category)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_size_chart_by_hash(session: AsyncSession, chart_hash: str) -> SizeChart | None:
    stmt = select(SizeChart).where(SizeChart.chart_hash == chart_hash)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def upsert_size_chart(
    session: AsyncSession,
    *,
    sizeapi_category: str,
    chart: dict[str, Any],
    source: str,
    confidence: float | None,
    chart_hash: str | None,
) -> SizeChart:
    existing = await get_size_chart_by_category(session, sizeapi_category)
    if existing is None and chart_hash:
        existing = await get_size_chart_by_hash(session, chart_hash)
    if existing is None:
        row = SizeChart(
            id=new_id(),
            sizeapi_category=sizeapi_category,
            chart=chart,
            source=source,
            confidence=confidence,
            chart_hash=chart_hash,
        )
        session.add(row)
        await session.flush()
        return row
    existing.chart = chart
    existing.source = source
    if confidence is not None:
        existing.confidence = confidence
    if chart_hash:
        existing.chart_hash = chart_hash
    await session.flush()
    return existing


async def mark_registered(session: AsyncSession, chart: SizeChart) -> SizeChart:
    from datetime import datetime, timezone

    chart.registered_at = datetime.now(timezone.utc)
    await session.flush()
    return chart
