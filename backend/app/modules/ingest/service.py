"""Ingest public service — links, jobs, recently viewed."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFound
from app.core.jobs import enqueue_job
from app.core.rate_limit import rate_limit_user
from app.core.types import GarmentRef, GarmentSource, JobKind
from app.modules.ingest import repo
from app.modules.ingest.schemas import (
    IngestJobOut,
    IngestLinkResponse,
    LinkItemOut,
    RecentlyViewedItem,
    RecentlyViewedResponse,
    SaveToWardrobeResponse,
)
from app.modules.ingest.ssrf import assert_safe_url, normalize_url

logger = logging.getLogger(__name__)


async def ingest_link(
    session: AsyncSession,
    user_id: UUID,
    url: str,
) -> IngestLinkResponse:
    # ~1 import / 10s average; enough for normal browsing, resists abuse at 500 users.
    await rate_limit_user(user_id, "ingest_links", limit=60, window=600)

    try:
        canonical = normalize_url(url)
        assert_safe_url(canonical)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(code="invalid_url", message=str(exc), status_code=400) from exc

    cached = await repo.get_cached_link(session, canonical)
    if cached is not None:
        job = await repo.create_ingest_job(
            session, user_id=user_id, url=url, canonical_url=canonical
        )
        await repo.update_ingest_job(
            session,
            job,
            status="succeeded",
            link_item_id=cached.id,
        )
        await repo.upsert_recently_viewed(
            session,
            user_id=user_id,
            garment_source=GarmentSource.LINK.value,
            garment_id=cached.id,
        )
        return IngestLinkResponse(
            job_id=job.id,
            status="succeeded",
            cached=True,
            link_item_id=cached.id,
        )

    link = await repo.create_link_item(session, canonical_url=canonical, status="pending")
    job = await repo.create_ingest_job(
        session, user_id=user_id, url=url, canonical_url=canonical
    )
    await repo.update_ingest_job(session, job, link_item_id=link.id)

    core_job = await enqueue_job(
        session,
        kind=JobKind.INGEST,
        user_id=user_id,
        payload={
            "ingest_job_id": str(job.id),
            "link_item_id": str(link.id),
            "url": canonical,
        },
    )
    await repo.update_ingest_job(session, job, core_job_id=core_job.id)

    return IngestLinkResponse(
        job_id=job.id,
        status=job.status,
        cached=False,
        link_item_id=link.id,
    )


async def get_job(session: AsyncSession, user_id: UUID, job_id: UUID) -> IngestJobOut:
    job = await repo.get_ingest_job(session, job_id)
    if job is None or job.user_id != user_id:
        raise NotFound(message="Ingest job not found")
    # server onupdate timestamps can expire after commit — refresh before validate
    try:
        await session.refresh(job)
    except Exception:
        pass
    return IngestJobOut.model_validate(job)


async def get_link_item(session: AsyncSession, item_id: UUID) -> LinkItemOut:
    item = await repo.get_link_item(session, item_id)
    if item is None:
        raise NotFound(message="Link item not found")
    return LinkItemOut.model_validate(item)


async def get_garment_ref(session: AsyncSession, item_id: UUID) -> dict[str, Any]:
    item = await repo.get_link_item(session, item_id)
    if item is None:
        raise NotFound(message="Link item not found")
    return {
        "ref": GarmentRef(source=GarmentSource.LINK, id=item.id).key(),
        "source": "link",
        "id": item.id,
        "name": item.name,
        "brand": item.brand,
        "price": item.price,
        "currency": item.currency,
        "sizes": item.sizes,
        "images": item.images,
        "image_asset_id": item.image_asset_id,
        "cutout_asset_id": item.cutout_asset_id,
        "tags": item.tags,
        "size_chart_id": item.size_chart_id,
        "embedding": list(item.embedding) if item.embedding is not None else None,
        "status": item.status,
    }


async def record_view(
    session: AsyncSession,
    user_id: UUID,
    *,
    source: str,
    garment_id: UUID,
) -> None:
    await repo.upsert_recently_viewed(
        session,
        user_id=user_id,
        garment_source=source,
        garment_id=garment_id,
    )


async def list_recently_viewed(
    session: AsyncSession,
    user_id: UUID,
) -> RecentlyViewedResponse:
    rows = await repo.list_recently_viewed(session, user_id, limit=50)
    items: list[RecentlyViewedItem] = []
    for row in rows:
        name = brand = image_url = status = None
        if row.garment_source == GarmentSource.LINK.value:
            link = await repo.get_link_item(session, row.garment_id)
            if link:
                name, brand, status = link.name, link.brand, link.status
                image_url = (link.images or [None])[0]
        elif row.garment_source == GarmentSource.CATALOG.value:
            try:
                from app.modules.catalog import service as catalog_service

                cat = await catalog_service.get_item(session, row.garment_id)
                name, brand = cat.name, cat.brand
                image_url = cat.image_url
                status = cat.status
            except Exception:
                pass
        items.append(
            RecentlyViewedItem(
                ref=f"{row.garment_source}:{row.garment_id}",
                source=row.garment_source,  # type: ignore[arg-type]
                id=row.garment_id,
                viewed_at=row.viewed_at,
                name=name,
                brand=brand,
                image_url=image_url,
                status=status,
            )
        )
    return RecentlyViewedResponse(items=items)


async def delete_recently_viewed(
    session: AsyncSession,
    user_id: UUID,
    ref: str,
) -> None:
    try:
        parsed = GarmentRef.parse(ref)
    except Exception as exc:
        raise AppError(code="invalid_garment_ref", message=str(exc), status_code=400) from exc
    ok = await repo.delete_recently_viewed(
        session,
        user_id=user_id,
        garment_source=parsed.source.value,
        garment_id=parsed.id,
    )
    if not ok:
        raise NotFound(message="Recently viewed item not found")


async def save_to_wardrobe(
    session: AsyncSession,
    user_id: UUID,
    ref: str,
) -> SaveToWardrobeResponse:
    """Copy a recently-viewed / link / catalog item into the closet via wardrobe.service."""
    try:
        parsed = GarmentRef.parse(ref)
    except Exception as exc:
        raise AppError(code="invalid_garment_ref", message=str(exc), status_code=400) from exc

    from app.modules.wardrobe import service as wardrobe_service

    if hasattr(wardrobe_service, "save_from_garment_ref"):
        garment = await wardrobe_service.save_from_garment_ref(session, user_id, parsed)
    elif hasattr(wardrobe_service, "create_from_ref"):
        garment = await wardrobe_service.create_from_ref(session, user_id, parsed)
    else:
        # Minimal fallback until wardrobe exposes a dedicated helper
        payload: dict[str, Any] = {
            "source": "link" if parsed.source == GarmentSource.LINK else "catalog_copy",
            "source_ref": parsed.key(),
        }
        if parsed.source == GarmentSource.LINK:
            link = await repo.get_link_item(session, parsed.id)
            if link is None:
                raise NotFound(message="Link item not found")
            payload.update(
                {
                    "image_asset_id": link.image_asset_id,
                    "name": link.name,
                    "brand": link.brand,
                    "tags": link.tags,
                    "cutout_asset_id": link.cutout_asset_id,
                    "embedding": list(link.embedding) if link.embedding is not None else None,
                }
            )
        else:
            from app.modules.catalog import service as catalog_service

            view = await catalog_service.get_garment_ref(session, parsed.id)
            payload.update(
                {
                    "image_asset_id": view.image_asset_id,
                    "name": view.name,
                    "brand": view.brand,
                    "tags": view.tags,
                    "cutout_asset_id": view.cutout_asset_id,
                    "embedding": view.embedding,
                }
            )
        if hasattr(wardrobe_service, "create_copy"):
            garment = await wardrobe_service.create_copy(session, user_id, payload)
        else:
            raise AppError(
                code="wardrobe_unavailable",
                message="wardrobe.service.save_from_garment_ref is not available yet",
                status_code=503,
            )

    garment_id = garment.id if hasattr(garment, "id") else UUID(str(garment["id"]))
    return SaveToWardrobeResponse(
        garment_id=garment_id,
        ref=f"closet:{garment_id}",
    )
