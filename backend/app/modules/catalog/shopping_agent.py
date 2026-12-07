"""HTTP client for the Catalog Shopping Agent (Search + LLM fallback)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _base_url() -> str:
    return (get_settings().catalog_shopping_agent_url or "").rstrip("/")


def product_to_card(p: dict[str, Any]) -> dict[str, Any]:
    """Normalize shopping-agent product payload to a stylist/BFF card."""
    product_id = str(p.get("product_id") or p.get("id") or "").strip()
    host = (p.get("host") or "").strip()
    # Agent often omits host; leave external_id as product_id until hydrated.
    external_id = f"{host}:{product_id}" if host and product_id else product_id or None
    image = p.get("image") or p.get("image_url") or p.get("source_url") or p.get("blob_url")
    price_raw = p.get("price")
    try:
        price_amount = float(price_raw) if price_raw is not None else None
    except (TypeError, ValueError):
        price_amount = None
    currency = p.get("currency") or "SEK"
    return {
        "id": external_id or product_id,
        "product_id": product_id,
        "external_id": external_id,
        "host": host or None,
        "name": p.get("name"),
        "brand": p.get("brand") or "",
        "price": {"amount": price_amount, "currency": currency}
        if price_amount is not None
        else None,
        "price_amount": price_amount,
        "currency": currency,
        "category": p.get("garment_type") or p.get("category_path") or "Other",
        "category_path": p.get("category_path"),
        "image_url": image,
        "images": [image] if image else [],
        "description": p.get("description"),
        "product_url": p.get("url") or p.get("product_url"),
        "garment_ref": f"catalog-ext:{external_id}" if external_id else None,
        "score": p.get("score"),
        "source": "shopping_agent",
    }


async def chat(
    message: str,
    *,
    session_id: str | None = None,
) -> dict[str, Any]:
    """POST /v1/chat — returns {session_id, reply, products} with normalized cards."""
    base = _base_url()
    if not base:
        return {"session_id": session_id, "reply": "", "products": []}

    payload: dict[str, Any] = {"message": (message or "").strip()}
    if session_id:
        payload["session_id"] = session_id

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(f"{base}/v1/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        logger.warning("shopping agent chat failed", exc_info=True)
        return {"session_id": session_id, "reply": "", "products": []}

    if not isinstance(data, dict):
        return {"session_id": session_id, "reply": "", "products": []}

    raw_products = data.get("products") or []
    cards = [product_to_card(p) for p in raw_products if isinstance(p, dict)]
    return {
        "session_id": data.get("session_id") or session_id,
        "reply": data.get("reply") or "",
        "products": cards,
        "filters_applied": data.get("filters_applied"),
        "needs_clarification": data.get("needs_clarification"),
    }
