"""Identity HTTP routes under /v1."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from app.core.auth import AuthUser, DbSession
from app.core.config import Settings, get_settings
from app.modules.identity import service
from app.modules.identity.schemas import (
    DeleteMeResponse,
    MessageResponse,
    OAuthRequest,
    OtpStartRequest,
    OtpStartResponse,
    OtpVerifyRequest,
    TokenResponse,
    UserOut,
)

router = APIRouter(prefix="/v1", tags=["identity"])


def _set_refresh_cookie(response: Response, refresh_raw: str, settings: Settings) -> None:
    max_age = settings.jwt_refresh_ttl_days * 24 * 60 * 60
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=refresh_raw,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
        max_age=max_age,
        path="/v1/auth",
        domain=settings.refresh_cookie_domain,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path="/v1/auth",
        domain=settings.refresh_cookie_domain,
    )


def _auth_json(body: TokenResponse, refresh_raw: str, settings: Settings) -> JSONResponse:
    resp = JSONResponse(content=body.model_dump(mode="json"))
    _set_refresh_cookie(resp, refresh_raw, settings)
    return resp


@router.post("/auth/oauth/{provider}", response_model=TokenResponse)
async def oauth_signin(
    provider: Literal["google", "apple"],
    body: OAuthRequest,
    session: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> JSONResponse:
    tokens, refresh_raw = await service.oauth_signin(
        session,
        provider=provider,
        id_token=body.id_token,
        settings=settings,
    )
    return _auth_json(tokens, refresh_raw, settings)


@router.post("/auth/otp/start", response_model=OtpStartResponse)
async def otp_start(
    body: OtpStartRequest,
    session: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> OtpStartResponse:
    return await service.start_otp(
        session,
        channel=body.channel,
        identifier=body.identifier,
        settings=settings,
    )


@router.post("/auth/otp/verify", response_model=TokenResponse)
async def otp_verify(
    body: OtpVerifyRequest,
    session: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> JSONResponse:
    tokens, refresh_raw = await service.verify_otp(
        session,
        channel=body.channel,
        identifier=body.identifier,
        code=body.code,
        settings=settings,
    )
    return _auth_json(tokens, refresh_raw, settings)


@router.post("/auth/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    session: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> JSONResponse:
    raw = request.cookies.get(settings.refresh_cookie_name)
    tokens, refresh_raw = await service.refresh_session(
        session,
        refresh_raw=raw,
        settings=settings,
    )
    return _auth_json(tokens, refresh_raw, settings)


@router.post("/auth/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    session: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> JSONResponse:
    raw = request.cookies.get(settings.refresh_cookie_name)
    await service.logout(session, refresh_raw=raw)
    resp = JSONResponse(content=MessageResponse().model_dump())
    _clear_refresh_cookie(resp, settings)
    return resp


@router.get("/me", response_model=UserOut)
async def me(session: DbSession, user: AuthUser) -> UserOut:
    return await service.get_me(session, user.id)


@router.delete("/me", response_model=DeleteMeResponse)
async def delete_me(
    session: DbSession,
    user: AuthUser,
    settings: Annotated[Settings, Depends(get_settings)],
) -> JSONResponse:
    result = await service.delete_me(session, user.id)
    resp = JSONResponse(content=result.model_dump())
    _clear_refresh_cookie(resp, settings)
    return resp
