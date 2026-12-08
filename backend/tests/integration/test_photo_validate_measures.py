"""Issue #5: the photo is measured by the size API when it is validated.

Needs a migrated Postgres on localhost at DATABASE_URL and Redis at REDIS_URL
(CI runs both). Blob storage is faked: CI has no Azurite.
"""
from __future__ import annotations

import base64
import io
import os
import uuid

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.core import blob
from app.core.providers import size_api
from app.core.providers.size_api import SizeApiError
from app.modules.identity import service as identity_service

DATABASE_URL = os.environ.get("DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith("postgresql") or make_url(DATABASE_URL).host not in {"localhost", "127.0.0.1"},
    reason="needs a migrated Postgres on localhost at DATABASE_URL",
)

NO_PERSON = "We couldn't see your whole body. Make sure your head and feet are in the photo."
UNREADABLE = "We couldn't read this photo. Try another one."


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 80), (200, 180, 160)).save(buf, format="JPEG")
    return buf.getvalue()


class FakeBlob:
    def __init__(self) -> None:
        self.content = _jpeg()
        self.deleted: list[str] = []

    def install(self, monkeypatch) -> None:
        async def ensure_containers():
            return None

        async def download_bytes(container, path):
            return self.content

        async def delete_blob(container, path):
            self.deleted.append(path)

        monkeypatch.setattr(blob, "ensure_containers", ensure_containers)
        monkeypatch.setattr(blob, "download_bytes", download_bytes)
        monkeypatch.setattr(blob, "delete_blob", delete_blob)
        monkeypatch.setattr(blob, "signed_upload_url", lambda c, p: f"https://blob.test/{c}/{p}?put")
        monkeypatch.setattr(blob, "signed_read_url", lambda c, p: f"https://blob.test/{c}/{p}")


@pytest.fixture
async def ctx(monkeypatch):
    from app.core.db import engine

    try:
        async with engine.connect():
            pass
    except OSError:
        pytest.skip(f"no Postgres reachable at {DATABASE_URL}")

    sub = f"g-{uuid.uuid4()}"

    async def fake_verify(id_token, settings=None):
        return {"sub": sub, "email": f"{sub}@example.com", "email_verified": True, "name": "Test"}

    monkeypatch.setattr(identity_service, "verify_google_id_token", fake_verify)
    fake_blob = FakeBlob()
    fake_blob.install(monkeypatch)
    calls: list[str] = []
    state = {"result": None}

    async def fake_measure(image_b64, *, transport=None):
        base64.b64decode(image_b64)
        calls.append(image_b64)
        if isinstance(state["result"], Exception):
            raise state["result"]
        return state["result"]

    monkeypatch.setattr(size_api, "measure", fake_measure)

    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://myfigura.test") as c:
        r = await c.post("/api/auth/google", json={"idToken": "x"})
        assert r.status_code == 200, r.text
        user_id = uuid.UUID(r.json()["user"]["id"])
        yield {"client": c, "user_id": user_id, "blob": fake_blob, "calls": calls, "state": state}
    await engine.dispose()
    from app.core.redis_client import close_redis

    await close_redis()  # the cached client belongs to this test's event loop


async def _upload_and_validate(c) -> dict:
    r = await c.post("/api/photos/upload-url", json={})
    assert r.status_code == 200, r.text
    photo_id = r.json()["photoId"]
    r = await c.post(f"/api/photos/{photo_id}/validate", json={})
    assert r.status_code == 200, r.text
    return r.json()


async def _measurements(user_id):
    from app.core.db import SessionLocal
    from app.modules.sizing.models import BodyMeasurement

    async with SessionLocal() as s:
        rows = await s.execute(select(BodyMeasurement).where(BodyMeasurement.user_id == user_id))
        return list(rows.scalars())


async def _person_photos(user_id):
    from app.core.db import SessionLocal
    from app.modules.tryon.models import PersonPhoto

    async with SessionLocal() as s:
        rows = await s.execute(select(PersonPhoto).where(PersonPhoto.user_id == user_id))
        return list(rows.scalars())


async def test_validate_saves_real_measurements(ctx):
    ctx["state"]["result"] = {
        "session_id": "sess-1",
        "measurements": {"chest_girth_cm": {"mu": 101.6, "sigma": 3.0}, "height_cm": {"mu": 175.2, "sigma": 2.0}},
        "low_confidence": False,
    }
    out = await _upload_and_validate(ctx["client"])
    assert out["status"] == "accepted"
    assert out["measured"] is True
    assert out["measurements"]["chest"] == 102
    assert out["measurements"]["height"] == 175
    rows = await _measurements(ctx["user_id"])
    assert [(r.sizeapi_session_id, r.sex_model, r.status) for r in rows] == [("sess-1", "unknown", "ready")]
    assert rows[0].measurements["chest_girth_cm"]["mu"] == 101.6
    me = (await ctx["client"].get("/api/me")).json()
    assert me["measurements"]["chest"] == 102


async def test_validate_rejects_no_person(ctx):
    ctx["state"]["result"] = SizeApiError("no_person_detected")
    out = await _upload_and_validate(ctx["client"])
    assert out == {"status": "rejected", "reason": NO_PERSON}
    assert await _person_photos(ctx["user_id"]) == []
    assert len(ctx["blob"].deleted) == 1
    assert await _measurements(ctx["user_id"]) == []


async def test_validate_unreadable_bytes_rejected(ctx):
    ctx["blob"].content = b"not an image"
    out = await _upload_and_validate(ctx["client"])
    assert out == {"status": "rejected", "reason": UNREADABLE}
    assert ctx["calls"] == []


async def test_validate_keeps_photo_when_api_down(ctx):
    ctx["state"]["result"] = SizeApiError("unavailable")
    out = await _upload_and_validate(ctx["client"])
    assert out["status"] == "accepted"
    assert out["measured"] is False
    assert await _measurements(ctx["user_id"]) == []
    assert len(await _person_photos(ctx["user_id"])) == 1
