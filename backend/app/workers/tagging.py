"""Garment image pipeline worker: normalise → rembg → tag → embed → publish."""

from __future__ import annotations

import hashlib
import io
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import blob
from app.core.db import SessionLocal
from app.core.ids import new_id
from app.core.jobs import Job, get_job, set_job_status
from app.core.providers import openai_client
from app.core.sse import publish_event
from app.core.types import JobStatus
from app.modules.media import service as media_service
from app.modules.wardrobe import service as wardrobe_service
from app.modules.wardrobe.tags import GarmentTags

logger = logging.getLogger(__name__)

MAX_EDGE = 2048
STAGE_ORDER = ("normalise", "cutout", "tag", "embed", "publish")


async def process_tagging_job(job_id: UUID) -> None:
    async with SessionLocal() as session:
        try:
            job = await get_job(session, job_id)
            if job is None:
                logger.warning("tagging job %s not found", job_id)
                return
            if job.status in {JobStatus.SUCCEEDED.value, JobStatus.FAILED.value}:
                return

            await set_job_status(session, job, JobStatus.RUNNING, progress=5)
            await session.commit()

            payload = job.payload or {}
            garment_id = UUID(payload["garment_id"])
            reembed_only = bool(payload.get("reembed_only"))

            garment = await wardrobe_service.worker_get_garment(session, garment_id)
            if garment is None:
                await set_job_status(
                    session,
                    job,
                    JobStatus.FAILED,
                    error="garment_not_found",
                )
                await session.commit()
                return

            if reembed_only:
                await _stage_embed(session, job, garment)
                await _stage_publish(session, job, garment)
                await session.commit()
                return

            image_asset_id = garment.image_asset_id
            if image_asset_id is None and payload.get("image_asset_id"):
                image_asset_id = UUID(payload["image_asset_id"])
            if image_asset_id is None:
                await set_job_status(
                    session, job, JobStatus.FAILED, error="missing_image_asset"
                )
                await wardrobe_service.worker_update_pipeline(
                    session, garment, status="needs_review", pipeline_stage="failed"
                )
                await session.commit()
                return

            try:
                normalised = await _stage_normalise(session, job, garment, image_asset_id)
                cutout = await _stage_cutout(session, job, garment, normalised)
                tags = await _stage_tag(session, job, garment, cutout)
                await _stage_embed(session, job, garment, tags=tags)
                await _stage_publish(session, job, garment)
            except Exception as exc:
                logger.exception("tagging job %s failed: %s", job_id, exc)
                await wardrobe_service.worker_update_pipeline(
                    session,
                    garment,
                    status="needs_review",
                    pipeline_stage=garment.pipeline_stage or "failed",
                )
                await set_job_status(
                    session,
                    job,
                    JobStatus.FAILED,
                    error=str(exc)[:2000],
                )
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def _stage_normalise(
    session: AsyncSession,
    job: Job,
    garment: Any,
    image_asset_id: UUID,
) -> dict[str, Any]:
    """Validate, EXIF-transpose, max 2048, WebP; rewrite garments blob."""
    if garment.pipeline_stage in STAGE_ORDER and STAGE_ORDER.index(
        garment.pipeline_stage or "queued"
    ) >= STAGE_ORDER.index("normalise"):
        # already past this stage — reload asset bytes
        asset = await media_service.get_asset(session, image_asset_id, require_owner=False)
        data = await blob.download_bytes(asset.container, asset.blob_path)
        return {
            "bytes": data,
            "asset_id": asset.id,
            "container": asset.container,
            "path": asset.blob_path,
            "width": asset.width,
            "height": asset.height,
            "sha256": asset.sha256,
        }

    await set_job_status(session, job, JobStatus.RUNNING, progress=15)
    asset = await media_service.get_asset(session, image_asset_id, require_owner=False)
    raw = await blob.download_bytes(asset.container, asset.blob_path)
    webp_bytes, width, height = _normalise_image(raw)
    digest = hashlib.sha256(webp_bytes).hexdigest()
    path = asset.blob_path
    # keep same path; overwrite with normalised webp
    if not path.endswith(".webp"):
        path = blob.blob_path(garment.owner_id, asset.id, "original.webp")
    await blob.upload_bytes(asset.container, path, webp_bytes, content_type="image/webp")
    await media_service.update_meta(
        session,
        asset.id,
        width=width,
        height=height,
        sha256=digest,
        content_type="image/webp",
        blob_path=path if path != asset.blob_path else None,
    )

    await wardrobe_service.worker_update_pipeline(
        session, garment, pipeline_stage="normalise", status="processing"
    )
    return {
        "bytes": webp_bytes,
        "asset_id": asset.id,
        "container": asset.container,
        "path": path,
        "width": width,
        "height": height,
        "sha256": digest,
    }


