"""Profile public service — onboarding, profile CRUD, questions, quick-pick."""

from __future__ import annotations

import hashlib
import logging
import math
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFound
from app.core.types import OnboardingState
from app.modules.consent import service as consent_service
from app.modules.identity import service as identity_service
from app.modules.profile import repo
from app.modules.profile.schemas import (
    AnswersRequest,
    NextQuestionsResponse,
    OnboardingBasicsBody,
    OnboardingConsentsBody,
    OnboardingFitBody,
    OnboardingStatus,
    OnboardingStyleBody,
    ProfileOut,
    ProfilePatch,
    ProfileQuestion,
    QuickPickRequest,
    QuickPickResponse,
)

logger = logging.getLogger(__name__)

ONBOARDING_ORDER: list[OnboardingState] = [
    "new",
    "consents",
    "basics",
    "style",
    "fit",
    "complete",
]

PROFILE_FIELDS = {
    "gender_identity",
    "catalog_pref",
    "birth_year",
    "city",
    "country",
    "lat",
    "lon",
    "height_cm",
    "weight_kg",
    "body_shape",
    "skin_tone",
    "undertone",
    "hair_colour",
    "fit_pref",
    "usual_size_tops",
    "usual_size_bottoms",
    "usual_size_shoes",
    "budget",
    "currency",
    "occupation",
    "dress_code",
    "climate_sensitivity",
    "second_hand_interest",
    "sizing_body_model",
    "notes",
}

STYLE_FIELDS = {
    "styles",
    "brands",
    "colors_love",
    "colors_avoid",
    "patterns_avoid",
    "occasions",
    "materials_avoid",
}

QUESTION_BANK: list[ProfileQuestion] = [
    ProfileQuestion(
        id="body_shape",
        group="body",
        prompt="Which body shape best describes you?",
        field="body_shape",
        input_type="select",
        options=["hourglass", "pear", "apple", "rectangle", "inverted_triangle"],
    ),
    ProfileQuestion(
        id="skin_tone",
        group="body",
        prompt="What is your skin tone?",
        field="skin_tone",
        input_type="select",
        options=["fair", "light", "medium", "tan", "deep"],
    ),
    ProfileQuestion(
        id="undertone",
        group="body",
        prompt="What is your undertone?",
        field="undertone",
        input_type="select",
        options=["cool", "warm", "neutral"],
    ),
    ProfileQuestion(
        id="hair_colour",
        group="body",
        prompt="What is your hair colour?",
        field="hair_colour",
        input_type="select",
        options=["blonde", "brown", "black", "red", "grey", "other"],
    ),
    ProfileQuestion(
        id="weight_kg",
        group="body",
        prompt="What is your weight (kg)? Optional — improves fit tips.",
        field="weight_kg",
        input_type="number",
    ),
    ProfileQuestion(
        id="styles",
        group="style",
        prompt="Which style archetypes feel like you?",
        field="styles",
        input_type="multi_select",
        options=["minimal", "streetwear", "classic", "boho", "sporty", "scandi", "romantic"],
    ),
    ProfileQuestion(
        id="colors_love",
        group="style",
        prompt="Colours you love wearing?",
        field="colors_love",
        input_type="multi_select",
        options=["black", "white", "navy", "beige", "earth", "pastels", "brights", "metallics"],
    ),
    ProfileQuestion(
        id="colors_avoid",
        group="style",
        prompt="Colours you avoid?",
        field="colors_avoid",
        input_type="multi_select",
        options=["neon", "orange", "yellow", "pink", "red", "purple", "green"],
    ),
    ProfileQuestion(
        id="patterns_avoid",
        group="style",
        prompt="Patterns you prefer to skip?",
        field="patterns_avoid",
        input_type="multi_select",
        options=["stripes", "florals", "animal", "logo", "checks", "polka"],
    ),
    ProfileQuestion(
        id="brands",
        group="style",
        prompt="Favourite brands?",
        field="brands",
        input_type="multi_select",
        options=["COS", "Arket", "H&M", "Zara", "Acne", "Nike", "Adidas", "Uniqlo"],
    ),
    ProfileQuestion(
        id="occasions",
        group="life",
        prompt="Typical occasions you dress for?",
        field="occasions",
        input_type="multi_select",
        options=["work", "gym", "nights_out", "events", "travel", "everyday"],
    ),
    ProfileQuestion(
        id="occupation",
        group="life",
        prompt="What is your occupation / dress code?",
        field="occupation",
        input_type="text",
    ),
    ProfileQuestion(
        id="climate_sensitivity",
        group="life",
        prompt="How sensitive are you to cold / heat?",
        field="climate_sensitivity",
        input_type="select",
        options=["runs_cold", "average", "runs_hot"],
    ),
    ProfileQuestion(
        id="budget",
        group="budget",
        prompt="Rough price range per category (SEK)?",
        field="budget",
        input_type="text",
    ),
    ProfileQuestion(
        id="second_hand_interest",
        group="sustainability",
        prompt="Are you open to second-hand pieces?",
        field="second_hand_interest",
        input_type="boolean",
    ),
    ProfileQuestion(
        id="materials_avoid",
        group="sustainability",
        prompt="Materials you avoid?",
        field="materials_avoid",
        input_type="multi_select",
        options=["leather", "wool", "fur", "silk", "synthetic"],
    ),
]


