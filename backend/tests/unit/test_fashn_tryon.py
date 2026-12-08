from __future__ import annotations

import base64
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from app.core.providers import tryon as tryon_mod


@pytest.mark.asyncio
async def test_fashn_posts_tryon_v16_shape_and_bearer(monkeypatch):
    settings = MagicMock()
    settings.fashn_api_key = "fa-test-key"
    settings.fashn_api_base_url = "https://api.fashn.ai/v1"
    monkeypatch.setattr(tryon_mod, "get_settings", lambda: settings)
    monkeypatch.setattr(tryon_mod, "_FASHN_POLL_SECONDS", 0)

    person = b"person-bytes"
    garment = b"garment-bytes"
    captured: dict[str, Any] = {}
    tiny_jpeg = base64.b64encode(b"\xff\xd8\xffresult-image").decode("ascii")

    class FakeResponse:
        def __init__(self, status_code: int, payload: dict[str, Any], text: str = ""):
            self.status_code = status_code
            self._payload = payload
            self.text = text or str(payload)

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError(
                    "err", request=MagicMock(), response=self
                )

    class FakeClient:
        def __init__(self, *a, **k):
            self._polls = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return FakeResponse(200, {"id": "pred-1", "status": "starting"})

        async def get(self, url, headers=None):
            self._polls += 1
            captured["status_url"] = url
            if self._polls < 2:
                return FakeResponse(200, {"id": "pred-1", "status": "processing"})
            return FakeResponse(
                200,
                {
                    "id": "pred-1",
                    "status": "completed",
                    "output": [f"data:image/jpeg;base64,{tiny_jpeg}"],
                },
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    provider = tryon_mod.FashnTryOnProvider()
    out = await provider.generate(
        person_image=person,
        product_images=[garment],
        sample_count=1,
        instruction="ignored",
        category="tops",
    )

    assert len(out) == 1
    assert out[0].startswith(b"\xff\xd8\xff")
    assert captured["url"] == "https://api.fashn.ai/v1/run"
    assert captured["headers"]["Authorization"] == "Bearer fa-test-key"
    body = captured["json"]
    assert body["model_name"] == "tryon-v1.6"
    inputs = body["inputs"]
    assert inputs["category"] == "tops"
    assert inputs["mode"] == "balanced"
    assert inputs["return_base64"] is True
    assert inputs["num_samples"] == 1
    assert inputs["model_image"].startswith("data:image/jpeg;base64,")
    assert inputs["garment_image"].startswith("data:image/jpeg;base64,")
    assert captured["status_url"] == "https://api.fashn.ai/v1/status/pred-1"


@pytest.mark.asyncio
async def test_fashn_failed_status_raises(monkeypatch):
    settings = MagicMock()
    settings.fashn_api_key = "fa-test-key"
    settings.fashn_api_base_url = "https://api.fashn.ai/v1"
    monkeypatch.setattr(tryon_mod, "get_settings", lambda: settings)
    monkeypatch.setattr(tryon_mod, "_FASHN_POLL_SECONDS", 0)

    class FakeResponse:
        status_code = 200
        text = ""

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            return FakeResponse({"id": "pred-fail"})

        async def get(self, url, headers=None):
            return FakeResponse(
                {
                    "id": "pred-fail",
                    "status": "failed",
                    "error": {
                        "name": "PoseError",
                        "message": "No pose detected",
                    },
                }
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    provider = tryon_mod.FashnTryOnProvider()
    with pytest.raises(RuntimeError, match="PoseError"):
        await provider.generate(
            person_image=b"p",
            product_images=[b"g"],
        )


def test_get_tryon_provider_returns_fashn(monkeypatch):
    settings = MagicMock()
    settings.tryon_stub = False
    settings.tryon_provider = "fashn"
    monkeypatch.setattr(tryon_mod, "get_settings", lambda: settings)
    provider = tryon_mod.get_tryon_provider()
    assert provider.name == "fashn"
    assert tryon_mod.prefers_one_shot(provider) is False


def test_fashn_category_from_role():
    assert tryon_mod.fashn_category_from_role("bottom") == "bottoms"
    assert tryon_mod.fashn_category_from_role("base_top") == "tops"
    assert tryon_mod.fashn_category_from_role("one_piece") == "one-pieces"
    assert tryon_mod.fashn_category_from_role(None) == "auto"
