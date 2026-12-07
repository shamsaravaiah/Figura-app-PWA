"""Issue #1 through the routes the PWA calls: sign in, session, sign out, sign in again.

Needs a migrated Postgres at DATABASE_URL (the app's own engine uses it), on
localhost: it commits real rows, so it refuses any other host. Skipped otherwise.
"""
from __future__ import annotations

import os
import uuid

import httpx
import pytest
from sqlalchemy.engine import make_url

from app.modules.identity import service

DATABASE_URL = os.environ.get("DATABASE_URL", "")


def _local_postgres() -> bool:
    if not DATABASE_URL.startswith("postgresql"):
        return False
    return make_url(DATABASE_URL).host in {"localhost", "127.0.0.1"}


pytestmark = pytest.mark.skipif(
    not _local_postgres(), reason="needs a migrated Postgres on localhost at DATABASE_URL")


@pytest.fixture
async def client(monkeypatch):
    from app.core.db import engine
    try:
        async with engine.connect():
            pass
    except OSError:
        pytest.skip(f"no Postgres reachable at {DATABASE_URL}")

    sub, email = f"g-{uuid.uuid4()}", f"http-{uuid.uuid4()}@example.com"

    async def fake_verify(id_token, settings=None):
        return {"sub": sub, "email": email, "email_verified": True, "name": "Test User"}
    monkeypatch.setattr(service, "verify_google_id_token", fake_verify)

    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="https://myfigura.test") as c:
        yield c
    await engine.dispose()  # pooled connections belong to this test's event loop


async def _who_am_i(client) -> dict | None:
    r = await client.get("/.auth/me")
    assert r.status_code == 200
    return r.json()["clientPrincipal"]


async def test_google_signin_sets_a_session_the_app_can_read(client):
    r = await client.post("/api/auth/google", json={"idToken": "x"})

    assert r.status_code == 200, r.text
    me = await _who_am_i(client)
    assert me is not None
    assert me["userId"] == r.json()["user"]["id"]


async def test_signing_in_again_after_sign_out_restores_the_same_account(client):
    first = (await client.post("/api/auth/google", json={"idToken": "x"})).json()["user"]["id"]
    await client.get("/.auth/logout")
    client.cookies.clear()  # also covers "fresh browser"
    assert await _who_am_i(client) is None

    r = await client.post("/api/auth/google", json={"idToken": "x"})

    assert r.status_code == 200, r.text
    assert r.json()["user"]["id"] == first
