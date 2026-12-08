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
   session id is exactly "bff-photo-validate"; in a profile, only when EVERY
   field the shopper did not edit equals the fixed set (at least two of them),
   and then only those fields; the stored height only when it is 182 and the
   height field went. A real person whose height happens to be 182 keeps it.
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


# A profile is fake only when at least this many unedited fields all equal the fixed set:
# one value that happens to match (a person 182 cm tall) proves nothing.
MIN_FIXED_FIELDS = 2


def plan(measurements: dict[str, Any], edited: Any) -> tuple[dict[str, Any], dict[str, bool]] | None:
    """What a profile becomes: (measurements kept, edited map), or None to leave it as it is.

    Fake when every field the shopper did not edit equals the fixed set. Then only the
    edited fields stay. A legacy ``measurementsEdited: true`` means the shopper saved
    My profile: on a fake profile the fields that differ from the fixed set were typed;
    on a real one every field was.
    """
    legacy = edited is True
    if legacy:
        edited = {f: True for f, v in measurements.items() if FIXED.get(f) != v}
    edited = {f: True for f, v in (edited or {}).items() if v is True and f in measurements} if isinstance(edited, dict) else {}
    unedited = {f: v for f, v in measurements.items() if f not in edited}
    if len(unedited) >= MIN_FIXED_FIELDS and all(FIXED.get(f) == v for f, v in unedited.items()):
        return {f: v for f, v in measurements.items() if f in edited}, edited
    if legacy:
        return dict(measurements), {f: True for f in measurements}
    return None


async def clean(session, redis, *, dry_run: bool, key_prefix: str = ME_PREFIX) -> dict[str, int]:
    from app.modules.profile import repo as profile_repo
    from app.modules.profile import service as profile_service
    from app.modules.sizing.models import BodyMeasurement, SizeRecommendation

    counts = {"rows_deleted": 0, "profiles_cleared": 0, "profiles_kept_edited": 0, "profiles_converted": 0}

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
        outcome = plan(measurements, extra.get("measurementsEdited"))
        if outcome is None:
            continue  # real values, already tracked per field: left as they are
        kept, edited = outcome
        if kept == measurements:
            counts["profiles_converted"] += 1  # real values; legacy flag becomes a per-field map
        else:
            counts["profiles_kept_edited" if kept else "profiles_cleared"] += 1
        if dry_run:
            continue
        if kept:
            extra["measurements"] = kept
        else:
            extra.pop("measurements", None)
        extra["measurementsEdited"] = edited
        if "height" not in kept and "height" in measurements:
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