async def _compose_profile(session: AsyncSession, user_id: UUID) -> ProfileOut:
    user = await identity_service.get_user(session, user_id)
    if user is None:
        raise NotFound(message="User not found")
    profile = await repo.get_or_create_profile(session, user_id)
    prefs = await repo.get_or_create_style_prefs(session, user_id)
    taste = await repo.get_taste_vector(session, user_id)

    data = {
        "user_id": user_id,
        "display_name": user.display_name,
        "onboarding_state": user.onboarding_state,
        "taste_signal_count": taste.signal_count if taste else 0,
    }
    for f in PROFILE_FIELDS:
        data[f] = getattr(profile, f)
    for f in STYLE_FIELDS:
        data[f] = getattr(prefs, f)
    return ProfileOut.model_validate(data)


async def get_profile(session: AsyncSession, user_id: UUID) -> ProfileOut:
    return await _compose_profile(session, user_id)


async def summary(session: AsyncSession, user_id: UUID) -> dict[str, Any]:
    """Compact profile context for the stylist agent."""
    try:
        profile = await _compose_profile(session, user_id)
    except Exception:
        return {}
    return {
        "display_name": profile.display_name,
        "city": profile.city,
        "country": profile.country,
        "lat": profile.lat,
        "lon": profile.lon,
        "catalog_pref": profile.catalog_pref,
        "fit_pref": profile.fit_pref,
        "styles": profile.styles,
        "brands": profile.brands,
        "colors_love": profile.colors_love,
        "colors_avoid": profile.colors_avoid,
        "occasions": profile.occasions,
        "dress_code": profile.dress_code,
        "climate_sensitivity": profile.climate_sensitivity,
        "usual_size_tops": profile.usual_size_tops,
        "usual_size_bottoms": profile.usual_size_bottoms,
        "usual_size_shoes": profile.usual_size_shoes,
        "budget": profile.budget,
    }


async def patch_profile(
    session: AsyncSession,
    user_id: UUID,
    body: ProfilePatch,
) -> ProfileOut:
    user = await identity_service.get_user(session, user_id)
    if user is None:
        raise NotFound(message="User not found")

    payload = body.model_dump(exclude_unset=True)
    if "display_name" in payload:
        await identity_service.update_display_name(
            session, user_id, payload.pop("display_name")
        )

    profile_updates = {k: v for k, v in payload.items() if k in PROFILE_FIELDS}
    style_updates = {k: v for k, v in payload.items() if k in STYLE_FIELDS}

    if profile_updates:
        profile = await repo.get_or_create_profile(session, user_id)
        await repo.update_profile_fields(session, profile, profile_updates)
    if style_updates:
        prefs = await repo.get_or_create_style_prefs(session, user_id)
        await repo.update_style_fields(session, prefs, style_updates)
        await repo.mark_questions_answered(
            session, prefs, {k: v for k, v in style_updates.items()}
        )

    return await _compose_profile(session, user_id)


async def clear_height(session: AsyncSession, user_id: UUID) -> None:
    """Empty the stored height (patch_profile cannot: the repo skips None)."""
    profile = await repo.get_profile(session, user_id)
    if profile is not None:
        profile.height_cm = None
        await session.flush()


