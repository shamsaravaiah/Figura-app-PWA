"""Feed ranking pipeline: filters → candidates → score → MMR → cache."""

from __future__ import annotations

import json
import logging
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import encode_cursor
from app.core.redis_client import get_redis
from app.core.types import GarmentSource
from app.modules.catalog import service as catalog_service
from app.modules.catalog.models import CatalogItem
from app.modules.feed import repo as feed_repo
from app.modules.feed.schemas import FeedItemOut

logger = logging.getLogger(__name__)

# PRD scoring weights
W_TASTE = 0.40
W_STYLE = 0.15
W_WEATHER = 0.10
W_BUDGET = 0.10
W_CLOSET_GAP = 0.10
W_BODY = 0.05
W_TREND = 0.05
W_FRESH = 0.05

MMR_LAMBDA = 0.7
FEED_CACHE_TTL = 15 * 60  # 15 min
WEATHER_CACHE_TTL = 30 * 60  # 30 min
CANDIDATE_TARGET = 500


@dataclass
class ScoredCandidate:
    item: CatalogItem
    score: float
    taste: float = 0.0
    reason: str = "mixed"
    signals: dict[str, float] = field(default_factory=dict)


def _gender_targets(catalog_pref: str | None) -> list[str] | None:
    if not catalog_pref or catalog_pref == "both":
        return None
    if catalog_pref in {"menswear", "men"}:
        return ["men", "unisex"]
    if catalog_pref in {"womenswear", "women"}:
        return ["women", "unisex"]
    return None


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return max(0.0, min(1.0, (dot / (na * nb) + 1.0) / 2.0))  # map [-1,1]→[0,1]


async def _weather_for_city(
    city: str | None,
    lat: float | None,
    lon: float | None,
) -> dict[str, Any]:
    """Open-Meteo current weather, Redis-cached 30 min."""
    redis = await get_redis()
    key = f"figura:weather:{(city or 'unknown').lower()}:{lat}:{lon}"
    cached = await redis.get(key)
    if cached:
        return json.loads(cached)

    if lat is None or lon is None:
        # Stockholm default
        lat, lon = 59.33, 18.07

    weather: dict[str, Any] = {
        "temp_c": 12.0,
        "precipitation": 0.0,
        "warmth_need": 3,
        "rain": False,
    }
    try:
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            "&current=temperature_2m,precipitation,weather_code"
        )
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json().get("current") or {}
        temp = float(data.get("temperature_2m") or 12.0)
        precip = float(data.get("precipitation") or 0.0)
        # Map temp → desired garment warmth 1–5
        if temp >= 24:
            warmth_need = 1
        elif temp >= 18:
            warmth_need = 2
        elif temp >= 12:
            warmth_need = 3
        elif temp >= 5:
            warmth_need = 4
        else:
            warmth_need = 5
        weather = {
            "temp_c": temp,
            "precipitation": precip,
            "warmth_need": warmth_need,
            "rain": precip > 0.2,
        }
    except Exception as exc:
        logger.debug("Open-Meteo unavailable: %s", exc)

    await redis.set(key, json.dumps(weather), ex=WEATHER_CACHE_TTL)
    return weather


def _style_score(item: CatalogItem, styles: list[str] | None, colors: list[str] | None) -> float:
    tags = item.tags or {}
    item_styles = set(tags.get("styles") or [])
    score = 0.5
    if styles:
        overlap = item_styles.intersection(set(styles))
        score = len(overlap) / max(len(styles), 1) if styles else 0.5
    if colors and item.primary_color:
        if item.primary_color.lower() in {c.lower() for c in colors}:
            score = min(1.0, score + 0.3)
    return max(0.0, min(1.0, score))


def _weather_score(item: CatalogItem, weather: dict[str, Any]) -> float:
    tags = item.tags or {}
    warmth = tags.get("warmth")
    if warmth is None:
        return 0.5
    need = int(weather.get("warmth_need") or 3)
    diff = abs(int(warmth) - need)
    score = max(0.0, 1.0 - 0.25 * diff)
    if weather.get("rain") and tags.get("rain_suitable"):
        score = min(1.0, score + 0.2)
    return score


def _budget_score(item: CatalogItem, budget: dict[str, Any] | None) -> float:
    if not budget or item.price is None:
        return 0.5
    # budget may be {category: {min, max}} or {min, max}
    cat = item.category or "default"
    band = budget.get(cat) if isinstance(budget.get(cat), dict) else budget
    if not isinstance(band, dict):
        return 0.5
    lo = band.get("min")
    hi = band.get("max")
    if lo is None and hi is None:
        return 0.5
    price = float(item.price)
    if lo is not None and price < float(lo):
        return 0.3
    if hi is not None and price > float(hi):
        return max(0.0, 1.0 - (price - float(hi)) / max(float(hi), 1.0))
    return 1.0


