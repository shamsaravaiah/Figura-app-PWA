"""Issue #5: one recommend path, an honest outcome per product, never an invented size.

Needs a migrated Postgres on localhost at DATABASE_URL and Redis at REDIS_URL.
The size API is faked; charts and bodies are checked in what it receives.
"""
from __future__ import annotations

import logging
import os
import uuid

import pytest
from sqlalchemy.engine import make_url

from app.core.providers import size_api
from app.core.providers.size_api import SizeApiError
from app.modules.bff import state as bff_state
from app.modules.sizing import repo as sizing_repo
from app.modules.sizing import service as sizing_service
from app.modules.sizing.service import SizedProduct

DATABASE_URL = os.environ.get("DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith("postgresql") or make_url(DATABASE_URL).host not in {"localhost", "127.0.0.1"},
    reason="needs a migrated Postgres on localhost at DATABASE_URL",
)


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.answers: list = []  # one per call: a results dict, or an exception

    async def recommend(self, *, session_id, measurements, charts, transport=None):
        self.calls.append({"session_id": session_id, "measurements": measurements, "charts": charts})
        answer = self.answers.pop(0) if self.answers else {}
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return answer(charts)
        return answer


@pytest.fixture
async def env(monkeypatch):
    from app.core.db import SessionLocal, engine
    from app.core.redis_client import close_redis

    try:
        async with engine.connect():
            pass
    except OSError:
        pytest.skip(f"no Postgres reachable at {DATABASE_URL}")
    api = FakeApi()
    monkeypatch.setattr(size_api, "recommend", api.recommend)
    user_id = uuid.uuid4()
    async with SessionLocal() as session:
        yield {"session": session, "user_id": user_id, "api": api}
        await session.rollback()
    redis = await bff_state.get_redis()
    keys = [k async for k in redis.scan_iter(f"figura:sizing:rec:{user_id}:*")]
    keys.append(f"figura:bff:me:{user_id}")
    await redis.delete(*keys)
    await engine.dispose()
    await close_redis()


async def _measured(session, user_id, sid: str) -> None:
    row = await sizing_repo.create_pending_measurement(
        session, user_id=user_id, sex_model="unknown", source_asset_id=None
    )
    await sizing_repo.finalize_measurement(
        session, row, sizeapi_session_id=sid, measurements={}, low_confidence=False, status="ready"
    )


async def _edited(user_id, profile: dict, edited: dict) -> None:
    await bff_state.patch_me_extra(user_id, {"measurements": profile, "measurementsEdited": edited})


def _product(category="Man", labels=("S", "M", "L"), own=None) -> SizedProduct:
    return SizedProduct(id=uuid.uuid4(), category=category, size_labels=list(labels), own_chart=own)


def _size_for_all(size: str, verdict: str = "good"):
    return lambda charts: {
        name: {"size": size, "confidence": 0.8, "sizes": {size: {"verdict": verdict}}} for name in charts
    }


async def test_success_with_session(env):
    await _measured(env["session"], env["user_id"], "s1")
    env["api"].answers = [_size_for_all("L")]
    p = _product()
    out = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    assert out[p.id].size == "L" and out[p.id].verdict == "good" and out[p.id].reason is None
    call = env["api"].calls[0]
    assert call["session_id"] == "s1"
    assert call["measurements"] is None
    assert list(call["charts"][str(p.id)]) == ["S", "M", "L"]


async def test_typed_sent_with_session(env):
    await _measured(env["session"], env["user_id"], "s1")
    await _edited(env["user_id"], {"chest": 96, "waist": 84}, {"chest": True})
    env["api"].answers = [_size_for_all("M")]
    await sizing_service.recommend_many(env["session"], env["user_id"], [_product()])
    assert env["api"].calls[0]["measurements"] == {"chest_girth_cm": 96.0}


async def test_fake_legacy_session_is_skipped(env):
    await _measured(env["session"], env["user_id"], "bff-photo-validate")
    p = _product()
    out = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    assert out[p.id].size is None and out[p.id].reason == "no_body"
    assert env["api"].calls == []


async def test_typed_only_without_girths_is_no_body(env):
    await _edited(env["user_id"], {"height": 180}, {"height": True})
    env["api"].answers = [lambda charts: {n: {"error": "no_shared_measurements"} for n in charts}]
    p = _product()
    out = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    assert env["api"].calls[0]["session_id"] is None
    assert out[p.id].reason == "no_body"


