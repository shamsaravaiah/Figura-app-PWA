"""Issue #5: the script that removes the fixed measurements saved before the fix.

Needs a migrated Postgres on localhost at DATABASE_URL and Redis on localhost (DB 15 only).
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import uuid

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.engine import make_url

DATABASE_URL = os.environ.get("DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith("postgresql") or make_url(DATABASE_URL).host not in {"localhost", "127.0.0.1"},
    reason="needs a migrated Postgres on localhost at DATABASE_URL",
)

FIXED = {"height": 182, "chest": 102, "waist": 84, "hips": 98, "shoulders": 46, "sleeve": 64, "inseam": 81, "neck": 39}
SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "clean_fake_measurements.py"


def _load():
    spec = importlib.util.spec_from_file_location("clean_fake_measurements", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
async def env():
    from app.core.db import SessionLocal, engine

    try:
        async with engine.connect():
            pass
    except OSError:
        pytest.skip(f"no Postgres reachable at {DATABASE_URL}")
    redis = Redis.from_url("redis://localhost:6379/15", decode_responses=True)
    prefix = f"test-clean-{uuid.uuid4()}:"
    async with SessionLocal() as session:
        yield {"session": session, "redis": redis, "prefix": prefix, "clean": _load().clean}
    async for key in redis.scan_iter(f"{prefix}*"):
        await redis.delete(key)
    await redis.aclose()
    await engine.dispose()


async def _user(env, *, height_cm=None):
    from app.modules.identity import repo as identity_repo
    from app.modules.profile import repo as profile_repo

    user = await identity_repo.create_user(env["session"], email=f"{uuid.uuid4()}@example.com")
    if height_cm is not None:
        profile = await profile_repo.get_or_create_profile(env["session"], user.id)
        profile.height_cm = height_cm
    await env["session"].commit()
    return user.id


async def _put(env, uid, extra):
    await env["redis"].set(f"{env['prefix']}{uid}", json.dumps(extra))


async def _get(env, uid):
    return json.loads(await env["redis"].get(f"{env['prefix']}{uid}"))


async def _run(env, dry_run=False):
    return await env["clean"](env["session"], env["redis"], dry_run=dry_run, key_prefix=env["prefix"])


async def test_fixed_set_nothing_edited_is_unset(env):
    uid = await _user(env)
    await _put(env, uid, {"measurements": dict(FIXED), "measurementsEdited": {}, "currency": "SEK"})
    counts = await _run(env)
    extra = await _get(env, uid)
    assert "measurements" not in extra and extra["measurementsEdited"] == {}
    assert extra["currency"] == "SEK"
    assert counts["profiles_cleared"] == 1


async def test_edited_field_is_kept(env):
    uid = await _user(env)
    await _put(env, uid, {"measurements": {**FIXED, "chest": 96}, "measurementsEdited": {"chest": True}})
    counts = await _run(env)
    extra = await _get(env, uid)
    assert extra["measurements"] == {"chest": 96}
    assert extra["measurementsEdited"] == {"chest": True}
    assert counts["profiles_kept_edited"] == 1


async def test_real_values_untouched(env):
    uid = await _user(env)
    real = {"height": 170, "chest": 99, "waist": 80}
    await _put(env, uid, {"measurements": dict(real), "measurementsEdited": {}})
    await _run(env)
    assert (await _get(env, uid)) == {"measurements": real, "measurementsEdited": {}}


async def test_legacy_true_keeps_changed_field(env):
    uid = await _user(env)
    await _put(env, uid, {"measurements": {**FIXED, "chest": 96}, "measurementsEdited": True})
    await _run(env)
    extra = await _get(env, uid)
    assert extra["measurements"] == {"chest": 96}
    assert extra["measurementsEdited"] == {"chest": True}


async def test_profile_height_182_cleared(env):
    from app.modules.profile import repo as profile_repo

    uid = await _user(env, height_cm=182)
    await _put(env, uid, {"measurements": dict(FIXED), "measurementsEdited": {}})
    await _run(env)
    env["session"].expire_all()
    assert (await profile_repo.get_profile(env["session"], uid)).height_cm is None


async def test_fake_rows_deleted(env):
    from app.modules.sizing import repo as sizing_repo
    from app.modules.sizing.models import BodyMeasurement

    uid = await _user(env)
    for sid in ("bff-photo-validate", "real-session"):
        row = await sizing_repo.create_pending_measurement(env["session"], user_id=uid, sex_model="unknown", source_asset_id=None)
        await sizing_repo.finalize_measurement(
            env["session"], row, sizeapi_session_id=sid, measurements={}, low_confidence=False, status="ready"
        )
    await env["session"].commit()
    counts = await _run(env)
    rows = (await env["session"].execute(select(BodyMeasurement).where(BodyMeasurement.user_id == uid))).scalars().all()
    assert [r.sizeapi_session_id for r in rows] == ["real-session"]
    assert counts["rows_deleted"] >= 1


async def test_dry_run_changes_nothing(env):
    uid = await _user(env, height_cm=182)
    before = {"measurements": dict(FIXED), "measurementsEdited": {}}
    await _put(env, uid, before)
    counts = await _run(env, dry_run=True)
    assert counts["profiles_cleared"] == 1
    assert (await _get(env, uid)) == before
    from app.modules.profile import repo as profile_repo

    env["session"].expire_all()
    assert (await profile_repo.get_profile(env["session"], uid)).height_cm == 182


async def test_real_profile_with_one_coincident_value_untouched(env):
    """A real person 182 cm tall keeps their height: one value equal to the fixed set proves nothing."""
    uid = await _user(env, height_cm=182)
    real = {"height": 182, "chest": 95, "waist": 80}
    await _put(env, uid, {"measurements": dict(real), "measurementsEdited": {}})
    await _run(env)
    assert (await _get(env, uid))["measurements"] == real
    from app.modules.profile import repo as profile_repo

    env["session"].expire_all()
    assert (await profile_repo.get_profile(env["session"], uid)).height_cm == 182


async def test_legacy_true_on_real_values_marks_every_field_edited(env):
    """Measurements typed before #5 (edited: true, no fixed values) keep working as typed values."""
    uid = await _user(env)
    real = {"height": 182, "chest": 95, "waist": 80}
    await _put(env, uid, {"measurements": dict(real), "measurementsEdited": True})
    counts = await _run(env)
    extra = await _get(env, uid)
    assert extra["measurements"] == real
    assert extra["measurementsEdited"] == {"height": True, "chest": True, "waist": True}
    assert counts["profiles_converted"] == 1
