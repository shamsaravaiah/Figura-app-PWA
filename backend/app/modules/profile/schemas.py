"""Profile request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.types import OnboardingState

CatalogPref = Literal["menswear", "womenswear", "both"]
FitPref = Literal["slim", "regular", "relaxed"]
OnboardingStep = Literal["consents", "basics", "style", "fit"]


class ProfileOut(BaseModel):
    user_id: UUID
    display_name: str | None = None
    gender_identity: str | None = None
    catalog_pref: CatalogPref | None = None
    birth_year: int | None = None
    city: str | None = None
    country: str | None = None
    lat: float | None = None
    lon: float | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    body_shape: str | None = None
    skin_tone: str | None = None
    undertone: str | None = None
    hair_colour: str | None = None
    fit_pref: FitPref | None = None
    usual_size_tops: str | None = None
    usual_size_bottoms: str | None = None
    usual_size_shoes: str | None = None
    budget: dict[str, Any] | None = None
    currency: str = "SEK"
    occupation: str | None = None
    dress_code: str | None = None
    climate_sensitivity: str | None = None
    second_hand_interest: bool | None = None
    sizing_body_model: Literal["male", "female"] | None = None
    notes: str | None = None
    styles: list[str] | None = None
    brands: list[str] | None = None
    colors_love: list[str] | None = None
    colors_avoid: list[str] | None = None
    patterns_avoid: list[str] | None = None
    occasions: list[str] | None = None
    materials_avoid: list[str] | None = None
    onboarding_state: OnboardingState | None = None
    taste_signal_count: int = 0

    model_config = {"from_attributes": True}


class ProfilePatch(BaseModel):
    display_name: str | None = None
    gender_identity: str | None = None
    catalog_pref: CatalogPref | None = None
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    city: str | None = None
    country: str | None = None
    lat: float | None = None
    lon: float | None = None
    height_cm: float | None = Field(default=None, ge=50, le=300)
    weight_kg: float | None = Field(default=None, ge=20, le=400)
    body_shape: str | None = None
    skin_tone: str | None = None
    undertone: str | None = None
    hair_colour: str | None = None
    fit_pref: FitPref | None = None
    usual_size_tops: str | None = None
    usual_size_bottoms: str | None = None
    usual_size_shoes: str | None = None
    budget: dict[str, Any] | None = None
    currency: str | None = None
    occupation: str | None = None
    dress_code: str | None = None
    climate_sensitivity: str | None = None
    second_hand_interest: bool | None = None
    sizing_body_model: Literal["male", "female"] | None = None
    notes: str | None = None
    styles: list[str] | None = None
    brands: list[str] | None = None
    colors_love: list[str] | None = None
    colors_avoid: list[str] | None = None
    patterns_avoid: list[str] | None = None
    occasions: list[str] | None = None
    materials_avoid: list[str] | None = None


class OnboardingStatus(BaseModel):
    state: OnboardingState
    steps: list[dict[str, Any]]
    next_step: OnboardingStep | Literal["complete"] | None = None


class OnboardingBasicsBody(BaseModel):
    display_name: str | None = None
    gender_identity: str | None = None
    catalog_pref: CatalogPref | None = None
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    city: str | None = None
    country: str | None = None
    lat: float | None = None
    lon: float | None = None


class OnboardingFitBody(BaseModel):
    height_cm: float | None = Field(default=None, ge=50, le=300)
    usual_size_tops: str | None = None
    usual_size_bottoms: str | None = None
    usual_size_shoes: str | None = None
    fit_pref: FitPref | None = None
    skip: bool = False


class OnboardingConsentsBody(BaseModel):
    """Frontend confirms required consents were recorded via consent API."""

    terms_granted: bool = True
    privacy_granted: bool = True


class OnboardingStyleBody(BaseModel):
    """Style step may be completed via quick-pick; this advances state."""

    completed: bool = True


class ProfileQuestion(BaseModel):
    id: str
    group: Literal["body", "style", "life", "budget", "sustainability"]
    prompt: str
    field: str
    input_type: Literal["text", "number", "select", "multi_select", "boolean"]
    options: list[str] | None = None
    value: Any = None


class NextQuestionsResponse(BaseModel):
    questions: list[ProfileQuestion]


class AnswerItem(BaseModel):
    field: str
    value: Any


class AnswersRequest(BaseModel):
    answers: list[AnswerItem] = Field(..., min_length=1)


class QuickPickItem(BaseModel):
    catalog_item_id: UUID
    liked: bool
    embedding: list[float] | None = Field(
        default=None,
        description="Optional 1536-d embedding; when omitted a stub unit vector is used in debug",
    )


class QuickPickRequest(BaseModel):
    picks: list[QuickPickItem] = Field(..., min_length=1, max_length=40)


class QuickPickResponse(BaseModel):
    signal_count: int
    onboarding_state: OnboardingState
