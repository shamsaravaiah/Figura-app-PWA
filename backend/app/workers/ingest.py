"""Ingest worker — scrape product pages, extract, size-guide, image pipeline."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlparse
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import blob, sse
from app.core.db import SessionLocal
from app.core.ids import new_id
from app.core.jobs import get_job, set_job_status
from app.core.providers import openai_client
from app.core.types import JobStatus
from app.modules.catalog import service as catalog_service
from app.modules.catalog.schemas import SizeChartIn
from app.modules.ingest import repo as ingest_repo
from app.modules.ingest.ssrf import MAX_PAGE_BYTES, MAX_REDIRECTS, assert_safe_url
from app.modules.media import service as media_service

logger = logging.getLogger(__name__)

SIZE_GUIDE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "source_url": {"type": "string"},
        "size_system": {"type": "string"},
        "measurement_basis": {"type": "string"},
        "unit_original": {"type": "string"},
        "garment_category": {"type": "string"},
        "chart": {"type": "object"},
        "unmapped_rows": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number"},
        "warnings": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["chart", "confidence"],
}

PRODUCT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "brand": {"type": "string"},
        "price": {"type": "number"},
        "currency": {"type": "string"},
        "description": {"type": "string"},
        "sizes": {"type": "array", "items": {"type": "string"}},
        "images": {"type": "array", "items": {"type": "string"}},
        "materials": {"type": "string"},
        "colour_variants": {"type": "array", "items": {"type": "string"}},
    },
}


async def handle_ingest_message(message: dict[str, Any]) -> None:
    """Entry point for queue consumer.

    Queue messages carry ``{job_id, kind, user_id}`` (and optionally ``payload``).
    Resolve ``ingest_job_id`` from the core Job row when it is not on the wire.
    """
    core_job_id = message.get("job_id")
    ingest_job_id = message.get("ingest_job_id") or (message.get("payload") or {}).get(
        "ingest_job_id"
    )

    async with SessionLocal() as session:
        try:
            if not ingest_job_id and core_job_id:
                core = await get_job(session, UUID(str(core_job_id)))
                if core is None:
                    logger.error("ingest core job %s not found", core_job_id)
                    return
                payload = core.payload or {}
                ingest_job_id = payload.get("ingest_job_id")

            if not ingest_job_id:
                logger.error("ingest message missing ingest_job_id: %s", message)
                if core_job_id:
                    core = await get_job(session, UUID(str(core_job_id)))
                    if core is not None:
                        await set_job_status(
                            session, core, JobStatus.FAILED, error="missing_ingest_job_id"
                        )
                        await session.commit()
                return

            await run_ingest_job(
                session,
                ingest_job_id=UUID(str(ingest_job_id)),
                core_job_id=UUID(str(core_job_id)) if core_job_id else None,
            )
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def run_ingest_job(
    session: AsyncSession,
    *,
    ingest_job_id: UUID,
    core_job_id: UUID | None = None,
) -> None:
    job = await ingest_repo.get_ingest_job(session, ingest_job_id)
    if job is None:
        logger.error("Ingest job %s not found", ingest_job_id)
        return

    await ingest_repo.update_ingest_job(session, job, status="running")
    if core_job_id:
        core = await get_job(session, core_job_id)
        if core:
            await set_job_status(session, core, JobStatus.RUNNING, progress=5)

    url = job.canonical_url or job.url
    link_id = job.link_item_id
    try:
        assert_safe_url(url)
        html, final_url = await _fetch_page(url)
        product = await _extract_product(html, final_url)
        # Size-guide enrichment is optional — never fail the garment import on it.
        chart = None
        try:
            size_guide_raw = await _extract_size_guide_text(html, final_url)
            chart = await _standardize_size_guide(size_guide_raw, final_url, product)
        except Exception:
            logger.exception("size guide enrichment failed for %s", url)

        size_chart_id = None
        if (
            isinstance(chart, dict)
            and float(chart.get("confidence") or 0) >= 0.6
            and chart.get("chart")
        ):
            try:
                h = hashlib.sha1(
                    json.dumps(chart.get("chart"), sort_keys=True, default=str).encode()
                ).hexdigest()
                registered = await catalog_service.register_size_chart(
                    session,
                    SizeChartIn(
                        sizeapi_category=f"lnk-{h}",
                        chart=chart,
                        source="link",
                        confidence=float(chart.get("confidence") or 0),
                    ),
                )
                size_chart_id = registered.id
            except Exception:
                logger.exception("size chart register failed for %s", url)

        image_url = _pick_best_image(product.get("images") or [])
        image_asset_id = None
        if image_url:
            try:
                image_asset_id = await _download_and_store_image(
                    session, user_id=job.user_id, image_url=image_url
                )
                await _enqueue_or_run_tagging(
                    session,
                    user_id=job.user_id,
                    link_item_id=link_id,
                    image_asset_id=image_asset_id,
                )
            except Exception:
                # Blob/Azurite outages must not block paste-link import — keep remote image URLs.
                logger.exception("image store/tagging skipped for %s", image_url)

        from app.modules.bff.mappers import (
            infer_category_from_text,
            role_from_tags_and_category,
        )

        inferred_category = infer_category_from_text(
            product.get("name"),
            product.get("description"),
            product.get("brand"),
        )
        inferred_tags: dict[str, Any] = {
            "category": inferred_category,
            "role": role_from_tags_and_category(
                tags={"category": inferred_category} if inferred_category else {},
                category=inferred_category,
                name=product.get("name"),
            ),
            "source": "ingest",
        }
        if product.get("materials"):
            inferred_tags["materials"] = product.get("materials")
        colour_variants = product.get("colour_variants") or []
        if colour_variants:
            inferred_tags["primary_color"] = colour_variants[0]

        fields: dict[str, Any] = {
            "retailer": urlparse(final_url).hostname,
            "name": product.get("name"),
            "brand": product.get("brand"),
            "price": product.get("price"),
            "currency": product.get("currency") or "SEK",
            "sizes": product.get("sizes") or [],
            "images": product.get("images") or [],
            "description": product.get("description"),
            "materials": product.get("materials"),
            "colour_variants": colour_variants,
            "image_asset_id": image_asset_id,
            "size_chart_id": size_chart_id,
            "tags": inferred_tags,
            "status": "ready",
            "fetched_at": datetime.now(timezone.utc),
        }
        if link_id:
            link = await ingest_repo.get_link_item(session, link_id)
            if link:
                await ingest_repo.update_link_item(session, link, fields)
        else:
            link = await ingest_repo.create_link_item(
                session, canonical_url=final_url, status="ready"
            )
            await ingest_repo.update_link_item(session, link, fields)
            link_id = link.id
            await ingest_repo.update_ingest_job(session, job, link_item_id=link_id)

        await ingest_repo.upsert_recently_viewed(
            session,
            user_id=job.user_id,
            garment_source="link",
            garment_id=link_id,
        )
        await ingest_repo.update_ingest_job(session, job, status="succeeded")
        if core_job_id:
            core = await get_job(session, core_job_id)
            if core:
                await set_job_status(
                    session,
                    core,
                    JobStatus.SUCCEEDED,
                    progress=100,
                    result={"link_item_id": str(link_id)},
                )

        await sse.publish_event(
            job.user_id,
            "ingest.ready",
            {
                "ingest_job_id": str(job.id),
                "link_item_id": str(link_id),
                "status": "ready",
            },
        )
    except Exception as exc:
        logger.exception("Ingest job %s failed", ingest_job_id)
        error_code = _classify_error(exc)
        await ingest_repo.update_ingest_job(
            session,
            job,
            status="failed",
            error_code=error_code,
            error_message=str(exc)[:500],
        )
        if link_id:
            link = await ingest_repo.get_link_item(session, link_id)
            if link:
                await ingest_repo.update_link_item(session, link, {"status": "failed"})
        if core_job_id:
            core = await get_job(session, core_job_id)
            if core:
                await set_job_status(
                    session,
                    core,
                    JobStatus.FAILED,
                    error=str(exc)[:500],
                )
        await sse.publish_event(
            job.user_id,
            "ingest.ready",
            {
                "ingest_job_id": str(job.id),
                "status": "failed",
                "error_code": error_code,
            },
        )


def _classify_error(exc: Exception) -> str:
    msg = str(exc).lower()
    if "429" in msg or "too many requests" in msg or "rate limit" in msg:
        return "rate_limited"
    if "403" in msg or "captcha" in msg or "blocked" in msg:
        return "site_blocked"
    if "ssrf" in msg:
        return "ssrf_blocked"
    if "timeout" in msg:
        return "timeout"
    if "404" in msg:
        return "fetch_failed"
    return "ingest_failed"


def _html_looks_productish(html: str) -> bool:
    low = html.lower()
    return (
        len(html) > 800
        and (
            "application/ld+json" in low
            or "og:title" in low
            or "og:image" in low
            or '"@type":"product"' in low
            or '"@type": "product"' in low
            or "itemprop=\"product\"" in low
            or "product" in low
        )
    )


async def _fetch_page(url: str) -> tuple[str, str]:
    """httpx first (fast, scales); Playwright only when the page needs JS."""
    httpx_err: Exception | None = None
    try:
        html, final = await _fetch_httpx(url)
        if _html_looks_productish(html):
            return html, final
        logger.info("httpx HTML weak for product signals; trying Playwright")
    except Exception as exc:
        httpx_err = exc
        logger.warning("httpx scrape failed (%s); trying Playwright", exc)
    try:
        return await _fetch_playwright(url)
    except Exception as exc:
        if httpx_err is not None:
            raise RuntimeError(f"fetch failed (httpx: {httpx_err}; playwright: {exc})") from exc
        raise


async def _fetch_playwright(url: str) -> tuple[str, str]:
    from playwright.async_api import async_playwright

    assert_safe_url(url)
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            context = await browser.new_context(
                locale="sv-SE",
                viewport={"width": 1280, "height": 800},
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
            )
            page = await context.new_page()
            resp = await page.goto(url, wait_until="networkidle", timeout=20_000)
            if resp and resp.status == 403:
                raise RuntimeError("403 Forbidden — site_blocked")
            if resp and resp.status == 429:
                raise RuntimeError("429 Too Many Requests — rate_limited")
            # Try opening size guide modals
            for selector in (
                "text=/size guide/i",
                "text=/storleksguide/i",
                "[data-testid*='size-guide']",
                "a[href*='size-guide']",
                "button:has-text('Size')",
            ):
                try:
                    loc = page.locator(selector).first
                    if await loc.count() > 0:
                        await loc.click(timeout=1500)
                        await page.wait_for_timeout(500)
                except Exception:
                    pass
            html = await page.content()
            final_url = page.url
            await context.close()
        finally:
            await browser.close()
    if len(html.encode()) > MAX_PAGE_BYTES:
        raise RuntimeError("Page exceeds max size")
    return html, final_url


async def _fetch_httpx(url: str) -> tuple[str, str]:
    assert_safe_url(url)
    async with httpx.AsyncClient(
        timeout=20.0,
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        headers={
            # Browser-like headers — many fashion CDNs block obvious bots.
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "sv-SE,sv;q=0.9,en-US;q=0.8,en;q=0.7",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Upgrade-Insecure-Requests": "1",
        },
    ) as client:
        resp = await client.get(url)
        if resp.status_code == 403:
            raise RuntimeError("403 Forbidden — site_blocked")
        if resp.status_code == 429:
            raise RuntimeError("429 Too Many Requests — rate_limited")
        resp.raise_for_status()
        final = str(resp.url)
        assert_safe_url(final)
        content = resp.content
        if len(content) > MAX_PAGE_BYTES:
            raise RuntimeError("Page exceeds max size")
        return content.decode(resp.encoding or "utf-8", errors="replace"), final


async def _extract_product(html: str, url: str) -> dict[str, Any]:
    merged: dict[str, Any] = {"images": [], "sizes": []}

    # a) JSON-LD via extruct
    try:
        import extruct

        data = extruct.extract(
            html,
            base_url=url,
            syntaxes=["json-ld", "opengraph", "microdata"],
        )
        for block in data.get("json-ld") or []:
            items = block if isinstance(block, list) else [block]
            for item in items:
                graph = item.get("@graph") if isinstance(item, dict) else None
                candidates = graph if isinstance(graph, list) else [item]
                for c in candidates:
                    if not isinstance(c, dict):
                        continue
                    t = c.get("@type")
                    types = t if isinstance(t, list) else [t]
                    if any(x in {"Product", "ProductGroup"} for x in types if x):
                        _merge_jsonld_product(merged, c, url)
    except Exception as exc:
        logger.debug("extruct unavailable/failed: %s", exc)
        _merge_regex_jsonld(merged, html, url)

    # b) OpenGraph / meta
    _merge_og(merged, html, url)

    # c) Shopify shortcut
    shopify = await _try_shopify_json(url)
    if shopify:
        for k, v in shopify.items():
            if v and not merged.get(k):
                merged[k] = v
            elif k == "images" and v:
                merged["images"] = list(dict.fromkeys((merged.get("images") or []) + v))
            elif k == "sizes" and v:
                merged["sizes"] = list(dict.fromkeys((merged.get("sizes") or []) + v))

    # d) Dedicated price scrape when JSON-LD/Shopify missed it
    if merged.get("price") is None:
        _merge_price_hints(merged, html)

    # e) LLM fallback if sparse (name/images) OR price still missing
    if not merged.get("name") or not merged.get("images") or merged.get("price") is None:
        text = _visible_text_stub(html)[:6000]
        llm = await openai_client.chat_json(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Extract fashion product fields as JSON. "
                        "Include numeric price and currency when visible. "
                        "Use absolute image URLs when possible."
                    ),
                },
                {
                    "role": "user",
                    "content": f"URL: {url}\n\nPage text:\n{text}\n\nImage candidates:\n"
                    + "\n".join((merged.get("images") or [])[:10]),
                },
            ],
            schema=PRODUCT_SCHEMA,
            mini=True,
        )
        for k, v in (llm or {}).items():
            if v and not merged.get(k):
                merged[k] = v
            elif k in {"images", "sizes"} and v:
                merged[k] = list(dict.fromkeys((merged.get(k) or []) + list(v)))

    # Absolutize images
    images = []
    for img in merged.get("images") or []:
        if isinstance(img, str) and img:
            images.append(urljoin(url, img))
    merged["images"] = list(dict.fromkeys(images))
    return merged


def _merge_price_hints(merged: dict[str, Any], html: str) -> None:
    """Pull price from meta tags / microdata / common price patterns."""
    if merged.get("price") is not None:
        return

    def meta(prop: str) -> str | None:
        m = re.search(
            rf'<meta[^>]+(?:property|name|itemprop)=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']+)',
            html,
            re.I,
        )
        if not m:
            m = re.search(
                rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name|itemprop)=["\']{re.escape(prop)}["\']',
                html,
                re.I,
            )
        return m.group(1) if m else None

    for prop in (
        "product:price:amount",
        "og:price:amount",
        "twitter:data1",
        "price",
    ):
        raw = meta(prop)
        if not raw:
            continue
        try:
            # Strip currency symbols / whitespace
            cleaned = re.sub(r"[^\d.,]", "", raw).replace(",", ".")
            if cleaned.count(".") > 1:
                cleaned = cleaned.replace(".", "", cleaned.count(".") - 1)
            merged["price"] = float(cleaned)
            break
        except (TypeError, ValueError):
            continue

    if not merged.get("currency"):
        cur = meta("product:price:currency") or meta("og:price:currency")
        if cur:
            merged["currency"] = cur.strip().upper()[:3]

    if merged.get("price") is not None:
        return

    # itemprop="price" content or text
    m = re.search(
        r'itemprop=["\']price["\'][^>]*content=["\']([^"\']+)',
        html,
        re.I,
    ) or re.search(
        r'content=["\']([^"\']+)["\'][^>]*itemprop=["\']price["\']',
        html,
        re.I,
    )
    if m:
        try:
            cleaned = re.sub(r"[^\d.,]", "", m.group(1)).replace(",", ".")
            merged["price"] = float(cleaned)
            return
        except (TypeError, ValueError):
            pass

    # Common data attributes
    m = re.search(
        r'data-price=["\'](\d+(?:[.,]\d+)?)["\']',
        html,
        re.I,
    ) or re.search(
        r'"price"\s*:\s*"?(?P<p>\d+(?:[.,]\d+)?)"?',
        html,
    )
    if m:
        try:
            raw = m.group(1) if m.lastindex else m.group("p")
            merged["price"] = float(str(raw).replace(",", "."))
        except (TypeError, ValueError, IndexError):
            pass


def _merge_jsonld_product(merged: dict[str, Any], c: dict[str, Any], base: str) -> None:
    if c.get("name") and not merged.get("name"):
        merged["name"] = c["name"]
    brand = c.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    if brand and not merged.get("brand"):
        merged["brand"] = brand
    offers = c.get("offers")
    if isinstance(offers, list) and offers:
        offers = offers[0]
    if isinstance(offers, dict):
        if offers.get("price") is not None and merged.get("price") is None:
            try:
                merged["price"] = float(offers["price"])
            except (TypeError, ValueError):
                pass
        if offers.get("priceCurrency") and not merged.get("currency"):
            merged["currency"] = offers["priceCurrency"]
    imgs = c.get("image")
    if isinstance(imgs, str):
        imgs = [imgs]
    if isinstance(imgs, list):
        merged["images"] = list(dict.fromkeys((merged.get("images") or []) + imgs))
    if c.get("description") and not merged.get("description"):
        merged["description"] = c["description"]
    sizes = c.get("size") or c.get("sizes")
    if isinstance(sizes, str):
        sizes = [sizes]
    if isinstance(sizes, list):
        merged["sizes"] = list(dict.fromkeys((merged.get("sizes") or []) + [str(s) for s in sizes]))


def _merge_regex_jsonld(merged: dict[str, Any], html: str, base: str) -> None:
    for match in re.finditer(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.I | re.S,
    ):
        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") in {"Product", "ProductGroup"}:
                _merge_jsonld_product(merged, item, base)


def _merge_og(merged: dict[str, Any], html: str, base: str) -> None:
    def meta(prop: str) -> str | None:
        m = re.search(
            rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']+)',
            html,
            re.I,
        )
        if not m:
            m = re.search(
                rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{re.escape(prop)}["\']',
                html,
                re.I,
            )
        return m.group(1) if m else None

    if not merged.get("name"):
        merged["name"] = meta("og:title") or meta("twitter:title")
    if not merged.get("description"):
        merged["description"] = meta("og:description")
    img = meta("og:image") or meta("twitter:image")
    if img:
        merged["images"] = list(dict.fromkeys((merged.get("images") or []) + [urljoin(base, img)]))
    # try selectolax for more images
    try:
        from selectolax.parser import HTMLParser

        tree = HTMLParser(html)
        for node in tree.css("img[src]"):
            src = node.attributes.get("src")
            if src and ("product" in src.lower() or "cdn" in src.lower()):
                merged["images"] = list(
                    dict.fromkeys((merged.get("images") or []) + [urljoin(base, src)])
                )
    except Exception:
        pass


async def _try_shopify_json(url: str) -> dict[str, Any] | None:
    parsed = urlparse(url)
    if "/products/" not in parsed.path:
        return None
    handle_path = parsed.path.rstrip("/")
    if not handle_path.endswith(".json"):
        json_url = f"{parsed.scheme}://{parsed.netloc}{handle_path}.json"
    else:
        json_url = url
    try:
        assert_safe_url(json_url)
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            resp = await client.get(json_url)
            if resp.status_code != 200:
                return None
            data = resp.json().get("product") or {}
        images = [img.get("src") for img in (data.get("images") or []) if img.get("src")]
        sizes = [
            v.get("title") or v.get("option1")
            for v in (data.get("variants") or [])
            if v.get("available", True)
        ]
        price = None
        currency = None
        variants = data.get("variants") or []
        if variants:
            try:
                price = float(variants[0].get("price"))
            except (TypeError, ValueError):
                pass
        return {
            "name": data.get("title"),
            "brand": data.get("vendor"),
            "description": data.get("body_html"),
            "images": images,
            "sizes": [s for s in sizes if s],
            "price": price,
            "currency": currency or "SEK",
            "materials": None,
        }
    except Exception:
        return None


def _visible_text_stub(html: str) -> str:
    try:
        from selectolax.parser import HTMLParser

        tree = HTMLParser(html)
        for tag in tree.css("script,style,noscript"):
            tag.decompose()
        return tree.body.text(separator=" ") if tree.body else tree.text()
    except Exception:
        return re.sub(r"<[^>]+>", " ", html)


async def _extract_size_guide_text(html: str, url: str) -> str:
    chunks: list[str] = []
    # tables
    for m in re.finditer(r"<table[\s\S]*?</table>", html, re.I):
        text = re.sub(r"<[^>]+>", " ", m.group(0))
        if re.search(r"\b(chest|bust|waist|hip|size|cm|inch)\b", text, re.I):
            chunks.append(text[:4000])
    # size guide sections
    for m in re.finditer(
        r"(size\s*guide|storleksguide)([\s\S]{0,3000})", html, re.I
    ):
        chunks.append(re.sub(r"<[^>]+>", " ", m.group(0))[:3000])
    if not chunks:
        chunks.append(_visible_text_stub(html)[:3000])
    return "\n---\n".join(chunks)[:8000]


async def _standardize_size_guide(
    raw_text: str,
    url: str,
    product: dict[str, Any],
) -> dict[str, Any] | None:
    if not raw_text.strip():
        return None
    result = await openai_client.chat_json(
        messages=[
            {
                "role": "system",
                "content": (
                    "Standardise this size guide into Figura Size API chart JSON. "
                    "Convert to cm girths. Only use allowed measurement keys; "
                    "put others in unmapped_rows."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Product: {product.get('name')} by {product.get('brand')}\n"
                    f"URL: {url}\n\nSize guide content:\n{raw_text}"
                ),
            },
        ],
        schema=SIZE_GUIDE_SCHEMA,
        mini=False,
    )
    if not result:
        return None
    # Stub / model quirks can return a list — normalize to a dict chart payload.
    if isinstance(result, list):
        result = next((x for x in result if isinstance(x, dict)), None) or {}
    if not isinstance(result, dict):
        return None
    result.setdefault("source_url", url)
    # Validate + one retry on bad ranges
    errors = _validate_chart(result.get("chart") or {})
    if errors:
        fixed = await openai_client.chat_json(
            messages=[
                {
                    "role": "system",
                    "content": "Fix the size chart JSON. Address the validation errors.",
                },
                {
                    "role": "user",
                    "content": f"Errors: {errors}\nPrevious: {json.dumps(result)}",
                },
            ],
            schema=SIZE_GUIDE_SCHEMA,
        )
        if isinstance(fixed, list):
            fixed = next((x for x in fixed if isinstance(x, dict)), None)
        if isinstance(fixed, dict):
            result = fixed
            result.setdefault("source_url", url)
    return result if isinstance(result, dict) else None


def _validate_chart(chart: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for size, measures in chart.items():
        if not isinstance(measures, dict):
            errors.append(f"{size}: not an object")
            continue
        for key, val in measures.items():
            if isinstance(val, list) and len(val) == 2:
                lo, hi = val
                try:
                    if float(lo) > float(hi):
                        errors.append(f"{size}.{key}: low > high")
                    if "chest" in key and float(lo) < 50:
                        errors.append(f"{size}.{key}: implausible chest < 50")
                except (TypeError, ValueError):
                    errors.append(f"{size}.{key}: non-numeric")
    return errors


def _pick_best_image(images: list[str]) -> str | None:
    if not images:
        return None
    # Prefer larger-looking CDN assets / product shots over lifestyle keywords
    scored: list[tuple[int, str]] = []
    for img in images:
        score = 0
        low = img.lower()
        if any(x in low for x in ("product", "detail", "flat", "pack")):
            score += 3
        if any(x in low for x in ("lifestyle", "model", "lookbook", "campaign")):
            score -= 2
        if any(x in low for x in ("large", "zoom", "2000", "1500", "master")):
            score += 2
        scored.append((score, img))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1]


async def _download_and_store_image(
    session: AsyncSession,
    *,
    user_id: UUID,
    image_url: str,
) -> UUID | None:
    try:
        assert_safe_url(image_url)
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(image_url)
            resp.raise_for_status()
            data = resp.content
            content_type = resp.headers.get("content-type", "image/jpeg")
        if len(data) > MAX_PAGE_BYTES:
            return None
        asset_id = new_id()
        path = blob.blob_path(user_id, asset_id, "original.webp")
        await blob.ensure_containers()
        await blob.upload_bytes("garments", path, data, content_type=content_type)
        sha = hashlib.sha256(data).hexdigest()
        await media_service.register_internal_asset(
            session,
            owner_id=user_id,
            kind="garment",
            container="garments",
            blob_path=path,
            content_type=content_type,
            sha256=sha,
            asset_id=asset_id,
        )
        return asset_id
    except Exception as exc:
        logger.warning("Image download failed: %s", exc)
        return None


async def _enqueue_or_run_tagging(
    session: AsyncSession,
    *,
    user_id: UUID,
    link_item_id: UUID | None,
    image_asset_id: UUID,
) -> None:
    """Enqueue tagging job, or call tagging stages inline if worker helper exists."""
    from app.core.jobs import enqueue_job
    from app.core.types import JobKind

    # Prefer dedicated tagging worker stages if present
    try:
        from app.workers import tagging as tagging_worker

        if hasattr(tagging_worker, "run_stages_for_asset"):
            tags = await tagging_worker.run_stages_for_asset(
                session, user_id=user_id, asset_id=image_asset_id
            )
            if link_item_id and tags:
                link = await ingest_repo.get_link_item(session, link_item_id)
                if link:
                    await ingest_repo.update_link_item(
                        session,
                        link,
                        {
                            "tags": tags if isinstance(tags, dict) else getattr(tags, "model_dump", lambda: tags)(),
                            "status": "ready",
                        },
                    )
            return
    except Exception as exc:
        logger.debug("Inline tagging unavailable: %s", exc)

    await enqueue_job(
        session,
        kind=JobKind.TAGGING,
        user_id=user_id,
        payload={
            "source": "link",
            "link_item_id": str(link_item_id) if link_item_id else None,
            "image_asset_id": str(image_asset_id),
        },
    )
