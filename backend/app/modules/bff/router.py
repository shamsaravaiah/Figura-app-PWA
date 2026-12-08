"""figura-web /api contract implemented on top of Figura /v1 services."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Annotated, Any
from urllib.parse import urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.db import get_db
from app.core.errors import AppError, NotFound
from app.core.providers.size_api import SizeApiError
from app.core.ids import new_id
from app.modules.bff import state as bff_state
from app.core.config import get_settings
from app.modules.bff.auth_swa import (
    create_swa_session_token,
    require_user,
    set_swa_cookies,
    user_from_request,
)
from app.modules.bff.mappers import (
    facets_from_products,
    product_from_item,
    product_from_link,
    role_from_tags_and_category,
    slot_from_role,
)
from app.modules.catalog import repo as catalog_repo
from app.modules.catalog.models import CatalogItem
from app.modules.consent import service as consent_service
from app.modules.identity import repo as identity_repo
from app.modules.identity import service as identity_service
from app.modules.ingest import service as ingest_service
from app.modules.media import service as media_service
from app.modules.media.schemas import MediaUploadRequest
from app.modules.outfits import service as outfits_service
from app.modules.outfits.schemas import OutfitCreate, OutfitItemIn, OutfitPatch
from app.modules.profile import service as profile_service
from app.modules.profile.schemas import ProfilePatch
from app.modules.sizing import service as sizing_service
from app.modules.sizing.fit_logic import SizeOutcome, fit_payload
from app.modules.stylist import service as stylist_service
from app.modules.stylist.schemas import ConversationCreate
from app.modules.tryon import service as tryon_service
from app.modules.tryon.schemas import PersonPhotoCreate, TryOnSessionCreate
from app.modules.wardrobe import service as wardrobe_service
from app.modules.wardrobe.schemas import WardrobeItemCreate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["web-bff"])

RATES = {"SEK": 1, "INR": 0.125, "EUR": 11.5, "USD": 10.5, "GBP": 13.4, "NOK": 0.98, "DKK": 1.54}


def _err(status: int, message: str, code: str = "http", **extra: Any) -> JSONResponse:
    return JSONResponse(status_code=status, content={"message": message, "code": code, **extra})


async def _sizes_for_tryon(
    session: AsyncSession,
    user_id: UUID,
    garment_refs: list[Any] | None,
) -> dict[str, Any]:
    """Map try-on garment refs → { externalProductId: { recommended, confidence } }.

    Only products the size API gave a size for are included (issue #5)."""
    sizes: dict[str, Any] = {}
    sized: list[sizing_service.SizedProduct] = []
    external: dict[UUID, str] = {}
    for ref in garment_refs or []:
        item_id: UUID | None = None
        if isinstance(ref, dict):
            raw = ref.get("id")
            try:
                item_id = UUID(str(raw)) if raw else None
            except Exception:
                item_id = None
        elif isinstance(ref, str) and ":" in ref:
            try:
                item_id = UUID(ref.split(":", 1)[1])
            except Exception:
                item_id = None
        if item_id is None:
            continue
        item = await catalog_repo.get_item(session, item_id)
        if item is None or not item.external_id:
            continue
        product = await sizing_service.sized_product(session, item.id)
        if product is not None:
            sized.append(product)
            external[item.id] = str(item.external_id)
    outcomes = await sizing_service.recommend_many(session, user_id, sized) if sized else {}
    for pid, outcome in outcomes.items():
        if outcome.size is not None:
            sizes[external[pid]] = {"recommended": outcome.size, "confidence": outcome.confidence}
    return sizes


_IMPORT_ERROR_COPY = {
    "site_blocked": "This store blocked automated reads. Try another link or add the garment with a photo.",
    "rate_limited": "This store is rate-limiting us right now. Wait a minute and try again, or add the garment with a photo.",
    "invalid_url": "That doesn’t look like a product link we can open.",
    "ssrf_blocked": "That URL can’t be fetched for safety reasons.",
    "timeout": "The store took too long to respond. Try again in a moment.",
    "fetch_failed": "We couldn’t read this product page. Try again or use a different link.",
    "ingest_failed": "We couldn’t import this product. Try another link or add it with a photo.",
    "dns_failed": "We couldn’t reach that store. Check the link and try again.",
}


def _import_user_message(code: str | None, fallback: str = "We couldn’t read this product page.") -> str:
    """Never leak raw httpx / stack text to the client."""
    if code and code in _IMPORT_ERROR_COPY:
        return _IMPORT_ERROR_COPY[code]
    return fallback


async def _await_ingest_job(
    session: AsyncSession,
    user_id: UUID,
    job_id: UUID,
    *,
    timeout_s: float = 50.0,
) -> Any:
    """Wait for the ingest worker; if the job stays queued, scrape inline.

    Paste-link import must work even when the worker is down or backlogged
    (hundreds of concurrent users). Inline run only steals still-queued jobs.
    """
    from app.modules.ingest import repo as ingest_repo
    from app.workers.ingest import run_ingest_job

    deadline = time.time() + timeout_s
    started = time.time()
    inline_tried = False
    while time.time() < deadline:
        job = await ingest_service.get_job(session, user_id, job_id)
        if job.status in {"succeeded", "failed"}:
            return job

        elapsed = time.time() - started
        # Give the worker a short head start, then do the crawl in-process.
        if not inline_tried and elapsed >= 1.2:
            orm = await ingest_repo.get_ingest_job(session, job_id)
            if orm is not None and orm.status == "queued":
                inline_tried = True
                try:
                    await run_ingest_job(
                        session,
                        ingest_job_id=job_id,
                        core_job_id=orm.core_job_id,
                    )
                    await session.commit()
                except Exception:
                    logger.exception("inline ingest failed for %s", job_id)
                    await session.rollback()
                else:
                    # Never rollback a finished crawl if only the read-back fails.
                    return await ingest_service.get_job(session, user_id, job_id)

        await session.commit()
        await asyncio.sleep(0.75)

    job = await ingest_service.get_job(session, user_id, job_id)
    if job.status not in {"succeeded", "failed"}:
        orm = await ingest_repo.get_ingest_job(session, job_id)
        if orm is not None and orm.status not in {"succeeded", "failed"}:
            await ingest_repo.update_ingest_job(
                session,
                orm,
                status="failed",
                error_code="timeout",
                error_message="Import timed out waiting for crawl",
            )
            await session.commit()
            return await ingest_service.get_job(session, user_id, job_id)
    return job


async def _link_to_catalog_product(
    session: AsyncSession,
    link: Any,
    *,
    url: str,
) -> dict[str, Any]:
    external_id = f"imp-{link.id}"
    product = product_from_link(link, external_id=external_id)
    product["url"] = url or product.get("url")
    link_tags = getattr(link, "tags", None) if isinstance(getattr(link, "tags", None), dict) else {}
    await catalog_repo.upsert_item(
        session,
        external_id=external_id,
        fields={
            "name": product.get("name"),
            "brand": product.get("brand"),
            "price": (product.get("price") or {}).get("amount"),
            "currency": (product.get("price") or {}).get("currency") or "SEK",
            "in_stock": True,
            "sizes": [s.get("label") for s in (product.get("sizes") or []) if s.get("label")],
            "product_url": product.get("url") or url,
            "image_url": (product.get("images") or [None])[0],
            "category": product.get("category"),
            "primary_color": (product.get("colors") or [{}])[0].get("name"),
            "tags": {
                **link_tags,
                "web_product": product,
                "imported": True,
                "category": product.get("category"),
                "role": product.get("role"),
            },
            "status": "ready",
            "popularity": 1.0,
        },
    )
    await session.commit()
    return product


async def _resolve_item(session: AsyncSession, product_id: str) -> CatalogItem | None:
    try:
        uid = UUID(product_id)
    except Exception:
        uid = None
    if uid is not None:
        item = await catalog_repo.get_item(session, uid)
        if item is not None:
            return item
    return await catalog_repo.get_by_external_id(session, product_id)


def _looks_like_outlet_placeholder(url: str | None) -> bool:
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


async def _list_products(session: AsyncSession, limit: int = 200) -> list[dict[str, Any]]:
    # Skip seed/mock + soft-hidden rows in SQL so high-popularity hidden seeds
    # don't starve the feed when we only fetch a page.
    from sqlalchemy import text as sql_text

    stmt = (
        select(CatalogItem)
        .where(
            sql_text("(tags->>'hidden') IS DISTINCT FROM 'true'")
        )
        .order_by(CatalogItem.popularity.desc(), CatalogItem.created_at.desc())
        .limit(min(max(limit * 2, limit), 500))
    )
    try:
        result = await session.execute(stmt)
        items = list(result.scalars().all())
    except Exception:
        # Older JSON shapes / dialects — fall back to Python filter with a larger page.
        logger.debug("catalog hidden SQL filter failed; falling back", exc_info=True)
        stmt = (
            select(CatalogItem)
            .order_by(CatalogItem.popularity.desc(), CatalogItem.created_at.desc())
            .limit(min(500, max(limit * 10, 200)))
        )
        result = await session.execute(stmt)
        items = list(result.scalars().all())
    out: list[dict[str, Any]] = []
    for i in items:
        tags = i.tags or {}
        if tags.get("hidden"):
            continue
        if _looks_like_outlet_placeholder(i.image_url):
            continue
        out.append(product_from_item(i))
        if len(out) >= limit:
            break
    return out


async def _ensure_tryon_consent(session: AsyncSession, user_id: UUID) -> None:
    for purpose in ("terms", "privacy", "tryon", "body_photo"):
        if not await consent_service.is_granted(session, user_id, purpose):
            await consent_service.record_action(
                session,
                user_id=user_id,
                purpose=purpose,
                action="granted",
                method="bff_auto",
            )


async def _require_or_guest(
    request: Request,
    session: AsyncSession,
) -> tuple[CurrentUser, str | None]:
    """Return authenticated user, or mint a guest SWA session token for try-on/photo."""
    user = await user_from_request(request)
    if user is not None:
        return user, None
    settings = get_settings()
    guest_email = f"guest-{new_id()}@figura.local"
    db_user = await identity_repo.create_user(
        session, email=guest_email, display_name="Guest"
    )
    await identity_repo.add_identity(
        session,
        user_id=db_user.id,
        provider="guest",
        provider_subject=str(db_user.id),
    )
    await _ensure_tryon_consent(session, db_user.id)
    uid = db_user.id
    role = db_user.role
    onboarding_state = db_user.onboarding_state
    user_email = db_user.email
    display = db_user.display_name
    token = create_swa_session_token(
        user_id=uid,
        role=role,
        onboarding_state=onboarding_state,
        provider="guest",
        email=user_email,
        display_name=display,
        settings=settings,
    )
    return CurrentUser(id=uid, role=role, onboarding_state=onboarding_state), token


# ------------------------------ Catalogue ------------------------------


@router.get("/products")
async def list_products(
    session: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    products = await _list_products(session, limit=limit)
    return {"items": products, "facets": facets_from_products(products)}


@router.get("/products/{product_id}")
async def get_product(
    product_id: str,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    item = await _resolve_item(session, product_id)
    if item is None:
        return _err(404, "Not found", code="not_found")
    return product_from_item(item)


@router.get("/me/recommendations")
async def recommendations(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    products = await _list_products(session, limit=40)
    return {"items": products[:16]}


@router.get("/rates")
async def rates() -> dict[str, Any]:
    return {"base": "SEK", "rates": RATES, "updatedAt": int(time.time() * 1000)}


# ------------------------------ Import ------------------------------


@router.post("/import/preview")
async def import_preview(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    url = (body or {}).get("url") or ""
    if not url:
        return _err(400, "url required", code="import_failed")
    try:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    except Exception:
        host = ""

    products = await _list_products(session, limit=200)
    # Exact URL / domain hits in catalog first (fast path).
    for p in products:
        if p.get("url") and str(p["url"]).rstrip("/") == url.rstrip("/"):
            return {"status": "existing", "product": p}
        domain = (p.get("storeDomain") or "").lower()
        if domain and host and (host == domain or host.endswith("." + domain)):
            if p.get("imported"):
                continue
            # Same store domain alone is not enough to claim "existing"; use as soft preview only.
            pass

    if "jaysonstore" in host:
        existing = next((p for p in products if p.get("id") == "jay-parka"), None)
        if existing:
            return {"status": "existing", "product": existing}

    user, guest_token = await _require_or_guest(request, session)
    try:
        accepted = await ingest_service.ingest_link(session, user.id, url)
        await session.commit()
    except AppError as exc:
        msg = _IMPORT_ERROR_COPY.get(exc.code) or exc.message or "We couldn’t read this product page."
        return _err(exc.status_code or 422, msg, code="import_failed", details={"url": url, "host": host})
    except Exception:
        logger.exception("ingest_link failed")
        return _err(422, "We couldn’t read this product page.", code="import_failed", details={"url": url, "host": host})

    job = await _await_ingest_job(session, user.id, accepted.job_id)
    if job.status != "succeeded" or not job.link_item_id:
        code = job.error_code or "fetch_failed"
        msg = _import_user_message(code)
        resp = _err(422, msg, code="import_failed", details={"url": url, "host": host, "error": code})
        if guest_token:
            set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
        return resp

    link = await ingest_service.get_link_item(session, job.link_item_id)
    product = product_from_link(link)
    payload = {
        "status": "preview",
        "preview": {
            "url": url,
            "host": host,
            "store": product.get("store"),
            "brand": product.get("brand"),
            "name": product.get("name"),
            "price": product.get("price"),
            "color": (product.get("colors") or [{}])[0].get("name"),
            "image": (product.get("images") or [None])[0],
            "category": product.get("category"),
            "role": product.get("role"),
            "linkItemId": str(link.id),
        },
    }
    if guest_token:
        resp = JSONResponse(content=payload)
        set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
        return resp
    return payload


@router.post("/import")
async def import_commit(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    url = (body or {}).get("url") or ""
    if not url:
        return _err(400, "url required", code="import_failed")

    user, guest_token = await _require_or_guest(request, session)
    try:
        accepted = await ingest_service.ingest_link(session, user.id, url)
        await session.commit()
        job = await _await_ingest_job(session, user.id, accepted.job_id)
        if job.status != "succeeded" or not job.link_item_id:
            code = job.error_code or "fetch_failed"
            return _err(422, _import_user_message(code, "Import failed"), code="import_failed")
        link = await ingest_service.get_link_item(session, job.link_item_id)
        imported = await _link_to_catalog_product(session, link, url=url)
        if guest_token:
            resp = JSONResponse(content=imported)
            set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
            return resp
        return imported
    except AppError as exc:
        msg = _import_user_message(exc.code, exc.message or "Import failed")
        return _err(exc.status_code or 422, msg, code="import_failed")
    except Exception:
        logger.exception("import_commit failed")
        return _err(422, "Import failed", code="import_failed")


# ------------------------------ Photos ------------------------------


@router.post("/photos/upload-url")
async def photos_upload_url(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user, guest_token = await _require_or_guest(request, session)
    await _ensure_tryon_consent(session, user.id)
    upload = await media_service.create_upload_slots(
        session,
        user.id,
        MediaUploadRequest(kind="tryon_person", count=1),
    )
    await session.commit()
    slot = upload.uploads[0]
    photo_id = str(slot.asset_id)
    await bff_state.save_photo_binding(
        photo_id,
        {"asset_id": photo_id, "user_id": str(user.id), "person_photo_id": None},
    )
    payload = {"uploadUrl": slot.upload_url, "photoId": photo_id}
    if guest_token:
        resp = JSONResponse(content=payload)
        set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
        return resp
    return payload


_UNREADABLE_PHOTO = "We couldn't open this photo. Try another one."
_PHOTO_REJECTED = {
    "no_person_detected": "We couldn't see all of you. Try a photo from head to toe.",
    "invalid_image": _UNREADABLE_PHOTO,
    "image_too_large": _UNREADABLE_PHOTO,
}


@router.post("/photos/{photo_id}/validate")
async def photos_validate(
    photo_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user = await require_user(request)
    await _ensure_tryon_consent(session, user.id)
    binding = await bff_state.get_photo_binding(photo_id)
    if binding is None or binding.get("user_id") != str(user.id):
        return _err(404, "Photo not found", code="not_found")

    asset_id = UUID(photo_id)
    try:
        asset = await media_service.get_asset(session, asset_id, owner_id=user.id, require_owner=True)
    except Exception:
        return _err(400, "Upload not found. Try again.", code="upload_missing", retryable=True)

    # Measure first: a photo the size API rejects is not kept (issue #5).
    try:
        measured: dict[str, int] | None = await sizing_service.measure_photo(session, user.id, asset_id)
    except SizeApiError as exc:
        if exc.code in _PHOTO_REJECTED:
            await media_service.delete_asset_and_blob(session, asset_id, owner_id=user.id)
            await session.commit()
            return {"status": "rejected", "reason": _PHOTO_REJECTED[exc.code]}
        measured = None  # API down: keep the photo and the measurements we had

    person = await tryon_service.create_person_photo(
        session,
        user.id,
        PersonPhotoCreate(media_asset_id=asset_id, remember=True),
    )
    await session.commit()

    read_url = person.read_url or media_service.signed_url_for_asset(asset)
    extra_patch: dict[str, Any] = {"photo": {"id": photo_id, "photoId": photo_id, "url": read_url}}
    if measured is not None:
        extra_patch.update({"measurements": measured, "measurementsEdited": {}})
    extra = await bff_state.patch_me_extra(user.id, extra_patch)
    await bff_state.save_photo_binding(
        photo_id,
        {
            "asset_id": photo_id,
            "user_id": str(user.id),
            "person_photo_id": str(person.id),
            "url": read_url,
        },
    )
    return {
        "status": "accepted",
        "photoId": photo_id,
        "url": read_url,
        "measurements": extra.get("measurements"),
        "measured": measured is not None,
    }


# ------------------------------ Try-on ------------------------------


@router.post("/tryon")
async def tryon_start(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user = await require_user(request)
    await _ensure_tryon_consent(session, user.id)
    photo_id = (body or {}).get("photoId")
    garments = (body or {}).get("garments") or []
    if not photo_id or not garments:
        return _err(400, "photoId and garments required", code="bad_request")

    binding = await bff_state.get_photo_binding(str(photo_id))
    person_photo_id = binding.get("person_photo_id") if binding else None
    if not person_photo_id:
        return _err(400, "Photo must be validated first", code="photo_required")

    refs: list[str] = []
    for g in garments[:3]:
        pid = g.get("productId")
        item = await _resolve_item(session, str(pid))
        if item is None:
            return _err(404, f"Product not found: {pid}", code="not_found")
        refs.append(f"catalog:{item.id}")

    accepted = await tryon_service.start_session(
        session,
        user.id,
        TryOnSessionCreate(
            person_photo_id=UUID(person_photo_id),
            garment_refs=refs,
            sample_count=1,
        ),
    )
    await session.commit()
    # Frontend polls by jobId — use session id so GET /tryon/{id} can resolve.
    return {"jobId": str(accepted.session_id)}


@router.get("/tryon/{job_id}")
async def tryon_poll(
    job_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user = await require_user(request)
    try:
        session_id = UUID(job_id)
    except Exception:
        return _err(404, "Job not found", code="not_found")
    try:
        out = await tryon_service.get_session(session, user.id, session_id)
    except NotFound:
        return _err(404, "Job not found", code="not_found")
    except AppError as exc:
        return _err(exc.status_code, exc.message, code=exc.code)

    status = out.status
    if status in {"queued", "running"}:
        stage = "Getting ready…" if status == "queued" else "Creating your outfit…"
        return {"status": status, "stage": stage}

    sample_images = [
        {"view": "Front", "url": "/assets/tryon/saved-outfit-2.webp"},
        {"view": "Side", "url": "/assets/tryon/vto5.webp"},
        {"view": "Back", "url": "/assets/tryon/vto6.webp"},
    ]

    sizes = await _sizes_for_tryon(session, user.id, out.garment_refs)

    if status == "failed":
        # Seeded catalog rows often lack cutout blobs; stub mode still shows sample VTO art.
        if get_settings().tryon_stub:
            return {
                "status": "succeeded",
                "images": sample_images,
                "sizes": sizes,
                "sample": True,
            }
        reason_map = {
            "missing_cutout": "We couldn’t find a clear garment photo for try-on.",
            "missing_garment_image": "We couldn’t find a clear garment photo for try-on.",
            "person_photo_missing": "Your body photo is missing — upload it again.",
            "tryon_failed": "We couldn’t create this outfit. Try another garment or photo.",
        }
        code = out.error_code or "tryon_failed"
        return {
            "status": "failed",
            "reason": reason_map.get(code, code.replace("_", " ").capitalize()),
            "code": code,
        }

    images = []
    for i, result in enumerate(out.results or []):
        view = ["Front", "Side", "Back"][i % 3]
        if result.read_url:
            images.append({"view": view, "url": result.read_url})
    if not images:
        # Stub provider may not emit assets yet — fall back to sample try-on art.
        if get_settings().tryon_stub:
            return {
                "status": "succeeded",
                "images": sample_images,
                "sizes": sizes,
                "sample": True,
            }
        return {
            "status": "failed",
            "reason": "Try-on finished without images.",
        }

    return {
        "status": "succeeded",
        "images": images,
        "sizes": sizes,
        "sample": bool(get_settings().tryon_stub),
    }


# ------------------------------ Fit ------------------------------


@router.post("/fit")
async def fit(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user = await user_from_request(request)
    product_id = (body or {}).get("productId")
    preference = (body or {}).get("preference") or "regular"
    item = await _resolve_item(session, str(product_id)) if product_id else None
    if item is None:
        return _err(404, "Product not found", code="not_found")

    # A size only from the size API; otherwise the reason there is none (issue #5).
    if user is None:
        return fit_payload(SizeOutcome(size=None, reason="no_body"), preference)
    product = await sizing_service.sized_product(session, item.id)
    if product is None:
        return _err(404, "Product not found", code="not_found")
    outcomes = await sizing_service.recommend_many(session, user.id, [product])
    return fit_payload(outcomes[product.id], preference)


# ------------------------------ Stylist ------------------------------


def _stylist_plain(text: str) -> str:
    import re

    t = str(text or "")
    t = t.replace("**", "").replace("__", "")
    t = t.replace("`", "")
    # Drop markdown links / bare URLs — cards carry the product UI.
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", t)
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _stylist_text_is_link_dump(text: str) -> bool:
    """True when the model pasted markdown lists/links instead of short copy."""
    t = (text or "").lower()
    if not t:
        return True
    if "[view item]" in t or "](http" in t:
        return True
    if "didn't find" in t and "closet" in t:
        return True
    if "did not find" in t and "closet" in t:
        return True
    if "not in your closet" in t or "in your closet" in t and "catalog" in t:
        return True
    # Numbered markdown product dump
    if t.count("\n1.") + t.count("\n2.") >= 1 and ("price" in t or "sek" in t):
        return True
    return False


def _stylist_format_client_context(client_state: dict[str, Any] | None) -> str:
    """Build a compact [User context] block from the PWA client state."""
    if not isinstance(client_state, dict):
        return ""
    lines: list[str] = []
    user = client_state.get("user")
    if isinstance(user, dict) and user.get("name"):
        lines.append(f"- name: {user.get('name')}")
    fit = client_state.get("fitPref") or client_state.get("fit_pref")
    if fit:
        lines.append(f"- fit preference: {fit}")
    measurements = client_state.get("measurements")
    if isinstance(measurements, dict) and measurements:
        parts = []
        for key, val in measurements.items():
            if val is None or val == "":
                continue
            parts.append(f"{key}={val}")
            if len(parts) >= 12:
                break
        if parts:
            lines.append("- measurements: " + ", ".join(parts))
    liked = client_state.get("liked")
    like_bits: list[str] = []
    if isinstance(liked, list):
        for row in liked[:12]:
            if isinstance(row, dict):
                label = row.get("name") or row.get("id")
                brand = row.get("brand")
                if label:
                    like_bits.append(f"{label}" + (f" ({brand})" if brand else ""))
            elif row:
                like_bits.append(str(row))
    elif isinstance(liked, dict):
        for pid in list(liked.keys())[:12]:
            like_bits.append(str(pid))
    if like_bits:
        lines.append("- liked: " + "; ".join(like_bits))
    outfits = client_state.get("outfits")
    if isinstance(outfits, list) and outfits:
        for o in outfits[:6]:
            if not isinstance(o, dict):
                continue
            name = o.get("name") or "Outfit"
            garments = o.get("garments") or []
            gnames = []
            for g in garments[:5]:
                if isinstance(g, dict):
                    gnames.append(str(g.get("name") or g.get("productId") or "piece"))
            lines.append(
                f"- saved outfit “{name}”"
                + (f": {', '.join(gnames)}" if gnames else "")
            )
    return ("[User context]\n" + "\n".join(lines)) if lines else ""


def _stylist_closet_products_from_hint(
    wardrobe_hint: list[Any] | None, *, limit: int = 6
) -> list[dict[str, Any]]:
    """Map client wardrobe rows into FE product cards for chat attachments."""
    if not isinstance(wardrobe_hint, list):
        return []
    closet_products: list[dict[str, Any]] = []
    for w in wardrobe_hint[:limit]:
        if not isinstance(w, dict):
            continue
        asset = w.get("imageAssetId") or w.get("image_asset_id")
        image = (
            f"/api/media/assets/{asset}"
            if asset
            else (w.get("image") if isinstance(w.get("image"), str) else None)
        )
        if image and "sig=" in image.lower():
            image = f"/api/media/assets/{asset}" if asset else None
        closet_products.append(
            {
                "id": f"closet:{w.get('id') or w.get('productId') or len(closet_products)}",
                "name": w.get("name") or "Wardrobe item",
                "brand": w.get("brand") or "Wardrobe",
                "category": w.get("category") or "Other",
                "store": "Your wardrobe",
                "images": [image] if image else [],
                "owned": True,
                "url": None,
                "price": None,
            }
        )
    return closet_products


def _stylist_is_size_ask(q: str) -> bool:
    import re

    t = (q or "").lower()
    if any(p in t for p in ("suit with", "go with", "pair with", "match with", "wear with")):
        return False
    if re.search(r"\b(size|sizing|sized)\b", t):
        return True
    if re.search(r"\b(too (tight|big|small|loose)|should i take|what size)\b", t):
        return True
    if re.search(r"\btake\s+(xxs|xs|s|m|l|xl|xxl|[0-9]{2})\b", t):
        return True
    return False


def _stylist_is_own_ask(q: str) -> bool:
    t = (q or "").lower()
    return any(
        p in t
        for p in (
            "i own",
            "my closet",
            "my wardrobe",
            "something i own",
            "from my closet",
            "style something i own",
            "what i own",
        )
    )


def _stylist_wants_catalog(q: str) -> bool:
    t = (q or "").lower()
    if _stylist_is_own_ask(t):
        return False
    return any(
        p in t
        for p in (
            "recommend",
            "suggest",
            "show me",
            "find",
            "search",
            "looking for",
            "garment",
            "jacket",
            "dress",
            "jeans",
            "trouser",
            "shirt",
            "knit",
            "polo",
            "parka",
            "coat",
            "outfit",
            "what should i wear",
            "catalog",
        )
    ) or len(t.split()) >= 2


async def _stylist_products_from_cards(
    session: AsyncSession,
    cards: list[dict[str, Any]],
    *,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Map vector/catalog cards → FE product objects; hydrate via local catalog when possible."""
    if not cards:
        return []
    catalog = {p["id"]: p for p in await _list_products(session, limit=500)}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in cards:
        if len(out) >= limit:
            break
        pid = str(card.get("id") or card.get("external_id") or "")
        local_id = card.get("local_id")
        product: dict[str, Any] | None = catalog.get(pid) if pid else None
        if product is None and local_id:
            try:
                item = await catalog_repo.get_item(session, UUID(str(local_id)))
            except Exception:
                item = None
            if item is not None:
                product = product_from_item(item)
        garment_ref = str(card.get("garment_ref") or "")
        if product is None and garment_ref.startswith("catalog:"):
            try:
                item = await catalog_repo.get_item(
                    session, UUID(garment_ref.split(":", 1)[1])
                )
            except Exception:
                item = None
            if item is not None:
                product = product_from_item(item)
        if product is None:
            if not card.get("name"):
                continue
            price = card.get("price")
            if not isinstance(price, dict):
                amount = card.get("price_amount")
                price = (
                    {"amount": amount, "currency": card.get("currency") or "SEK"}
                    if amount is not None
                    else None
                )
            images = card.get("images") if isinstance(card.get("images"), list) else None
            if not images and card.get("image_url"):
                images = [card["image_url"]]
            product = {
                "id": pid or str(card.get("garment_ref") or new_id()),
                "name": card.get("name"),
                "brand": card.get("brand") or "Figura",
                "images": images or [],
                "store": card.get("brand") or card.get("host") or "Figura",
                "category": card.get("category") or "Other",
                "colors": [{"name": "Default", "family": "Grey"}],
                "sizes": [{"label": "M", "stock": "unknown"}],
                "price": price,
                "url": card.get("product_url"),
                "description": card.get("description"),
            }
        key = str(product.get("id") or "")
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(product)
    return out


@router.post("/stylist")
async def stylist(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    from app.modules.catalog import retrieval as catalog_retrieval

    user, guest_token = await _require_or_guest(request, session)
    messages = (body or {}).get("messages") or []
    context = (body or {}).get("context") or {}
    client_state = (body or {}).get("state") or {}
    user_text = ""
    for m in messages:
        if m.get("role") == "user":
            user_text = m.get("text") or user_text
    if not user_text:
        payload = {"text": "Tell me what you’re looking for and I’ll help.", "products": []}
        if guest_token:
            resp = JSONResponse(content=payload)
            set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
            return resp
        return payload

    def _guest_or(payload: dict[str, Any]) -> Any:
        if guest_token:
            resp = JSONResponse(content=payload)
            set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
            return resp
        return payload

    # Reuse the latest web conversation when possible so history sticks.
    conv_id = (body or {}).get("conversationId") or (
        context.get("conversationId") if isinstance(context, dict) else None
    )
    conv = None
    if conv_id:
        try:
            detail = await stylist_service.get_conversation(
                session, user.id, UUID(str(conv_id))
            )
            conv = detail.conversation
        except Exception:
            conv = None
    if conv is None:
        listed = await stylist_service.list_conversations(session, user.id, limit=1)
        items = getattr(listed, "items", None) or []
        conv = items[0] if items else None
    if conv is None:
        conv = await stylist_service.create_conversation(
            session, user.id, ConversationCreate(title="Web stylist")
        )

    product_ids = list(context.get("productIds") or []) if isinstance(context, dict) else []
    ctx_product = context.get("product") if isinstance(context, dict) else None
    if isinstance(ctx_product, dict) and ctx_product.get("id"):
        pid0 = str(ctx_product["id"])
        if pid0 not in {str(x) for x in product_ids}:
            product_ids.insert(0, pid0)

    focus_items: list[CatalogItem] = []
    for raw_pid in product_ids[:6]:
        item = await _resolve_item(session, str(raw_pid))
        if item is not None:
            focus_items.append(item)

    wardrobe_hint = client_state.get("wardrobe") if isinstance(client_state, dict) else None
    last = user_text
    ctx_block = _stylist_format_client_context(
        client_state if isinstance(client_state, dict) else None
    )
    if ctx_block:
        last = f"{last}\n\n{ctx_block}"
    if focus_items:
        bits = []
        for item in focus_items:
            bits.append(
                f"- {item.name or 'Garment'}"
                + (f" by {item.brand}" if item.brand else "")
                + f" garment_ref=catalog:{item.id}"
                + (f" product_id={item.external_id}" if item.external_id else "")
            )
        last = f"{last}\n\n[Focus garments — use these garment_ref values for recommend_size]\n" + "\n".join(
            bits
        )
    elif isinstance(ctx_product, dict) and ctx_product.get("name"):
        last = (
            f"{last}\n\n[Focus product] {ctx_product.get('name')}"
            + (f" by {ctx_product.get('brand')}" if ctx_product.get("brand") else "")
            + (f" ({ctx_product.get('category')})" if ctx_product.get("category") else "")
        )
    if isinstance(wardrobe_hint, list) and wardrobe_hint:
        bits = []
        for w in wardrobe_hint[:12]:
            if not isinstance(w, dict):
                continue
            bits.append(
                f"- {w.get('name') or 'Garment'}"
                + (f" by {w.get('brand')}" if w.get("brand") else "")
                + (f" [{w.get('id')}]" if w.get("id") else "")
                + (f" category={w.get('category')}" if w.get("category") else "")
            )
        if bits:
            last = f"{last}\n\n[User wardrobe]\n" + "\n".join(bits)

    size_ask = _stylist_is_size_ask(user_text)
    own_ask = _stylist_is_own_ask(user_text)

    # Deterministic size answer only when the size API returns a real size.
    # Otherwise fall through: the agent's recommend_size tool returns the reason.
    if size_ask and focus_items:
        item = focus_items[0]
        product = product_from_item(item)
        recommended = None
        detail = None
        sized = await sizing_service.sized_product(session, item.id)
        if sized is not None:
            recommended = (await sizing_service.recommend_many(session, user.id, [sized]))[sized.id].size
        if recommended:
            fit = None
            if isinstance(client_state, dict):
                fit = client_state.get("fitPref") or client_state.get("fit_pref")
            text = (
                f"For {item.name or 'this piece'}, I’d go with size {recommended}"
                + (f" ({fit} fit)" if fit else "")
                + "."
                + (f" {detail}" if detail else " That matches your Figura size profile.")
            )
            await session.commit()
            return _guest_or(
                {
                    "text": _stylist_plain(text),
                    "products": [product],
                    "conversationId": str(conv.id),
                }
            )

    chunks: list[str] = []
    done_text: str | None = None
    stream_products: list[dict[str, Any]] = []

    def _sse_payload(raw: Any) -> Any:
        if isinstance(raw, str):
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return raw
        return raw

    try:
        async for event in stylist_service.stream_message(session, user.id, conv.id, last):
            et = event.get("event") if isinstance(event, dict) else None
            data = _sse_payload(event.get("data") if isinstance(event, dict) else None)
            if et == "token" and data:
                if isinstance(data, dict):
                    piece = data.get("text")
                    if piece:
                        chunks.append(str(piece))
                else:
                    chunks.append(str(data))
            elif et == "products" and isinstance(data, dict):
                stream_products = list(data.get("items") or [])
            elif et == "outfit" and isinstance(data, dict):
                maybe = data.get("products")
                if isinstance(maybe, list) and maybe:
                    stream_products = list(maybe)
            elif et == "done" and isinstance(data, dict):
                if data.get("text"):
                    done_text = str(data["text"])
                if isinstance(data.get("products"), list) and data["products"]:
                    stream_products = list(data["products"])
    except Exception:
        logger.exception("stylist stream failed")
        await session.commit()
        return _guest_or(
            {
                "text": "I had trouble answering just now — try again in a moment.",
                "products": [],
                "conversationId": str(conv.id),
            }
        )

    await session.commit()
    text = (done_text or "".join(chunks)).strip() or ""

    # Drop unhelpful UUID / tool-schema leaks from the model.
    low = text.lower()
    if "uuid" in low or "garment_ref" in low or "source and uuid" in low:
        text = ""

    products = await _stylist_products_from_cards(session, stream_products, limit=6)

    # Attach client wardrobe cards for closet-first asks when the agent returned none.
    closet_products = (
        _stylist_closet_products_from_hint(wardrobe_hint, limit=6) if own_ask else []
    )
    if own_ask and closet_products and not products:
        products = list(closet_products)

    # Prefer vector + catalog DB for discovery / pairing asks (not closet-only).
    catalog_ask = _stylist_wants_catalog(user_text)
    needs_retrieval = (
        (not products and not own_ask)
        or catalog_ask
        or (
            focus_items
            and any(
                p in user_text.lower()
                for p in ("suit", "pair", "match", "with", "jeans", "trouser", "go with")
            )
        )
    )
    if needs_retrieval and not size_ask:
        search_q = user_text
        if focus_items:
            focus_name = focus_items[0].name or "this garment"
            if any(p in user_text.lower() for p in ("suit", "pair", "match", "with", "go with")):
                search_q = f"{user_text} to wear with {focus_name}"
        try:
            cards = await catalog_retrieval.search_catalog_cards(
                search_q,
                session=session,
                limit=8,
                allow_agent_fallback=True,
            )
            retrieved = await _stylist_products_from_cards(session, cards, limit=6)
            if retrieved:
                if focus_items:
                    focus_p = product_from_item(focus_items[0])
                    rest = [p for p in retrieved if p.get("id") != focus_p.get("id")]
                    products = [focus_p] + rest[:5]
                elif own_ask and closet_products:
                    # Keep closet cards first, then catalog complements.
                    seen = {str(p.get("id")) for p in closet_products}
                    products = closet_products + [
                        p for p in retrieved if str(p.get("id")) not in seen
                    ][:3]
                elif catalog_ask or not products:
                    # Discovery asks always prefer retrieval cards so the FE shows tiles.
                    products = retrieved
                agent_hint = next(
                    (
                        str(c.get("_agent_reply") or "").strip()
                        for c in cards
                        if c.get("_agent_reply")
                    ),
                    "",
                )
                # Rewrite empty / tool-leak / markdown link dumps; keep good short copy.
                weak = (
                    not text
                    or "uuid" in text.lower()
                    or "garment_ref" in text.lower()
                    or "source and uuid" in text.lower()
                    or (catalog_ask and _stylist_text_is_link_dump(text))
                )
                if weak:
                    names = ", ".join(
                        str(p.get("name") or "piece") for p in products[:3] if p.get("name")
                    )
                    if agent_hint and not _stylist_text_is_link_dump(agent_hint):
                        text = agent_hint
                    else:
                        text = f"Here are some picks for “{user_text[:80]}”: {names}."
        except Exception:
            logger.exception("stylist vector/catalog retrieval failed")

    # Catalog discovery with products but leftover closet/markdown dump → clean copy.
    if catalog_ask and products and _stylist_text_is_link_dump(text):
        names = ", ".join(str(p.get("name") or "piece") for p in products[:3] if p.get("name"))
        text = f"Here are some picks for “{user_text[:80]}”: {names}."

    if focus_items and not products:
        products = [product_from_item(focus_items[0])]

    if not text:
        if products:
            names = ", ".join(str(p.get("name") or "piece") for p in products[:3])
            if own_ask and closet_products:
                text = (
                    f"Starting from your wardrobe: {names}. "
                    "Tell me an occasion or colour and I’ll refine the look."
                )
            else:
                text = f"Here are a few options: {names}."
        elif own_ask:
            text = (
                "It looks like your closet is empty. "
                "Add a photo of something you own, or ask me to search the catalog."
            )
        else:
            text = "Tell me a garment, colour, or occasion and I’ll search the catalog."

    # Never attach random popular parkas for pure size asks without focus resolution.
    if size_ask and focus_items:
        products = [product_from_item(focus_items[0])]

    payload = {
        "text": _stylist_plain(text),
        "products": products,
        "conversationId": str(conv.id),
    }
    return _guest_or(payload)


# ------------------------------ Me ------------------------------


@router.get("/me")
async def me_get(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user = await require_user(request)
    profile = await profile_service.get_profile(session, user.id)
    extra = await bff_state.get_me_extra(user.id)
    likes = await bff_state.get_likes(user.id)

    outfits_resp = await outfits_service.list_outfits(session, user.id, limit=50)

    # Web client expects an array of products (store does items.forEach).
    products = await _list_products(session, limit=200)

    outfits = []
    for o in outfits_resp.items:
        garments = []
        for it in o.items:
            pid = None
            role = None
            color = None
            size = None
            layout = it.layout if isinstance(getattr(it, "layout", None), dict) else {}
            if isinstance(layout, dict):
                role = layout.get("role")
                color = layout.get("color")
                size = layout.get("size")
            if it.garment_ref.startswith("catalog:"):
                item = await catalog_repo.get_item(session, UUID(it.garment_ref.split(":", 1)[1]))
                if item:
                    pid = item.external_id
                    if not role:
                        role = role_from_tags_and_category(
                            tags=item.tags if isinstance(item.tags, dict) else None,
                            category=item.category,
                            name=item.name,
                        )
            # Map outfit slot → FE role when layout/role missing
            if not role:
                role = {
                    "top": "base_top",
                    "bottom": "bottom",
                    "outerwear": "outerwear",
                    "shoes": "shoes",
                    "bag": "bag",
                    "accessory": "accessory",
                }.get(it.slot, "base_top")
            garments.append(
                {
                    "productId": pid,
                    "color": color,
                    "size": size,
                    "role": role,
                }
            )
        cover, images = _parse_outfit_cover(o.notes)
        outfits.append(
            {
                "id": str(o.id),
                "name": o.name or "Outfit",
                "date": int(o.created_at.timestamp() * 1000) if o.created_at else None,
                "garments": garments,
                "image": cover,
                "images": images,
            }
        )

    wardrobe = list(extra.get("wardrobe") or [])
    try:
        native = await wardrobe_service.list_items(session, user.id, limit=40)
        by_id = {str(w.get("id")): w for w in wardrobe if w.get("id")}
        for g in native.items:
            gid = str(g.id)
            asset_id = str(g.image_asset_id) if g.image_asset_id else None
            # Stable app URL — never persist short-lived blob SAS in Redis/client state.
            image = f"/api/media/assets/{asset_id}" if asset_id else (g.image_url or g.cutout_url)
            if gid in by_id:
                entry = by_id[gid]
                entry["name"] = g.name or entry.get("name") or "Uploaded garment"
                entry["brand"] = g.brand if g.brand is not None else entry.get("brand")
                entry["image"] = image
                entry["imageAssetId"] = asset_id
                entry["status"] = g.status
                entry["source"] = entry.get("source") or "upload"
            else:
                wardrobe.append(
                    {
                        "id": gid,
                        "productId": None,
                        "name": g.name or "Uploaded garment",
                        "brand": g.brand,
                        "image": image,
                        "imageAssetId": asset_id,
                        "size": None,
                        "source": "upload",
                        "status": g.status,
                    }
                )
    except Exception:
        logger.debug("native wardrobe merge skipped", exc_info=True)

    # Persist stable media proxy URLs so Redis never keeps short-lived blob SAS links.
    rewritten = False
    for w in wardrobe:
        asset_id = w.get("imageAssetId") or w.get("image_asset_id")
        if asset_id:
            stable = f"/api/media/assets/{asset_id}"
            if w.get("image") != stable or w.get("imageAssetId") != str(asset_id):
                w["image"] = stable
                w["imageAssetId"] = str(asset_id)
                rewritten = True
        elif isinstance(w.get("image"), str) and "sig=" in w["image"].lower():
            # Drop expired SAS when we have no asset id — FE shows placeholder until re-upload.
            w["image"] = None
            rewritten = True
    if rewritten:
        try:
            await bff_state.patch_me_extra(user.id, {"wardrobe": wardrobe})
        except Exception:
            logger.debug("wardrobe url rewrite persist skipped", exc_info=True)

    # Enrich yourSize for a small set of products the user cares about.
    try:
        focus_ids = set(str(x) for x in (likes or []) if x) | set(
            str(x) for x in (extra.get("added") or []) if x
        )
        for w in wardrobe:
            if w.get("productId"):
                focus_ids.add(str(w["productId"]))
        by_id = {str(p.get("id")): p for p in products}
        wanted: dict[UUID, dict[str, Any]] = {}
        sized_list: list[sizing_service.SizedProduct] = []
        for pid in sorted(focus_ids):
            p = by_id.get(pid)
            if not p or p.get("yourSize"):
                continue
            item = await _resolve_item(session, pid)
            sized = await sizing_service.sized_product(session, item.id) if item is not None else None
            if sized is not None:
                wanted[sized.id] = p
                sized_list.append(sized)
        # One API call for up to 20 products; a size only where the API gave one.
        outcomes = await sizing_service.recommend_many(session, user.id, sized_list) if sized_list else {}
        for sid, outcome in outcomes.items():
            if outcome.size is not None:
                wanted[sid]["yourSize"] = outcome.size
    except Exception:
        logger.warning("yourSize enrichment failed", exc_info=True)

    measurements = extra.get("measurements") or {
        k: v
        for k, v in {
            "height": profile.height_cm,
            "chest": None,
            "waist": None,
            "hips": None,
        }.items()
        if v is not None
    }

    # Frontend contract: liked is { productId: timestamp }, measurementsEdited is
    # { field: true }, photo has both id and photoId.
    liked_map = {
        str(pid): idx + 1 for idx, pid in enumerate(likes or []) if pid
    }
    edited_raw = extra.get("measurementsEdited")
    measurements_edited = edited_raw if isinstance(edited_raw, dict) else {}
    photo = extra.get("photo")
    if isinstance(photo, dict):
        pid = photo.get("id") or photo.get("photoId")
        photo = {**photo, "id": pid, "photoId": photo.get("photoId") or pid}

    return {
        "photo": photo,
        "measurements": measurements,
        "measurementsEdited": measurements_edited,
        "liked": liked_map,
        "added": extra.get("added") or [],
        "wardrobe": wardrobe,
        "outfits": outfits,
        "currency": profile.currency or extra.get("currency") or "SEK",
        "products": products,
    }


def _edited_after(old: Any, new: dict[str, Any], old_edited: Any) -> dict[str, bool]:
    """Per-field edited map after a profile save: a changed value is edited, a cleared one is not.

    A legacy ``measurementsEdited: true`` (before issue #5) counts as no field.
    """
    old = old if isinstance(old, dict) else {}
    edited = dict(old_edited) if isinstance(old_edited, dict) else {}
    for field, value in new.items():
        if value is None:
            edited.pop(field, None)
        elif value != old.get(field):
            edited[field] = True
    return edited


@router.patch("/me/profile")
async def me_profile(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user = await require_user(request)
    patch: dict[str, Any] = {}
    if "currency" in (body or {}):
        patch["currency"] = body["currency"]
    if "measurements" in (body or {}) and isinstance(body["measurements"], dict):
        m = body["measurements"]
        if m.get("height") is not None:
            patch["height_cm"] = m["height"]
        extra = await bff_state.get_me_extra(user.id)
        edited = _edited_after(extra.get("measurements"), m, extra.get("measurementsEdited"))
        await bff_state.patch_me_extra(user.id, {"measurements": m, "measurementsEdited": edited})
    if patch:
        await profile_service.patch_profile(session, user.id, ProfilePatch(**patch))
        await session.commit()
    return body or {"ok": True}


@router.put("/me/likes/{product_id}")
async def me_like(product_id: str, request: Request) -> dict[str, Any]:
    user = await require_user(request)
    await bff_state.add_like(user.id, product_id)
    return {"ok": True}


@router.delete("/me/likes/{product_id}")
async def me_unlike(product_id: str, request: Request) -> dict[str, Any]:
    user = await require_user(request)
    await bff_state.remove_like(user.id, product_id)
    return {"ok": True}


def _outfit_cover_notes(body: dict[str, Any] | None) -> str | None:
    """Persist try-on cover URLs in notes JSON so /me can restore thumbnails."""
    body = body or {}
    image = body.get("image")
    images = body.get("images") or []
    if not image and not images:
        return None
    urls: list[str] = []
    if isinstance(image, str) and image:
        urls.append(image)
    for entry in images:
        if isinstance(entry, dict) and entry.get("url"):
            urls.append(str(entry["url"]))
        elif isinstance(entry, str) and entry:
            urls.append(entry)
    # de-dupe preserve order
    seen: set[str] = set()
    ordered = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            ordered.append(u)
    if not ordered:
        return None
    return json.dumps({"coverUrl": ordered[0], "images": ordered})


def _parse_outfit_cover(notes: str | None) -> tuple[str | None, list[Any]]:
    if not notes:
        return None, []
    try:
        data = json.loads(notes)
    except Exception:
        return None, []
    if not isinstance(data, dict):
        return None, []
    cover = data.get("coverUrl")
    raw_images = data.get("images") or ([cover] if cover else [])
    images = [{"url": u, "kind": "tryon"} for u in raw_images if isinstance(u, str)]
    return (str(cover) if cover else None), images


def _role_for_outfit_garment(g: dict[str, Any], item: CatalogItem) -> str:
    role = g.get("role")
    if isinstance(role, str) and role.strip():
        return role.strip()
    tags = item.tags if isinstance(item.tags, dict) else {}
    return role_from_tags_and_category(
        tags=tags, category=item.category, name=item.name
    )


@router.post("/me/outfits")
async def me_create_outfit(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    try:
        user = await require_user(request)
        garments = (body or {}).get("garments") or []
        items: list[OutfitItemIn] = []
        resolved_garments: list[dict[str, Any]] = []
        for i, g in enumerate(garments):
            item = await _resolve_item(session, str(g.get("productId")))
            if item is None:
                continue
            role = _role_for_outfit_garment(g if isinstance(g, dict) else {}, item)
            items.append(
                OutfitItemIn(
                    garment_ref=f"catalog:{item.id}",
                    slot=slot_from_role(role),  # type: ignore[arg-type]
                    position=i,
                    layout={"color": g.get("color"), "size": g.get("size"), "role": role},
                )
            )
            resolved_garments.append(
                {
                    "productId": item.external_id or str(item.id),
                    "color": g.get("color"),
                    "size": g.get("size"),
                    "role": role,
                }
            )
        if garments and not items:
            return _err(400, "None of those garments could be saved.", code="outfit_empty")
        cover_notes = _outfit_cover_notes(body)
        created = await outfits_service.create_outfit(
            session,
            user.id,
            OutfitCreate(
                name=(body or {}).get("name") or "Outfit",
                items=items,
                created_by="user",
                notes=cover_notes,
            ),
        )
        await session.commit()
        cover, images = _parse_outfit_cover(cover_notes)
        return {
            "id": str(created.id),
            "name": created.name,
            "date": int(time.time() * 1000),
            "garments": resolved_garments or garments,
            "image": cover or (body or {}).get("image"),
            "images": images or (body or {}).get("images") or [],
        }
    except AppError as exc:
        return _err(exc.status_code or 400, exc.message, code=exc.code or "outfit_failed")
    except Exception:
        logger.exception("me_create_outfit failed")
        return _err(500, "Saving outfit failed. Try again.", code="outfit_failed")


@router.put("/me/outfits/{outfit_id}")
async def me_update_outfit(
    outfit_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    try:
        user = await require_user(request)
        garments = (body or {}).get("garments")
        cover_notes = _outfit_cover_notes(body)
        patch = OutfitPatch(name=(body or {}).get("name"), notes=cover_notes)
        resolved_garments: list[dict[str, Any]] = []
        if garments is not None:
            items: list[OutfitItemIn] = []
            for i, g in enumerate(garments):
                item = await _resolve_item(session, str(g.get("productId")))
                if item is None:
                    continue
                role = _role_for_outfit_garment(g if isinstance(g, dict) else {}, item)
                items.append(
                    OutfitItemIn(
                        garment_ref=f"catalog:{item.id}",
                        slot=slot_from_role(role),  # type: ignore[arg-type]
                        position=i,
                        layout={"color": g.get("color"), "size": g.get("size"), "role": role},
                    )
                )
                resolved_garments.append(
                    {
                        "productId": item.external_id or str(item.id),
                        "color": g.get("color"),
                        "size": g.get("size"),
                        "role": role,
                    }
                )
            if garments and not items:
                return _err(400, "None of those garments could be saved.", code="outfit_empty")
            patch.items = items
        updated = await outfits_service.patch_outfit(session, user.id, UUID(outfit_id), patch)
        await session.commit()
        cover, images = _parse_outfit_cover(updated.notes or cover_notes)
        return {
            "id": str(updated.id),
            "name": updated.name,
            "date": int(time.time() * 1000),
            "garments": resolved_garments or garments or [],
            "image": cover or (body or {}).get("image"),
            "images": images or (body or {}).get("images") or [],
        }
    except AppError as exc:
        return _err(exc.status_code or 400, exc.message, code=exc.code or "outfit_failed")
    except Exception:
        logger.exception("me_update_outfit failed")
        return _err(500, "Saving outfit failed. Try again.", code="outfit_failed")


@router.delete("/me/outfits/{outfit_id}")
async def me_delete_outfit(
    outfit_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    user = await require_user(request)
    await outfits_service.delete_outfit(session, user.id, UUID(outfit_id))
    await session.commit()
    return {"ok": True}


@router.post("/media/uploads")
async def media_uploads(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user, guest_token = await _require_or_guest(request, session)
    kind = (body or {}).get("kind") or "garment"
    if kind not in {"garment", "ootd", "tryon_person", "body"}:
        kind = "garment"
    upload = await media_service.create_upload_slots(
        session,
        user.id,
        MediaUploadRequest(kind=kind, count=1),  # type: ignore[arg-type]
    )
    await session.commit()
    slot = upload.uploads[0]
    payload = {"uploadUrl": slot.upload_url, "assetId": str(slot.asset_id)}
    if guest_token:
        resp = JSONResponse(content=payload)
        set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
        return resp
    return payload


@router.get("/media/assets/{asset_id}")
async def media_asset_redirect(
    asset_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    """Fresh SAS redirect so wardrobe thumbnails don’t die after BLOB_SAS_TTL."""
    user = await user_from_request(request)
    try:
        uid = UUID(str(asset_id))
    except Exception:
        return _err(400, "Invalid asset id", code="bad_request")
    try:
        asset = await media_service.get_asset(
            session,
            uid,
            owner_id=user.id if user else None,
            require_owner=False,
        )
    except NotFound:
        return _err(404, "Asset not found", code="not_found")
    except Exception:
        logger.exception("media asset lookup failed")
        return _err(404, "Asset not found", code="not_found")
    return RedirectResponse(url=media_service.signed_url_for_asset(asset), status_code=302)


@router.post("/auth/google")
async def auth_google(
    body: dict[str, Any],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    """Exchange a Google ID token (or GIS popup auth code) for the SWA session cookie."""
    id_token = (body or {}).get("idToken") or (body or {}).get("id_token") or ""
    auth_code = (body or {}).get("code") or ""
    redirect_uri = (body or {}).get("redirectUri") or (body or {}).get("redirect_uri") or "postmessage"
    settings = get_settings()
    try:
        if not id_token and auth_code:
            id_token = await identity_service.exchange_google_auth_code(
                str(auth_code),
                redirect_uri=str(redirect_uri) or "postmessage",
                settings=settings,
            )
        if not id_token:
            await session.rollback()
            return _err(400, "idToken or code required", code="auth_failed")
        tokens, _refresh = await identity_service.oauth_signin(
            session, provider="google", id_token=id_token, settings=settings
        )
        user_out = tokens.user
        user = await identity_repo.get_user_by_id(session, user_out.id)
        if user is None:
            await session.rollback()
            return _err(401, "Sign-in failed", code="auth_failed")
        # Consent is best-effort — savepoint so a consent error can't poison sign-in.
        try:
            async with session.begin_nested():
                await _ensure_tryon_consent(session, user.id)
        except Exception:
            logger.exception("tryon consent after google auth failed")
        # Capture scalars before commit (avoids expired ORM attrs / MissingGreenlet).
        uid = user.id
        role = user.role
        onboarding_state = user.onboarding_state
        user_email = user.email
        display = user.display_name
        await session.commit()
        swa_token = create_swa_session_token(
            user_id=uid,
            role=role,
            onboarding_state=onboarding_state,
            provider="google",
            email=user_email,
            display_name=display,
            settings=settings,
        )
        payload = {
            "user": {
                "id": str(uid),
                "name": display,
                "email": user_email,
                "provider": "google",
            }
        }
        resp = JSONResponse(content=payload)
        set_swa_cookies(resp, token=swa_token, provider="google", settings=settings)
        return resp
    except AppError as exc:
        await session.rollback()
        return _err(exc.status_code or 401, exc.message, code=exc.code or "auth_failed")
    except Exception:
        logger.exception("google auth failed")
        await session.rollback()
        return _err(401, "Sign-in failed", code="auth_failed")


@router.post("/me/wardrobe")
async def me_add_wardrobe(
    body: dict[str, Any],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user, guest_token = await _require_or_guest(request, session)
    image_asset_ids = (body or {}).get("imageAssetIds") or (body or {}).get("image_asset_ids")
    if image_asset_ids:
        ids: list[UUID] = []
        for raw in image_asset_ids:
            try:
                ids.append(UUID(str(raw)))
            except Exception:
                return _err(400, "Invalid imageAssetIds", code="bad_request")
        created = await wardrobe_service.create_items(
            session,
            user.id,
            WardrobeItemCreate(image_asset_ids=ids, source="upload"),
        )
        await session.commit()
        g = created[0]
        asset_id = str(g.image_asset_id) if g.image_asset_id else (str(ids[0]) if ids else None)
        entry = {
            "id": str(g.id),
            "productId": None,
            "name": g.name or "Uploaded garment",
            "brand": g.brand,
            "image": f"/api/media/assets/{asset_id}" if asset_id else (g.image_url or g.cutout_url),
            "imageAssetId": asset_id,
            "size": (body or {}).get("size"),
            "source": "upload",
            "status": g.status,
            "jobId": str(g.job_id) if g.job_id else None,
        }
        extra = await bff_state.get_me_extra(user.id)
        wardrobe = list(extra.get("wardrobe") or [])
        wardrobe.append(entry)
        await bff_state.patch_me_extra(user.id, {"wardrobe": wardrobe})
        if guest_token:
            resp = JSONResponse(content=entry)
            set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
            return resp
        return entry

    product_id = (body or {}).get("productId")
    item = await _resolve_item(session, str(product_id)) if product_id else None
    # Web wardrobe is product-linked; store as a lightweight extra entry if no media asset.
    wid = str(new_id())
    entry = {"id": wid, "productId": product_id, "size": (body or {}).get("size"), "source": "catalog"}
    extra = await bff_state.get_me_extra(user.id)
    wardrobe = list(extra.get("wardrobe") or [])
    wardrobe.append(entry)
    if item is not None:
        await bff_state.patch_me_extra(
            user.id,
            {"wardrobe": wardrobe, "added": list(set((extra.get("added") or []) + [item.external_id]))},
        )
    else:
        await bff_state.patch_me_extra(user.id, {"wardrobe": wardrobe})
    if guest_token:
        resp = JSONResponse(content=entry)
        set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
        return resp
    return entry


@router.delete("/me/wardrobe/{item_id}")
async def me_remove_wardrobe(
    item_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user, guest_token = await _require_or_guest(request, session)
    extra = await bff_state.get_me_extra(user.id)
    wardrobe = [w for w in (extra.get("wardrobe") or []) if str(w.get("id")) != item_id]
    await bff_state.patch_me_extra(user.id, {"wardrobe": wardrobe})
    try:
        await wardrobe_service.delete_item(session, user.id, UUID(item_id))
        await session.commit()
    except Exception:
        pass
    payload = {"ok": True}
    if guest_token:
        resp = JSONResponse(content=payload)
        set_swa_cookies(resp, token=guest_token, provider="guest", settings=get_settings())
        return resp
    return payload


@router.delete("/me/photo")
async def me_delete_photo(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """Delete the photo and every measurement, as the delete dialog promises (issue #5)."""
    user = await require_user(request)
    # Database first: if it fails, the photo stays and a retry deletes everything.
    await profile_service.clear_height(session, user.id)  # GET /me falls back to it
    await sizing_service.delete_measurements(session, user.id)
    await session.commit()
    await bff_state.unset_me_extra(user.id, ["photo", "measurements", "measurementsEdited"])
    return {"ok": True}


@router.delete("/me")
async def me_delete_account(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Any:
    user = await require_user(request)
    result = await identity_service.delete_me(session, user.id)
    await session.commit()
    return result.model_dump() if hasattr(result, "model_dump") else {"ok": True}


@router.post("/stores/requests")
async def store_request(body: dict[str, Any], request: Request) -> dict[str, Any]:
    user = await user_from_request(request)
    logger.info("store request user=%s body=%s", getattr(user, "id", None), body)
    return {"ok": True}