def _normalise_image(raw: bytes) -> tuple[bytes, int, int]:
    from PIL import Image, ImageOps

    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except Exception:
        pass

    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    # strip EXIF by rebuilding
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")

    w, h = img.size
    scale = min(1.0, MAX_EDGE / max(w, h))
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="WEBP", quality=90, method=4)
    out = buf.getvalue()
    return out, img.size[0], img.size[1]


async def _stage_cutout(
    session: AsyncSession,
    job: Job,
    garment: Any,
    normalised: dict[str, Any],
) -> dict[str, Any]:
    if garment.cutout_asset_id is not None and garment.pipeline_stage in {
        "cutout",
        "tag",
        "embed",
        "publish",
    }:
        asset = await media_service.get_asset(
            session, garment.cutout_asset_id, require_owner=False
        )
        data = await blob.download_bytes(asset.container, asset.blob_path)
        return {
            "bytes": data,
            "asset_id": asset.id,
            "container": asset.container,
            "path": asset.blob_path,
            "width": asset.width,
            "height": asset.height,
        }

    await set_job_status(session, job, JobStatus.RUNNING, progress=35)
    cutout_bytes, width, height = _remove_background(normalised["bytes"])
    digest = hashlib.sha256(cutout_bytes).hexdigest()
    cutout_id = new_id()
    path = blob.blob_path(garment.owner_id, cutout_id, "cutout.webp")
    await blob.ensure_containers()
    await blob.upload_bytes("garments-cutout", path, cutout_bytes, content_type="image/webp")
    asset = await media_service.register_internal_asset(
        session,
        owner_id=garment.owner_id,
        kind="cutout",
        container="garments-cutout",
        blob_path=path,
        content_type="image/webp",
        width=width,
        height=height,
        sha256=digest,
        asset_id=cutout_id,
    )
    await wardrobe_service.worker_update_pipeline(
        session,
        garment,
        cutout_asset_id=asset.id,
        pipeline_stage="cutout",
        status="processing",
    )
    return {
        "bytes": cutout_bytes,
        "asset_id": asset.id,
        "container": "garments-cutout",
        "path": path,
        "width": width,
        "height": height,
    }


def _remove_background(image_bytes: bytes) -> tuple[bytes, int, int]:
    """rembg cutout; on failure return a transparent-capable copy stub."""
    from PIL import Image

    try:
        from rembg import remove

        out = remove(image_bytes)
        img = Image.open(io.BytesIO(out)).convert("RGBA")
    except Exception as exc:
        logger.warning("rembg failed (%s); using transparent-capable stub copy", exc)
        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")

    # tight bbox crop when alpha present
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)

    buf = io.BytesIO()
    img.save(buf, format="WEBP", quality=90, method=4)
    return buf.getvalue(), img.size[0], img.size[1]


def _coerce_tag_payload(raw: dict[str, Any], *, hint: str = "") -> dict[str, Any]:
    """Normalize LLM / heuristic tag dict so GarmentTags validation rarely wipes all fields."""
    from app.modules.bff.mappers import infer_category_from_text, normalize_category_label

    data = dict(raw or {})
    category = normalize_category_label(data.get("category"))
    if category not in {
        "top",
        "bottom",
        "dress",
        "outerwear",
        "footwear",
        "bag",
        "accessory",
        "jewellery",
        "swimwear",
        "underwear",
        "activewear",
        "set",
    }:
        category = infer_category_from_text(
            data.get("name"),
            data.get("subcategory"),
            data.get("brand"),
            hint,
        )
    if category:
        data["category"] = category

    layering = str(data.get("layering_role") or "").strip().lower()
    if layering not in {"base", "mid", "outer", "standalone"}:
        if category == "outerwear":
            data["layering_role"] = "outer"
        elif category in {"dress", "set"}:
            data["layering_role"] = "standalone"
        elif category == "top":
            sub = f"{data.get('subcategory') or ''} {data.get('name') or ''} {hint}".lower()
            data["layering_role"] = (
                "mid"
                if any(k in sub for k in ("hoodie", "sweat", "sweater", "jumper", "knit", "cardigan"))
                else "base"
            )
        else:
            data.pop("layering_role", None)
    else:
        data["layering_role"] = layering

    # Drop enum fields that would invalidate the whole model; keep the rest.
    soft_enums = {
        "gender_target": {"men", "women", "unisex"},
        "color_family": {"neutral", "earth", "pastel", "jewel", "bright", "dark"},
        "undertone": {"warm", "cool", "neutral"},
        "pattern": {
            "solid",
            "stripe",
            "check",
            "plaid",
            "houndstooth",
            "floral",
            "polka",
            "animal",
            "geometric",
            "abstract",
            "graphic",
            "logo",
            "camo",
            "tie-dye",
            "paisley",
        },
        "pattern_scale": {"small", "medium", "large"},
        "texture": {"smooth", "ribbed", "textured", "fuzzy", "sheer", "glossy"},
        "weight": {"light", "mid", "heavy"},
        "fit": {"skinny", "slim", "regular", "relaxed", "oversized"},
        "length": {"cropped", "regular", "longline", "mini", "midi", "maxi", "ankle", "full"},
        "statement_level": {"basic", "accent", "statement"},
    }
    for key, allowed in soft_enums.items():
        val = data.get(key)
        if val is None:
            continue
        low = str(val).strip().lower()
        if low not in allowed:
            data.pop(key, None)
        else:
            data[key] = low

    seasons = data.get("seasons")
    if isinstance(seasons, list):
        data["seasons"] = [
            s for s in seasons if str(s).lower() in {"spring", "summer", "autumn", "winter"}
        ]

    return data


