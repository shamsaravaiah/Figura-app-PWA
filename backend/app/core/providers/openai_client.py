from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


def _normalize_foundry_base(endpoint: str) -> str:
    """Accept resource root or full .../chat/completions URL → .../openai/v1/."""
    e = (endpoint or "").strip().rstrip("/")
    if not e:
        return ""
    for suffix in ("/chat/completions", "/completions", "/embeddings"):
        if e.endswith(suffix):
            e = e[: -len(suffix)].rstrip("/")
    if e.endswith("/openai/v1"):
        return e + "/"
    if "/openai/v1" in e:
        return e.split("/openai/v1")[0].rstrip("/") + "/openai/v1/"
    # Resource root (e.g. https://xxx.services.ai.azure.com)
    return e + "/openai/v1/"


def llm_configured(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    if (settings.foundry_api_key or "").strip() and (settings.foundry_endpoint or "").strip():
        return True
    key = (settings.azure_openai_api_key or "").strip()
    endpoint = (settings.azure_openai_endpoint or "").strip().lower()
    if key and endpoint.startswith("http") and "your_resource" not in endpoint:
        return True
    return False


def _chat_client(*, fallback: bool = False):
    """OpenAI-compatible client for Foundry primary/fallback or Azure OpenAI."""
    from openai import AsyncOpenAI, AsyncAzureOpenAI

    settings = get_settings()
    if fallback:
        key = (settings.foundry_fallback_api_key or settings.foundry_api_key or "").strip()
        endpoint = (settings.foundry_fallback_endpoint or settings.foundry_endpoint or "").strip()
        if key and endpoint:
            return AsyncOpenAI(
                base_url=_normalize_foundry_base(endpoint),
                api_key=key,
                default_headers={"api-key": key},
            )
    if (settings.foundry_api_key or "").strip() and (settings.foundry_endpoint or "").strip():
        key = settings.foundry_api_key.strip()
        return AsyncOpenAI(
            base_url=_normalize_foundry_base(settings.foundry_endpoint),
            api_key=key,
            default_headers={"api-key": key},
        )
    return AsyncAzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        api_key=settings.azure_openai_api_key or "stub",
        api_version=settings.azure_openai_api_version,
    )


def _deployment(*, mini: bool = False, fallback: bool = False) -> str:
    settings = get_settings()
    if fallback:
        return (
            settings.foundry_fallback_deployment
            or settings.foundry_deployment
            or settings.azure_openai_deployment
        )
    if (settings.foundry_api_key or "").strip():
        # Mini path still uses primary Foundry deployment unless a separate mini is configured
        return settings.foundry_deployment or settings.azure_openai_deployment
    return (
        settings.azure_openai_mini_deployment if mini else settings.azure_openai_deployment
    )


def _client():
    """Back-compat alias used by older call sites."""
    return _chat_client(fallback=False)


async def chat_json(
    *,
    messages: list[dict[str, Any]],
    schema: dict[str, Any] | None = None,
    mini: bool = False,
    temperature: float = 0.2,
) -> dict[str, Any]:
    settings = get_settings()
    if settings.openai_stub and not llm_configured(settings):
        return _stub_json(messages, schema)

    # Encourage JSON even when the model ignores response_format
    aug_messages = list(messages)
    if schema and not any(
        isinstance(m.get("content"), str) and "JSON" in (m.get("content") or "")
        for m in aug_messages
        if m.get("role") == "system"
    ):
        aug_messages = [
            {
                "role": "system",
                "content": "Respond with a single JSON object only. No markdown fences.",
            },
            *aug_messages,
        ]

    async def _once(*, fallback: bool) -> dict[str, Any]:
        client = _chat_client(fallback=fallback)
        model = _deployment(mini=mini, fallback=fallback)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": aug_messages,
            "temperature": temperature,
        }
        # Prefer json_object; json_schema is not reliably supported on Mistral/DeepSeek
        try:
            kwargs["response_format"] = {"type": "json_object"}
            resp = await client.chat.completions.create(**kwargs)
        except Exception:
            kwargs.pop("response_format", None)
            resp = await client.chat.completions.create(**kwargs)
        content = (resp.choices[0].message.content or "{}").strip()
        if content.startswith("```"):
            content = content.strip("`")
            if content.startswith("json"):
                content = content[4:].strip()
        return json.loads(content)

    try:
        return await _once(fallback=False)
    except Exception as exc:
        logger.warning("Primary LLM JSON failed (%s); trying fallback", exc)
        try:
            return await _once(fallback=True)
        except Exception as exc2:
            logger.warning("Fallback LLM JSON failed (%s); trying Gemini", exc2)
            return await _gemini_json(messages)


