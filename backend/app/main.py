from __future__ import annotations

import asyncio
import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.blob import close_blob, ensure_containers
from app.core.config import get_settings
from app.core.errors import AppError, app_error_handler, http_exception_handler
from app.core.logging import setup_logging
from app.core.queue import close_queue
from app.core.redis_client import close_redis, get_redis

logger = logging.getLogger("figura.api")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

# Python slim images often omit these; iOS Safari refuses webp/woff2 as octet-stream.
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("application/manifest+json", ".webmanifest")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.debug)
    await get_redis()
    try:
        # Azurite/Blob can hang forever when unreachable — never block API boot.
        await asyncio.wait_for(ensure_containers(), timeout=3.0)
    except Exception as exc:
        logger.warning("blob container ensure skipped: %s", exc)
    # Seed consent documents
    try:
        from app.core.db import SessionLocal
        from app.modules.consent import service as consent_service

        async with SessionLocal() as session:
            await asyncio.wait_for(consent_service.ensure_documents(session), timeout=5.0)
            await session.commit()
    except Exception as exc:
        logger.warning("consent seed skipped: %s", exc)
    yield
    await close_queue()
    await close_blob()
    await close_redis()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Figura API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=settings.docs_url,
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    _register_routes(app)
    return app


def _register_routes(app: FastAPI) -> None:
    from app.modules.admin.router import router as admin_router
    from app.modules.bff.auth_swa import router as swa_auth_router
    from app.modules.bff.router import router as web_bff_router
    from app.modules.catalog.router import router as catalog_router
    from app.modules.consent.router import router as consent_router
    from app.modules.feed.router import router as feed_router
    from app.modules.identity.router import router as identity_router
    from app.modules.ingest.router import router as ingest_router
    from app.modules.media.router import router as media_router
    from app.modules.notifications.router import router as notifications_router
    from app.modules.outfits.router import router as outfits_router
    from app.modules.privacy.router import router as privacy_router
    from app.modules.profile.router import router as profile_router
    from app.modules.sizing.router import router as sizing_router
    from app.modules.stylist.router import router as stylist_router
    from app.modules.tryon.router import router as tryon_router
    from app.modules.wardrobe.router import router as wardrobe_router
    from app.routers.system import router as system_router

    for r in (
        system_router,
        swa_auth_router,
        web_bff_router,
        identity_router,
        consent_router,
        profile_router,
        media_router,
        wardrobe_router,
        ingest_router,
        catalog_router,
        feed_router,
        sizing_router,
        tryon_router,
        outfits_router,
        stylist_router,
        notifications_router,
        privacy_router,
        admin_router,
    ):
        app.include_router(r)

    _mount_frontend(app)


_STATIC_MEDIA_TYPES = {
    ".webp": "image/webp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".webmanifest": "application/manifest+json",
}


class _FiguraStaticFiles(StaticFiles):
    """StaticFiles with explicit MIME types for formats missing on slim Python images."""

    def file_response(self, full_path, stat_result, scope, status_code: int = 200):  # type: ignore[no-untyped-def]
        from starlette.datastructures import Headers
        from starlette.staticfiles import NotModifiedResponse

        request_headers = Headers(scope=scope)
        media = _STATIC_MEDIA_TYPES.get(Path(str(full_path)).suffix.lower())
        response = FileResponse(
            full_path,
            status_code=status_code,
            stat_result=stat_result,
            media_type=media,
        )
        if self.is_not_modified(response.headers, request_headers):
            return NotModifiedResponse(response.headers)
        return response


def _file_response(path: Path) -> FileResponse:
    media = _STATIC_MEDIA_TYPES.get(path.suffix.lower())
    return FileResponse(path, media_type=media) if media else FileResponse(path)


def _mount_frontend(app: FastAPI) -> None:
    """Serve the built SPA (frontend/dist copied to backend/static in the Azure image)."""
    if not STATIC_DIR.is_dir() or not (STATIC_DIR / "index.html").exists():
        return
    assets = STATIC_DIR / "assets"
    if assets.is_dir():
        app.mount("/assets", _FiguraStaticFiles(directory=assets), name="assets")

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"])
    async def spa_fallback(full_path: str):
        # Never shadow API / auth / docs / health.
        if full_path.startswith(
            ("api/", "v1/", ".auth/", "docs", "openapi.json", "health", "ready", "assets/")
        ):
            raise StarletteHTTPException(status_code=404)
        candidate = STATIC_DIR / full_path
        if full_path and candidate.is_file():
            return _file_response(candidate)
        return _file_response(STATIC_DIR / "index.html")


app = create_app()
