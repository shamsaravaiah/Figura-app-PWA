"""Profile / onboarding HTTP routes under /v1."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Body

from app.core.auth import AuthUser, DbSession
from app.modules.profile import service
from app.modules.profile.schemas import (
    AnswersRequest,
    NextQuestionsResponse,
    OnboardingStatus,
    ProfileOut,
    ProfilePatch,
    QuickPickRequest,
    QuickPickResponse,
)

router = APIRouter(prefix="/v1", tags=["profile"])

OnboardingStepPath = Literal["consents", "basics", "style", "fit"]


@router.get("/onboarding", response_model=OnboardingStatus)
async def get_onboarding(session: DbSession, user: AuthUser) -> OnboardingStatus:
    return await service.get_onboarding(session, user.id)


@router.put("/onboarding/{step}", response_model=OnboardingStatus)
async def put_onboarding_step(
    step: OnboardingStepPath,
    session: DbSession,
    user: AuthUser,
    body: dict[str, Any] = Body(default_factory=dict),
) -> OnboardingStatus:
    return await service.put_onboarding_step(session, user.id, step, body)


@router.get("/profile", response_model=ProfileOut)
async def get_profile(session: DbSession, user: AuthUser) -> ProfileOut:
    return await service.get_profile(session, user.id)


@router.patch("/profile", response_model=ProfileOut)
async def patch_profile(
    body: ProfilePatch,
    session: DbSession,
    user: AuthUser,
) -> ProfileOut:
    return await service.patch_profile(session, user.id, body)


@router.get("/profile/next-questions", response_model=NextQuestionsResponse)
async def next_questions(session: DbSession, user: AuthUser) -> NextQuestionsResponse:
    return await service.next_questions(session, user.id)


@router.post("/profile/answers", response_model=ProfileOut)
async def submit_answers(
    body: AnswersRequest,
    session: DbSession,
    user: AuthUser,
) -> ProfileOut:
    return await service.submit_answers(session, user.id, body)


@router.post("/profile/quick-pick", response_model=QuickPickResponse)
async def quick_pick(
    body: QuickPickRequest,
    session: DbSession,
    user: AuthUser,
) -> QuickPickResponse:
    return await service.quick_pick(session, user.id, body)
