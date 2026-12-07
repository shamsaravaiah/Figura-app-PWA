"""HTTP client for the external Products API (vendor catalog)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200


def _base_url() -> str:
    return get_settings().products_api_base_url.rstrip("/")


async def list_categories(
    host: str,
    *,
    prefix: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> Any:
    """GET /v1/sites/{host}/categories — returns the vendor category tree."""
    params: dict[str, str] = {}
    if prefix:
        params["prefix"] = prefix
    url = f"{_base_url()}/v1/sites/{host}/categories"

    async def _get(http: httpx.AsyncClient) -> Any:
        resp = await http.get(url, params=params)
        resp.raise_for_status()
        return resp.json()

    if client is not None:
        return await _get(client)
    async with httpx.AsyncClient(timeout=30.0) as http:
        return await _get(http)


async def fetch_products_page(
    host: str,
    *,
    prefix: str | None = None,
    category: str | None = None,
    category_id: int | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """GET /v1/sites/{host}/products — one page."""
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if prefix:
        params["prefix"] = prefix
    if category:
        params["category"] = category
    if category_id is not None:
        params["category_id"] = category_id
    url = f"{_base_url()}/v1/sites/{host}/products"

    async def _get(http: httpx.AsyncClient) -> dict[str, Any]:
        resp = await http.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError(f"Unexpected products response type: {type(data)}")
        return data

    if client is not None:
        return await _get(client)
    async with httpx.AsyncClient(timeout=60.0) as http:
        return await _get(http)


async def iter_products(
    host: str,
    *,
    prefix: str | None = None,
    category: str | None = None,
    category_id: int | None = None,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> AsyncIterator[dict[str, Any]]:
    """Yield product dicts across all pages for one vendor site.

    Stops when a page returns fewer than ``page_size`` items (or empty).
    """
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    offset = 0
    async with httpx.AsyncClient(timeout=60.0) as client:
        while True:
            try:
                data = await fetch_products_page(
                    host,
                    prefix=prefix,
                    category=category,
                    category_id=category_id,
                    limit=page_size,
                    offset=offset,
                    client=client,
                )
            except Exception:
                logger.exception(
                    "Products API failed host=%s prefix=%s offset=%s",
                    host,
                    prefix,
                    offset,
                )
                return

            products = data.get("products") or []
            if not isinstance(products, list):
                logger.warning(
                    "Products API missing products list host=%s offset=%s", host, offset
                )
                return

            for product in products:
                if isinstance(product, dict):
                    yield product

            if len(products) < page_size:
                return
            offset += page_size
