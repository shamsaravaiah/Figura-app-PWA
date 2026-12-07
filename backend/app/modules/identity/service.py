"""Identity public service — auth flows, sessions, account lifecycle."""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import httpx
import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import create_access_token
from app.core.config import Settings, get_settings
from app.core.errors import AppError, Forbidden, NotFound, Unauthorized
from app.core.ids import new_id
from app.core.jobs import enqueue_job
from app.core.providers import otp as otp_provider
from app.core.rate_limit import check_rate_limit
from app.core.types import JobKind
from app.modules.identity import repo
from app.modules.identity.models import User
from app.modules.identity.schemas import (
    DeleteMeResponse,
    OtpStartResponse,
    TokenResponse,
    UserOut,
)

logger = logging.getLogger(__name__)

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
OTP_TTL_SECONDS = 600
OTP_MAX_ATTEMPTS = 5
_jwks_cache: dict[str, Any] = {"keys": None, "fetched_at": None}


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _user_out(user: User) -> UserOut:
    return UserOut.model_validate(user)


def _access_ttl(settings: Settings) -> int:
    return settings.jwt_access_ttl_minutes * 60


async def _issue_tokens(
    session: AsyncSession,
    user: User,
    *,
    family_id: UUID | None = None,
    settings: Settings | None = None,
) -> tuple[str, str, int]:
    """Return (access_token, refresh_raw, expires_in)."""
    settings = settings or get_settings()
    access = create_access_token(
        user_id=user.id,
        role=user.role,
        onboarding_state=user.onboarding_state,
        settings=settings,
    )
    raw_refresh = secrets.token_urlsafe(48)
    family = family_id or new_id()
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.jwt_refresh_ttl_days)
    await repo.create_refresh_token(
        session,
        user_id=user.id,
        token_hash=_hash_token(raw_refresh),
        family_id=family,
        expires_at=expires_at,
    )
    return access, raw_refresh, _access_ttl(settings)


def _token_response(user: User, access: str, expires_in: int) -> TokenResponse:
    return TokenResponse(
        access_token=access,
        expires_in=expires_in,
        user=_user_out(user),
    )


# ---------------------------------------------------------------------------
# OAuth / Google
# ---------------------------------------------------------------------------


async def _fetch_google_jwks() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    cached = _jwks_cache.get("keys")
    fetched_at: datetime | None = _jwks_cache.get("fetched_at")
    if cached and fetched_at and (now - fetched_at) < timedelta(hours=6):
        return cached
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(GOOGLE_JWKS_URL)
        resp.raise_for_status()
        data = resp.json()
    _jwks_cache["keys"] = data
    _jwks_cache["fetched_at"] = now
    return data


def _parse_stub_token(id_token: str) -> dict[str, Any]:
    """Dev stub: stub:email:sub  (email_verified implied)."""
    # format: stub:<email>:<sub>
    parts = id_token.split(":", 2)
    if len(parts) != 3 or parts[0] != "stub":
        raise Unauthorized("Invalid stub token; expected stub:email:sub")
    _, email, sub = parts
    if not email or not sub:
        raise Unauthorized("Invalid stub token; expected stub:email:sub")
    return {
        "email": email,
        "sub": sub,
        "email_verified": True,
        "iss": "stub",
        "aud": "stub",
    }