async def get_onboarding(session: AsyncSession, user_id: UUID) -> OnboardingStatus:
    user = await identity_service.get_user(session, user_id)
    if user is None:
        raise NotFound(message="User not found")
    state: OnboardingState = user.onboarding_state  # type: ignore[assignment]
    if state == "new":
        # Enter consents as soon as onboarding is viewed
        await identity_service.set_onboarding_state(session, user_id, "consents")
        state = "consents"

    steps = [
        {"id": "consents", "label": "Consents", "required": True},
        {"id": "basics", "label": "Basics", "required": True},
        {"id": "style", "label": "Style quick-pick", "required": True},
        {"id": "fit", "label": "Fit basics", "required": False},
    ]
    for step in steps:
        sid = step["id"]
        try:
            step_idx = ONBOARDING_ORDER.index(sid)  # type: ignore[arg-type]
            state_idx = ONBOARDING_ORDER.index(state)
        except ValueError:
            step["status"] = "pending"
            continue
        if state == "complete" or state_idx > step_idx:
            step["status"] = "done"
        elif state_idx == step_idx:
            step["status"] = "current"
        else:
            step["status"] = "pending"

    nxt = None if state == "complete" else state
    if nxt == "new":
        nxt = "consents"
    return OnboardingStatus(
        state=state,
        steps=steps,
        next_step=None if state == "complete" else nxt,  # type: ignore[arg-type]
    )


def _as_model[T](body: Any, model: type[T]) -> T:
    if isinstance(body, model):
        return body
    if body is None:
        return model.model_validate({})  # type: ignore[attr-defined]
    if isinstance(body, dict):
        return model.model_validate(body)  # type: ignore[attr-defined]
    return model.model_validate(body)  # type: ignore[attr-defined]


async def put_onboarding_step(
    session: AsyncSession,
    user_id: UUID,
    step: str,
    body: Any,
) -> OnboardingStatus:
    user = await identity_service.get_user(session, user_id)
    if user is None:
        raise NotFound(message="User not found")

    if step not in {"consents", "basics", "style", "fit"}:
        raise AppError(code="invalid_step", message=f"Unknown onboarding step: {step}")

    current: str = user.onboarding_state
    if current == "new":
        current = "consents"
        await identity_service.set_onboarding_state(session, user_id, "consents")

    if current != "complete":
        try:
            if ONBOARDING_ORDER.index(step) > ONBOARDING_ORDER.index(current):  # type: ignore[arg-type]
                raise AppError(
                    code="step_locked",
                    message=f"Complete '{current}' before '{step}'",
                    status_code=409,
                )
        except ValueError as exc:
            raise AppError(code="invalid_state", message=str(exc)) from exc

    if step == "consents":
        data = _as_model(body, OnboardingConsentsBody)
        if not data.terms_granted or not data.privacy_granted:
            raise AppError(
                code="required_consent",
                message="Terms and privacy consents are required",
                status_code=400,
            )
        if not await consent_service.is_granted(session, user_id, "terms"):
            raise AppError(
                code="consent_required",
                message="Grant terms via POST /v1/consents/terms first",
                status_code=403,
                details={"purpose": "terms"},
            )
        if not await consent_service.is_granted(session, user_id, "privacy"):
            raise AppError(
                code="consent_required",
                message="Grant privacy via POST /v1/consents/privacy first",
                status_code=403,
                details={"purpose": "privacy"},
            )
        await identity_service.set_onboarding_state(session, user_id, "basics")

    elif step == "basics":
        data = _as_model(body, OnboardingBasicsBody)
        await patch_profile(
            session,
            user_id,
            ProfilePatch(
                display_name=data.display_name,
                gender_identity=data.gender_identity,
                catalog_pref=data.catalog_pref,
                birth_year=data.birth_year,
                city=data.city,
                country=data.country,
                lat=data.lat,
                lon=data.lon,
            ),
        )
        await identity_service.set_onboarding_state(session, user_id, "style")

    elif step == "style":
        _as_model(body if body is not None else {"completed": True}, OnboardingStyleBody)
        taste = await repo.get_taste_vector(session, user_id)
        if taste is None or (taste.signal_count or 0) < 1:
            raise AppError(
                code="style_incomplete",
                message="Complete POST /v1/profile/quick-pick before finishing style step",
                status_code=400,
            )
        await identity_service.set_onboarding_state(session, user_id, "fit")

    elif step == "fit":
        data = _as_model(body if body is not None else {"skip": True}, OnboardingFitBody)
        if not data.skip:
            await patch_profile(
                session,
                user_id,
                ProfilePatch(
                    height_cm=data.height_cm,
                    usual_size_tops=data.usual_size_tops,
                    usual_size_bottoms=data.usual_size_bottoms,
                    usual_size_shoes=data.usual_size_shoes,
                    fit_pref=data.fit_pref,
                ),
            )
        await identity_service.set_onboarding_state(session, user_id, "complete")

    return await get_onboarding(session, user_id)


