"""Local Azure Static Web Apps auth emulator (/.auth/*) for figura-web."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.errors import Unauthorized
from app.modules.consent import service as consent_service
from app.modules.identity import repo as identity_repo

SWA_COOKIE = "FiguraLocalAuth"
SWA_PROVIDER_COOKIE = "FiguraLocalAuthProvider"

router = APIRouter(tags=["swa-auth"])


def _normalize_pem(raw: str) -> str:
    """Container env often stores PEMs with literal \\n — turn them into real newlines."""
    text = (raw or "").strip().strip('"').strip("'")
    if "\\n" in text and "\n" not in text:
        text = text.replace("\\n", "\n")
    return text.strip()


def _require_keys(settings: Settings) -> tuple[str, str]:
    private_key = _normalize_pem(settings.jwt_private_key or "")
    public_key = _normalize_pem(settings.jwt_public_key or "")
    if not private_key or not public_key:
        raise RuntimeError("JWT_PRIVATE_KEY and JWT_PUBLIC_KEY must be set")
    return private_key, public_key


def create_swa_session_token(
    *,
    user_id: UUID,
    role: str,
    onboarding_state: str,
    provider: str,
    email: str | None,
    display_name: str | None,
    settings: Settings | None = None,
) -> str:
    settings = settings or get_settings()
    private_key, _ = _require_keys(settings)
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role,
        "onb": onboarding_state,
        "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=settings.jwt_refresh_ttl_days)).timestamp()),
        "typ": "swa_session",
        "provider": provider,
        "email": email,
        "name": display_name,
    }
    return jwt.encode(payload, private_key, algorithm="RS256")


def decode_swa_session(token: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    _, public_key = _require_keys(settings)
    try:
        payload = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            issuer=settings.jwt_issuer,
        )
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid or expired session") from exc
    if payload.get("typ") != "swa_session":
        raise Unauthorized("Invalid session type")
    return payload


def set_swa_cookies(
    response: Response,
    *,
    token: str,
    provider: str,
    settings: Settings,
) -> None:
    max_age = settings.jwt_refresh_ttl_days * 24 * 60 * 60
    response.set_cookie(
        key=SWA_COOKIE,
        value=token,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
        max_age=max_age,
        path="/",
        domain=settings.refresh_cookie_domain,
    )
    response.set_cookie(
        key=SWA_PROVIDER_COOKIE,
        value=provider,
        httponly=False,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
        max_age=max_age,
        path="/",
        domain=settings.refresh_cookie_domain,
    )


def clear_swa_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(key=SWA_COOKIE, path="/", domain=settings.refresh_cookie_domain)
    response.delete_cookie(
        key=SWA_PROVIDER_COOKIE, path="/", domain=settings.refresh_cookie_domain
    )


def principal_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    provider = payload.get("provider") or "google"
    email = payload.get("email") or ""
    name = payload.get("name")
    claims = []
    if name:
        claims.append({"typ": "name", "val": name})
    if email:
        claims.append({"typ": "email", "val": email})
    return {
        "identityProvider": provider,
        "userId": payload["sub"],
        "userDetails": email,
        "userRoles": ["anonymous", "authenticated"],
        "claims": claims,
    }


async def user_from_request(
    request: Request,
    settings: Settings | None = None,
) -> CurrentUser | None:
    settings = settings or get_settings()
    raw = request.cookies.get(SWA_COOKIE)
    if not raw:
        return None
    try:
        payload = decode_swa_session(raw, settings)
    except Unauthorized:
        return None
    return CurrentUser(
        id=UUID(payload["sub"]),
        role=payload.get("role", "user"),
        onboarding_state=payload.get("onb", "new"),
    )


async def require_user(request: Request) -> CurrentUser:
    user = await user_from_request(request)
    if user is None:
        raise Unauthorized()
    return user


async def _ensure_consents(session: AsyncSession, user_id: UUID) -> None:
    for purpose in ("terms", "privacy", "tryon", "body_photo", "personalisation"):
        try:
            if not await consent_service.is_granted(session, user_id, purpose):
                await consent_service.record_action(
                    session,
                    user_id=user_id,
                    purpose=purpose,
                    action="granted",
                    method="swa_local",
                )
        except Exception:
            pass


async def _upsert_demo_user(
    session: AsyncSession,
    *,
    provider: str,
    email: str,
    sub: str,
    display_name: str,
) -> UUID:
    identity = await identity_repo.get_identity(
        session, provider=provider, provider_subject=sub
    )
    if identity is not None:
        return identity.user_id
    user = await identity_repo.get_user_by_email(session, email)
    if user is None:
        user = await identity_repo.create_user(
            session, email=email, display_name=display_name
        )
    await identity_repo.add_identity(
        session,
        user_id=user.id,
        provider=provider,
        provider_subject=sub,
    )
    return user.id


@router.get("/.auth/me")
async def auth_me(request: Request) -> JSONResponse:
    settings = get_settings()
    raw = request.cookies.get(SWA_COOKIE)
    if not raw:
        return JSONResponse({"clientPrincipal": None})
    try:
        payload = decode_swa_session(raw, settings)
    except Unauthorized:
        return JSONResponse({"clientPrincipal": None})
    return JSONResponse({"clientPrincipal": principal_from_payload(payload)})


@router.get("/.auth/login/{provider}")
async def auth_login(
    provider: Literal["google", "apple"],
    session: Annotated[AsyncSession, Depends(get_db)],
    post_login_redirect_uri: str = Query(default="/"),
) -> RedirectResponse:
    """Dev-only SWA login: creates/finds a stub user and sets the session cookie."""
    settings = get_settings()
    provider_l = provider.lower()
    if provider_l not in {"google", "apple"}:
        return RedirectResponse(url="/", status_code=302)

    email = f"demo@{provider_l}.local"
    sub = f"{provider_l}-demo-sub"
    user_id = await _upsert_demo_user(
        session,
        provider=provider_l,
        email=email,
        sub=sub,
        display_name="Demo User",
    )
    await _ensure_consents(session, user_id)
    user = await identity_repo.get_user_by_id(session, user_id)
    if user is None:
        return RedirectResponse(url="/", status_code=302)
    # Capture scalars before commit (avoids MissingGreenlet on expired ORM attrs).
    uid = user.id
    role = user.role
    onboarding_state = user.onboarding_state
    user_email = user.email
    display = user.display_name
    await session.commit()

    token = create_swa_session_token(
        user_id=uid,
        role=role,
        onboarding_state=onboarding_state,
        provider=provider_l,
        email=user_email,
        display_name=display,
        settings=settings,
    )
    redirect = post_login_redirect_uri or "/"
    if not redirect.startswith("/") or redirect.startswith("//"):
        redirect = "/"
    resp = RedirectResponse(url=redirect, status_code=302)
    set_swa_cookies(resp, token=token, provider=provider_l, settings=settings)
    return resp


@router.get("/.auth/logout")
async def auth_logout(
    post_logout_redirect_uri: str = Query(default="/"),
) -> RedirectResponse:
    settings = get_settings()
    redirect = post_logout_redirect_uri or "/"
    if not redirect.startswith("/") or redirect.startswith("//"):
        redirect = "/"
    resp = RedirectResponse(url=redirect, status_code=302)
    clear_swa_cookies(resp, settings)
    return resp
