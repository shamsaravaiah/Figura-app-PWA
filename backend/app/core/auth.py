"""JWT helpers and FastAPI auth dependencies."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Cookie, Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.errors import Forbidden, Unauthorized

bearer_scheme = HTTPBearer(auto_error=False)


def _require_keys(settings: Settings) -> tuple[str, str]:
    if not settings.jwt_private_key or not settings.jwt_public_key:
        # Dev fallback ephemeral keys would break restarts; require configured keys.
        raise RuntimeError(
            "JWT_PRIVATE_KEY and JWT_PUBLIC_KEY must be set. "
            "Run: python scripts/gen_jwt_keys.py"
        )
    return settings.jwt_private_key, settings.jwt_public_key


def create_access_token(
    *,
    user_id: UUID,
    role: str,
    onboarding_state: str,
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
        "exp": int((now + timedelta(minutes=settings.jwt_access_ttl_minutes)).timestamp()),
        "typ": "access",
    }
    return jwt.encode(payload, private_key, algorithm="RS256")


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    _, public_key = _require_keys(settings)
    try:
        return jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            issuer=settings.jwt_issuer,
        )
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid or expired access token") from exc


class CurrentUser:
    def __init__(self, id: UUID, role: str, onboarding_state: str) -> None:
        self.id = id
        self.role = role
        self.onboarding_state = onboarding_state

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise Unauthorized()
    payload = decode_access_token(credentials.credentials)
    return CurrentUser(
        id=UUID(payload["sub"]),
        role=payload.get("role", "user"),
        onboarding_state=payload.get("onb", "new"),
    )


async def get_optional_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> CurrentUser | None:
    if credentials is None:
        return None
    try:
        return await get_current_user(credentials)
    except Unauthorized:
        return None


async def require_admin(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
    if not user.is_admin:
        raise Forbidden(message="Admin role required")
    return user


DbSession = Annotated[AsyncSession, Depends(get_db)]
AuthUser = Annotated[CurrentUser, Depends(get_current_user)]
AdminUser = Annotated[CurrentUser, Depends(require_admin)]
