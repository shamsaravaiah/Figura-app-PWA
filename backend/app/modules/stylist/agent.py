"""Stylist agent loop — stub or Azure OpenAI tool-calling with SSE events."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.providers import openai_client
from app.modules.stylist import repo
from app.modules.stylist.tools import (
    MAX_TOOL_CALLS,
    TOOL_DEFINITIONS,
    parse_tool_args,
    run_tool,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are Figura, a personal stylist. Help the user pick outfits from their "
    "closet and catalog. "
    "The user message may include [User context], [User wardrobe], and "
    "[Focus garments] blocks — treat those as ground truth about this person "
    "(measurements, fit preference, likes, saved outfits, closet pieces). "
    "Personalize every reply using that context when it is relevant. "
    "For product discovery (show me / find / search / looking for a garment, "
    "colour, or category), call search_catalog with the user's words and do "
    "NOT search the closet first — skip any “not in your closet” preamble. "
    "Product cards are shown in the UI from tool results: reply in 1–2 short "
    "sentences naming a few pieces. Never use markdown, numbered lists, or "
    "URLs / [View item] links. "
    "For size questions, call recommend_size with garment_ref exactly as "
    "catalog:<uuid> or closet:<uuid> from [Focus garments] or tool results — "
    "never ask the user for a UUID. If recommend_size fails, reason from the "
    "measurements and fit preference in [User context]. "
    "For styling/pairing questions (e.g. what goes with X), answer in plain "
    "language and use search_catalog for complementary pieces. "
    "When the user asks to style something they own, use [User wardrobe] / "
    "search_closet first even if search_closet returns empty. "
    "Keep replies concise, friendly, and plain text (no markdown). "
    "When you assemble a look, call save_outfit."
)


async def _weather_for_city(
    city: str | None,
    lat: float | None,
    lon: float | None,
) -> dict[str, Any]:
    from app.core.redis_client import get_redis

    redis = await get_redis()
    key = f"figura:weather:{(city or 'unknown').lower()}:{lat}:{lon}"
    cached = await redis.get(key)
    if cached:
        return json.loads(cached)

    if lat is None or lon is None:
        lat, lon = 59.33, 18.07

    weather: dict[str, Any] = {
        "temp_c": 12.0,
        "precipitation": 0.0,
        "warmth_need": 3,
        "rain": False,
        "city": city,
    }
    try:
        import httpx

        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            "&current=temperature_2m,precipitation,weather_code"
        )
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json().get("current") or {}
        temp = float(data.get("temperature_2m") or 12.0)
        precip = float(data.get("precipitation") or 0.0)
        if temp >= 24:
            warmth_need = 1
        elif temp >= 18:
            warmth_need = 2
        elif temp >= 12:
            warmth_need = 3
        elif temp >= 5:
            warmth_need = 4
        else:
            warmth_need = 5
        weather = {
            "temp_c": temp,
            "precipitation": precip,
            "warmth_need": warmth_need,
            "rain": precip > 0.2,
            "city": city,
        }
    except Exception as exc:
        logger.debug("Open-Meteo unavailable: %s", exc)

    await redis.set(key, json.dumps(weather), ex=1800)
    return weather


async def _build_context(session: AsyncSession, user_id: UUID) -> str:
    parts: list[str] = []
    summary: dict[str, Any] = {}

    try:
        from app.modules.profile import service as profile_service

        summary = await profile_service.summary(session, user_id)
        if summary:
            parts.append("Profile: " + json.dumps(summary, default=str))
    except Exception:
        logger.debug("profile summary unavailable", exc_info=True)

    try:
        weather = await _weather_for_city(
            summary.get("city"), summary.get("lat"), summary.get("lon")
        )
        parts.append("Weather: " + json.dumps(weather))
    except Exception:
        logger.debug("weather unavailable", exc_info=True)

    try:
        from app.modules.wardrobe import service as wardrobe_service

        wear = await wardrobe_service.recent_wear(session, user_id, limit=10)
        if wear:
            parts.append("Recent wear: " + json.dumps(wear, default=str))
    except Exception:
        logger.debug("wear history unavailable", exc_info=True)

    try:
        memories = await repo.list_memories(session, user_id, limit=12)
        if memories:
            parts.append(
                "Memories: "
                + json.dumps([{"content": m.content} for m in memories], default=str)
            )
    except Exception:
        logger.debug("memories unavailable", exc_info=True)

    return "\n".join(parts) if parts else "No extra context."


def _sse(event: str, data: dict[str, Any]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(data, default=str)}


_FASHION_KEYWORDS = (
    "dress", "jeans", "jacket", "coat", "parka", "hoodie", "sweater", "jumper",
    "shirt", "blouse", "trousers", "pants", "skirt", "boots", "sneakers", "shoes",
    "bag", "blazer", "cardigan", "tshirt", "tee", "top", "bottom", "outerwear",
    "knit", "denim", "leather", "wool", "silk", "cotton", "linen",
    "black", "white", "navy", "beige", "brown", "green", "red", "blue", "grey", "gray",
    "pink", "cream", "olive",
)
_OCCASION_WORDS = (
    "date", "work", "office", "party", "wedding", "casual", "formal", "interview",
    "dinner", "weekend", "travel", "gym", "sport", "beach", "night out", "nightout",
)
_STOPWORDS = frozenset(
    {
        "a", "an", "the", "i", "me", "my", "for", "to", "and", "or", "with", "in",
        "on", "of", "at", "is", "are", "be", "can", "you", "please", "want", "need",
        "some", "something", "look", "looks", "wear", "wearing", "outfit", "outfits",
        "style", "stylist", "help", "suggest", "find", "show", "give", "what", "should",
        "like", "from", "this", "that", "have", "get", "make", "put", "together",
    }
)


def _extract_search_tokens(text: str) -> list[str]:
    """Pull fashion-relevant tokens from free-form chat for ILIKE search."""
    low = (text or "").lower()
    tokens: list[str] = []
    for kw in _FASHION_KEYWORDS:
        if kw in low and kw not in tokens:
            tokens.append(kw)
    for occ in _OCCASION_WORDS:
        if occ in low and occ not in tokens:
            # Map occasion → rough garment hints
            hint = {
                "date": "dress",
                "dinner": "blazer",
                "party": "dress",
                "wedding": "blazer",
                "work": "blazer",
                "office": "shirt",
                "interview": "blazer",
                "casual": "jeans",
                "weekend": "hoodie",
                "gym": "hoodie",
                "sport": "sneakers",
                "beach": "linen",
                "formal": "blazer",
                "travel": "jacket",
                "night out": "dress",
                "nightout": "dress",
            }.get(occ)
            if hint and hint not in tokens:
                tokens.append(hint)
    # Remaining content words longer than 3 chars
    for raw in low.replace("'", " ").replace("“", " ").replace("”", " ").split():
        word = "".join(ch for ch in raw if ch.isalnum())
        if len(word) < 4 or word in _STOPWORDS or word in tokens:
            continue
        if word not in tokens:
            tokens.append(word)
        if len(tokens) >= 6:
            break
    return tokens[:6]


def _use_live_llm(settings: Any) -> bool:
    """Prefer live tool-calling when Foundry / Azure OpenAI keys are configured."""
    from app.core.providers.openai_client import llm_configured

    if llm_configured(settings):
        return True
    return not bool(getattr(settings, "openai_stub", True))


async def _stub_stream(
    session: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    user_text: str,
) -> AsyncIterator[dict[str, str]]:
    """Context-aware stub: closet keywords + vector catalog (Search → agent)."""
    from app.modules.catalog import retrieval as catalog_retrieval
    from app.modules.catalog import service as catalog_service
    from app.modules.wardrobe import service as wardrobe_service

    q = (user_text or "").strip()
    q_low = q.lower()
    tokens = _extract_search_tokens(q)

    items: list[Any] = []
    catalog_hits: list[Any] = []
    catalog_cards: list[dict[str, Any]] = []
    seen_closet: set[str] = set()
    seen_catalog: set[str] = set()

    async def _add_closet(search_q: str | None) -> None:
        nonlocal items
        try:
            closet = await wardrobe_service.search(session, user_id, q=search_q, limit=6)
            for item in closet.items or []:
                key = str(getattr(item, "id", ""))
                if key and key not in seen_closet:
                    seen_closet.add(key)
                    items.append(item)
        except Exception:
            logger.debug("stub closet search failed", exc_info=True)

    async def _add_catalog_vector(search_q: str) -> None:
        nonlocal catalog_cards
        try:
            cards = await catalog_retrieval.search_catalog_cards(
                search_q, session=session, limit=8, allow_agent_fallback=True
            )
            for card in cards:
                key = str(card.get("id") or card.get("product_id") or "")
                if key and key not in seen_catalog:
                    seen_catalog.add(key)
                    catalog_cards.append(card)
        except Exception:
            logger.debug("stub vector catalog search failed", exc_info=True)

    async def _add_catalog_local(search_q: str | None) -> None:
        nonlocal catalog_hits
        try:
            page = await catalog_service.search(session, q=search_q, limit=6)
            for item in page.items or []:
                key = str(getattr(item, "id", ""))
                if key and key not in seen_catalog:
                    seen_catalog.add(key)
                    catalog_hits.append(item)
        except Exception:
            logger.debug("stub local catalog search failed", exc_info=True)

    # Prefer full-query vector/agent retrieval once, then token closet search
    if q:
        await _add_catalog_vector(q)
    for token in tokens:
        await _add_closet(token)
        if len(items) >= 4 and len(catalog_cards) >= 3:
            break

    if not items:
        await _add_closet(None)
    if not catalog_cards:
        for token in tokens[:3]:
            await _add_catalog_local(token)
        if not catalog_hits:
            await _add_catalog_local(None)

    occasion = next((o for o in _OCCASION_WORDS if o in q_low), None)
    wants_outfit = any(
        w in q_low
        for w in ("outfit", "wear", "look", "style me", "what should", "dress me")
    ) or occasion is not None

    def _has_phrase(*phrases: str) -> bool:
        import re

        for p in phrases:
            if " " in p:
                if p in q_low:
                    return True
            elif re.search(rf"\b{re.escape(p)}\b", q_low):
                return True
        return False

    size_intent = _has_phrase(
        "size", "sizing", "too tight", "too big", "too small", "should i take", "what size"
    ) and not any(
        p in q_low for p in ("suit with", "go with", "pair with", "match with", "wear with")
    )
    if size_intent:
        text = (
            f"For “{q[:80]}”: start with your recommended size and prefer a regular fit. "
            "If this is about a specific piece, open Ask about it from that garment — "
            "I’ll use its catalog id for a precise size."
        )
    elif _has_phrase("rain", "wet", "cold", "winter", "warm", "summer"):
        name_bits = [
            (i.name or i.brand or "piece")
            for i in items[:3]
            if (getattr(i, "name", None) or getattr(i, "brand", None))
        ]
        if not name_bits:
            name_bits = [
                (c.get("name") or c.get("brand") or "piece")
                for c in catalog_cards[:3]
                if (c.get("name") or c.get("brand"))
            ]
        if not name_bits:
            name_bits = [
                (i.name or i.brand or "piece")
                for i in catalog_hits[:3]
                if (getattr(i, "name", None) or getattr(i, "brand", None))
            ]
        names = ", ".join(name_bits)
        text = (
            f"Given “{q[:80]}”, I’d lean on weather-ready layers"
            + (f" — try {names}" if names else " — a solid outer layer over a mid layer")
            + "."
        )
    elif items:
        names = ", ".join(
            (i.name or i.brand or "piece") for i in items[:3] if (i.name or i.brand)
        )
        if occasion or wants_outfit:
            lead = f"For a {occasion}" if occasion else f"For “{q[:60] or 'your ask'}”"
            text = (
                f"{lead}, I’d start with {names or 'pieces from your wardrobe'}. "
                "Want a tweak? Tell me the vibe or a colour."
            )
        else:
            text = (
                f"Based on “{q[:60] or 'your closet'}”, I’d start with "
                f"{names or 'pieces from your wardrobe'}. "
                "Want a smarter swap? Tell me the occasion."
            )
    elif catalog_cards:
        agent_hint = next(
            (str(c.get("_agent_reply") or "").strip() for c in catalog_cards if c.get("_agent_reply")),
            "",
        )
        if agent_hint:
            text = agent_hint
        else:
            names = ", ".join(
                (c.get("name") or c.get("brand") or "item")
                for c in catalog_cards[:3]
                if (c.get("name") or c.get("brand"))
            )
            lead = f"For a {occasion}" if occasion else f"For “{q[:60] or 'your ask'}”"
            text = (
                f"{lead}, these picks work well: {names}. "
                "Add a wardrobe photo and I’ll tailor closer to you."
            )
    elif catalog_hits:
        names = ", ".join(
            (i.name or i.brand or "item") for i in catalog_hits[:3] if (i.name or i.brand)
        )
        lead = f"For a {occasion}" if occasion else f"For “{q[:60] or 'your ask'}”"
        text = (
            f"{lead}, these picks work well: {names}. "
            "Add a wardrobe photo and I’ll tailor closer to you."
        )
    else:
        text = (
            f"I heard “{q[:80] or 'your request'}”. Add a few wardrobe photos or likes "
            "and I’ll tailor looks to you."
        )

    for token in text.split(" "):
        yield _sse("token", {"text": token + " "})

    slots = ["top", "bottom", "shoes", "outerwear", "accessory", "bag"]
    outfit_items: list[dict[str, Any]] = []
    for idx, item in enumerate(items[:4]):
        asset = getattr(item, "image_asset_id", None)
        outfit_image = (
            f"/api/media/assets/{asset}"
            if asset
            else (item.image_url or item.cutout_url)
        )
        outfit_items.append(
            {
                "garment_ref": f"closet:{item.id}",
                "slot": slots[idx % len(slots)],
                "position": idx,
                "name": item.name,
                "brand": item.brand,
                "image_url": outfit_image,
            }
        )

    product_cards: list[dict[str, Any]] = []
    own_closet = any(
        p in q_low
        for p in ("i own", "my closet", "my wardrobe", "something i own", "from my closet")
    ) or "style something i own" in q_low
    # Always surface closet pieces when we have them (and prefer them for “own” asks).
    for item in items[:6]:
        asset = getattr(item, "image_asset_id", None)
        image = (
            f"/api/media/assets/{asset}"
            if asset
            else (item.image_url or item.cutout_url)
        )
        product_cards.append(
            {
                "id": f"closet:{item.id}",
                "name": item.name or "Your garment",
                "brand": item.brand or "Wardrobe",
                "image_url": image,
                "garment_ref": f"closet:{item.id}",
                "category": item.category or "Other",
            }
        )
    if not own_closet or not product_cards:
        if catalog_cards:
            for card in catalog_cards[:6]:
                product_cards.append(
                    {
                        "id": card.get("id") or card.get("external_id"),
                        "name": card.get("name"),
                        "brand": card.get("brand"),
                        "image_url": card.get("image_url"),
                        "garment_ref": card.get("garment_ref"),
                        "price": card.get("price"),
                        "price_amount": card.get("price_amount"),
                        "currency": card.get("currency"),
                        "category": card.get("category"),
                        "description": card.get("description"),
                    }
                )
        else:
            for item in catalog_hits[:3]:
                product_cards.append(
                    {
                        "id": getattr(item, "external_id", None) or str(item.id),
                        "name": item.name,
                        "brand": item.brand,
                        "image_url": item.image_url,
                        "garment_ref": f"catalog:{item.id}",
                    }
                )

    outfit_card = {
        "name": "Suggested look",
        "notes": f"Inspired by: {user_text[:120]}",
        "created_by": "stylist",
        "items": outfit_items,
        "saved": False,
        "products": product_cards,
    }

    if outfit_items:
        tool_result = await run_tool(
            session,
            user_id,
            "save_outfit",
            {
                "name": "Suggested look",
                "notes": f"Inspired by: {user_text[:120]}",
                "items": [
                    {
                        "garment_ref": i["garment_ref"],
                        "slot": i["slot"],
                        "position": i["position"],
                    }
                    for i in outfit_items
                ],
            },
        )
        yield _sse(
            "tool_call",
            {"name": "save_outfit", "arguments": {}, "result": tool_result},
        )
        if "id" in tool_result:
            outfit_card["id"] = tool_result["id"]
            outfit_card["saved"] = True
            outfit_card["items"] = tool_result.get("items", outfit_items)

    yield _sse("outfit", outfit_card)
    if product_cards:
        yield _sse("products", {"items": product_cards})

    await repo.add_message(
        session,
        conversation_id=conversation_id,
        role="assistant",
        content=text,
        meta={"outfit": outfit_card},
    )
    yield _sse(
        "done",
        {
            "conversation_id": str(conversation_id),
            "text": text,
            "products": product_cards,
        },
    )


def _product_cards_from_tool_items(items: list[Any] | None) -> list[dict[str, Any]]:
    """Normalize search_catalog / search_closet tool rows into product cards."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        pid = str(
            raw.get("id")
            or raw.get("external_id")
            or raw.get("garment_ref")
            or ""
        ).strip()
        name = raw.get("name")
        if not name and not pid:
            continue
        key = pid or str(name)
        if key in seen:
            continue
        seen.add(key)
        images = raw.get("images") if isinstance(raw.get("images"), list) else None
        if not images and raw.get("image_url"):
            images = [raw["image_url"]]
        card = {
            "id": pid or None,
            "name": name,
            "brand": raw.get("brand"),
            "image_url": (images[0] if images else raw.get("image_url")),
            "images": images,
            "garment_ref": raw.get("garment_ref"),
            "price": raw.get("price"),
            "price_amount": raw.get("price_amount"),
            "currency": raw.get("currency"),
            "category": raw.get("category"),
            "description": raw.get("description"),
            "product_url": raw.get("product_url") or raw.get("url"),
            "host": raw.get("host"),
            "local_id": raw.get("local_id"),
            "external_id": raw.get("external_id") or pid,
        }
        out.append(card)
        if len(out) >= 8:
            break
    return out


