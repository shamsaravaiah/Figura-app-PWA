"""Identity persistence helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.ids import new_id
from app.modules.identity.models import AuthIdentity, OtpCode, RefreshToken, User


async def get_user_by_id(session: AsyncSession, user_id: UUID) -> User | None:
    return await session.get(User, user_id)


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    stmt = select(User).where(User.email == email.lower())
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_user_by_phone(session: AsyncSession, phone: str) -> User | None:
    stmt = select(User).where(User.phone == phone)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_identity(
    session: AsyncSession,
    *,
    provider: str,
    provider_subject: str,
) -> AuthIdentity | None:
    stmt = (
        select(AuthIdentity)
        .options(selectinload(AuthIdentity.user))
        .where(
            AuthIdentity.provider == provider,
            AuthIdentity.provider_subject == provider_subject,
        )
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def create_user(
    session: AsyncSession,
    *,
    email: str | None = None,
    phone: str | None = None,
    display_name: str | None = None,
    role: str = "user",
    onboarding_state: str = "new",
) -> User:
    user = User(
        id=new_id(),
        email=email.lower() if email else None,
        phone=phone,
        display_name=display_name,
        role=role,
        onboarding_state=onboarding_state,
        status="active",
    )
    session.add(user)
    await session.flush()
    return user


async def add_identity(
    session: AsyncSession,
    *,
    user_id: UUID,
    provider: str,
    provider_subject: str,
    verified_at: datetime | None = None,
) -> AuthIdentity:
    identity = AuthIdentity(
        id=new_id(),
        user_id=user_id,
        provider=provider,
        provider_subject=provider_subject,
        verified_at=verified_at or datetime.now(timezone.utc),
    )
    session.add(identity)
    await session.flush()
    return identity


async def touch_last_seen(session: AsyncSession, user: User) -> User:
    user.last_seen_at = datetime.now(timezone.utc)
    await session.flush()
    return user


async def set_user_status(session: AsyncSession, user: User, status: str) -> User:
    user.status = status
    await session.flush()
    return user


async def set_onboarding_state(session: AsyncSession, user: User, state: str) -> User:
    user.onboarding_state = state
    await session.flush()
    return user


async def update_user_profile_fields(
    session: AsyncSession,
    user: User,
    *,
    email: str | None = None,
    phone: str | None = None,
    display_name: str | None = None,
) -> User:
    if email is not None:
        user.email = email.lower()
    if phone is not None:
        user.phone = phone
    if display_name is not None:
        user.display_name = display_name
    await session.flush()
    return user


# --- Refresh tokens ---


async def create_refresh_token(
    session: AsyncSession,
    *,
    user_id: UUID,
    token_hash: str,
    family_id: UUID,
    expires_at: datetime,
) -> RefreshToken:
    row = RefreshToken(
        id=new_id(),
        user_id=user_id,
        token_hash=token_hash,
        family_id=family_id,
        expires_at=expires_at,
    )
    session.add(row)
    await session.flush()
    return row


async def get_refresh_by_hash(session: AsyncSession, token_hash: str) -> RefreshToken | None:
    stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def revoke_refresh(session: AsyncSession, token: RefreshToken) -> None:
    token.revoked_at = datetime.now(timezone.utc)
    await session.flush()


async def revoke_family(session: AsyncSession, family_id: UUID) -> None:
    now = datetime.now(timezone.utc)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def revoke_all_user_tokens(session: AsyncSession, user_id: UUID) -> None:
    now = datetime.now(timezone.utc)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


# --- OTP ---


async def create_otp(
    session: AsyncSession,
    *,
    identifier: str,
    channel: str,
    code_hash: str,
    expires_at: datetime,
) -> OtpCode:
    # Invalidate prior active codes for this identifier
    now = datetime.now(timezone.utc)
    await session.execute(
        update(OtpCode)
        .where(
            OtpCode.identifier == identifier,
            OtpCode.consumed_at.is_(None),
            OtpCode.expires_at > now,
        )
        .values(consumed_at=now)
    )
    row = OtpCode(
        id=new_id(),
        identifier=identifier,
        channel=channel,
        code_hash=code_hash,
        attempts=0,
        expires_at=expires_at,
    )
    session.add(row)
    await session.flush()
    return row


async def get_active_otp(session: AsyncSession, identifier: str, channel: str) -> OtpCode | None:
    now = datetime.now(timezone.utc)
    stmt = (
        select(OtpCode)
        .where(
            OtpCode.identifier == identifier,
            OtpCode.channel == channel,
            OtpCode.consumed_at.is_(None),
            OtpCode.expires_at > now,
        )
        .order_by(OtpCode.created_at.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def increment_otp_attempts(session: AsyncSession, otp: OtpCode) -> OtpCode:
    otp.attempts = (otp.attempts or 0) + 1
    await session.flush()
    return otp


async def consume_otp(session: AsyncSession, otp: OtpCode) -> None:
    otp.consumed_at = datetime.now(timezone.utc)
    await session.flush()
