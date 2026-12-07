"""Wardrobe public service — closet CRUD, tags, wear log, insights."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Forbidden, NotFound
from app.core.jobs import enqueue_job
from app.core.types import GarmentRef, GarmentSource, JobKind
from app.modules.media import service as media_service
from app.modules.wardrobe import repo
from app.modules.wardrobe.models import Garment
from app.modules.wardrobe.schemas import (
    CategoryCount,
    ClosetGap,
    ColorCount,
    TagsPatch,
    WardrobeInsights,
    WardrobeItemCreate,
    WardrobeItemOut,
    WardrobeItemPatch,
    WardrobeListResponse,
    WearLogOut,
    WornRequest,
)
from app.modules.wardrobe.tags import GarmentTags


async def _cutout_url(session: AsyncSession, garment: Garment) -> str | None:
    if garment.cutout_asset_id is None:
        return None
    try:
        asset = await media_service.get_asset(
            session,
            garment.cutout_asset_id,
            owner_id=garment.owner_id,
            require_owner=False,
        )
        return media_service.signed_url_for_asset(asset)
    except NotFound:
        return None


async def _image_url(session: AsyncSession, garment: Garment) -> str | None:
    if garment.image_asset_id is None:
        return None
    try:
        asset = await media_service.get_asset(
            session,
            garment.image_asset_id,
            owner_id=garment.owner_id,
            require_owner=False,
        )
        return media_service.signed_url_for_asset(asset)
    except NotFound:
        return None


async def _to_out(
    session: AsyncSession,
    garment: Garment,
    *,
    job_id: UUID | None = None,
) -> WardrobeItemOut:
    # After flush(), server onupdate cols (updated_at) are expired; refresh so
    # AsyncSession does not raise MissingGreenlet on attribute access.
    try:
        from sqlalchemy import inspect as sa_inspect

        insp = sa_inspect(garment)
        if insp.expired or insp.unloaded:
            await session.refresh(garment)
    except Exception:
        try:
            await session.refresh(garment)
        except Exception:
            pass
    tags = garment.tags
    if isinstance(tags, dict):
        try:
            tags = GarmentTags.model_validate(tags)
        except Exception:
            pass
    return WardrobeItemOut(
        id=garment.id,
        owner_id=garment.owner_id,
        source=garment.source,  # type: ignore[arg-type]
        source_ref=garment.source_ref,
        image_asset_id=garment.image_asset_id,
        cutout_asset_id=garment.cutout_asset_id,
        status=garment.status,  # type: ignore[arg-type]
        name=garment.name,
        brand=garment.brand,
        category=garment.category,
        subcategory=garment.subcategory,
        primary_color=garment.primary_color,
        formality=garment.formality,
        seasons=list(garment.seasons) if garment.seasons else None,
        occasions=list(garment.occasions) if garment.occasions else None,
        tags=tags,
        favourite=bool(garment.favourite),
        wear_count=garment.wear_count or 0,
        last_worn_at=garment.last_worn_at,
        archived=bool(garment.archived),
        notes=garment.notes,
        image_url=await _image_url(session, garment),
        cutout_url=await _cutout_url(session, garment),
        created_at=garment.created_at,
        updated_at=garment.updated_at,
        job_id=job_id,
    )


async def get_garment_ref(session: AsyncSession, garment_id: UUID) -> dict[str, Any]:
    """
    Dict suitable for GarmentRef consumers:
    source closet, id, cutout URL helper, tags, embedding.
    """
    garment = await repo.get_garment(session, garment_id)
    if garment is None:
        raise NotFound(message="Garment not found")

    async def cutout_url() -> str | None:
        return await _cutout_url(session, garment)

    return {
        "source": GarmentSource.CLOSET.value,
        "id": garment.id,
        "cutout_url": await cutout_url(),
        "cutout_url_fn": cutout_url,
        "tags": garment.tags or {},
        "embedding": list(garment.embedding) if garment.embedding is not None else None,
        "name": garment.name,
        "brand": garment.brand,
        "category": garment.category,
        "status": garment.status,
        "image_asset_id": garment.image_asset_id,
        "cutout_asset_id": garment.cutout_asset_id,
        "owner_id": garment.owner_id,
    }


async def list_items(
    session: AsyncSession,
    owner_id: UUID,
    *,
    category: str | None = None,
    primary_color: str | None = None,
    season: str | None = None,
    occasion: str | None = None,
    status: str | None = None,
    favourite: bool | None = None,
    include_archived: bool = False,
    q: str | None = None,
    sort: str = "recent",
    cursor: str | None = None,
    limit: int = 40,
) -> WardrobeListResponse:
    rows, next_cursor = await repo.list_garments(
        session,
        owner_id,
        category=category,
        primary_color=primary_color,
        season=season,
        occasion=occasion,
        status=status,
        favourite=favourite,
        include_archived=include_archived,
        q=q,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )
    items = [await _to_out(session, g) for g in rows]
    return WardrobeListResponse(items=items, next_cursor=next_cursor)


async def create_items(
    session: AsyncSession,
    owner_id: UUID,
    body: WardrobeItemCreate,
) -> list[WardrobeItemOut]:
    created: list[WardrobeItemOut] = []
    for asset_id in body.image_asset_ids:
        asset = await media_service.get_asset(
            session, asset_id, owner_id=owner_id, require_owner=True
        )
        if asset.kind not in {"garment", "ootd"}:
            raise AppError(
                code="invalid_media_kind",
                message="Wardrobe items require garment or ootd media assets",
                status_code=400,
            )
        garment = await repo.create_garment(
            session,
            owner_id=owner_id,
            image_asset_id=asset.id,
            source=body.source,
            source_ref=body.source_ref,
            name=body.name,
            brand=body.brand,
            status="pending",
        )
        job = await enqueue_job(
            session,
            kind=JobKind.TAGGING,
            user_id=owner_id,
            payload={
                "garment_id": str(garment.id),
                "image_asset_id": str(asset.id),
                "source": body.source,
            },
        )
        garment.status = "processing"
        await session.flush()
        created.append(await _to_out(session, garment, job_id=job.id))
    return created


async def get_item(
    session: AsyncSession,
    owner_id: UUID,
    garment_id: UUID,
) -> WardrobeItemOut:
    garment = await repo.get_owned_garment(session, garment_id, owner_id)
    if garment is None:
        raise NotFound(message="Garment not found")
    return await _to_out(session, garment)


async def patch_item(
    session: AsyncSession,
    owner_id: UUID,
    garment_id: UUID,
    body: WardrobeItemPatch,
) -> WardrobeItemOut:
    garment = await repo.get_owned_garment(session, garment_id, owner_id)
    if garment is None:
        raise NotFound(message="Garment not found")
    fields = body.model_dump(exclude_unset=True)
    await repo.update_garment_fields(session, garment, fields)
    return await _to_out(session, garment)


async def delete_item(
    session: AsyncSession,
    owner_id: UUID,
    garment_id: UUID,
) -> None:
    garment = await repo.get_owned_garment(session, garment_id, owner_id)
    if garment is None:
        raise NotFound(message="Garment not found")
    image_id = garment.image_asset_id
    cutout_id = garment.cutout_asset_id
    await repo.soft_delete(session, garment)
    if image_id is not None:
        try:
            await media_service.delete_asset_and_blob(session, image_id, owner_id=owner_id)
        except (NotFound, Forbidden):
            pass
    if cutout_id is not None:
        try:
            await media_service.delete_asset_and_blob(session, cutout_id, owner_id=owner_id)
        except (NotFound, Forbidden):
            pass


async def patch_tags(
    session: AsyncSession,
    owner_id: UUID,
    garment_id: UUID,
    body: TagsPatch,
) -> WardrobeItemOut:
    garment = await repo.get_owned_garment(session, garment_id, owner_id)
    if garment is None:
        raise NotFound(message="Garment not found")
    current = GarmentTags.model_validate(garment.tags or {})
    merged = current.merge_user_edits(body.tags)
    await repo.set_tags(session, garment, merged.model_dump())
    # re-embed after user tag edits
    job = await enqueue_job(
        session,
        kind=JobKind.TAGGING,
        user_id=owner_id,
        payload={
            "garment_id": str(garment.id),
            "image_asset_id": str(garment.image_asset_id) if garment.image_asset_id else None,
            "reembed_only": True,
        },
    )
    return await _to_out(session, garment, job_id=job.id)


async def mark_worn(
    session: AsyncSession,
    owner_id: UUID,
    garment_id: UUID,
    body: WornRequest,
) -> WearLogOut:
    garment = await repo.get_owned_garment(session, garment_id, owner_id)
    if garment is None:
        raise NotFound(message="Garment not found")
    worn_on = body.worn_on or date.today()
    entry = await repo.add_wear(
        session,
        user_id=owner_id,
        garment_id=garment_id,
        outfit_id=body.outfit_id,
        worn_on=worn_on,
        note=body.note,
    )
    return WearLogOut(
        id=entry.id,
        garment_id=entry.garment_id,
        outfit_id=entry.outfit_id,
        worn_on=entry.worn_on,
        note=entry.note,
        wear_count=garment.wear_count or 0,
    )


def _detect_gaps(
    categories: set[str],
    by_color: list[tuple[str, int]],
) -> list[ClosetGap]:
    gaps: list[ClosetGap] = []
    expected = {
        "top": "No tops — add shirts, knits or tees",
        "bottom": "No bottoms — add trousers, jeans or skirts",
        "outerwear": "No outerwear — useful for colder days",
        "footwear": "No footwear logged yet",
    }
    for cat, message in expected.items():
        if cat not in categories:
            gaps.append(ClosetGap(code=f"missing_{cat}", message=message))

    neutrals = {"black", "white", "grey", "gray", "navy", "beige", "cream", "brown"}
    color_names = {c.lower() for c, _ in by_color}
    if "outerwear" in categories and not (color_names & neutrals):
        gaps.append(
            ClosetGap(
                code="no_neutral_outerwear",
                message="No neutral outerwear — hard to pair with everything",
            )
        )
    if categories and len(by_color) == 1:
        gaps.append(
            ClosetGap(
                code="low_color_variety",
                message="Closet is dominated by one colour — mix in a contrast piece",
            )
        )
    return gaps


async def insights(session: AsyncSession, owner_id: UUID) -> WardrobeInsights:
    counts = await repo.insight_counts(session, owner_id)
    by_category = await repo.count_by_category(session, owner_id)
    by_color = await repo.count_by_color(session, owner_id)
    categories = {c for c, _ in by_category}
    return WardrobeInsights(
        total_items=counts["total_items"],
        ready_items=counts["ready_items"],
        by_category=[CategoryCount(category=c, count=n) for c, n in by_category],
        by_color=[ColorCount(color=c, count=n) for c, n in by_color],
        favourites=counts["favourites"],
        unworn_30d=counts["unworn_30d"],
        gaps=_detect_gaps(categories, by_color),
    )


async def save_from_garment_ref(
    session: AsyncSession,
    owner_id: UUID,
    ref: GarmentRef,
) -> WardrobeItemOut:
    """Copy a link/catalog garment into the closet (used by ingest recently-viewed)."""
    if ref.source == GarmentSource.CLOSET:
        return await get_item(session, owner_id, ref.id)

    name = brand = None
    image_asset_id = cutout_asset_id = None
    tags: dict[str, Any] | None = None
    embedding: list[float] | None = None
    source = "catalog_copy"
    status = "ready"

    if ref.source == GarmentSource.LINK:
        from app.modules.ingest import service as ingest_service

        view = await ingest_service.get_garment_ref(session, ref.id)
        name = view.get("name")
        brand = view.get("brand")
        image_asset_id = view.get("image_asset_id")
        cutout_asset_id = view.get("cutout_asset_id")
        tags = view.get("tags")
        embedding = view.get("embedding")
        source = "link"
        if view.get("status") != "ready":
            status = "pending"
    elif ref.source == GarmentSource.CATALOG:
        from app.modules.catalog import service as catalog_service

        view = await catalog_service.get_garment_ref(session, ref.id)
        name = view.name
        brand = view.brand
        image_asset_id = view.image_asset_id
        cutout_asset_id = view.cutout_asset_id
        tags = view.tags
        embedding = view.embedding
        source = "catalog_copy"
    else:
        raise AppError(code="invalid_source", message=f"Cannot save {ref.source}")

    garment = await repo.create_garment(
        session,
        owner_id=owner_id,
        image_asset_id=image_asset_id,
        source=source,
        source_ref=ref.key(),
        name=name,
        brand=brand,
        status=status,
    )
    if cutout_asset_id:
        garment.cutout_asset_id = cutout_asset_id
    if tags:
        await repo.set_tags(session, garment, tags)
    if embedding is not None:
        garment.embedding = embedding
    await session.flush()

    if status == "pending" and image_asset_id:
        job = await enqueue_job(
            session,
            kind=JobKind.TAGGING,
            user_id=owner_id,
            payload={
                "garment_id": str(garment.id),
                "image_asset_id": str(image_asset_id),
                "source": source,
            },
        )
        garment.status = "processing"
        await session.flush()
        return await _to_out(session, garment, job_id=job.id)
    return await _to_out(session, garment)


async def search(
    session: AsyncSession,
    owner_id: UUID,
    *,
    q: str | None = None,
    category: str | None = None,
    season: str | None = None,
    occasion: str | None = None,
    limit: int = 20,
) -> WardrobeListResponse:
    """Closet search used by stylist agent tools."""
    return await list_items(
        session,
        owner_id,
        category=category,
        season=season,
        occasion=occasion,
        q=q,
        sort="recent",
        limit=limit,
    )


async def recent_wear(
    session: AsyncSession,
    owner_id: UUID,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    rows = await repo.list_recent_wear(session, owner_id, limit=limit)
    return [
        {
            "id": str(r.id),
            "garment_id": str(r.garment_id) if r.garment_id else None,
            "outfit_id": str(r.outfit_id) if r.outfit_id else None,
            "worn_on": r.worn_on.isoformat(),
            "note": r.note,
        }
        for r in rows
    ]


# --- helpers used by workers (via service, not repo) ---


async def worker_get_garment(session: AsyncSession, garment_id: UUID) -> Garment | None:
    return await repo.get_garment(session, garment_id)


async def worker_update_pipeline(
    session: AsyncSession,
    garment: Garment,
    *,
    status: str | None = None,
    pipeline_stage: str | None = None,
    cutout_asset_id: UUID | None = None,
    tags: dict[str, Any] | None = None,
    embedding: list[float] | None = None,
    name: str | None = None,
    brand: str | None = None,
) -> Garment:
    if status is not None:
        garment.status = status
    if pipeline_stage is not None:
        garment.pipeline_stage = pipeline_stage
    if cutout_asset_id is not None:
        garment.cutout_asset_id = cutout_asset_id
    if name is not None and not garment.name:
        garment.name = name
    if brand is not None and not garment.brand:
        garment.brand = brand
    if tags is not None:
        await repo.set_tags(session, garment, tags)
    if embedding is not None:
        garment.embedding = embedding
    garment.updated_at = datetime.now(timezone.utc)
    await session.flush()
    return garment
