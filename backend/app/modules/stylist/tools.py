"""Stylist agent tools — call other modules via service only."""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.providers import openai_client
from app.modules.stylist import repo

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 8

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_closet",
            "description": "Search the user's wardrobe/closet for garments.",
            "parameters": {
                "type": "object",
                "properties": {
                    "q": {"type": "string"},
                    "category": {"type": "string"},
                    "season": {"type": "string"},
                    "occasion": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recently_viewed",
            "description": "List garments the user recently viewed (links/catalog).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_catalog",
            "description": (
                "Search the vendor product catalog via vector search "
                "(Azure AI Search) with shopping-agent fallback."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "q": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_size",
            "description": "Recommend a size for a garment_ref (source:uuid).",
            "parameters": {
                "type": "object",
                "properties": {"garment_ref": {"type": "string"}},
                "required": ["garment_ref"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_outfit",
            "description": "Save an outfit for the user.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "occasion": {"type": "string"},
                    "season": {"type": "string"},
                    "notes": {"type": "string"},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "garment_ref": {"type": "string"},
                                "slot": {"type": "string"},
                                "position": {"type": "integer"},
                            },
                            "required": ["garment_ref", "slot"],
                        },
                    },
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_tryon",
            "description": "Start a virtual try-on session.",
            "parameters": {
                "type": "object",
                "properties": {
                    "person_photo_id": {"type": "string"},
                    "garment_refs": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                "required": ["person_photo_id", "garment_refs"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember",
            "description": "Store a long-term memory about the user's style preferences.",
            "parameters": {
                "type": "object",
                "properties": {"content": {"type": "string"}},
                "required": ["content"],
            },
        },
    },
]


def _item_card(item: Any) -> dict[str, Any]:
    if hasattr(item, "model_dump"):
        data = item.model_dump()
    elif isinstance(item, dict):
        data = item
    else:
        data = {
            "id": getattr(item, "id", None),
            "name": getattr(item, "name", None),
            "brand": getattr(item, "brand", None),
            "category": getattr(item, "category", None),
        }
    return {
        "id": str(data.get("id")) if data.get("id") else None,
        "name": data.get("name"),
        "brand": data.get("brand"),
        "category": data.get("category"),
        "primary_color": data.get("primary_color"),
        "image_url": data.get("image_url") or data.get("cutout_url"),
        "garment_ref": (
            f"closet:{data['id']}"
            if data.get("id") and "external_id" not in data
            else (f"catalog:{data['id']}" if data.get("id") else None)
        ),
    }


async def run_tool(
    session: AsyncSession,
    user_id: UUID,
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    try:
        if name == "search_closet":
            from app.modules.bff import state as bff_state
            from app.modules.wardrobe import service as wardrobe_service

            limit = int(arguments.get("limit") or 12)
            result = await wardrobe_service.search(
                session,
                user_id,
                q=arguments.get("q"),
                category=arguments.get("category"),
                season=arguments.get("season"),
                occasion=arguments.get("occasion"),
                limit=limit,
            )
            items = [_item_card(i) for i in result.items]
            # Web “add to wardrobe” often lives only in BFF extras — merge those too.
            try:
                extra = await bff_state.get_me_extra(user_id)
                q = (arguments.get("q") or "").strip().lower()
                cat = (arguments.get("category") or "").strip().lower()
                for w in (extra.get("wardrobe") or [])[:40]:
                    if not isinstance(w, dict):
                        continue
                    name = str(w.get("name") or "")
                    brand = str(w.get("brand") or "")
                    category = str(w.get("category") or "")
                    hay = f"{name} {brand} {category}".lower()
                    if q and q not in hay:
                        continue
                    if cat and cat not in category.lower():
                        continue
                    wid = w.get("id") or w.get("productId")
                    items.append(
                        {
                            "id": str(wid) if wid else None,
                            "name": name or "Wardrobe item",
                            "brand": brand or None,
                            "category": category or None,
                            "primary_color": None,
                            "image_url": w.get("image"),
                            "garment_ref": f"closet:{wid}" if wid else None,
                            "source": "bff_extra",
                        }
                    )
                    if len(items) >= limit:
                        break
            except Exception:
                logger.debug("bff wardrobe merge failed", exc_info=True)
            return {"items": items[:limit]}

        if name == "recently_viewed":
            from app.modules.ingest import service as ingest_service

            result = await ingest_service.list_recently_viewed(session, user_id)
            items = getattr(result, "items", result)
            out = []
            for i in items or []:
                if hasattr(i, "model_dump"):
                    d = i.model_dump()
                elif isinstance(i, dict):
                    d = i
                else:
                    d = {"garment_ref": getattr(i, "garment_ref", None)}
                out.append(d)
            return {"items": out}

        if name == "search_catalog":
            from app.modules.catalog import retrieval as catalog_retrieval
            from app.modules.catalog import service as catalog_service

            q = (arguments.get("q") or "").strip()
            limit = int(arguments.get("limit") or 12)
            cards = await catalog_retrieval.search_catalog_cards(
                q, session=session, limit=limit, allow_agent_fallback=True
            )
            if cards:
                return {"items": cards}

            # Last resort: local catalog_items ILIKE
            result = await catalog_service.search(session, q=q or None, limit=limit)
            local_cards = []
            for i in result.items:
                card = _item_card(i)
                card["garment_ref"] = f"catalog:{i.id}"
                card["id"] = i.external_id or str(i.id)
                card["external_id"] = i.external_id
                card["image_url"] = i.image_url
                local_cards.append(card)
            return {"items": local_cards}

        if name == "recommend_size":
            from app.core.types import GarmentRef, GarmentSource
            from app.modules.sizing import service as sizing_service
            from app.modules.sizing.fit_logic import outcome_for_stylist

            # Only catalog items have sizes to recommend; never a size the API did not give.
            try:
                ref = GarmentRef.parse(str(arguments.get("garment_ref") or ""))
            except Exception:
                ref = None
            if ref is None or ref.source != GarmentSource.CATALOG:
                return {"size": None, "reason": "no_chart"}
            product = await sizing_service.sized_product(session, ref.id)
            if product is None:
                return {"size": None, "reason": "no_chart"}
            outcome = (await sizing_service.recommend_many(session, user_id, [product]))[product.id]
            return outcome_for_stylist(outcome)

        if name == "save_outfit":
            from app.modules.outfits import service as outfits_service
            from app.modules.outfits.schemas import OutfitCreate, OutfitItemIn

            items = [
                OutfitItemIn(
                    garment_ref=it["garment_ref"],
                    slot=it.get("slot", "top"),
                    position=int(it.get("position") or 0),
                )
                for it in (arguments.get("items") or [])
            ]
            body = OutfitCreate(
                name=arguments.get("name") or "Stylist look",
                occasion=arguments.get("occasion"),
                season=arguments.get("season"),
                notes=arguments.get("notes"),
                created_by="stylist",
                items=items,
            )
            saved = await outfits_service.create_outfit(session, user_id, body)
            return saved.model_dump(mode="json")

        if name == "start_tryon":
            from app.modules.tryon import service as tryon_service
            from app.modules.tryon.schemas import TryOnSessionCreate

            body = TryOnSessionCreate(
                person_photo_id=UUID(arguments["person_photo_id"]),
                garment_refs=list(arguments.get("garment_refs") or []),
            )
            out = await tryon_service.start_session(session, user_id, body)
            return out.model_dump(mode="json")

        if name == "remember":
            content = str(arguments.get("content") or "").strip()
            if not content:
                return {"ok": False, "error": "empty_content"}
            embedding = None
            try:
                vectors = await openai_client.embed_texts([content])
                embedding = vectors[0] if vectors else None
            except Exception:
                logger.debug("memory embed failed", exc_info=True)
            mem = await repo.create_memory(
                session,
                user_id=user_id,
                content=content,
                embedding=embedding,
                source="stylist",
            )
            return {"ok": True, "memory_id": str(mem.id)}

        return {"error": f"unknown_tool:{name}"}
    except Exception as exc:
        logger.warning("tool %s failed: %s", name, exc)
        return {"error": str(exc)[:500]}


def parse_tool_args(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}
