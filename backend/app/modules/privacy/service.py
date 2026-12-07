"""Privacy public service — export/erase request lifecycle."""

from __future__ import annotations

import io
import json
import logging
import zipfile
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import blob
from app.core.errors import AppError
from app.core.ids import new_id
from app.core.jobs import enqueue_job
from app.core.sse import publish_event
from app.core.types import JobKind
from app.modules.privacy import repo
from app.modules.privacy.schemas import (
    ExportAccepted,
    PrivacyRequestListResponse,
    PrivacyRequestOut,
)

logger = logging.getLogger(__name__)

# Tables keyed by user_id that privacy erase should clear (schema.table).
ERASE_TABLES: tuple[tuple[str, str], ...] = (
    ("stylist", "user_memories"),
    ("stylist", "messages"),
    ("stylist", "conversations"),
    ("notifications", "notifications"),
    ("notifications", "push_subscriptions"),
    ("outfits", "outfit_items"),  # via outfits join — handled separately
    ("outfits", "outfits"),
    ("tryon", "tryon_results"),
    ("tryon", "tryon_sessions"),
    ("tryon", "person_photos"),
    ("sizing", "size_recommendations"),
    ("sizing", "body_measurements"),
    ("feed", "feed_events"),
    ("feed", "feed_impressions"),
    ("ingest", "recently_viewed"),
    ("wardrobe", "wear_log"),
    ("wardrobe", "garments"),
    ("media", "media_assets"),
    ("profile", "taste_vectors"),
    ("profile", "style_preferences"),
    ("profile", "profiles"),
    ("consent", "consent_records"),
    ("privacy", "privacy_requests"),
)


async def request_export(session: AsyncSession, user_id: UUID) -> ExportAccepted:
    row = await repo.create_request(session, user_id=user_id, action="export")
    job = await enqueue_job(
        session,
        kind=JobKind.PRIVACY,
        user_id=user_id,
        payload={
            "action": "export",
            "user_id": str(user_id),
            "request_id": str(row.id),
        },
    )
    await repo.update_request(session, row, job_id=job.id, status="queued")
    return ExportAccepted(request_id=row.id, job_id=job.id, status="queued")


async def list_requests(
    session: AsyncSession, user_id: UUID
) -> PrivacyRequestListResponse:
    rows = await repo.list_requests(session, user_id)
    return PrivacyRequestListResponse(
        items=[PrivacyRequestOut.model_validate(r) for r in rows]
    )


async def _json_dump(obj: Any) -> bytes:
    return json.dumps(obj, default=str, indent=2).encode("utf-8")


async def build_export_zip(
    session: AsyncSession,
    user_id: UUID,
) -> tuple[bytes, dict[str, Any]]:
    """Collect JSON snapshots + media blobs into a zip archive."""
    export: dict[str, Any] = {"user_id": str(user_id), "tables": {}}

    queries = {
        "profile": "SELECT row_to_json(t) FROM profile.profiles t WHERE user_id = :uid",
        "style_preferences": (
            "SELECT row_to_json(t) FROM profile.style_preferences t WHERE user_id = :uid"
        ),
        "wardrobe_garments": (
            "SELECT coalesce(json_agg(row_to_json(t)), '[]'::json) "
            "FROM wardrobe.garments t WHERE owner_id = :uid"
        ),
        "wear_log": (
            "SELECT coalesce(json_agg(row_to_json(t)), '[]'::json) "
            "FROM wardrobe.wear_log t WHERE user_id = :uid"
        ),
        "outfits": (
            "SELECT coalesce(json_agg(row_to_json(t)), '[]'::json) "
            "FROM outfits.outfits t WHERE user_id = :uid"
        ),
        "stylist_conversations": (
            "SELECT coalesce(json_agg(row_to_json(t)), '[]'::json) "
            "FROM stylist.conversations t WHERE user_id = :uid"
        ),
        "stylist_memories": (
            "SELECT coalesce(json_agg(row_to_json(t)), '[]'::json) "
            "FROM stylist.user_memories t WHERE user_id = :uid"
        ),
        "notifications": (
            "SELECT coalesce(json_agg(row_to_json(t)), '[]'::json) "
            "FROM notifications.notifications t WHERE user_id = :uid"
        ),
        "consent_records": (
            "SELECT coalesce(json_agg(row_to_json(t)), '[]'::json) "
            "FROM consent.consent_records t WHERE user_id = :uid"
        ),
    }

    for key, sql in queries.items():
        try:
            result = await session.execute(text(sql), {"uid": user_id})
            export["tables"][key] = result.scalar()
        except Exception as exc:
            logger.debug("export query %s failed: %s", key, exc)
            export["tables"][key] = None

    buf = io.BytesIO()
    image_count = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("export.json", await _json_dump(export))

        try:
            from app.modules.media import service as media_service

            assets = await media_service.list_for_owner(session, user_id)
            for asset in assets:
                try:
                    data = await blob.download_bytes(asset.container, asset.blob_path)
                    name = asset.blob_path.split("/")[-1] or "file.bin"
                    zf.writestr(f"images/{asset.id}_{name}", data)
                    image_count += 1
                except Exception:
                    logger.debug("export image skip %s", asset.id, exc_info=True)
        except Exception:
            logger.debug("media listing unavailable", exc_info=True)

    meta = {"image_count": image_count, "bytes": buf.tell()}
    return buf.getvalue(), meta


