"""Stylist HTTP routes under /v1/stylist."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Response
from sse_starlette.sse import EventSourceResponse

from app.core.auth import AuthUser, DbSession
from app.modules.stylist import service
from app.modules.stylist.schemas import (
    ConversationCreate,
    ConversationDetail,
    ConversationListResponse,
    ConversationOut,
    MemoryListResponse,
    MessageCreate,
)

router = APIRouter(prefix="/v1/stylist", tags=["stylist"])


@router.post("/conversations", response_model=ConversationOut)
async def create_conversation(
    session: DbSession,
    user: AuthUser,
    body: ConversationCreate | None = None,
) -> ConversationOut:
    return await service.create_conversation(session, user.id, body)


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    session: DbSession,
    user: AuthUser,
    cursor: str | None = None,
    limit: int = Query(default=40, ge=1, le=100),
) -> ConversationListResponse:
    return await service.list_conversations(
        session, user.id, cursor=cursor, limit=limit
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> ConversationDetail:
    return await service.get_conversation(session, user.id, conversation_id)


@router.post("/conversations/{conversation_id}/messages")
async def post_message(
    conversation_id: UUID,
    body: MessageCreate,
    session: DbSession,
    user: AuthUser,
) -> EventSourceResponse:
    async def event_gen():
        async for event in service.stream_message(
            session, user.id, conversation_id, body.content
        ):
            yield event

    return EventSourceResponse(event_gen())


@router.get("/memories", response_model=MemoryListResponse)
async def get_memories(session: DbSession, user: AuthUser) -> MemoryListResponse:
    return await service.list_memories(session, user.id)


@router.delete("/memories", status_code=204)
async def clear_memories(session: DbSession, user: AuthUser) -> Response:
    await service.delete_memories(session, user.id)
    return Response(status_code=204)


@router.delete("/memories/{memory_id}", status_code=204)
async def delete_memory(
    memory_id: UUID,
    session: DbSession,
    user: AuthUser,
) -> Response:
    await service.delete_memory(session, user.id, memory_id)
    return Response(status_code=204)
