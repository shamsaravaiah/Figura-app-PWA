#!/usr/bin/env python3
"""Seed catalog.catalog_items from figura-web mock catalogue (web_catalog_seed.json)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SEED = Path(__file__).with_name("web_catalog_seed.json")


async def main() -> None:
    from app.core.db import SessionLocal
    from app.modules.catalog import repo as catalog_repo

    data = json.loads(SEED.read_text())
    products = data["catalog"]
    async with SessionLocal() as session:
        created = updated = 0
        for i, p in enumerate(products):
            price = p.get("price") or {}
            colors = p.get("colors") or []
            primary = colors[0]["name"] if colors else None
            sizes = [s.get("label") for s in (p.get("sizes") or []) if s.get("label")]
            fields = {
                "name": p.get("name"),
                "brand": p.get("brand"),
                "price": price.get("amount"),
                "currency": price.get("currency") or "SEK",
                "gender_target": "unisex",
                "in_stock": True,
                "sizes": sizes or ["XS", "S", "M", "L", "XL"],
                "product_url": p.get("url"),
                "image_url": (p.get("images") or [None])[0],
                "category": p.get("category"),
                "primary_color": primary,
                "tags": {
                    "web_product": p,
                    "role": p.get("role"),
                    "materialTags": p.get("materialTags") or [],
                    "description": p.get("description"),
                    "materials": p.get("materials"),
                    "care": p.get("care"),
                    "sizeGuideUrl": p.get("sizeGuideUrl"),
                    "hidden": bool(p.get("hidden")),
                },
                "status": "ready",
                "popularity": float(len(products) - i),
            }
            _item, was_created = await catalog_repo.upsert_item(
                session, external_id=p["id"], fields=fields
            )
            if was_created:
                created += 1
            else:
                updated += 1
        await session.commit()
    print(f"seeded web catalog: created={created} updated={updated} total={len(products)}")


if __name__ == "__main__":
    asyncio.run(main())
