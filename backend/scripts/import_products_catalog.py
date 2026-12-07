#!/usr/bin/env python3
"""Import vendor products from Products API into catalog.catalog_items.

Also hides seed mock rows (external_id without a host: prefix) after a
successful import so the feed shows real garments.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def _hide_seed_rows(session) -> int:
    """Mark seed / mock catalog rows as hidden (external_id has no host prefix)."""
    from sqlalchemy import select

    from app.modules.catalog.models import CatalogItem

    result = await session.execute(select(CatalogItem))
    items = list(result.scalars().all())
    hidden = 0
    for item in items:
        ext = (item.external_id or "").strip()
        # Real Products API ids look like "www.johnells.se:123"
        if ":" in ext and ("." in ext.split(":", 1)[0]):
            continue
        tags = dict(item.tags or {})
        if tags.get("hidden"):
            continue
        tags["hidden"] = True
        item.tags = tags
        try:
            from sqlalchemy.orm.attributes import flag_modified

            flag_modified(item, "tags")
        except Exception:
            pass
        hidden += 1
    if hidden:
        await session.flush()
    return hidden


async def main() -> None:
    from app.core.db import SessionLocal
    from app.modules.catalog import service as catalog_service

    async with SessionLocal() as session:
        result = await catalog_service.import_catalog(session, body=None)
        hidden = 0
        upserted = int(getattr(result, "upserted", 0) or 0)
        if upserted > 0:
            hidden = await _hide_seed_rows(session)
        await session.commit()

    print(
        "import products catalog: "
        f"source={getattr(result, 'source', None)} "
        f"upserted={upserted} "
        f"created={getattr(result, 'created', None)} "
        f"updated={getattr(result, 'updated', None)} "
        f"tagging_queued={getattr(result, 'tagging_queued', None)} "
        f"sites_ok={getattr(result, 'sites_ok', None)} "
        f"sites_failed={getattr(result, 'sites_failed', None)} "
        f"seed_hidden={hidden}"
    )


if __name__ == "__main__":
    asyncio.run(main())
