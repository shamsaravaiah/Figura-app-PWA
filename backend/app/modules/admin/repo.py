"""Admin persistence helpers."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.admin.models import FeatureFlag


async def get_flag(session: AsyncSession, name: str) -> FeatureFlag | None:
    result = await session.execute(select(FeatureFlag).where(FeatureFlag.name == name))
    return result.scalar_one_or_none()


async def list_flags(session: AsyncSession) -> list[FeatureFlag]:
    result = await session.execute(select(FeatureFlag).order_by(FeatureFlag.name.asc()))
    return list(result.scalars().all())


async def upsert_flag(
    session: AsyncSession,
    *,
    name: str,
    value: str,
    description: str | None = None,
) -> FeatureFlag:
    row = await get_flag(session, name)
    if row is None:
        row = FeatureFlag(
            id=new_id(),
            name=name,
            value=value,
            description=description,
        )
        session.add(row)
    else:
        row.value = value
        if description is not None:
            row.description = description
    await session.flush()
    return row
