#!/usr/bin/env python3
"""Local-only: backfill missing brands + hide outlet placeholder images in catalog_items.

Does NOT deploy or push to Azure. Run against the DB in backend/.env.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _brand_from_host(host: str | None) -> str | None:
    if not host:
        return None
    h = str(host).strip().lower()
    if "://" in h:
        h = h.split("://", 1)[1]
    h = h.split("/", 1)[0]
    if h.startswith("www."):
        h = h[4:]
    label = h.split(".", 1)[0].replace("-", " ").replace("_", " ").strip()
    if not label or label in {"www", "cdn", "static", "images", "img"}:
        return None
    return label.title()


def _is_outlet_placeholder(url: str | None) -> bool:
    if not url:
        return False
    path = str(url).split("?", 1)[0].lower()
    return any(
        tok in path
        for tok in (
            "/outlet",
            "_outlet",
            "-outlet",
            "outlet.",
            "outlet/",
            "placeholder",
            "no-image",
            "no_image",
            "missing-image",
            "/overlay/",
            "overlay6",
            "overlay_",
            "/watermark/",
        )
    )


async def main() -> None:
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.catalog.models import CatalogItem

    brand_fixed = 0
    hidden = 0
    scanned = 0

    async with SessionLocal() as session:
        result = await session.execute(select(CatalogItem))
        items = list(result.scalars().all())
        for item in items:
            scanned += 1
            tags = dict(item.tags or {})
            host = tags.get("host")
            if not item.brand or str(item.brand).strip().lower() in {"unknown", "none", "null"}:
                fb = _brand_from_host(str(host) if host else None)
                if not fb and item.product_url:
                    fb = _brand_from_host(item.product_url)
                if not fb and item.external_id and ":" in str(item.external_id):
                    fb = _brand_from_host(str(item.external_id).split(":", 1)[0])
                if fb:
                    item.brand = fb
                    brand_fixed += 1
            if _is_outlet_placeholder(item.image_url):
                tags["hidden"] = True
                tags["hidden_reason"] = "outlet_placeholder_image"
                item.tags = tags
                try:
                    from sqlalchemy.orm.attributes import flag_modified

                    flag_modified(item, "tags")
                except Exception:
                    pass
                hidden += 1
        await session.commit()

    print(
        json.dumps(
            {
                "scanned": scanned,
                "brand_fixed": brand_fixed,
                "hidden_outlet_images": hidden,
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