async def verify_google_id_token(id_token: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()

    if settings.debug and id_token.startswith("stub:"):
        return _parse_stub_token(id_token)

    if not settings.google_oauth_client_id:
        if settings.debug:
            # Allow stub only when client id unset in debug
            if id_token.startswith("stub:"):
                return _parse_stub_token(id_token)
            raise AppError(
                code="auth_misconfigured",
                message="GOOGLE_OAUTH_CLIENT_ID is not set; use stub:email:sub in debug",
                status_code=500,
            )
        raise AppError(
            code="auth_misconfigured",
            message="GOOGLE_OAUTH_CLIENT_ID is not configured",
            status_code=500,
        )

    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid Google id_token") from exc

    kid = header.get("kid")
    jwks = await _fetch_google_jwks()
    key_data = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
    if key_data is None:
        # refresh once
        _jwks_cache["keys"] = None
        jwks = await _fetch_google_jwks()
        key_data = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
    if key_data is None:
        raise Unauthorized("Google JWKS key not found")

    public_key = jwt.algorithms.RSAAlgorithm.from_jwk(key_data)
    try:
        claims = jwt.decode(
            id_token,
            public_key,
            algorithms=["RS256"],
            audience=settings.google_oauth_client_id,
            issuer=list(GOOGLE_ISSUERS),
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise Unauthorized("Google id_token verification failed") from exc

    if not claims.get("email"):
        raise Unauthorized("Google token missing email")
    # Some Google accounts omit email_verified in edge cases; require email but only warn.
    if not claims.get("email_verified", False):
        logger.warning("Google token email_verified=false for sub=%s", claims.get("sub"))
    return claims


async def exchange_google_auth_code(
    code: str,
    *,
    redirect_uri: str = "postmessage",
    settings: Settings | None = None,
) -> str:
    """Exchange a GIS popup auth code for an id_token. Returns the id_token string."""
    settings = settings or get_settings()
    client_id = (settings.google_oauth_client_id or "").strip()
    client_secret = (settings.google_oauth_client_secret or "").strip()
    if not client_id or not client_secret:
        raise AppError(
            code="auth_misconfigured",
            message="Google OAuth client id/secret are not configured",
            status_code=500,
        )
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri or "postmessage",
                "grant_type": "authorization_code",
            },
        )
    if resp.status_code >= 400:
        logger.error("Google code exchange failed status=%s body=%s", resp.status_code, resp.text[:400])
        err_code = ""
        err_desc = ""
        try:
            err_body = resp.json()
            err_code = str(err_body.get("error") or "")
            err_desc = str(err_body.get("error_description") or "")
        except Exception:
            pass
        hint = {
            "redirect_uri_mismatch": (
                "Google redirect URI mismatch. Confirm Authorized JavaScript origins "
                "include https://myfigura.app (and www)."
            ),
            "invalid_client": (
                "Google OAuth client id/secret mismatch. Check GOOGLE_OAUTH_CLIENT_SECRET."
            ),
            "invalid_grant": "Google sign-in code expired or already used. Try again.",
            "unauthorized_client": "Google OAuth client is not allowed for this sign-in flow.",
        }.get(err_code)
        if hint:
            raise Unauthorized(hint)
        if err_desc:
            raise Unauthorized(f"Google sign-in failed: {err_desc[:180]}")
        raise Unauthorized("Google sign-in failed. Try again.")
    data = resp.json()
    id_token = data.get("id_token")
    if not id_token:
        raise Unauthorized("Google did not return an id_token")
    return str(id_token)


