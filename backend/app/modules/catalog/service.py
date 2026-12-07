"""Catalog public service — import, lookup, search, size charts."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import NotFound
from app.core.jobs import enqueue_job
from app.core.types import GarmentRef, GarmentSource, JobKind
from app.modules.catalog import products_api, repo
from app.modules.catalog.models import CatalogItem, SizeChart
from app.modules.catalog.schemas import (
    CatalogGarmentView,
    CatalogImportItem,
    CatalogImportRequest,
    CatalogImportResult,
    CatalogItemOut,
    CatalogSearchResponse,
    SizeChartIn,
    SizeChartOut,
)

logger = logging.getLogger(__name__)

_MEN_TOKENS = frozenset(
    {
        "man",
        "men",
        "mens",
        "herr",
        "herre",
        "homme",
        "male",
    }
)
_WOMEN_TOKENS = frozenset(
    {
        "woman",
        "women",
        "womens",
        "dam",
        "dame",
        "kvinna",
        "kvinnor",
        "femme",
        "female",
    }
)
_KIDS_TOKENS = frozenset(
    {
        "kid",
        "kids",
        "barn",
        "child",
        "children",
        "boy",
        "boys",
        "girl",
        "girls",
    }
)


def _to_out(item: CatalogItem) -> CatalogItemOut:
    return CatalogItemOut.model_validate(item)


async def get_item(
    session: AsyncSession,
    item_id: UUID,
    *,
    user_id: UUID | None = None,
) -> CatalogItemOut:
    item = await repo.get_item(session, item_id)
    if item is None:
        raise NotFound(message="Catalog item not found")
    if user_id is not None:
        try:
            from app.modules.ingest import service as ingest_service

            await ingest_service.record_view(
                session,
                user_id,
                source=GarmentSource.CATALOG.value,
                garment_id=item_id,
            )
        except Exception:
            logger.debug("recently_viewed write skipped", exc_info=True)
    return _to_out(item)


async def search(
    session: AsyncSession,
    *,
    q: str | None = None,
    gender_target: str | None = None,
    cursor: str | None = None,
    limit: int = 20,
) -> CatalogSearchResponse:
    rows, next_cursor = await repo.search_items(
        session,
        q=q,
        gender_target=gender_target,
        cursor=cursor,
        limit=min(max(limit, 1), 50),
    )
    return CatalogSearchResponse(items=[_to_out(r) for r in rows], next_cursor=next_cursor)


async def get_garment_ref(session: AsyncSession, item_id: UUID) -> CatalogGarmentView:
    item = await repo.get_item(session, item_id)
    if item is None:
        raise NotFound(message="Catalog item not found")
    return CatalogGarmentView(
        ref=GarmentRef(source=GarmentSource.CATALOG, id=item.id).key(),
        id=item.id,
        name=item.name,
        brand=item.brand,
        price=item.price,
        currency=item.currency,
        gender_target=item.gender_target,
        sizes=item.sizes,
        product_url=item.product_url,
        image_url=item.image_url,
        image_asset_id=item.image_asset_id,
        cutout_asset_id=item.cutout_asset_id,
        tags=item.tags,
        size_chart_id=item.size_chart_id,
        embedding=list(item.embedding) if item.embedding is not None else None,
    )


def _chart_hash(chart: dict[str, Any]) -> str:
    raw = json.dumps(chart, sort_keys=True, default=str).encode()
    return hashlib.sha1(raw).hexdigest()


async def register_size_chart(
    session: AsyncSession,
    body: SizeChartIn,
) -> SizeChartOut:
    """Upsert a standardised chart; sizeapi_category should be cat-<sha1> for catalog."""
    h = _chart_hash(body.chart)
    category = body.sizeapi_category or f"cat-{h}"
    row = await repo.upsert_size_chart(
        session,
        sizeapi_category=category,
        chart=body.chart,
        source=body.source,
        confidence=body.confidence,
        chart_hash=h,
    )
    return SizeChartOut.model_validate(row)


async def get_size_chart(session: AsyncSession, chart_id: UUID) -> SizeChartOut:
    row = await repo.get_size_chart(session, chart_id)
    if row is None:
        raise NotFound(message="Size chart not found")
    return SizeChartOut.model_validate(row)


async def upsert_generic_chart(
    session: AsyncSession,
    *,
    category_id: str,
    chart: dict[str, Any],
    source: str = "generic",
) -> SizeChartOut:
    return await register_size_chart(
        session,
        SizeChartIn(
            sizeapi_category=category_id,
            chart=chart,
            source=source,
            confidence=float(chart.get("confidence") or 0.7),
        ),
    )


def _normalize_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.strip().lower())


def gender_from_category_path(category_path: str | None) -> str | None:
    """Map top segment of category_path → men | women | unisex."""
    if not category_path:
        return None
    top = category_path.split("/")[0].strip()
    if not top:
        return None
    token = _normalize_token(top)
    if token in _MEN_TOKENS or token.startswith("men") or token.startswith("herr"):
        return "men"
    if token in _WOMEN_TOKENS or token.startswith("women") or token.startswith("dam"):
        return "women"
    if token in _KIDS_TOKENS or token.startswith("barn") or token.startswith("kid"):
        return "unisex"
    return None


def _parse_price(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        return float(str(raw).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


_OUTLET_IMAGE_RE = re.compile(
    r"(?:^|[/_\-.])outlet(?:[/_\-.]|$)|placeholder|no[_-]?image|missing[_-]?image|"
    r"/overlay/|overlay\d|watermark|badge",
    re.IGNORECASE,
)


def _brand_from_host(host: str | None) -> str | None:
    """Derive a readable store brand from a product host (e.g. www.johnells.se → Johnells)."""
    if not host:
        return None
    h = str(host).strip().lower()
    if not h:
        return None
    if "://" in h:
        h = h.split("://", 1)[1]
    h = h.split("/", 1)[0]
    if h.startswith("www."):
        h = h[4:]
    label = h.split(".", 1)[0].replace("-", " ").replace("_", " ").strip()
    if not label or label in {"www", "cdn", "static", "images", "img"}:
        return None
    return label.title()


def _normalize_brand(raw: Any, *, host: str | None = None) -> str | None:
    brand: str | None = None
    if isinstance(raw, dict):
        for key in ("name", "label", "title", "brand"):
            val = raw.get(key)
            if val:
                brand = str(val).strip()
                break
    elif raw is not None:
        brand = str(raw).strip()
    if brand and brand.lower() not in {"unknown", "n/a", "na", "none", "null", "-"}:
        return brand
    return _brand_from_host(host)


def _image_url_from_entry(entry: Any) -> str | None:
    if isinstance(entry, str):
        url = entry.strip()
        return url or None
    if not isinstance(entry, dict):
        return None
    for key in ("source_url", "url", "src", "image_url", "cdn_url"):
        val = entry.get(key)
        if val:
            url = str(val).strip()
            if url:
                return url
    return None


def _is_bad_product_image(url: str | None) -> bool:
    if not url:
        return True
    path = url.split("?", 1)[0]
    return bool(_OUTLET_IMAGE_RE.search(path))


def _image_source_url(product: dict[str, Any]) -> str | None:
    """Pick the best public product image; skip outlet/overlay placeholder frames.

    Prefer ``source_url`` / ``url``. If those are overlays, fall back to
    ``blob_url`` (catalog CDN) so cards still show the garment.
    """
    images = product.get("images") or []
    if not isinstance(images, list) or not images:
        return None
    primary: list[str] = []
    blobs: list[str] = []
    for entry in images:
        url = _image_url_from_entry(entry)
        if url and url not in primary:
            primary.append(url)
        if isinstance(entry, dict):
            blob = entry.get("blob_url")
            if blob:
                b = str(blob).strip()
                if b and b not in blobs:
                    blobs.append(b)
    for url in primary:
        if not _is_bad_product_image(url):
            return url
    for url in blobs:
        if not _is_bad_product_image(url):
            return url
    # Last resort: first non-empty URL even if it looks like an overlay.
    return (primary or blobs or [None])[0]


def _variant_sizes(product: dict[str, Any]) -> list[str]:
    sizes: list[str] = []
    seen: set[str] = set()
    for variant in product.get("variants") or []:
        if not isinstance(variant, dict):
            continue
        size = variant.get("size")
        if size is None:
            continue
        label = str(size).strip()
        if not label or label in seen:
            continue
        seen.add(label)
        sizes.append(label)
    return sizes


def _in_stock(product: dict[str, Any]) -> bool:
    availability = product.get("availability")
    if availability is None:
        return True
    text = str(availability).strip().lower()
    if not text:
        return True
    if text in {"out_of_stock", "outofstock", "sold_out", "soldout", "false", "0", "no"}:
        return False
    return True


def map_product_to_import_item(
    product: dict[str, Any],
    *,
    host: str,
    prefix: str | None = None,
) -> CatalogImportItem | None:
    """Map one Products API product dict → CatalogImportItem."""
    product_id = product.get("id")
    if product_id is None:
        return None
    category_path = product.get("category_path")
    category_path_str = str(category_path) if category_path else None
    gender = gender_from_category_path(category_path_str)
    tags: dict[str, Any] = {
        "host": host,
        "locale_prefix": prefix or "",
        "sku": product.get("sku"),
        "description": product.get("description"),
        "category_path": category_path_str,
        "category_id": product.get("category_id"),
        "compare_at_price": product.get("compare_at_price"),
        "source": "products_api",
    }
    # Prefer first path segment as coarse category for filters
    if category_path_str:
        parts = [p.strip() for p in category_path_str.split("/") if p.strip()]
        if parts:
            tags["category"] = parts[0]
        if len(parts) > 1:
            tags["subcategory"] = parts[-1]

    brand = _normalize_brand(
        product.get("brand") or product.get("vendor") or product.get("manufacturer"),
        host=host,
    )
    image_url = _image_source_url(product)
    category_path_l = (category_path_str or "").lower()
    # Soft-hide outlet/sale dumps that only have placeholder imagery.
    if image_url and _is_bad_product_image(image_url):
        tags["hidden"] = True
        tags["hidden_reason"] = "outlet_placeholder_image"
    elif any(tok in category_path_l for tok in ("outlet", "till erbjudandet", "rea", "sale")):
        # Keep sale items if they have a real product photo; mark for ranking demotion.
        tags["outlet"] = True

    return CatalogImportItem(
        external_id=f"{host}:{product_id}",
        name=product.get("name"),
        brand=brand,
        price=_parse_price(product.get("price")),
        currency=(product.get("currency") or "SEK"),
        gender_target=gender,
        in_stock=_in_stock(product),
        sizes=_variant_sizes(product),
        product_url=product.get("product_url"),
        image_url=image_url,
        tags=tags,
    )


def _resolve_sites(
    body: CatalogImportRequest | None,
) -> list[tuple[str, str | None]]:
    """Return (host, prefix) pairs for this import."""
    settings = get_settings()
    if body and body.hosts:
        # Body hosts override env list; shared body.prefix applies to all
        return [(h.strip(), body.prefix) for h in body.hosts if h and h.strip()]
    sites = list(settings.catalog_site_list)
    if body and body.prefix is not None:
        # Override prefix for all configured sites when body.prefix is set
        return [(host, body.prefix) for host, _ in sites]
    return sites


async def _fetch_legacy_json_url() -> list[CatalogImportItem]:
    """Deprecated CATALOG_SOURCE_URL flat JSON array fallback."""
    settings = get_settings()
    url = (settings.catalog_source_url or "").strip()
    if not url or "your-catalog-source" in url:
        return []
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
        if not isinstance(data, list):
            logger.warning("Catalog source did not return a JSON array")
            return []
        return [CatalogImportItem.model_validate(x) for x in data]
    except Exception as exc:
        logger.warning("Catalog source fetch failed: %s", exc)
        return []


async def _fetch_products_api_items(
    body: CatalogImportRequest | None,
) -> tuple[list[CatalogImportItem], int, int]:
    """Pull all configured sites from Products API. Returns (items, ok, failed)."""
    settings = get_settings()
    if not (settings.products_api_base_url or "").strip():
        return [], 0, 0

    sites = _resolve_sites(body)
    if not sites:
        return [], 0, 0

    category = body.category if body else None
    category_id = body.category_id if body else None
    items: list[CatalogImportItem] = []
    sites_ok = 0
    sites_failed = 0

    page_size = products_api.DEFAULT_PAGE_SIZE
    for host, prefix in sites:
        count_before = len(items)
        try:
            offset = 0
            while True:
                page = await products_api.fetch_products_page(
                    host,
                    prefix=prefix,
                    category=category,
                    category_id=category_id,
                    limit=page_size,
                    offset=offset,
                )
                page_products = page.get("products") or []
                if not isinstance(page_products, list):
                    raise ValueError("products field is not a list")
                for product in page_products:
                    if isinstance(product, dict):
                        mapped = map_product_to_import_item(
                            product, host=host, prefix=prefix
                        )
                        if mapped is not None:
                            items.append(mapped)
                if len(page_products) < page_size:
                    break
                offset += page_size
        except Exception:
            logger.exception("Skipping site after Products API error host=%s", host)
            sites_failed += 1
            continue

        sites_ok += 1
        logger.info(
            "Products API imported host=%s prefix=%s count=%s",
            host,
            prefix,
            len(items) - count_before,
        )

    return items, sites_ok, sites_failed


async def import_catalog(
    session: AsyncSession,
    body: CatalogImportRequest | None = None,
) -> CatalogImportResult:
    """
    Admin import: Products API (paginated multi-site) → upsert catalog_items.
    Manual body.items[] used when Products API returns nothing / as override-only.
    """
    sites_ok = 0
    sites_failed = 0
    items: list[CatalogImportItem] = []
    source: str = "empty"

    # Manual-only path: items provided and no host scoping / prefer body when
    # caller sends items without asking for a live Products pull via hosts/env.
    manual_only = bool(body and body.items and body.hosts is None and not body.category)

    if not manual_only:
        items, sites_ok, sites_failed = await _fetch_products_api_items(body)
        if items:
            source = "products_api"

    if not items:
        legacy = await _fetch_legacy_json_url()
        if legacy:
            items = legacy
            source = "url"

    if not items and body and body.items:
        items = body.items
        source = "body"

    if not items:
        return CatalogImportResult(
            upserted=0,
            created=0,
            updated=0,
            tagging_queued=0,
            source="empty",
            sites_ok=sites_ok,
            sites_failed=sites_failed,
        )

    created = 0
    updated = 0
    tagging_queued = 0
    for raw in items:
        fields: dict[str, Any] = {
            "name": raw.name,
            "brand": raw.brand,
            "price": raw.price,
            "currency": raw.currency or "SEK",
            "gender_target": raw.gender_target,
            "in_stock": raw.in_stock,
            "sizes": raw.sizes or [],
            "product_url": raw.product_url,
            "image_url": raw.image_url,
        }
        if raw.popularity is not None:
            fields["popularity"] = raw.popularity
        if raw.tags:
            fields["tags"] = raw.tags
            fields["category"] = raw.tags.get("category")
            fields["subcategory"] = raw.tags.get("subcategory")
            fields["primary_color"] = raw.tags.get("primary_color")
            fields["formality"] = raw.tags.get("formality")
            fields["seasons"] = raw.tags.get("seasons")
            fields["occasions"] = raw.tags.get("occasions")

        if raw.size_chart:
            chart_out = await register_size_chart(
                session,
                SizeChartIn(
                    sizeapi_category=f"cat-{_chart_hash(raw.size_chart)}",
                    chart=raw.size_chart,
                    source="catalog",
                    confidence=float(raw.size_chart.get("confidence") or 0.8),
                ),
            )
            fields["size_chart_id"] = chart_out.id

        item, was_created = await repo.upsert_item(
            session, external_id=raw.external_id, fields=fields
        )
        if was_created:
            created += 1
            await enqueue_job(
                session,
                kind=JobKind.CATALOG_TAG,
                user_id=None,
                payload={
                    "catalog_item_id": str(item.id),
                    "image_url": item.image_url,
                    "external_id": item.external_id,
                },
            )
            tagging_queued += 1
        else:
            updated += 1

    return CatalogImportResult(
        upserted=created + updated,
        created=created,
        updated=updated,
        tagging_queued=tagging_queued,
        source=source,  # type: ignore[arg-type]
        sites_ok=sites_ok,
        sites_failed=sites_failed,
    )


async def resolve_size_chart_id(
    session: AsyncSession, item_id: UUID
) -> SizeChart | None:
    item = await repo.get_item(session, item_id)
    if item is None or item.size_chart_id is None:
        return None
    return await repo.get_size_chart(session, item.size_chart_id)


async def list_in_stock(
    session: AsyncSession,
    *,
    gender_targets: list[str] | None = None,
    exclude_ids: set[UUID] | None = None,
    limit: int = 500,
) -> list[CatalogItem]:
    return await repo.list_in_stock(
        session,
        gender_targets=gender_targets,
        exclude_ids=exclude_ids,
        limit=limit,
    )


async def list_by_ids(session: AsyncSession, ids: list[UUID]) -> list[CatalogItem]:
    return await repo.list_by_ids(session, ids)


async def nearest_by_embedding(
    session: AsyncSession,
    vector: list[float],
    *,
    gender_targets: list[str] | None = None,
    exclude_ids: set[UUID] | None = None,
    limit: int = 250,
) -> list[tuple[CatalogItem, float]]:
    return await repo.nearest_by_embedding(
        session,
        vector,
        gender_targets=gender_targets,
        exclude_ids=exclude_ids,
        limit=limit,
    )