async def test_no_shared_with_session_is_no_chart(env):
    await _measured(env["session"], env["user_id"], "s1")
    env["api"].answers = [lambda charts: {n: {"error": "no_shared_measurements"} for n in charts}]
    p = _product()
    out = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    assert out[p.id].reason == "no_chart"


async def test_second_call_hits_cache(env):
    await _measured(env["session"], env["user_id"], "s1")
    env["api"].answers = [_size_for_all("M")]
    p = _product()
    first = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    second = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    assert len(env["api"].calls) == 1
    assert second[p.id] == first[p.id]


async def test_session_expired_falls_back_to_typed(env):
    await _measured(env["session"], env["user_id"], "s1")
    await _edited(env["user_id"], {"chest": 96}, {"chest": True})
    env["api"].answers = [SizeApiError("session_not_found"), _size_for_all("M")]
    p = _product()
    out = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    assert out[p.id].size == "M"
    assert [c["session_id"] for c in env["api"].calls] == ["s1", None]
    assert env["api"].calls[1]["measurements"] == {"chest_girth_cm": 96.0}


async def test_session_expired_without_typed_is_photo_expired(env):
    await _measured(env["session"], env["user_id"], "s1")
    env["api"].answers = [SizeApiError("session_not_found")]
    p = _product()
    out = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    assert out[p.id].size is None and out[p.id].reason == "photo_expired"
    assert len(env["api"].calls) == 1


async def test_not_clothing_and_no_chart_skip_the_api(env):
    await _measured(env["session"], env["user_id"], "s1")
    bag = _product(category="Hem")
    shoe = _product(labels=("38", "40"))
    out = await sizing_service.recommend_many(env["session"], env["user_id"], [bag, shoe])
    assert out[bag.id].size is None and out[bag.id].reason == "not_clothing"
    assert out[shoe.id].size is None and out[shoe.id].reason == "no_chart"
    assert env["api"].calls == []


async def test_sized_product_loads_own_chart(env):
    from app.modules.catalog import repo as catalog_repo
    from app.modules.catalog import service as catalog_service
    from app.modules.catalog.schemas import SizeChartIn

    wrapped = {
        "size_system": "alpha",
        "chart": {"M": {"chest_girth_cm": [96, 104]}, "L": {"chest_girth_cm": [104, 112]}},
        "confidence": 0.8,
        "warnings": [],
    }
    session = env["session"]
    chart = await catalog_service.register_size_chart(
        session, SizeChartIn(sizeapi_category=f"test-{uuid.uuid4()}", chart=wrapped)
    )
    item, _ = await catalog_repo.upsert_item(
        session,
        external_id=f"test-{uuid.uuid4()}",
        fields={"name": "Shirt", "category": "Man", "sizes": ["M", "L"], "size_chart_id": chart.id},
    )
    p = await sizing_service.sized_product(session, item.id)
    assert p == SizedProduct(id=item.id, category="Man", size_labels=["M", "L"], own_chart=wrapped)
    assert await sizing_service.sized_product(session, uuid.uuid4()) is None

    await _measured(session, env["user_id"], "s1")
    env["api"].answers = [_size_for_all("M")]
    await sizing_service.recommend_many(session, env["user_id"], [p])
    assert env["api"].calls[0]["charts"][str(item.id)] == wrapped["chart"]


async def test_unavailable_never_gives_a_size(env):
    await _measured(env["session"], env["user_id"], "s1")
    env["api"].answers = [SizeApiError("unavailable")]
    p = _product()
    out = await sizing_service.recommend_many(env["session"], env["user_id"], [p])
    assert out[p.id].size is None and out[p.id].reason == "unavailable"


async def test_recommend_many_one_call_max_20(env):
    await _measured(env["session"], env["user_id"], "s1")
    env["api"].answers = [_size_for_all("M")]
    products = [_product() for _ in range(24)]
    out = await sizing_service.recommend_many(env["session"], env["user_id"], products)
    assert len(env["api"].calls) == 1
    assert len(env["api"].calls[0]["charts"]) == 20
    assert set(out) == {p.id for p in products[:20]}


async def test_recommend_many_logs_once_when_down(env, caplog):
    await _measured(env["session"], env["user_id"], "s1")
    env["api"].answers = [SizeApiError("unavailable")]
    products = [_product() for _ in range(20)]
    with caplog.at_level(logging.WARNING, logger="app.modules.sizing"):
        out = await sizing_service.recommend_many(env["session"], env["user_id"], products)
    assert {o.reason for o in out.values()} == {"unavailable"}
    sizing_warnings = [r for r in caplog.records if r.name.startswith("app.modules.sizing") and r.levelno == logging.WARNING]
    assert len(sizing_warnings) == 1
