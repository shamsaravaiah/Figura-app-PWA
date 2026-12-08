"""Issue #5: deleting the photo deletes its measurements; edits are tracked per field.

Needs a migrated Postgres on localhost at DATABASE_URL and Redis at REDIS_URL.
"""
from __future__ import annotations

import os
import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.core.providers import size_api
from app.modules.bff import state as bff_state
from app.modules.identity import service as identity_service

DATABASE_URL = os.environ.get("DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith("postgresql") or make_url(DATABASE_URL).host not in {"localhost", "127.0.0.1"},
    reason="needs a migrated Postgres on localhost at DATABASE_URL",
)

ALL_FIELDS = {"height": 182, "chest": 102, "waist": 84, "hips": 98, "shoulders": 46, "sleeve": 64, "inseam": 81, "neck": 39}


@pytest.fixture
async def ctx(monkeypatch):
    from app.core.db import engine
    from app.core.redis_client import close_redis

    try:
        async with engine.connect():
            pass
    except OSError:
        pytest.skip(f"no Postgres reachable at {DATABASE_URL}")
    sub = f"g-{uuid.uuid4()}"

    async def fake_verify(id_token, settings=None):
        return {"sub": sub, "email": f"{sub}@example.com", "email_verified": True, "name": "Test"}

    async def no_api(**kwargs):
        raise AssertionError("the size API must not be called")

    monkeypatch.setattr(identity_service, "verify_google_id_token", fake_verify)
    monkeypatch.setattr(size_api, "recommend", no_api)
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://myfigura.test") as c:
        r = await c.post("/api/auth/google", json={"idToken": "x"})
        assert r.status_code == 200, r.text
        yield {"client": c, "user_id": uuid.UUID(r.json()["user"]["id"])}
    await engine.dispose()
    await close_redis()


async def _measured_photo(user_id, height: int) -> None:
    """The state a measured upload leaves: a ready row, the photo, profile measurements."""
    from app.core.db import SessionLocal
    from app.modules.sizing import repo as sizing_repo

    async with SessionLocal() as s:
        row = await sizing_repo.create_pending_measurement(s, user_id=user_id, sex_model="unknown", source_asset_id=None)
        await sizing_repo.finalize_measurement(
            s, row, sizeapi_session_id="s1", measurements={}, low_confidence=False, status="ready"
        )
        await s.commit()
    await bff_state.patch_me_extra(
        user_id,
        {
            "photo": {"id": "p1", "photoId": "p1", "url": "https://blob.test/p1"},
            "measurements": {**ALL_FIELDS, "height": height},
            "measurementsEdited": {},
        },
    )
    redis = await bff_state.get_redis()
    await redis.set(f"figura:sizing:rec:{user_id}:s1:x:y", "{}")


async def _rows(user_id):
    from app.core.db import SessionLocal
    from app.modules.sizing.models import BodyMeasurement

    async with SessionLocal() as s:
        return list((await s.execute(select(BodyMeasurement).where(BodyMeasurement.user_id == user_id))).scalars())


async def test_delete_photo_removes_photo_and_measurements(ctx):
    c, uid = ctx["client"], ctx["user_id"]
    await _measured_photo(uid, height=175)
    # The shopper saves My profile: all 8 fields, height typed as 182 (so height is edited).
    r = await c.patch("/api/me/profile", json={"measurements": dict(ALL_FIELDS)})
    assert r.status_code == 200, r.text

    r = await c.delete("/api/me/photo")
    assert r.status_code == 200, r.text

    me = (await c.get("/api/me")).json()
    assert not me.get("photo")
    assert not me.get("measurements")
    assert await _rows(uid) == []
    redis = await bff_state.get_redis()
    assert [k async for k in redis.scan_iter(f"figura:sizing:rec:{uid}:*")] == []
    from app.core.db import SessionLocal
    from app.modules.catalog import repo as catalog_repo

    async with SessionLocal() as s:
        item, _ = await catalog_repo.upsert_item(
            s, external_id=f"test-{uuid.uuid4()}", fields={"name": "Shirt", "category": "Man", "sizes": ["S", "M", "L"]}
        )
        await s.commit()
    fit = (await c.post("/api/fit", json={"productId": str(item.id)})).json()
    assert fit == {"recommended": None, "reason": "no_body"}


async def test_patch_me_marks_only_changed_fields(ctx):
    c, uid = ctx["client"], ctx["user_id"]
    await bff_state.patch_me_extra(uid, {"measurements": {"chest": 102, "waist": 84}, "measurementsEdited": {}})

    await c.patch("/api/me/profile", json={"measurements": {"chest": 96, "waist": 84}})
    assert (await bff_state.get_me_extra(uid))["measurementsEdited"] == {"chest": True}

    await c.patch("/api/me/profile", json={"measurements": {"chest": None, "waist": 84}})
    assert (await bff_state.get_me_extra(uid))["measurementsEdited"] == {}


async def test_patch_me_from_legacy_bool(ctx):
    c, uid = ctx["client"], ctx["user_id"]
    await bff_state.patch_me_extra(uid, {"measurements": {"chest": 102, "waist": 84}, "measurementsEdited": True})
    r = await c.patch("/api/me/profile", json={"measurements": {"chest": 96, "waist": 84}})
    assert r.status_code == 200, r.text
    assert (await bff_state.get_me_extra(uid))["measurementsEdited"] == {"chest": True}


async def test_failed_delete_keeps_photo_and_rows_together(ctx, monkeypatch):
    """A delete that fails in the database must not leave a photo-less profile sized from old rows."""
    from app.modules.sizing import service as sizing_service

    c, uid = ctx["client"], ctx["user_id"]
    await _measured_photo(uid, height=175)

    async def broken(session, user_id):
        raise RuntimeError("db down")

    monkeypatch.setattr(sizing_service, "delete_measurements", broken)
    with pytest.raises(RuntimeError):
        await c.delete("/api/me/photo")
    extra = await bff_state.get_me_extra(uid)
    assert extra.get("photo") and extra.get("measurements")
    assert len(await _rows(uid)) == 1
