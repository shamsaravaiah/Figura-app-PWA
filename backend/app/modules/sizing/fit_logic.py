"""Pure sizing decisions (seam extraction): no I/O, so every rule has a unit test.

The impure shell is ``sizing.service`` (calls the API, caches) and the BFF
routes (read the profile, render the payload). Decisions made here:
profile field <-> API key, which typed values count, which chart a product
gets, whether it is clothing, what an API result means, what ``/fit`` says.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# My-profile field -> sizing API body key (tailor-swift chart_schema long keys).
PROFILE_TO_API: dict[str, str] = {
    "height": "height_cm",
    "chest": "chest_girth_cm",
    "waist": "waist_girth_cm",
    "hips": "hip_girth_cm",
    "shoulders": "shoulder_length_cm",
    "sleeve": "arm_length_cm",
    "inseam": "leg_length_cm",
    "neck": "neck_girth_cm",
}
# The live model's shoulder_length_cm is ~16 cm (neck to shoulder point), while My profile's
# "Shoulders" is a 30-70 cm width: never copy it from a photo. A typed width is still sent.
# Drop this exclusion once tailor-swift's shoulder_length_cm means width, as its docs say.
_NOT_FROM_PHOTO = {"shoulder_length_cm"}
_API_TO_PROFILE = {v: k for k, v in PROFILE_TO_API.items() if v not in _NOT_FROM_PHOTO}

# Catalog categories that carry no sizes (bags, accessories, ...).
NOT_CLOTHING: frozenset[str] = frozenset({"Hem"})

# The size labels a product shows when the catalog lists none (bff/mappers.py).
DEFAULT_SIZE_LABELS: tuple[str, ...] = ("S", "M", "L")

# Generic chart for products without their own: touching bands, in cm.
GENERIC_CHART: dict[str, dict[str, list[float]]] = {
    "XS": {"chest_girth_cm": [81, 87], "waist_girth_cm": [65, 71], "hip_girth_cm": [87, 93]},
    "S": {"chest_girth_cm": [87, 93], "waist_girth_cm": [71, 77], "hip_girth_cm": [93, 99]},
    "M": {"chest_girth_cm": [93, 99], "waist_girth_cm": [77, 83], "hip_girth_cm": [99, 105]},
    "L": {"chest_girth_cm": [99, 106], "waist_girth_cm": [83, 90], "hip_girth_cm": [105, 112]},
    "XL": {"chest_girth_cm": [106, 114], "waist_girth_cm": [90, 98], "hip_girth_cm": [112, 120]},
}

# The size API takes no fit preference, so the line never claims one (issue #5).
SIZED_FROM_BODY = "Based on your measurements."


@dataclass(frozen=True)
class SizeOutcome:
    """A size, or the reason there is none (no_body, photo_expired, no_chart,
    unavailable, not_clothing). Never both."""

    size: str | None
    reason: str | None
    confidence: float | None = None
    verdict: str | None = None
    direction: str | None = None


def profile_from_api(measurements: dict[str, dict[str, Any]]) -> dict[str, int]:
    """API measurements ``{key: {mu, sigma}}`` -> profile fields in whole cm."""
    out: dict[str, int] = {}
    for key, cell in measurements.items():
        field = _API_TO_PROFILE.get(key)
        if field is not None and isinstance(cell, dict) and cell.get("mu") is not None:
            out[field] = round(float(cell["mu"]))
    return out


def typed_from_profile(profile: dict[str, Any] | None, edited: object) -> dict[str, float]:
    """The profile fields the shopper edited, as API body values.

    ``edited`` is the per-field map ``{field: True}``; anything else (the legacy
    bool ``True``) counts as no edits until the cleanup script converts it.
    """
    if not profile or not isinstance(edited, dict):
        return {}
    out: dict[str, float] = {}
    for field, key in PROFILE_TO_API.items():
        value = profile.get(field)
        if edited.get(field) is True and isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = float(value)
    return out


def is_clothing(category: str | None) -> bool:
    return category not in NOT_CLOTHING


def chart_for_product(own_chart: dict[str, Any] | None, size_labels: list[str]) -> dict[str, Any] | None:
    """The chart sent inline for a product, or None when there is none to send.

    A stored chart is wrapped (``{"size_system", "chart": {...}, "confidence"}``);
    it is unwrapped and only dict-valued sizes are kept. Without one, the generic
    chart limited to the sizes the product shows.
    """
    if own_chart:
        inner = own_chart.get("chart") or own_chart.get("sizes") or own_chart
        sizes = {k: v for k, v in inner.items() if isinstance(v, dict)}
        return sizes or None
    labels = set(size_labels)
    generic = {k: v for k, v in GENERIC_CHART.items() if k in labels}
    return generic or None


def outcome_from_result(result: dict[str, Any]) -> SizeOutcome:
    """One chart's entry in ``/recommend`` results -> outcome.

    ``no_shared_measurements`` reads as ``no_chart`` here; the service rewrites
    it to ``no_body`` when the body was typed values only.
    """
    size = result.get("size")
    if result.get("error") or not size:
        no_shared = result.get("error") == "no_shared_measurements"
        return SizeOutcome(size=None, reason="no_chart" if no_shared else "unavailable")
    fit = (result.get("sizes") or {}).get(size) or {}
    return SizeOutcome(
        size=size,
        reason=None,
        confidence=result.get("confidence"),
        verdict=fit.get("verdict"),
        direction=fit.get("direction"),
    )


def fit_payload(outcome: SizeOutcome) -> dict[str, Any]:
    """The ``/fit`` response: a size with its notes, or the reason there is none."""
    if outcome.size is None:
        return {"recommended": None, "reason": outcome.reason}
    caution = None
    if outcome.verdict == "poor" and outcome.direction:
        caution = f"Heads up: it may still feel {outcome.direction}."
    return {
        "recommended": outcome.size,
        "headline": f"We recommend {outcome.size}",
        "detail": SIZED_FROM_BODY,
        "confidence": outcome.confidence,
        "verdict": outcome.verdict,
        "direction": outcome.direction,
        "caution": caution,
    }