def _closet_gap_score(item: CatalogItem, owned_categories: set[str]) -> float:
    cat = item.category
    if not cat:
        return 0.4
    if cat not in owned_categories:
        return 1.0
    return 0.2


def _body_score(item: CatalogItem, fit_pref: str | None, body_shape: str | None) -> float:
    tags = item.tags or {}
    fit = tags.get("fit")
    if fit_pref and fit:
        if fit == fit_pref:
            return 1.0
        if {fit, fit_pref} <= {"slim", "skinny"} or {fit, fit_pref} <= {"relaxed", "oversized"}:
            return 0.7
        return 0.4
    return 0.5


def _fresh_score(item: CatalogItem) -> float:
    if not item.created_at:
        return 0.3
    created = item.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    age_days = (datetime.now(timezone.utc) - created).total_seconds() / 86400.0
    if age_days <= 7:
        return 1.0
    if age_days <= 30:
        return 0.6
    return 0.2


def _mmr_rerank(
    scored: list[ScoredCandidate],
    *,
    limit: int = 200,
    lambda_: float = MMR_LAMBDA,
) -> list[ScoredCandidate]:
    """Maximal Marginal Relevance + brand/subcategory caps."""
    if not scored:
        return []
    remaining = list(scored)
    remaining.sort(key=lambda c: c.score, reverse=True)
    selected: list[ScoredCandidate] = []

    def _caps_ok(c: ScoredCandidate, window: list[ScoredCandidate]) -> bool:
        brand_n = sum(1 for x in window if x.item.brand and x.item.brand == c.item.brand)
        sub_n = sum(
            1
            for x in window
            if x.item.subcategory and x.item.subcategory == c.item.subcategory
        )
        if c.item.brand and brand_n >= 2:
            return False
        if c.item.subcategory and sub_n >= 3:
            return False
        return True

    while remaining and len(selected) < limit:
        best_idx = 0
        best_val = -1e9
        window = selected[-10:] if selected else []
        for i, cand in enumerate(remaining):
            if selected and not _caps_ok(cand, window):
                continue
            if not selected:
                mmr = cand.score
            else:
                # diversity vs already selected (embedding if present else brand/sub)
                max_sim = 0.0
                emb = list(cand.item.embedding) if cand.item.embedding is not None else None
                for s in selected:
                    if emb is not None and s.item.embedding is not None:
                        max_sim = max(max_sim, _cosine(emb, list(s.item.embedding)))
                    elif cand.item.brand and cand.item.brand == s.item.brand:
                        max_sim = max(max_sim, 0.8)
                    elif cand.item.subcategory and cand.item.subcategory == s.item.subcategory:
                        max_sim = max(max_sim, 0.6)
                mmr = lambda_ * cand.score - (1 - lambda_) * max_sim
            if mmr > best_val:
                best_val = mmr
                best_idx = i
        chosen = remaining.pop(best_idx)
        selected.append(chosen)
    return selected


async def _owned_category_ids(session: AsyncSession, user_id: UUID) -> tuple[set[UUID], set[str]]:
    """Best-effort closet ids + categories via wardrobe.service if available."""
    owned_ids: set[UUID] = set()
    cats: set[str] = set()
    try:
        from app.modules.wardrobe import service as wardrobe_service

        if hasattr(wardrobe_service, "list_owned_refs"):
            refs = await wardrobe_service.list_owned_refs(session, user_id)
            for r in refs:
                owned_ids.add(r.get("id") if isinstance(r, dict) else getattr(r, "id", None))
                cat = r.get("category") if isinstance(r, dict) else getattr(r, "category", None)
                if cat:
                    cats.add(cat)
        elif hasattr(wardrobe_service, "insights"):
            insights = await wardrobe_service.insights(session, user_id)
            for row in getattr(insights, "by_category", []) or []:
                cats.add(getattr(row, "category", None) or row.get("category"))
    except Exception:
        pass
    # Fallback: query wardrobe repo columns if service missing
    if not cats:
        try:
            from app.modules.wardrobe.repo import list_categories_present, list_garments

            cats = set(await list_categories_present(session, user_id))
            items, _ = await list_garments(session, user_id, limit=200)
            owned_ids = {g.id for g in items}
            # catalog copies tracked via source_ref
            for g in items:
                if g.source == "catalog_copy" and g.source_ref:
                    try:
                        owned_ids.add(UUID(g.source_ref.split(":")[-1]))
                    except Exception:
                        pass
        except Exception:
            pass
    return owned_ids, cats


