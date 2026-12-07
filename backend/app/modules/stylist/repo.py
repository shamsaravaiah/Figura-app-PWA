"""Stylist persistence helpers."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.modules.stylist.models import Conversation, Message, UserMemory


async def create_conversation(
    session: AsyncSession,
    *,
    user_id: UUID,
    title: str | None = None,
) -> Conversation:
    row = Conversation(id=new_id(), user_id=user_id, title=title)
    session.add(row)
    await session.flush()
    return row


async def get_conversation(
    session: AsyncSession, conversation_id: UUID
) -> Conversation | None:
    return await session.get(Conversation, conversation_id)


async def get_owned_conversation(
    session: AsyncSession,
    conversation_id: UUID,
    user_id: UUID,
) -> Conversation | None:
    stmt = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.user_id == user_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_conversations(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 40,
    after_id: UUID | None = None,
) -> list[Conversation]:
    stmt = (
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
    )
    if after_id is not None:
        pivot = await session.get(Conversation, after_id)
        if pivot is not None:
            stmt = (
                select(Conversation)
                .where(
                    Conversation.user_id == user_id,
                    Conversation.updated_at < pivot.updated_at,
                )
                .order_by(Conversation.updated_at.desc())
                .limit(limit)
            )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def add_message(
    session: AsyncSession,
    *,
    conversation_id: UUID,
    role: str,
    content: str | None = None,
    tool_name: str | None = None,
    tool_call_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> Message:
    row = Message(
        id=new_id(),
        conversation_id=conversation_id,
        role=role,
        content=content,
        tool_name=tool_name,
        tool_call_id=tool_call_id,
        meta=meta,
    )
    session.add(row)
    conv = await session.get(Conversation, conversation_id)
    if conv is not None and not conv.title and role == "user" and content:
        conv.title = content[:80]
    await session.flush()
    return row


async def list_messages(
    session: AsyncSession,
    conversation_id: UUID,
    *,
    limit: int = 100,
) -> list[Message]:
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def create_memory(
    session: AsyncSession,
    *,
    user_id: UUID,
    content: str,
    embedding: list[float] | None = None,
    source: str | None = None,
) -> UserMemory:
    row = UserMemory(
        id=new_id(),
        user_id=user_id,
        content=content,
        embedding=embedding,
        source=source,
    )
    session.add(row)
    await session.flush()
    return row


async def list_memories(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 50,
) -> list[UserMemory]:
    stmt = (
        select(UserMemory)
        .where(UserMemory.user_id == user_id)
        .order_by(UserMemory.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def delete_memories(session: AsyncSession, user_id: UUID) -> int:
    result = await session.execute(
        delete(UserMemory).where(UserMemory.user_id == user_id)
    )
    await session.flush()
    return int(result.rowcount or 0)


async def delete_memory(
    session: AsyncSession,
    memory_id: UUID,
    user_id: UUID,
) -> bool:
    stmt = select(UserMemory).where(
        UserMemory.id == memory_id,
        UserMemory.user_id == user_id,
    )
    result = await session.execute(stmt)
    row = result.scalar_one_or_none()
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    return True