async def next_questions(session: AsyncSession, user_id: UUID) -> NextQuestionsResponse:
    profile = await repo.get_or_create_profile(session, user_id)
    prefs = await repo.get_or_create_style_prefs(session, user_id)
    answered = dict(prefs.answered_questions or {})

    def _is_answered(field: str) -> bool:
        if field in answered:
            return True
        if field in PROFILE_FIELDS and getattr(profile, field) is not None:
            return True
        if field in STYLE_FIELDS:
            val = getattr(prefs, field)
            if val is not None and val != [] and val != {}:
                return True
        return False

    pending = [q for q in QUESTION_BANK if not _is_answered(q.field)]
    # Rank: body/style first (highest impact), then life, budget, sustainability
    group_rank = {"body": 0, "style": 1, "life": 2, "budget": 3, "sustainability": 4}
    pending.sort(key=lambda q: group_rank.get(q.group, 9))
    selected = pending[:2]
    enriched: list[ProfileQuestion] = []
    for q in selected:
        val = None
        if q.field in PROFILE_FIELDS:
            val = getattr(profile, q.field)
        elif q.field in STYLE_FIELDS:
            val = getattr(prefs, q.field)
        enriched.append(q.model_copy(update={"value": val}))
    return NextQuestionsResponse(questions=enriched)


async def submit_answers(
    session: AsyncSession,
    user_id: UUID,
    body: AnswersRequest,
) -> ProfileOut:
    patch_data: dict[str, Any] = {}
    answered: dict[str, Any] = {}
    for item in body.answers:
        field = item.field
        if field not in PROFILE_FIELDS and field not in STYLE_FIELDS:
            raise AppError(code="unknown_field", message=f"Unknown profile field: {field}")
        patch_data[field] = item.value
        answered[field] = item.value

    await patch_profile(session, user_id, ProfilePatch.model_validate(patch_data))
    prefs = await repo.get_or_create_style_prefs(session, user_id)
    await repo.mark_questions_answered(session, prefs, answered)
    return await _compose_profile(session, user_id)


def _stub_embedding(seed: str, dim: int = 1536) -> list[float]:
    """Deterministic unit-ish vector for debug when catalog embeddings aren't available."""
    digest = hashlib.sha256(seed.encode()).digest()
    vals: list[float] = []
    while len(vals) < dim:
        for b in digest:
            vals.append((b / 255.0) * 2.0 - 1.0)
            if len(vals) >= dim:
                break
        digest = hashlib.sha256(digest).digest()
    norm = math.sqrt(sum(x * x for x in vals)) or 1.0
    return [x / norm for x in vals]


async def quick_pick(
    session: AsyncSession,
    user_id: UUID,
    body: QuickPickRequest,
) -> QuickPickResponse:
    liked: list[list[float]] = []
    disliked: list[list[float]] = []
    for pick in body.picks:
        if pick.embedding is not None:
            if len(pick.embedding) != 1536:
                raise AppError(
                    code="invalid_embedding",
                    message="embedding must be length 1536",
                    status_code=400,
                )
            vec = pick.embedding
        else:
            vec = _stub_embedding(str(pick.catalog_item_id))
        if pick.liked:
            liked.append(vec)
        else:
            disliked.append(vec)

    taste = await repo.upsert_taste_from_picks(session, user_id, liked, disliked)

    user = await identity_service.get_user(session, user_id)
    state: OnboardingState = (user.onboarding_state if user else "style")  # type: ignore[assignment]
    # Auto-advance from style when enough picks during onboarding
    if user and user.onboarding_state in {"style", "basics", "consents", "new"}:
        if user.onboarding_state == "style" and taste.signal_count >= 8:
            await identity_service.set_onboarding_state(session, user_id, "fit")
            state = "fit"
        elif user.onboarding_state == "style":
            state = "style"

    user = await identity_service.get_user(session, user_id)
    return QuickPickResponse(
        signal_count=taste.signal_count,
        onboarding_state=(user.onboarding_state if user else state),  # type: ignore[arg-type]
    )