async def _load_user_context(session: AsyncSession, user_id: UUID) -> dict[str, Any]:
    """Pull profile / style / taste via profile.service (repo fallback)."""
    from app.modules.profile import service as profile_service

    profile_out = await profile_service.get_profile(session, user_id)
    taste_vec = None
    if hasattr(profile_service, "get_taste_vector"):
        taste_row = await profile_service.get_taste_vector(session, user_id)  # type: ignore[attr-defined]
        taste_vec = list(taste_row.vector) if taste_row and taste_row.vector is not None else None
    else:
        try:
            from app.modules.profile import repo as profile_repo

            taste_row = await profile_repo.get_taste_vector(session, user_id)
            taste_vec = (
                list(taste_row.vector) if taste_row and taste_row.vector is not None else None
            )
        except Exception:
            taste_vec = None
    return {
        "catalog_pref": profile_out.catalog_pref,
        "city": profile_out.city,
        "lat": profile_out.lat,
        "lon": profile_out.lon,
        "budget": profile_out.budget,
        "fit_pref": profile_out.fit_pref,
        "body_shape": profile_out.body_shape,
        "styles": profile_out.styles,
        "colors_love": profile_out.colors_love,
        "taste_vector": taste_vec,
    }


async def build_ranked_ids(
    session: AsyncSession,
    user_id: UUID,
) -> list[dict[str, Any]]:
    ctx = await _load_user_context(session, user_id)

    gender_targets = _gender_targets(ctx["catalog_pref"])
    disliked = await feed_repo.disliked_or_hidden_ids(session, user_id)
    recently_shown = await feed_repo.shown_in_last_hours(session, user_id, hours=48)
    owned_ids, owned_cats = await _owned_category_ids(session, user_id)
    exclude = disliked | recently_shown | owned_ids

    weather = await _weather_for_city(ctx["city"], ctx["lat"], ctx["lon"])
    trending = set(await feed_repo.trending_ids(session, hours=24, limit=80))

    by_id: dict[UUID, ScoredCandidate] = {}

    def _add(item: CatalogItem, taste_s: float, reason: str) -> None:
        if item.id in exclude:
            return
        if gender_targets and item.gender_target and item.gender_target not in gender_targets:
            return
        if not item.in_stock:
            return
        style_s = _style_score(item, ctx["styles"], ctx["colors_love"])
        weather_s = _weather_score(item, weather)
        budget_s = _budget_score(item, ctx["budget"])
        gap_s = _closet_gap_score(item, owned_cats)
        body_s = _body_score(item, ctx["fit_pref"], ctx["body_shape"])
        trend_s = 1.0 if item.id in trending else 0.2
        fresh_s = _fresh_score(item)
        score = (
            W_TASTE * taste_s
            + W_STYLE * style_s
            + W_WEATHER * weather_s
            + W_BUDGET * budget_s
            + W_CLOSET_GAP * gap_s
            + W_BODY * body_s
            + W_TREND * trend_s
            + W_FRESH * fresh_s
        )
        existing = by_id.get(item.id)
        if existing is None or score > existing.score:
            by_id[item.id] = ScoredCandidate(
                item=item,
                score=score,
                taste=taste_s,
                reason=reason,
                signals={
                    "taste": taste_s,
                    "style": style_s,
                    "weather": weather_s,
                    "budget": budget_s,
                    "closet_gap": gap_s,
                    "body": body_s,
                    "trend": trend_s,
                    "fresh": fresh_s,
                },
            )

    # --- Candidate generation (~500) ---
    # 50% taste NN
    taste_quota = int(CANDIDATE_TARGET * 0.50)
    taste_vector = ctx["taste_vector"]
    if taste_vector is not None:
        nn = await catalog_service.nearest_by_embedding(
            session,
            taste_vector,
            gender_targets=gender_targets,
            exclude_ids=exclude,
            limit=taste_quota,
        )
        for item, sim in nn:
            _add(item, sim, "taste")
    else:
        recent = await catalog_service.list_in_stock(
            session, gender_targets=gender_targets, exclude_ids=exclude, limit=taste_quota
        )
        for item in recent:
            _add(item, 0.4, "recent")

    # 15% complements stub (closet-gap categories + pairs_well hint)
    complement_quota = int(CANDIDATE_TARGET * 0.15)
    pool = await catalog_service.list_in_stock(
        session,
        gender_targets=gender_targets,
        exclude_ids=exclude | set(by_id.keys()),
        limit=complement_quota * 3,
    )
    gap_items = [i for i in pool if i.category and i.category not in owned_cats]
    for item in (gap_items or pool)[:complement_quota]:
        _add(item, 0.45, "complement")

    # 15% weather/season
    weather_quota = int(CANDIDATE_TARGET * 0.15)
    need = int(weather.get("warmth_need") or 3)
    weather_pool = await catalog_service.list_in_stock(
        session,
        gender_targets=gender_targets,
        exclude_ids=exclude | set(by_id.keys()),
        limit=weather_quota * 4,
    )
    matched = []
    for item in weather_pool:
        tags = item.tags or {}
        w = tags.get("warmth")
        if w is not None and abs(int(w) - need) <= 1:
            matched.append(item)
        elif item.seasons:
            month = datetime.now(timezone.utc).month
            season = (
                "winter"
                if month in (12, 1, 2)
                else "spring"
                if month in (3, 4, 5)
                else "summer"
                if month in (6, 7, 8)
                else "autumn"
            )
            if season in item.seasons:
                matched.append(item)
    for item in (matched or weather_pool)[:weather_quota]:
        _add(item, 0.5, "weather")

    # 10% trending
    trend_quota = int(CANDIDATE_TARGET * 0.10)
    if trending:
        trend_items = await catalog_service.list_by_ids(session, list(trending)[:trend_quota])
        for item in trend_items:
            _add(item, 0.55, "trending")

    # 10% exploration (adjacent styles / random)
    explore_quota = int(CANDIDATE_TARGET * 0.10)
    explore_pool = await catalog_service.list_in_stock(
        session,
        gender_targets=gender_targets,
        exclude_ids=exclude | set(by_id.keys()),
        limit=explore_quota * 5,
    )
    random.shuffle(explore_pool)
    for item in explore_pool[:explore_quota]:
        _add(item, 0.35, "explore")

    ranked = _mmr_rerank(list(by_id.values()), limit=200)
    return [
        {
            "id": str(c.item.id),
            "score": round(c.score, 4),
            "reason": c.reason,
        }
        for c in ranked
    ]


