"""Issue #5 through the routes: /fit never invents a size, GET /me stays up when the API is down.

Needs a migrated Postgres on localhost at DATABASE_URL and Redis at REDIS_URL.
"""
from __future__ import annotations

import logging
import os
import uuid

import httpx
import pytest
from sqlalchemy.engine import make_url

from app.core.providers import size_api
from app.core.providers.size_api import SizeApiError
from app.modules.bff import state as bff_state
from app.modules.identity import service as identity_service

DATABASE_URL = os.environ.get("DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith("postgresql") or make_url(DATABASE_URL).host not in {"localhost", "127.0.0.1"},
    reason="needs a migrated Postgres on localhost at DATABASE_URL",
)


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

    monkeypatch.setattr(identity_service, "verify_google_id_token", fake_verify)
    state: dict = {"answer": None, "calls": 0}

    async def fake_recommend(*, session_id, measurements, charts, transport=None):
        state["calls"] += 1
        answer = state["answer"]
        if isinstance(answer, Exception):
            raise answer
        fit = {"chest_girth_cm": {"band": [99, 106], "body": 102.0, "sigma": 2.0, "status": "in", "z": 0.0}}
        return {
            name: {"size": answer, "confidence": 0.8, "sizes": {answer: {"verdict": "good", "fit": fit}}}
            for name in charts
        }

    monkeypatch.setattr(size_api, "recommend", fake_recommend)
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://myfigura.test") as c:
        r = await c.post("/api/auth/google", json={"idToken": "x"})
        assert r.status_code == 200, r.text
        yield {"client": c, "user_id": uuid.UUID(r.json()["user"]["id"]), "state": state}
    await engine.dispose()
    await close_redis()


async def _item(category: str = "Man", sizes=("S", "M", "L"), popularity: float = 0.0, tags=None):
    from app.core.db import SessionLocal
    from app.modules.catalog import repo as catalog_repo

    async with SessionLocal() as s:
        item, _ = await catalog_repo.upsert_item(
            s,
            external_id=f"test-{uuid.uuid4()}",
            fields={
                "name": "Test shirt",
                "category": category,
                "sizes": list(sizes),
                "popularity": popularity,
                "image_url": "https://img.test/shirt.jpg",
                "status": "ready",
                "tags": tags,
            },
        )
        await s.commit()
        return item


async def _measured(user_id, sid: str = "s1") -> None:
    from app.core.db import SessionLocal
    from app.modules.sizing import repo as sizing_repo

    async with SessionLocal() as s:
        row = await sizing_repo.create_pending_measurement(
            s, user_id=user_id, sex_model="unknown", source_asset_id=None
        )
        await sizing_repo.finalize_measurement(
            s, row, sizeapi_session_id=sid, measurements={}, low_confidence=False, status="ready"
        )
        await s.commit()


async def _fit(c, item, preference="regular") -> dict:
    r = await c.post("/api/fit", json={"productId": str(item.id), "preference": preference})
    assert r.status_code == 200, r.text
    return r.json()


async def test_fit_returns_api_size(ctx):
    await _measured(ctx["user_id"])
    ctx["state"]["answer"] = "L"
    out = await _fit(ctx["client"], await _item())
    assert out["recommended"] == "L"
    assert out["headline"] == "We recommend L"
    assert out["bySize"]["L"]["verdict"] == "good"


async def test_fit_shows_every_size_and_the_cut(ctx):
    await _measured(ctx["user_id"])
    ctx["state"]["answer"] = "L"
    out = await _fit(ctx["client"], await _item(tags={"fit": "regular"}))
    assert list(out["bySize"]) == ["S", "M", "L"]
    assert out["bySize"]["L"]["heading"] == "Your recommended size"
    assert out["bySize"]["L"]["bars"][0]["text"] == "Perfect"
    assert out["bySize"]["S"]["verdict"] is None  # the API judged only L here
    assert out["fitLabel"] == "Regular fit"


@pytest.mark.parametrize("reason", ["no_body", "photo_expired", "no_chart", "unavailable", "not_clothing"])
async def test_fit_never_returns_m_on_failure(ctx, reason):
    item = await _item()
    if reason == "no_body":
        pass  # no measurement, no edits
    elif reason == "photo_expired":
        await _measured(ctx["user_id"])
        ctx["state"]["answer"] = SizeApiError("session_not_found")
    elif reason == "no_chart":
        await _measured(ctx["user_id"])
        item = await _item(sizes=("38", "40"))
    elif reason == "unavailable":
        await _measured(ctx["user_id"])
        ctx["state"]["answer"] = SizeApiError("unavailable")
    elif reason == "not_clothing":
        await _measured(ctx["user_id"])
        item = await _item(category="Hem")
    out = await _fit(ctx["client"], item)
    assert out == {"recommended": None, "reason": reason}


async def test_fit_anonymous_is_no_body(ctx):
    item = await _item()
    await ctx["client"].get("/.auth/logout")
    ctx["client"].cookies.clear()
    out = await _fit(ctx["client"], item)
    assert out == {"recommended": None, "reason": "no_body"}
    assert ctx["state"]["calls"] == 0


async def test_fit_without_measurements_still_answers(ctx):
    out = await _fit(ctx["client"], await _item(category="Hem"))
    assert out == {"recommended": None, "reason": "not_clothing"}


def test_stylist_prompt_forbids_inventing_sizes():
    from app.modules.stylist import agent

    prompt = agent.SYSTEM_PROMPT
    assert "never name a size yourself" in prompt
    assert "reason from the measurements" not in prompt


async def test_your_size_one_warning_when_api_down(ctx, caplog):
    from app.modules.bff.mappers import product_from_item

    await _measured(ctx["user_id"])
    ctx["state"]["answer"] = SizeApiError("unavailable")
    items = [await _item(popularity=1e12) for _ in range(20)]
    for item in items:
        await bff_state.add_like(ctx["user_id"], product_from_item(item)["id"])
    with caplog.at_level(logging.WARNING, logger="app.modules.sizing"):
        r = await ctx["client"].get("/api/me")
    assert r.status_code == 200, r.text
    assert ctx["state"]["calls"] == 1
    assert not any(p.get("yourSize") for p in r.json()["products"])
    sizing_warnings = [x for x in caplog.records if x.name.startswith("app.modules.sizing") and x.levelno == logging.WARNING]
    assert len(sizing_warnings) == 1