async def verify_apple_id_token(id_token: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    if not settings.auth_apple_enabled:
        raise AppError(
            code="provider_disabled",
            message="Apple Sign In is not enabled",
            status_code=501,
        )
    if settings.debug and id_token.startswith("stub:"):
        claims = _parse_stub_token(id_token)
        claims["iss"] = "https://appleid.apple.com"
        return claims
    # Scaffold: full Apple JWKS verification can be wired when APPLE_* are set.
    raise AppError(
        code="provider_not_implemented",
        message="Apple Sign In verification is scaffolded; configure APPLE_* and enable AUTH_APPLE_ENABLED",
        status_code=501,
    )


async def oauth_signin(
    session: AsyncSession,
    *,
    provider: str,
    id_token: str,
    settings: Settings | None = None,
) -> tuple[TokenResponse, str]:
    """Returns (token_response, refresh_raw)."""
    settings = settings or get_settings()
    provider = provider.lower()
    if provider not in {"google", "apple"}:
        raise AppError(code="invalid_provider", message="provider must be google or apple")

    if provider == "google":
        claims = await verify_google_id_token(id_token, settings)
    else:
        claims = await verify_apple_id_token(id_token, settings)

    email = (claims.get("email") or "").lower() or None
    sub = str(claims["sub"])
    email_verified = bool(claims.get("email_verified", True))
    display_name = claims.get("name")

    identity = await repo.get_identity(session, provider=provider, provider_subject=sub)
    if identity is not None:
        user = identity.user
        if user.status != "active":
            raise Forbidden(message="Account is not active")
    else:
        user = None
        if email and email_verified:
            user = await repo.get_user_by_email(session, email)
        if user is None:
            user = await repo.create_user(
                session,
                email=email if email_verified else None,
                display_name=display_name,
            )
        elif email and not user.email:
            await repo.update_user_profile_fields(session, user, email=email)
        await repo.add_identity(
            session,
            user_id=user.id,
            provider=provider,
            provider_subject=sub,
        )
        if user.status != "active":
            raise Forbidden(message="Account is not active")

    await repo.touch_last_seen(session, user)
    access, refresh_raw, expires_in = await _issue_tokens(session, user, settings=settings)
    return _token_response(user, access, expires_in), refresh_raw


# ---------------------------------------------------------------------------
# OTP
# ---------------------------------------------------------------------------


def _normalize_identifier(channel: str, identifier: str) -> str:
    identifier = identifier.strip()
    if channel == "email":
        return identifier.lower()
    # phone: keep as provided; expect E.164
    return identifier


async def start_otp(
    session: AsyncSession,
    *,
    channel: str,
    identifier: str,
    settings: Settings | None = None,
) -> OtpStartResponse:
    settings = settings or get_settings()
    if channel not in {"email", "phone"}:
        raise AppError(code="invalid_channel", message="channel must be email or phone")
    if channel == "phone" and not settings.auth_phone_otp_enabled:
        raise AppError(
            code="provider_disabled",
            message="Phone OTP is not enabled",
            status_code=501,
        )

    ident = _normalize_identifier(channel, identifier)
    await check_rate_limit(f"otp:{channel}:{ident}", limit=5, window_seconds=3600)

    code = otp_provider.generate_otp_code()
    code_hash = otp_provider.hash_otp(code)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=OTP_TTL_SECONDS)
    await repo.create_otp(
        session,
        identifier=ident,
        channel=channel,
        code_hash=code_hash,
        expires_at=expires_at,
    )

    if channel == "email":
        await otp_provider.send_email_otp(ident, code)
    else:
        await otp_provider.send_sms_otp(ident, code)

    return OtpStartResponse(channel=channel, identifier=ident, expires_in_seconds=OTP_TTL_SECONDS)


async def verify_otp(
    session: AsyncSession,
    *,
    channel: str,
    identifier: str,
    code: str,
    settings: Settings | None = None,
) -> tuple[TokenResponse, str]:
    settings = settings or get_settings()
    if channel == "phone" and not settings.auth_phone_otp_enabled:
        raise AppError(
            code="provider_disabled",
            message="Phone OTP is not enabled",
            status_code=501,
        )

    ident = _normalize_identifier(channel, identifier)
    otp = await repo.get_active_otp(session, ident, channel)
    if otp is None:
        raise Unauthorized("OTP expired or not found")

    if otp.attempts >= OTP_MAX_ATTEMPTS:
        await repo.consume_otp(session, otp)
        raise Unauthorized("OTP max attempts exceeded")

    if not secrets.compare_digest(otp.code_hash, otp_provider.hash_otp(code)):
        await repo.increment_otp_attempts(session, otp)
        raise Unauthorized("Invalid OTP code")

    await repo.consume_otp(session, otp)

    provider = "email" if channel == "email" else "phone"
    identity = await repo.get_identity(session, provider=provider, provider_subject=ident)
    if identity is not None:
        user = identity.user
    else:
        if channel == "email":
            user = await repo.get_user_by_email(session, ident)
            if user is None:
                user = await repo.create_user(session, email=ident)
            elif not user.email:
                await repo.update_user_profile_fields(session, user, email=ident)
        else:
            user = await repo.get_user_by_phone(session, ident)
            if user is None:
                user = await repo.create_user(session, phone=ident)
            elif not user.phone:
                await repo.update_user_profile_fields(session, user, phone=ident)
        await repo.add_identity(
            session,
            user_id=user.id,
            provider=provider,
            provider_subject=ident,
        )

    if user.status != "active":
        raise Forbidden(message="Account is not active")

    await repo.touch_last_seen(session, user)
    access, refresh_raw, expires_in = await _issue_tokens(session, user, settings=settings)
    return _token_response(user, access, expires_in), refresh_raw


# ---------------------------------------------------------------------------
# Refresh / logout
# ---------------------------------------------------------------------------


