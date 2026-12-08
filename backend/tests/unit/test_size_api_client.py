"""The size-API client speaks the v9 contract (tailor-swift docs/api-integration.md)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from app.core.errors import BusyError
from app.core.providers import size_api
from app.core.providers.size_api import SizeApiError


@pytest.fixture(autouse=True)
def live_client(monkeypatch):
    settings = SimpleNamespace(size_api_stub=False, size_api_base_url="https://size.test/")
    monkeypatch.setattr(size_api, "get_settings", lambda: settings)

    async def key():
        return "k-1"

    async def closed():
        return False

    async def noop():
        return None

    monkeypatch.setattr(size_api, "_pick_key", key)
    monkeypatch.setattr(size_api, "_circuit_open", closed)
    monkeypatch.setattr(size_api, "_trip_circuit", noop)


def _transport(handler):
    return httpx.MockTransport(handler)


async def test_measure_sends_x_api_key_and_v9_fields():
    body = {"session_id": "s1", "measurements": {}, "low_confidence": False}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/measure"
        assert request.headers["x-api-key"] == "k-1"
        assert "authorization" not in request.headers
        assert json.loads(request.content) == {"image_b64": "AAA", "sex": "unknown"}
        return httpx.Response(200, json=body)

    assert await size_api.measure("AAA", transport=_transport(handler)) == body


async def test_recommend_sends_inline_charts_and_typed():
    chart = {"M": {"chest_girth_cm": [93, 99]}}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/recommend"
        assert request.headers["x-api-key"] == "k-1"
        assert json.loads(request.content) == {
            "session_id": "s1",
            "measurements": {"chest_girth_cm": 96.0},
            "charts": {"p": chart},
        }
        return httpx.Response(200, json={"results": {"p": {"size": "M"}}})

    out = await size_api.recommend(
        session_id="s1",
        measurements={"chest_girth_cm": 96.0},
        charts={"p": chart},
        transport=_transport(handler),
    )
    assert out == {"p": {"size": "M"}}


async def test_recommend_omits_absent_body_sources():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"results": {}})

    await size_api.recommend(
        session_id=None, measurements={"chest_girth_cm": 96.0}, charts={}, transport=_transport(handler)
    )
    assert "session_id" not in seen
    seen.clear()
    await size_api.recommend(session_id="s1", measurements=None, charts={}, transport=_transport(handler))
    assert "measurements" not in seen


@pytest.mark.parametrize(
    ("status", "error", "code"),
    [
        (422, "no_person_detected", "no_person_detected"),
        (400, "invalid_image", "invalid_image"),
        (413, "image_too_large", "image_too_large"),
        (404, "session_not_found", "session_not_found"),
        (422, "invalid_request", "unavailable"),
        (401, "unauthorized", "unavailable"),
        (400, "invalid_chart", "unavailable"),
        (503, "chart_store_unavailable", "unavailable"),
        (429, "rate_limited", "unavailable"),
        (500, None, "unavailable"),
    ],
)
async def test_errors_map_to_codes(status, error, code):
    def handler(request: httpx.Request) -> httpx.Response:
        if error is None:
            return httpx.Response(status, text="boom")
        return httpx.Response(status, json={"error": error})

    with pytest.raises(SizeApiError) as exc:
        await size_api.measure("AAA", transport=_transport(handler))
    assert exc.value.code == code


async def test_timeout_is_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    with pytest.raises(SizeApiError) as exc:
        await size_api.recommend(session_id="s1", measurements=None, charts={}, transport=_transport(handler))
    assert exc.value.code == "unavailable"


async def test_rate_bucket_full_is_unavailable(monkeypatch):
    async def busy():
        raise BusyError("size_api_busy", "busy", retry_after=30)

    monkeypatch.setattr(size_api, "_pick_key", busy)
    with pytest.raises(SizeApiError) as exc:
        await size_api.measure("AAA", transport=_transport(lambda r: httpx.Response(200, json={})))
    assert exc.value.code == "unavailable"


async def test_open_circuit_is_unavailable(monkeypatch):
    async def open_():
        return True

    monkeypatch.setattr(size_api, "_circuit_open", open_)
    with pytest.raises(SizeApiError) as exc:
        await size_api.measure("AAA", transport=_transport(lambda r: httpx.Response(200, json={})))
    assert exc.value.code == "unavailable"


async def test_stub_mode_never_invents_a_body_or_a_size(monkeypatch):
    """Stub mode (no real API) answers 'unavailable': the app says so instead of guessing."""
    monkeypatch.setattr(size_api, "get_settings", lambda: SimpleNamespace(size_api_stub=True))
    with pytest.raises(SizeApiError) as measured:
        await size_api.measure("aGk=")
    assert measured.value.code == "unavailable"
    with pytest.raises(SizeApiError) as recommended:
        await size_api.recommend(session_id="s", measurements=None, charts={"c": {"S": {}, "M": {}}})
    assert recommended.value.code == "unavailable"


def test_deploy_script_runs_the_real_size_api():
    from pathlib import Path

    script = Path(__file__).resolve().parents[3] / "scripts" / "deploy_sweden.sh"
    text = script.read_text()
    # Literal false, or default-false env expansion — both keep prod on the real API.
    assert (
        '"SIZE_API_STUB=false"' in text
        or '"SIZE_API_STUB=${SIZE_API_STUB:-false}"' in text
    )