async def run_export(
    session: AsyncSession,
    *,
    user_id: UUID,
    request_id: UUID,
) -> dict[str, Any]:
    row = await repo.get_request(session, request_id)
    if row is None:
        raise AppError(code="privacy_request_missing", message="Privacy request not found")

    await repo.update_request(session, row, status="running")
    await session.flush()

    zip_bytes, meta = await build_export_zip(session, user_id)
    asset_id = new_id()
    path = blob.blob_path(user_id, asset_id, "export.zip")
    await blob.ensure_containers()
    await blob.upload_bytes("exports", path, zip_bytes, content_type="application/zip")

    try:
        from app.modules.media import service as media_service

        await media_service.register_internal_asset(
            session,
            owner_id=user_id,
            kind="export",
            container="exports",
            blob_path=path,
            content_type="application/zip",
            asset_id=asset_id,
        )
    except Exception:
        logger.debug("export asset register skipped", exc_info=True)

    download_url = blob.signed_read_url("exports", path)
    result = {
        "asset_id": str(asset_id),
        "blob_path": path,
        "download_url": download_url,
        **meta,
    }
    await repo.update_request(session, row, status="ready", result=result)
    await publish_event(
        user_id,
        "export.ready",
        {"request_id": str(request_id), **result},
    )
    return result


async def run_erase(session: AsyncSession, *, user_id: UUID) -> dict[str, Any]:
    """Erase user data across modules via service helpers + raw SQL deletes."""
    deleted: dict[str, int] = {}

    # Delete media blobs first via service
    try:
        from app.modules.media import service as media_service

        assets = await media_service.list_for_owner(session, user_id)
        for asset in assets:
            try:
                await media_service.delete_asset_and_blob(
                    session, asset.id, owner_id=user_id
                )
            except Exception:
                logger.debug("erase media skip %s", asset.id, exc_info=True)
        deleted["media_assets"] = len(assets)
    except Exception:
        logger.debug("media erase unavailable", exc_info=True)

    # Outfit items referenced by user's outfits
    try:
        await session.execute(
            text(
                "DELETE FROM outfits.outfit_items WHERE outfit_id IN "
                "(SELECT id FROM outfits.outfits WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
    except Exception:
        logger.debug("outfit_items erase skipped", exc_info=True)

    # Stylist messages for user's conversations
    try:
        await session.execute(
            text(
                "DELETE FROM stylist.messages WHERE conversation_id IN "
                "(SELECT id FROM stylist.conversations WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
    except Exception:
        logger.debug("stylist messages erase skipped", exc_info=True)

    for schema, table in ERASE_TABLES:
        if table in {"outfit_items", "messages", "media_assets"}:
            continue
        col = "owner_id" if table in {"garments", "media_assets"} else "user_id"
        if table == "media_assets":
            continue
        sql = f"DELETE FROM {schema}.{table} WHERE {col} = :uid"  # noqa: S608
        try:
            result = await session.execute(text(sql), {"uid": user_id})
            deleted[f"{schema}.{table}"] = int(result.rowcount or 0)
        except Exception as exc:
            logger.debug("erase %s.%s failed: %s", schema, table, exc)

    # Anonymise identity user (keep row for FK integrity / audit)
    try:
        from app.modules.identity import service as identity_service

        await identity_service.anonymize_erased_user(session, user_id)
    except Exception:
        logger.exception("identity anonymise failed for %s", user_id)

    await session.flush()
    return {"deleted": deleted, "status": "erased"}
