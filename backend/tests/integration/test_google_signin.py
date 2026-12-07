"""Google sign-in against a real Postgres (issue #1).

Needs a migrated database at DATABASE_URL; skipped when none is reachable.
Only Google's token check is replaced: it is a network call to Google.
"""
from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.modules.identity import service

DATABASE_URL = os.environ.get("DATABASE_URL", "")


@pytest.fixture
async def session():
    if not DATABASE_URL.startswith("postgresql"):
        pytest.skip("needs a migrated Postgres at DATABASE_URL")
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        conn = await engine.connect()
    except OSError:
        await engine.dispose()
        pytest.skip(f"no Postgres reachable at {DATABASE_URL}")
    trans = await conn.begin()
    s = AsyncSession(bind=conn, expire_on_commit=False)
    try:
        yield s
    finally:
        await s.close()
        await trans.rollback()  # nothing a test writes survives it
        await conn.close()
        await engine.dispose()


@pytest.fixture
def google_says(monkeypatch):
    """Make Google's id_token check return these claims."""
    def _set(sub: str, email: str):
        async def fake_verify(id_token, settings=None):
            return {"sub": sub, "email": email, "email_verified": True, "name": "Test User"}
        monkeypatch.setattr(service, "verify_google_id_token", fake_verify)
    return _set


async def test_first_google_signin_creates_the_account(session, google_says):
    google_says(sub=f"g-{uuid.uuid4()}", email=f"new-{uuid.uuid4()}@example.com")

    tokens, refresh = await service.oauth_signin(session, provider="google", id_token="x")

    assert tokens.user.email.startswith("new-")
    assert tokens.user.updated_at is not None
    assert refresh


async def test_returning_google_user_gets_the_same_account(session, google_says):
    sub, email = f"g-{uuid.uuid4()}", f"back-{uuid.uuid4()}@example.com"
    google_says(sub=sub, email=email)
    first, _ = await service.oauth_signin(session, provider="google", id_token="x")

    again, _ = await service.oauth_signin(session, provider="google", id_token="x")

    assert again.user.id == first.user.id