async def refresh_session(
    session: AsyncSession,
    *,
    refresh_raw: str | None,
    settings: Settings | None = None,
) -> tuple[TokenResponse, str]:
    settings = settings or get_settings()
    if not refresh_raw:
        raise Unauthorized("Missing refresh token")

    token_hash = _hash_token(refresh_raw)
    row = await repo.get_refresh_by_hash(session, token_hash)
    if row is None:
        raise Unauthorized("Invalid refresh token")

    now = datetime.now(timezone.utc)
    if row.revoked_at is not None:
        # Reuse detection — revoke entire family
        await repo.revoke_family(session, row.family_id)
        raise Unauthorized("Refresh token reuse detected")
    if row.expires_at <= now:
        await repo.revoke_refresh(session, row)
        raise Unauthorized("Refresh token expired")

    user = await repo.get_user_by_id(session, row.user_id)
    if user is None or user.status != "active":
        raise Unauthorized("User not available")

    # Rotate: revoke current, issue new in same family
    await repo.revoke_refresh(session, row)
    await repo.touch_last_seen(session, user)
    access, new_refresh, expires_in = await _issue_tokens(
        session, user, family_id=row.family_id, settings=settings
    )
    return _token_response(user, access, expires_in), new_refresh


async def logout(
    session: AsyncSession,
    *,
    refresh_raw: str | None,
    user_id: UUID | None = None,
) -> None:
    if refresh_raw:
        row = await repo.get_refresh_by_hash(session, _hash_token(refresh_raw))
        if row is not None and row.revoked_at is None:
            await repo.revoke_family(session, row.family_id)
    elif user_id is not None:
        await repo.revoke_all_user_tokens(session, user_id)


# ---------------------------------------------------------------------------
# Me
# ---------------------------------------------------------------------------


async def get_me(session: AsyncSession, user_id: UUID) -> UserOut:
    user = await repo.get_user_by_id(session, user_id)
    if user is None:
        raise NotFound(message="User not found")
    await repo.touch_last_seen(session, user)
    return _user_out(user)


async def set_onboarding_state(session: AsyncSession, user_id: UUID, state: str) -> UserOut:
    user = await repo.get_user_by_id(session, user_id)
    if user is None:
        raise NotFound(message="User not found")
    await repo.set_onboarding_state(session, user, state)
    return _user_out(user)


async def get_user(session: AsyncSession, user_id: UUID) -> User | None:
    return await repo.get_user_by_id(session, user_id)


async def update_display_name(
    session: AsyncSession,
    user_id: UUID,
    display_name: str,
) -> UserOut:
    user = await repo.get_user_by_id(session, user_id)
    if user is None:
        raise NotFound(message="User not found")
    await repo.update_user_profile_fields(session, user, display_name=display_name)
    return _user_out(user)


async def delete_me(session: AsyncSession, user_id: UUID) -> DeleteMeResponse:
    user = await repo.get_user_by_id(session, user_id)
    if user is None:
        raise NotFound(message="User not found")
    await repo.set_user_status(session, user, "erasing")
    await repo.revoke_all_user_tokens(session, user_id)
    try:
        await enqueue_job(
            session,
            kind=JobKind.PRIVACY,
            user_id=user_id,
            payload={"action": "erase", "user_id": str(user_id)},
        )
    except Exception:
        logger.exception("Failed to enqueue privacy erase job for %s", user_id)
    return DeleteMeResponse(status="erasing")


async def disable_user(session: AsyncSession, user_id: UUID) -> UserOut:
    user = await repo.get_user_by_id(session, user_id)
    if user is None:
        raise NotFound(message="User not found")
    await repo.set_user_status(session, user, "disabled")
    await repo.revoke_all_user_tokens(session, user_id)
    return _user_out(user)


async def anonymize_erased_user(session: AsyncSession, user_id: UUID) -> None:
    """Clear PII and mark erased after privacy worker deletes user data."""
    user = await repo.get_user_by_id(session, user_id)
    if user is None:
        return
    user.email = None
    user.phone = None
    user.display_name = "deleted"
    await repo.set_user_status(session, user, "erased")
    await repo.revoke_all_user_tokens(session, user_id)
