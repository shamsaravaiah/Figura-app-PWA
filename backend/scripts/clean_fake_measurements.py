"""Remove the fixed measurements saved before issue #5.

Before #5, validating a photo saved the same body for everyone
(height 182, chest 102, ...) and a measurement row with the session id
"bff-photo-validate". This script removes them. Dry run by default:

    python scripts/clean_fake_measurements.py            # prints the counts
    python scripts/clean_fake_measurements.py --apply    # changes data

What it deletes, and why that is safe:
1. Who else owns it: the API's Postgres (sizing.body_measurements,
   sizing.size_recommendations, profile.profiles.height_cm) and its Redis
   (figura:bff:me:* keys). The worker does not read any of these.
2. The guard is on what it touches, not on who runs it: only rows whose
   session id is exactly "bff-photo-validate", only measurement fields whose
   value equals the fixed value and that the shopper never edited, and the
   stored height only when it is 182 and the height field went.
3. Restore: nothing to restore. Every value removed is the fixed placeholder,
   never a measurement of a person; a shopper gets real ones by uploading a
   photo again. Run the dry run first and read its counts.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select  # noqa: E402

FAKE_SESSION_ID = "bff-photo-validate"
FIXED = {"height": 182, "chest": 102, "waist": 84, "hips": 98, "shoulders": 46, "sleeve": 64, "inseam": 81, "neck": 39}
ME_PREFIX = "figura:bff:me:"


def kept_fields(measurements: dict[str, Any], edited: Any) -> dict[str, Any]:
    """The fields that stay: a value other than the fixed one, or one the shopper edited.

    A legacy ``measurementsEdited: true`` counts as no field.
    """
    edited = edited if isinstance(edited, dict) else {}
    return {
        field: value
        for field, value in measurements.items()
        if FIXED.get(field) != value or edited.get(field) is True
    }


async def clean(session, redis, *, dry_run: bool, key_prefix: str = ME_PREFIX) -> dict[str, int]:
    from app.modules.profile import repo as profile_repo
    from app.modules.profile import service as profile_service
    from app.modules.sizing.models import BodyMeasurement, SizeRecommendation

    counts = {"rows_deleted": 0, "profiles_cleared": 0, "profiles_kept_edited": 0}

    fake_ids = (
        await session.execute(select(BodyMeasurement.id).where(BodyMeasurement.sizeapi_session_id == FAKE_SESSION_ID))
    ).scalars().all()
    counts["rows_deleted"] = len(fake_ids)
    if fake_ids and not dry_run:
        await session.execute(delete(SizeRecommendation).where(SizeRecommendation.measurement_id.in_(fake_ids)))
        await session.execute(delete(BodyMeasurement).where(BodyMeasurement.id.in_(fake_ids)))

    async for key in redis.scan_iter(f"{key_prefix}*"):
        raw = await redis.get(key)
        try:
            extra = json.loads(raw) if raw else None
            user_id = UUID(key[len(key_prefix):])
        except ValueError:
            print(f"skipped {key}: not a profile")
            continue
        measurements = extra.get("measurements") if isinstance(extra, dict) else None
        if not isinstance(measurements, dict):
            continue
        kept = kept_fields(measurements, extra.get("measurementsEdited"))
        if kept == measurements:
            continue  # nothing fixed in it: real values, left as they are
        counts["profiles_kept_edited" if kept else "profiles_cleared"] += 1
        if dry_run:
            continue
        if kept:
            extra["measurements"] = kept
        else:
            extra.pop("measurements", None)
        extra["measurementsEdited"] = {field: True for field in kept}
        if "height" not in kept:
            profile = await profile_repo.get_profile(session, user_id)
            if profile is not None and profile.height_cm == FIXED["height"]:
                await profile_service.clear_height(session, user_id)
        await redis.set(key, json.dumps(extra, default=str))

    if not dry_run:
        await session.commit()
    return counts


async def _main(apply: bool) -> None:
    from app.core.db import SessionLocal
    from app.core.redis_client import close_redis, get_redis

    redis = await get_redis()
    async with SessionLocal() as session:
        counts = await clean(session, redis, dry_run=not apply)
    await close_redis()
    print(("Applied: " if apply else "Dry run (nothing changed): ") + json.dumps(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="change data (default: dry run)")
    asyncio.run(_main(parser.parse_args().apply))
