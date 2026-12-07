"""Catalog retrieval for stylist: Azure Search first, shopping agent fallback."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.catalog import repo as catalog_repo
from app.modules.catalog import shopping_agent, vector_search

logger = logging.getLogger(__name__)


async def _hydrate_local(
    session: AsyncSession | None,
    cards: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Prefer local catalog_items by external_id for garment_ref / try-on."""
    if session is None or not cards:
        return cards

    out: list[dict[str, Any]] = []
    for card in cards:
        external_id = (card.get("external_id") or card.get("id") or "").strip()
        product_id = str(card.get("product_id") or "").strip()
        host = (card.get("host") or "").strip()
        candidates = []
        if external_id and ":" in external_id:
            candidates.append(external_id)
        if host and product_id:
            candidates.append(f"{host}:{product_id}")
        if product_id:
            # Agent sometimes returns bare product_id; try common hosts from CATALOG_SITES
            settings = get_settings()
            for site_host, _prefix in settings.catalog_site_list:
                candidates.append(f"{site_host}:{product_id}")

        local = None
        seen: set[str] = set()
        for cand in candidates:
            if not cand or cand in seen:
                continue
            seen.add(cand)
            try:
                local = await catalog_repo.get_by_external_id(session, cand)
            except Exception:
                local = None
            if local:
                break

        if local is not None:
            merged = dict(card)
            merged["id"] = local.external_id
            merged["external_id"] = local.external_id
            merged["local_id"] = str(local.id)
            merged["garment_ref"] = f"catalog:{local.id}"
            if not merged.get("image_url") and local.image_url:
                merged["image_url"] = local.image_url
                merged["images"] = [local.image_url]
            if not merged.get("name") and local.name:
                merged["name"] = local.name
            if not merged.get("brand") and local.brand:
                merged["brand"] = local.brand
            if merged.get("price_amount") is None and local.price is not None:
                merged["price_amount"] = local.price
                merged["price"] = {
                    "amount": local.price,
                    "currency": local.currency or "SEK",
                }
            if local.product_url:
                merged["product_url"] = local.product_url
            out.append(merged)
        else:
            out.append(card)
    return out


async def search_catalog_cards(
    q: str,
    *,
    session: AsyncSession | None = None,
    limit: int = 12,
    allow_agent_fallback: bool = True,
) -> list[dict[str, Any]]:
    """Search vector catalog; fall back to shopping agent when hits are weak."""
    settings = get_settings()
    min_hits = max(1, int(getattr(settings, "catalog_search_min_hits", 3) or 3))
    top = max(1, min(int(limit) or 12, 50))
    query = (q or "").strip()
    if not query:
        return []

    cards: list[dict[str, Any]] = []
    try:
        cards = await vector_search.search_products(query, top=top)
    except Exception:
        logger.warning("vector search failed", exc_info=True)
        cards = []

    q_low = query.lower()
    wants_price_filter = any(
        tok in q_low
        for tok in (
            " under ",
            " below ",
            " max ",
            "budget",
            "sek",
            " kr",
            "cheap",
            "affordable",
            "less than",
            "€",
            "$",
        )
    ) or any(ch.isdigit() for ch in query)

    used_agent = False
    agent_reply = ""
    need_agent = allow_agent_fallback and (
        len(cards) < min_hits or wants_price_filter
    )
    if need_agent:
        try:
            agent = await shopping_agent.chat(query)
            agent_cards = list(agent.get("products") or [])
            agent_reply = str(agent.get("reply") or "")
            if agent_cards:
                # Prefer agent when Search empty/weak or user asked for a budget
                if not cards or wants_price_filter or len(cards) < min_hits:
                    cards = agent_cards
                    used_agent = True
                else:
                    seen = {str(c.get("id") or c.get("product_id")) for c in cards}
                    for ac in agent_cards:
                        key = str(ac.get("id") or ac.get("product_id"))
                        if key and key not in seen:
                            cards.append(ac)
                            seen.add(key)
                    used_agent = True
        except Exception:
            logger.warning("shopping agent fallback failed", exc_info=True)

    cards = cards[:top]
    hydrated = await _hydrate_local(session, cards)

    # Final fallback: local catalog_items DB (ILIKE) when vector + agent are empty.
    if len(hydrated) < min_hits and session is not None:
        try:
            from app.modules.catalog import service as catalog_service

            page = await catalog_service.search(session, q=query, limit=top)
            local_cards: list[dict[str, Any]] = []
            for item in page.items or []:
                local_cards.append(
                    {
                        "id": item.external_id or str(item.id),
                        "external_id": item.external_id,
                        "local_id": str(item.id),
                        "name": item.name,
                        "brand": item.brand,
                        "image_url": item.image_url,
                        "images": [item.image_url] if item.image_url else [],
                        "garment_ref": f"catalog:{item.id}",
                        "category": item.category,
                        "price_amount": item.price,
                        "currency": item.currency or "SEK",
                        "product_url": item.product_url,
                    }
                )
            if local_cards:
                if not hydrated:
                    hydrated = local_cards
                else:
                    seen = {
                        str(c.get("id") or c.get("external_id") or c.get("local_id"))
                        for c in hydrated
                    }
                    for lc in local_cards:
                        key = str(lc.get("id") or lc.get("local_id") or "")
                        if key and key not in seen:
                            hydrated.append(lc)
                            seen.add(key)
                hydrated = hydrated[:top]
        except Exception:
            logger.debug("local catalog fallback failed", exc_info=True)

    if used_agent and agent_reply:
        for c in hydrated:
            c.setdefault("_agent_reply", agent_reply)
    return hydrated