async def _stage_tag(
    session: AsyncSession,
    job: Job,
    garment: Any,
    cutout: dict[str, Any],
) -> GarmentTags:
    if garment.pipeline_stage in {"tag", "embed", "publish"} and garment.tags:
        return GarmentTags.model_validate(garment.tags)

    await set_job_status(session, job, JobStatus.RUNNING, progress=55)
    import base64

    b64 = base64.b64encode(cutout["bytes"]).decode("ascii")
    data_url = f"data:image/webp;base64,{b64}"
    hint_bits = []
    if garment.name:
        hint_bits.append(f"name: {garment.name}")
    if garment.brand:
        hint_bits.append(f"brand: {garment.brand}")
    hint = "; ".join(hint_bits) if hint_bits else "closet upload"

    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "You are a fashion tagging expert. Return JSON with a 'garments' array. "
                "Tag each visible garment richly for styling. "
                "category MUST be exactly one of: top, bottom, dress, outerwear, footwear, "
                "bag, accessory, jewellery, swimwear, underwear, activewear, set. "
                "Examples: t-shirt/tee/blouse/hoodie/sweatshirt/sweater → top; "
                "jeans/trousers/skirt → bottom; coat/jacket/parka/blazer → outerwear; "
                "dress → dress; sneakers/boots → footwear. "
                "layering_role: base for tees/shirts, mid for hoodies/sweaters, "
                "outer for jackets/coats, standalone for dresses."
            ),
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": f"Tag this garment image. Context: {hint}",
                },
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]

    try:
        result = await openai_client.chat_json(
            messages=messages,
            schema=GarmentTags.json_schema_for_llm(),
            mini=False,
        )
        garments = result.get("garments") or [result]
        raw = garments[0] if garments else {}
        if isinstance(raw, dict):
            raw = _coerce_tag_payload(raw, hint=hint)
        model_tags = GarmentTags.model_validate(raw)
    except Exception as exc:
        logger.warning("tag LLM failed (%s); using heuristic tags", exc)
        model_tags = GarmentTags.model_validate(
            _coerce_tag_payload({"name": garment.name, "brand": garment.brand}, hint=hint)
        )

    current = GarmentTags.model_validate(garment.tags or {})
    merged = current.apply_model_tags(model_tags)
    # stamp model sources
    sources = dict(merged.source or {})
    for key, value in merged.model_dump().items():
        if key in {"confidence", "source", "tag_version"}:
            continue
        if value is None or value == [] or value == {}:
            continue
        sources.setdefault(key, "model")
    merged = merged.model_copy(update={"source": sources})

    await wardrobe_service.worker_update_pipeline(
        session,
        garment,
        tags=merged.model_dump(),
        pipeline_stage="tag",
        status="processing",
        name=merged.name,
        brand=merged.brand,
    )
    return merged


async def _stage_embed(
    session: AsyncSession,
    job: Job,
    garment: Any,
    tags: GarmentTags | None = None,
) -> list[float]:
    await set_job_status(session, job, JobStatus.RUNNING, progress=75)
    if tags is None:
        tags = GarmentTags.model_validate(garment.tags or {})
    description = tags.canonical_description()
    vectors = await openai_client.embed_texts([description])
    embedding = vectors[0]
    await wardrobe_service.worker_update_pipeline(
        session,
        garment,
        embedding=embedding,
        pipeline_stage="embed",
        status="processing",
    )
    return embedding


async def _stage_publish(session: AsyncSession, job: Job, garment: Any) -> None:
    await set_job_status(session, job, JobStatus.RUNNING, progress=90)
    await wardrobe_service.worker_update_pipeline(
        session,
        garment,
        status="ready",
        pipeline_stage="publish",
    )
    await publish_event(
        garment.owner_id,
        "garment.ready",
        {
            "garment_id": str(garment.id),
            "status": "ready",
            "category": garment.category,
            "name": garment.name,
        },
    )
    await set_job_status(
        session,
        job,
        JobStatus.SUCCEEDED,
        progress=100,
        result={"garment_id": str(garment.id), "status": "ready"},
    )


async def handle_message(message: dict[str, Any]) -> None:
    """Queue consumer entry — expects {job_id, kind}."""
    job_id = message.get("job_id")
    if not job_id:
        return
    await process_tagging_job(UUID(job_id))
