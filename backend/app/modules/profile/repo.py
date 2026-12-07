"""Profile persistence helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.profile.models import Profile, StylePreference, TasteVector


async def get_profile(session: AsyncSession, user_id: UUID) -> Profile | None:
    return await session.get(Profile, user_id)


async def get_or_create_profile(session: AsyncSession, user_id: UUID) -> Profile:
    profile = await get_profile(session, user_id)
    if profile is not None:
        return profile
    profile = Profile(user_id=user_id)
    session.add(profile)
    await session.flush()
    return profile


async def get_style_prefs(session: AsyncSession, user_id: UUID) -> StylePreference | None:
    return await session.get(StylePreference, user_id)


async def get_or_create_style_prefs(session: AsyncSession, user_id: UUID) -> StylePreference:
    prefs = await get_style_prefs(session, user_id)
    if prefs is not None:
        return prefs
    prefs = StylePreference(user_id=user_id, answered_questions={})
    session.add(prefs)
    await session.flush()
    return prefs


async def get_taste_vector(session: AsyncSession, user_id: UUID) -> TasteVector | None:
    return await session.get(TasteVector, user_id)


async def get_or_create_taste_vector(session: AsyncSession, user_id: UUID) -> TasteVector:
    row = await get_taste_vector(session, user_id)
    if row is not None:
        return row
    row = TasteVector(user_id=user_id, vector=None, signal_count=0)
    session.add(row)
    await session.flush()
    return row


async def update_profile_fields(
    session: AsyncSession,
    profile: Profile,
    fields: dict[str, Any],
) -> Profile:
    for key, value in fields.items():
        if hasattr(profile, key) and value is not None:
            setattr(profile, key, value)
    await session.flush()
    return profile


async def update_style_fields(
    session: AsyncSession,
    prefs: StylePreference,
    fields: dict[str, Any],
) -> StylePreference:
    for key, value in fields.items():
        if key == "answered_questions":
            continue
        if hasattr(prefs, key) and value is not None:
            setattr(prefs, key, value)
    await session.flush()
    return prefs


async def mark_questions_answered(
    session: AsyncSession,
    prefs: StylePreference,
    answered: dict[str, Any],
) -> StylePreference:
    current = dict(prefs.answered_questions or {})
    current.update(answered)
    prefs.answered_questions = current
    await session.flush()
    return prefs


async def upsert_taste_from_picks(
    session: AsyncSession,
    user_id: UUID,
    liked_vectors: list[list[float]],
    disliked_vectors: list[list[float]],
) -> TasteVector:
    """Simple running average: mean(liked) - 0.5 * mean(disliked)."""
    row = await get_or_create_taste_vector(session, user_id)
    dim = 1536

    def _mean(vecs: list[list[float]]) -> list[float] | None:
        if not vecs:
            return None
        acc = [0.0] * dim
        for v in vecs:
            if len(v) != dim:
                raise ValueError(f"embedding must be length {dim}")
            for i, x in enumerate(v):
                acc[i] += float(x)
        n = float(len(vecs))
        return [x / n for x in acc]

    liked_mean = _mean(liked_vectors)
    disliked_mean = _mean(disliked_vectors)

    if liked_mean is None and disliked_mean is None:
        return row

    if row.vector is None:
        base = liked_mean or [0.0] * dim
        if disliked_mean is not None:
            base = [a - 0.5 * b for a, b in zip(base, disliked_mean, strict=True)]
        row.vector = base
    else:
        current = list(row.vector)
        # blend new signal at 0.4 weight
        alpha = 0.4
        target = liked_mean or current
        if disliked_mean is not None:
            target = [a - 0.5 * b for a, b in zip(target, disliked_mean, strict=True)]
        row.vector = [
            (1 - alpha) * c + alpha * t for c, t in zip(current, target, strict=True)
        ]

    row.signal_count = (row.signal_count or 0) + len(liked_vectors) + len(disliked_vectors)
    row.updated_at = datetime.now(timezone.utc)
    await session.flush()
    return row