async def chat_text(
    *,
    messages: list[dict[str, Any]],
    mini: bool = False,
) -> str:
    settings = get_settings()
    if settings.openai_stub and not llm_configured(settings):
        return "Here's a look that fits your vibe."

    async def _once(*, fallback: bool) -> str:
        client = _chat_client(fallback=fallback)
        model = _deployment(mini=mini, fallback=fallback)
        resp = await client.chat.completions.create(
            model=model, messages=messages, temperature=0.4
        )
        return resp.choices[0].message.content or ""

    try:
        return await _once(fallback=False)
    except Exception as exc:
        logger.warning("Primary LLM text failed (%s); trying fallback", exc)
        try:
            return await _once(fallback=True)
        except Exception:
            return "Here's a look that fits your vibe."


async def chat_tools(
    *,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    temperature: float = 0.5,
) -> Any:
    """Chat completion with tools; raises on total failure."""
    settings = get_settings()
    if settings.openai_stub and not llm_configured(settings):
        raise RuntimeError("llm_stub")

    last_exc: Exception | None = None
    for fallback in (False, True):
        try:
            client = _chat_client(fallback=fallback)
            model = _deployment(fallback=fallback)
            return await client.chat.completions.create(
                model=model,
                messages=messages,
                tools=tools,
                temperature=temperature,
            )
        except Exception as exc:
            last_exc = exc
            logger.warning("LLM tools call failed (fallback=%s): %s", fallback, exc)
    assert last_exc is not None
    raise last_exc


async def embed_texts(texts: list[str]) -> list[list[float]]:
    settings = get_settings()
    # Foundry mistral/deepseek deployments typically have no embeddings — keep deterministic stub.
    if settings.openai_stub or (settings.foundry_api_key or "").strip():
        return [_stub_embedding(t) for t in texts]
    client = _client()
    resp = await client.embeddings.create(
        model=settings.azure_openai_embedding_deployment,
        input=texts,
        dimensions=1536,
    )
    return [item.embedding for item in resp.data]


async def _gemini_json(messages: list[dict[str, Any]]) -> dict[str, Any]:
    settings = get_settings()
    if not settings.gemini_api_key:
        return _stub_json(messages, None)
    import httpx

    prompt = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
    )
    async with httpx.AsyncClient(timeout=60) as http:
        r = await http.post(
            url,
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"},
            },
        )
        r.raise_for_status()
        data = r.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)


def _stub_embedding(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode()).digest()
    vals = []
    seed = digest
    while len(vals) < 1536:
        seed = hashlib.sha256(seed).digest()
        for b in seed:
            vals.append((b / 255.0) * 2 - 1)
            if len(vals) >= 1536:
                break
    # L2 normalize
    norm = sum(v * v for v in vals) ** 0.5 or 1.0
    return [v / norm for v in vals]


def _stub_json(messages: list[dict[str, Any]], schema: dict[str, Any] | None) -> dict[str, Any]:
    content = " ".join(str(m.get("content", "")) for m in messages).lower()
    if "tag" in content or "garment" in content:
        return {
            "garments": [
                {
                    "category": "top",
                    "subcategory": "shirt",
                    "gender_target": "unisex",
                    "brand": "",
                    "name": "Stub garment",
                    "primary_color": "navy",
                    "secondary_colors": [],
                    "color_hex": ["#1B2A41"],
                    "color_family": "dark",
                    "undertone": "cool",
                    "pattern": "solid",
                    "pattern_scale": "small",
                    "materials": ["cotton"],
                    "texture": "smooth",
                    "weight": "mid",
                    "fit": "regular",
                    "length": "regular",
                    "styles": ["classic", "smart-casual"],
                    "formality": 3,
                    "occasions": ["work", "casual"],
                    "seasons": ["spring", "autumn"],
                    "warmth": 3,
                    "rain_suitable": False,
                    "layering_role": "base",
                    "pairs_well_with": ["dark jeans", "white sneakers"],
                    "statement_level": "basic",
                    "confidence": {"category": 0.9, "primary_color": 0.85},
                    "source": {"category": "model", "primary_color": "model"},
                }
            ]
        }
    if "size" in content and "chart" in content:
        return {
            "source_url": "",
            "size_system": "alpha",
            "measurement_basis": "body",
            "unit_original": "cm",
            "garment_category": "mens-blazer",
            "chart": {
                "S": {"chest_girth_cm": [88, 96]},
                "M": {"chest_girth_cm": [96, 104]},
                "L": {"chest_girth_cm": [104, 112]},
            },
            "unmapped_rows": [],
            "confidence": 0.8,
            "warnings": [],
        }
    if "product" in content:
        return {
            "name": "Stub product",
            "brand": "StubBrand",
            "price": 999.0,
            "currency": "SEK",
            "description": "Stub description",
            "sizes": ["S", "M", "L"],
            "images": [],
            "materials": "cotton",
        }
    return {"ok": True}