async def _live_stream(
    session: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    user_text: str,
    history: list[dict[str, Any]],
) -> AsyncIterator[dict[str, str]]:
    settings = get_settings()
    context = await _build_context(session, user_id)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT + "\n\n" + context},
        *history,
        {"role": "user", "content": user_text},
    ]

    assistant_text = ""
    tool_calls_used = 0
    outfit_payload: dict[str, Any] | None = None
    product_cards: list[dict[str, Any]] = []
    seen_product_keys: set[str] = set()

    def _merge_cards(cards: list[dict[str, Any]]) -> None:
        for card in cards:
            key = str(card.get("id") or card.get("garment_ref") or card.get("name") or "")
            if not key or key in seen_product_keys:
                continue
            seen_product_keys.add(key)
            product_cards.append(card)

    while tool_calls_used < MAX_TOOL_CALLS:
        try:
            resp = await openai_client.chat_tools(
                messages=messages,
                tools=TOOL_DEFINITIONS,
                temperature=0.5,
            )
        except Exception as exc:
            logger.warning("LLM tool loop failed: %s; falling back to text", exc)
            fallback = await openai_client.chat_text(messages=messages)
            for token in fallback.split(" "):
                yield _sse("token", {"text": token + " "})
            assistant_text = fallback
            break

        choice = resp.choices[0].message
        tool_calls = choice.tool_calls or []
        if choice.content:
            assistant_text += choice.content
            for token in choice.content.split(" "):
                yield _sse("token", {"text": token + " "})

        if not tool_calls:
            break

        messages.append(
            {
                "role": "assistant",
                "content": choice.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments or "{}",
                        },
                    }
                    for tc in tool_calls
                ],
            }
        )

        for tc in tool_calls:
            if tool_calls_used >= MAX_TOOL_CALLS:
                break
            tool_calls_used += 1
            name = tc.function.name
            args = parse_tool_args(tc.function.arguments)
            yield _sse("tool_call", {"name": name, "arguments": args})
            result = await run_tool(session, user_id, name, args)
            yield _sse("tool_call", {"name": name, "arguments": args, "result": result})
            if name == "save_outfit" and "id" in result:
                outfit_payload = result
                yield _sse("outfit", result)
            if name in {"search_catalog", "search_closet", "recently_viewed"}:
                items = result.get("items") if isinstance(result, dict) else None
                _merge_cards(_product_cards_from_tool_items(items if isinstance(items, list) else []))
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result, default=str),
                }
            )
            await repo.add_message(
                session,
                conversation_id=conversation_id,
                role="tool",
                content=json.dumps(result, default=str)[:4000],
                tool_name=name,
                tool_call_id=tc.id,
                meta={"arguments": args},
            )

    if not assistant_text:
        if product_cards:
            names = ", ".join(
                str(c.get("name") or "piece") for c in product_cards[:3] if c.get("name")
            )
            assistant_text = f"Here are a few options: {names}."
        else:
            assistant_text = "Here's what I put together for you."

    await repo.add_message(
        session,
        conversation_id=conversation_id,
        role="assistant",
        content=assistant_text,
        meta={
            "outfit": outfit_payload,
            "products": product_cards[:8],
        }
        if (outfit_payload or product_cards)
        else None,
    )
    if outfit_payload:
        yield _sse("outfit", outfit_payload)
    if product_cards:
        yield _sse("products", {"items": product_cards[:8]})
    yield _sse(
        "done",
        {
            "conversation_id": str(conversation_id),
            "tool_calls": tool_calls_used,
            "text": assistant_text,
            "products": product_cards[:8],
        },
    )


async def stream_reply(
    session: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    user_text: str,
) -> AsyncIterator[dict[str, str]]:
    await repo.add_message(
        session,
        conversation_id=conversation_id,
        role="user",
        content=user_text,
    )
    await session.flush()

    settings = get_settings()
    if not _use_live_llm(settings):
        async for event in _stub_stream(session, user_id, conversation_id, user_text):
            yield event
        return

    prior = await repo.list_messages(session, conversation_id, limit=40)
    history: list[dict[str, Any]] = []
    for m in prior[:-1]:  # exclude the user message we just added
        if m.role in {"user", "assistant"} and m.content:
            history.append({"role": m.role, "content": m.content})

    async for event in _live_stream(
        session, user_id, conversation_id, user_text, history
    ):
        yield event
