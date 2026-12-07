"""Azure AI Search client for the vectorized product catalog."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.providers import openai_client

logger = logging.getLogger(__name__)

_SELECT = (
    "product_id,site_id,host,name,brand,price,currency,category_path,"
    "gender,garment_type,colors,style,occasion,season,source_url,blob_url,description"
)


def _configured() -> bool:
    settings = get_settings()
    return bool(
        (settings.azure_search_endpoint or "").strip()
        and (settings.azure_search_api_key or "").strip()
        and (settings.azure_search_index or "").strip()
    )


def doc_to_card(doc: dict[str, Any]) -> dict[str, Any]:
    """Normalize an Azure Search document into a stylist/BFF product card."""
    product_id = str(doc.get("product_id") or "").strip()
    host = (doc.get("host") or "").strip()
    external_id = f"{host}:{product_id}" if host and product_id else product_id or None
    image = doc.get("source_url") or doc.get("blob_url")
    price_raw = doc.get("price")
    try:
        price_amount = float(price_raw) if price_raw is not None else None
    except (TypeError, ValueError):
        price_amount = None
    currency = doc.get("currency") or "SEK"
    garment_ref = f"catalog-ext:{external_id}" if external_id else None
    return {
        "id": external_id or product_id,
        "product_id": product_id,
        "external_id": external_id,
        "host": host or None,
        "name": doc.get("name"),
        "brand": doc.get("brand") or "",
        "price": {"amount": price_amount, "currency": currency}
        if price_amount is not None
        else None,
        "price_amount": price_amount,
        "currency": currency,
        "category": doc.get("garment_type") or doc.get("category_path") or "Other",
        "category_path": doc.get("category_path"),
        "gender": doc.get("gender"),
        "image_url": image,
        "images": [image] if image else [],
        "description": doc.get("description"),
        "product_url": None,
        "garment_ref": garment_ref,
        "score": doc.get("@search.score"),
        "source": "azure_search",
    }


async def search_products(
    q: str,
    *,
    top: int = 12,
    filters: str | None = None,
) -> list[dict[str, Any]]:
    """Vector (+ optional text) search against the products-vectors index."""
    if not _configured():
        logger.debug("Azure Search not configured; skipping")
        return []

    query = (q or "").strip()
    if not query:
        return []

    settings = get_settings()
    try:
        vectors = await openai_client.embed_texts([query])
        embedding = vectors[0] if vectors else None
    except Exception:
        logger.warning("catalog query embed failed", exc_info=True)
        embedding = None

    if not embedding:
        return []

    endpoint = settings.azure_search_endpoint.rstrip("/")
    index = settings.azure_search_index
    url = f"{endpoint}/indexes/{index}/docs/search?api-version=2024-07-01"
    body: dict[str, Any] = {
        "search": query,
        "top": max(1, min(int(top), 50)),
        "select": _SELECT,
        "vectorQueries": [
            {
                "kind": "vector",
                "vector": embedding,
                "fields": "content_vector",
                "k": max(1, min(int(top), 50)),
            }
        ],
    }
    if filters:
        body["filter"] = filters

    headers = {
        "Content-Type": "application/json",
        "api-key": settings.azure_search_api_key,
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        logger.warning("Azure Search request failed", exc_info=True)
        return []

    docs = data.get("value") or []
    return [doc_to_card(d) for d in docs if isinstance(d, dict)]
