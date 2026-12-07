"""Stylist public service — conversations, messages, memories."""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.core.pagination import decode_cursor, uuid_cursor
from app.modules.stylist import agent, repo
from app.modules.stylist.schemas import (
    ConversationCreate,
    ConversationDetail,
    ConversationListResponse,
    ConversationOut,
    MemoryListResponse,
    MemoryOut,
    MessageOut,
)


def _conv_out(row) -> ConversationOut:
    return ConversationOut.model_validate(row)


def _msg_out(row) -> MessageOut:
    return MessageOut(
        id=row.id,
        conversation_id=row.conversation_id,
        role=row.role,
        content=row.content,
        tool_name=row.tool_name,
        meta=row.meta,
        created_at=row.created_at,
    )


async def create_conversation(
    session: AsyncSession,
    user_id: UUID,
    body: ConversationCreate | None = None,
) -> ConversationOut:
    row = await repo.create_conversation(
        session, user_id=user_id, title=(body.title if body else None)
    )
    return _conv_out(row)


async def list_conversations(
    session: AsyncSession,
    user_id: UUID,
    *,
    cursor: str | None = None,
    limit: int = 40,
) -> ConversationListResponse:
    after_id = None
    payload = decode_cursor(cursor)
    if payload and "id" in payload:
        after_id = UUID(payload["id"])
    rows = await repo.list_conversations(
        session, user_id, limit=limit + 1, after_id=after_id
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = uuid_cursor(rows[-1].id) if has_more and rows else None
    return ConversationListResponse(
        items=[_conv_out(r) for r in rows], next_cursor=next_cursor
    )


async def get_conversation(
    session: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
) -> ConversationDetail:
    conv = await repo.get_owned_conversation(session, conversation_id, user_id)
    if conv is None:
        raise NotFound(message="Conversation not found")
    messages = await repo.list_messages(session, conversation_id)
    return ConversationDetail(
        conversation=_conv_out(conv),
        messages=[_msg_out(m) for m in messages if m.role != "tool"],
    )


async def stream_message(
    session: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    content: str,
) -> AsyncIterator[dict[str, str]]:
    conv = await repo.get_owned_conversation(session, conversation_id, user_id)
    if conv is None:
        raise NotFound(message="Conversation not found")
    async for event in agent.stream_reply(session, user_id, conversation_id, content):
        yield event


async def list_memories(session: AsyncSession, user_id: UUID) -> MemoryListResponse:
    rows = await repo.list_memories(session, user_id)
    return MemoryListResponse(items=[MemoryOut.model_validate(r) for r in rows])


async def delete_memories(session: AsyncSession, user_id: UUID) -> int:
    return await repo.delete_memories(session, user_id)


async def delete_memory(
    session: AsyncSession, user_id: UUID, memory_id: UUID
) -> None:
    ok = await repo.delete_memory(session, memory_id, user_id)
    if not ok:
        raise NotFound(message="Memory not found")