def feed_cache_key(user_id: UUID) -> str:
    return f"figura:feed:{user_id}"


async def get_or_build_feed_ids(
    session: AsyncSession,
    user_id: UUID,
    *,
    force: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    redis = await get_redis()
    key = feed_cache_key(user_id)
    if not force:
        cached = await redis.get(key)
        if cached:
            return json.loads(cached), True
    ranked = await build_ranked_ids(session, user_id)
    await redis.set(key, json.dumps(ranked), ex=FEED_CACHE_TTL)
    return ranked, False


async def invalidate_feed_cache(user_id: UUID) -> None:
    redis = await get_redis()
    await redis.delete(feed_cache_key(user_id))


async def page_feed(
    session: AsyncSession,
    user_id: UUID,
    *,
    cursor: str | None,
    limit: int = 20,
) -> tuple[list[FeedItemOut], str | None, bool]:
    from app.core.pagination import decode_cursor

    ranked, cached = await get_or_build_feed_ids(session, user_id)
    offset = 0
    decoded = decode_cursor(cursor)
    if decoded and "offset" in decoded:
        offset = int(decoded["offset"])

    slice_rows = ranked[offset : offset + limit]
    ids = [UUID(r["id"]) for r in slice_rows]
    items = await catalog_service.list_by_ids(session, ids)
    by_id = {i.id: i for i in items}
    out: list[FeedItemOut] = []
    for row in slice_rows:
        item = by_id.get(UUID(row["id"]))
        if item is None:
            continue
        out.append(
            FeedItemOut(
                id=item.id,
                ref=f"{GarmentSource.CATALOG.value}:{item.id}",
                name=item.name,
                brand=item.brand,
                price=item.price,
                currency=item.currency,
                image_url=item.image_url,
                gender_target=item.gender_target,
                category=item.category,
                subcategory=item.subcategory,
                primary_color=item.primary_color,
                score=row.get("score"),
                reason=row.get("reason"),
            )
        )

    next_offset = offset + limit
    next_cursor = None
    if next_offset < len(ranked):
        next_cursor = encode_cursor({"offset": next_offset})
    return out, next_cursor, cached
