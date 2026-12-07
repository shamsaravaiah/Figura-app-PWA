"""Wardrobe persistence helpers."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.pagination import decode_cursor, uuid_cursor
from app.modules.wardrobe.models import Garment, WearLog


async def create_garment(
    session: AsyncSession,
    *,
    owner_id: UUID,
    image_asset_id: UUID | None,
    source: str = "upload",
    source_ref: str | None = None,
    name: str | None = None,
    brand: str | None = None,
    status: str = "pending",
) -> Garment:
    garment = Garment(
        id=new_id(),
        owner_id=owner_id,
        source=source,
        source_ref=source_ref,
        image_asset_id=image_asset_id,
        status=status,
        name=name,
        brand=brand,
        tags={},
        pipeline_stage="queued",
    )
    session.add(garment)
    await session.flush()
    return garment


async def get_garment(session: AsyncSession, garment_id: UUID) -> Garment | None:
    return await session.get(Garment, garment_id)


async def get_owned_garment(
    session: AsyncSession,
    garment_id: UUID,
    owner_id: UUID,
) -> Garment | None:
    stmt = select(Garment).where(Garment.id == garment_id, Garment.owner_id == owner_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


def _list_stmt(
    owner_id: UUID,
    *,
    category: str | None = None,
    primary_color: str | None = None,
    season: str | None = None,
    occasion: str | None = None,
    status: str | None = None,
    favourite: bool | None = None,
    include_archived: bool = False,
    q: str | None = None,
) -> Select[tuple[Garment]]:
    stmt = select(Garment).where(Garment.owner_id == owner_id)
    if not include_archived:
        stmt = stmt.where(Garment.archived.is_(False))
    if category:
        stmt = stmt.where(Garment.category == category)
    if primary_color:
        stmt = stmt.where(Garment.primary_color == primary_color)
    if season:
        stmt = stmt.where(Garment.seasons.contains([season]))
    if occasion:
        stmt = stmt.where(Garment.occasions.contains([occasion]))
    if status:
        stmt = stmt.where(Garment.status == status)
    if favourite is not None:
        stmt = stmt.where(Garment.favourite.is_(favourite))
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Garment.name.ilike(pattern),
                Garment.brand.ilike(pattern),
                Garment.category.ilike(pattern),
                Garment.subcategory.ilike(pattern),
                Garment.primary_color.ilike(pattern),
            )
        )
    return stmt


async def list_garments(
    session: AsyncSession,
    owner_id: UUID,
    *,
    category: str | None = None,
    primary_color: str | None = None,
    season: str | None = None,
    occasion: str | None = None,
    status: str | None = None,
    favourite: bool | None = None,
    include_archived: bool = False,
    q: str | None = None,
    sort: str = "recent",
    cursor: str | None = None,
    limit: int = 40,
) -> tuple[list[Garment], str | None]:
    stmt = _list_stmt(
        owner_id,
        category=category,
        primary_color=primary_color,
        season=season,
        occasion=occasion,
        status=status,
        favourite=favourite,
        include_archived=include_archived,
        q=q,
    )

    if sort == "most_worn":
        stmt = stmt.order_by(Garment.wear_count.desc(), Garment.created_at.desc())
    elif sort == "least_worn":
        stmt = stmt.order_by(Garment.wear_count.asc(), Garment.created_at.desc())
    elif sort == "name":
        stmt = stmt.order_by(Garment.name.asc().nulls_last(), Garment.created_at.desc())
    else:
        stmt = stmt.order_by(Garment.created_at.desc(), Garment.id.desc())

    decoded = decode_cursor(cursor)
    if decoded and "id" in decoded:
        cursor_id = UUID(decoded["id"])
        if sort == "recent":
            created = decoded.get("created_at")
            if created:
                created_at = datetime.fromisoformat(created)
                stmt = stmt.where(
                    or_(
                        Garment.created_at < created_at,
                        (Garment.created_at == created_at) & (Garment.id < cursor_id),
                    )
                )
            else:
                stmt = stmt.where(Garment.id < cursor_id)

    stmt = stmt.limit(limit + 1)
    result = await session.execute(stmt)
    rows = list(result.scalars().all())
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        rows = rows[:limit]
        next_cursor = uuid_cursor(last.id, created_at=last.created_at.isoformat())
    return rows, next_cursor


async def update_garment_fields(
    session: AsyncSession,
    garment: Garment,
    fields: dict[str, Any],
) -> Garment:
    for key, value in fields.items():
        if hasattr(garment, key) and value is not None:
            setattr(garment, key, value)
    await session.flush()
    return garment


async def set_tags(
    session: AsyncSession,
    garment: Garment,
    tags: dict[str, Any],
) -> Garment:
    garment.tags = tags
    # denormalise indexed columns from tags
    if tags.get("category") is not None:
        garment.category = tags["category"]
    if tags.get("subcategory") is not None:
        garment.subcategory = tags["subcategory"]
    if tags.get("primary_color") is not None:
        garment.primary_color = tags["primary_color"]
    if tags.get("formality") is not None:
        garment.formality = tags["formality"]
    if tags.get("seasons") is not None:
        garment.seasons = list(tags["seasons"])
    if tags.get("occasions") is not None:
        garment.occasions = list(tags["occasions"])
    if tags.get("gender_target") is not None:
        garment.gender_target = tags["gender_target"]
    if tags.get("name") and not garment.name:
        garment.name = tags["name"]
    if tags.get("brand") and not garment.brand:
        garment.brand = tags["brand"]
    await session.flush()
    return garment


async def soft_delete(session: AsyncSession, garment: Garment) -> None:
    await session.delete(garment)
    await session.flush()


async def add_wear(
    session: AsyncSession,
    *,
    user_id: UUID,
    garment_id: UUID | None,
    outfit_id: UUID | None,
    worn_on: date,
    note: str | None = None,
) -> WearLog:
    entry = WearLog(
        id=new_id(),
        user_id=user_id,
        garment_id=garment_id,
        outfit_id=outfit_id,
        worn_on=worn_on,
        note=note,
    )
    session.add(entry)
    if garment_id is not None:
        garment = await get_garment(session, garment_id)
        if garment is not None:
            garment.wear_count = (garment.wear_count or 0) + 1
            garment.last_worn_at = datetime.now(timezone.utc)
    await session.flush()
    return entry


async def count_by_category(
    session: AsyncSession,
    owner_id: UUID,
) -> list[tuple[str, int]]:
    stmt = (
        select(Garment.category, func.count())
        .where(
            Garment.owner_id == owner_id,
            Garment.archived.is_(False),
            Garment.category.is_not(None),
        )
        .group_by(Garment.category)
        .order_by(func.count().desc())
    )
    result = await session.execute(stmt)
    return [(str(cat), int(n)) for cat, n in result.all() if cat]


async def count_by_color(
    session: AsyncSession,
    owner_id: UUID,
) -> list[tuple[str, int]]:
    stmt = (
        select(Garment.primary_color, func.count())
        .where(
            Garment.owner_id == owner_id,
            Garment.archived.is_(False),
            Garment.primary_color.is_not(None),
        )
        .group_by(Garment.primary_color)
        .order_by(func.count().desc())
    )
    result = await session.execute(stmt)
    return [(str(color), int(n)) for color, n in result.all() if color]


async def insight_counts(
    session: AsyncSession,
    owner_id: UUID,
) -> dict[str, int]:
    from datetime import timedelta

    def _count_stmt(*extra):
        stmt = (
            select(func.count())
            .select_from(Garment)
            .where(
                Garment.owner_id == owner_id,
                Garment.archived.is_(False),
            )
        )
        for clause in extra:
            stmt = stmt.where(clause)
        return stmt

    total = int((await session.execute(_count_stmt())).scalar_one())
    ready = int(
        (await session.execute(_count_stmt(Garment.status == "ready"))).scalar_one()
    )
    favourites = int(
        (await session.execute(_count_stmt(Garment.favourite.is_(True)))).scalar_one()
    )
    since = datetime.now(timezone.utc) - timedelta(days=30)
    unworn = int(
        (
            await session.execute(
                _count_stmt(
                    or_(
                        Garment.last_worn_at.is_(None),
                        Garment.last_worn_at < since,
                    ),
                    Garment.status.in_(["ready", "needs_review"]),
                )
            )
        ).scalar_one()
    )
    return {
        "total_items": total,
        "ready_items": ready,
        "favourites": favourites,
        "unworn_30d": unworn,
    }


async def list_recent_wear(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 20,
) -> list[WearLog]:
    stmt = (
        select(WearLog)
        .where(WearLog.user_id == user_id)
        .order_by(WearLog.worn_on.desc(), WearLog.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_embeddings_for_owner(
    session: AsyncSession,
    owner_id: UUID,
) -> list[list[float]]:
    stmt = select(Garment.embedding).where(
        Garment.owner_id == owner_id,
        Garment.embedding.is_not(None),
        Garment.archived.is_(False),
    )
    result = await session.execute(stmt)
    out: list[list[float]] = []
    for (emb,) in result.all():
        if emb is not None:
            out.append(list(emb))
    return out


async def list_categories_present(
    session: AsyncSession,
    owner_id: UUID,
) -> set[str]:
    stmt = select(Garment.category).where(
        Garment.owner_id == owner_id,
        Garment.archived.is_(False),
        Garment.category.is_not(None),
    )
    result = await session.execute(stmt)
    return {str(c) for (c,) in result.all() if c}
