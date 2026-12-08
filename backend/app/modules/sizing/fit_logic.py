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
    # Every size of the chart, trimmed: {label: {verdict, direction, fit: {key: {status, z}}}}.
    sizes: dict[str, Any] | None = None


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
        sizes=_trim_sizes(result.get("sizes")),
    )


def _trim_sizes(sizes: Any) -> dict[str, Any] | None:
    if not isinstance(sizes, dict):
        return None
    out: dict[str, Any] = {}
    for label, cell in sizes.items():
        if not isinstance(cell, dict):
            continue
        fit = cell.get("fit") if isinstance(cell.get("fit"), dict) else {}
        out[label] = {
            "verdict": cell.get("verdict"),
            "direction": cell.get("direction"),
            "fit": {
                k: {"status": v.get("status"), "z": float(v.get("z") or 0.0)}
                for k, v in fit.items()
                if isinstance(v, dict)
            },
        }
    return out


def fit_payload(
    outcome: SizeOutcome, labels: list[str] | tuple[str, ...] = (), fit_label: str | None = None
) -> dict[str, Any]:
    """The ``/fit`` response: a size with how every chip fits, or the reason there is none.
    Confidence stays internal (issue #2)."""
    if outcome.size is None:
        return {"recommended": None, "reason": outcome.reason}
    return {
        "recommended": outcome.size,
        "headline": f"We recommend {outcome.size}",
        "detail": SIZED_FROM_BODY,
        "bySize": size_fits(outcome.sizes, outcome.size, list(labels)),
        "fitLabel": fit_label,
    }


def outcome_for_stylist(outcome: SizeOutcome) -> dict[str, Any]:
    """What the stylist's recommend_size tool returns: no per-size blob, no confidence."""
    return {"size": outcome.size, "reason": outcome.reason, "verdict": outcome.verdict, "direction": outcome.direction}


def fit_label(tags: dict[str, Any] | None) -> str | None:
    """The garment's cut from its catalog tags, for the pill: ``regular`` -> "Regular fit"."""
    cut = (tags or {}).get("fit")
    if not isinstance(cut, str) or not cut.strip():
        return None
    return f"{cut.strip().capitalize()} fit"


# ---- How every size fits (issue #2): the words, from the API's codes. ----------------
#
# The API grades every key of the chart, shoulders and height included. The verdict a
# shopper reads is judged again here from the areas that get a bar, so a hidden key can
# never drive a heading the bars contradict (review, 2026-12-08).

# Bar label, sentence noun, width or length; in screen order. Shoulders are left out: the
# model's shoulder_length_cm is a length (~16 cm), so a width band would read "Too loose".
_AREAS: dict[str, tuple[str, str, str]] = {
    "chest_girth_cm": ("Chest", "chest", "width"),
    "waist_girth_cm": ("Waist", "waist", "width"),
    "hip_girth_cm": ("Hips", "hips", "width"),
    "neck_girth_cm": ("Neck", "neck", "width"),
    "arm_length_cm": ("Sleeve", "sleeves", "length"),
    "leg_length_cm": ("Inseam", "legs", "length"),
}
_STATUS_TEXT = {
    "in": "Perfect",
    "a_little_tight": "A little tight", "too_tight": "Too tight",
    "a_little_loose": "A little loose", "too_loose": "Too loose",
    "a_little_short": "A little short", "too_short": "Too short",
    "a_little_long": "A little long", "too_long": "Too long",
}
# Tight and short sit left of the centre tick, loose and long right of it.
_LEFT = ("tight", "short")
_HEADING = {
    ("close", "tight"): "A little snug", ("close", "loose"): "A little roomy",
    ("close", "short"): "A little short", ("close", "long"): "A little long",
    ("poor", "tight"): "Way too tight", ("poor", "loose"): "Way too loose",
    ("poor", "short"): "Way too short", ("poor", "long"): "Way too long",
}
_AREA_LINE = {
    ("close", "tight"): "Expect a snug feel across the {}.",
    ("close", "loose"): "Expect a little extra room through the {}.",
    ("close", "short"): "It may run a little short in the {}.",
    ("close", "long"): "It may run a little long in the {}.",
    ("poor", "tight"): "Very restrictive across the {}.",
    ("poor", "loose"): "Much too big through the {}.",
    ("poor", "short"): "Much too short in the {}.",
    ("poor", "long"): "Much too long in the {}.",
}
_STEPS = {1: "One", 2: "Two", 3: "Three"}
_NOT_JUDGED = {
    "verdict": None,
    "heading": "We can’t judge this size",
    "reason": "We have no measurements for this size.",
    "bars": [],
}
_OUR_PICK = {"verdict": None, "heading": "Our pick for you", "reason": "Based on your measurements.", "bars": []}


def size_fits(sizes: dict[str, Any] | None, recommended: str, labels: list[str]) -> dict[str, dict[str, Any]]:
    """For each size chip, in chip order: verdict, heading, reason and one bar per area.

    ``sizes`` is ``SizeOutcome.sizes``; None (an outcome cached before issue #2) gives {}.
    """
    if not sizes:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for label in labels:
        fit = (sizes.get(label) or {}).get("fit") or {}
        shown = [(k, fit[k]) for k in _AREAS if k in fit and fit[k].get("status") in _STATUS_TEXT]
        if not shown:
            out[label] = dict(_OUR_PICK if label == recommended else _NOT_JUDGED)
            continue
        verdict, direction = _judge(shown)
        out[label] = {
            "verdict": verdict,
            "heading": _heading(verdict, direction, label == recommended),
            "reason": _reason(verdict, direction, shown, _steps(labels, label, recommended)),
            "bars": [_bar(k, v) for k, v in shown],
        }
    return out


def _judge(shown: list[tuple[str, dict[str, Any]]]) -> tuple[str, str | None]:
    """Verdict and direction from the shown areas only, by the API's own rules."""
    off = [(k, v) for k, v in shown if v["status"] != "in"]
    if not off:
        return "good", None
    verdict = "poor" if any(v["status"].startswith("too_") for _, v in off) else "close"
    worst = max(off, key=lambda kv: kv[1]["z"])  # first wins a tie: widths come first
    return verdict, worst[1]["status"].rsplit("_", 1)[-1]


def _heading(verdict: str, direction: str | None, is_recommended: bool) -> str:
    if verdict == "good":
        return "Your recommended size" if is_recommended else "Also a good fit"
    return _HEADING[(verdict, direction or "")]


def _steps(labels: list[str], label: str, recommended: str) -> int | None:
    if recommended not in labels:
        return None
    return labels.index(label) - labels.index(recommended)


def _reason(verdict: str, direction: str | None, shown: list[tuple[str, dict[str, Any]]], steps: int | None) -> str:
    lines: list[str] = []
    if steps == 0 and verdict != "good":
        lines.append("Our best match for you.")
    elif steps:
        count = _STEPS.get(abs(steps), str(abs(steps)))
        unit = "size" if abs(steps) == 1 else "sizes"
        lines.append(f"{count} {unit} {'above' if steps > 0 else 'below'} your recommendation.")
    if verdict == "good":
        names = [_AREAS[k][1] for k, _ in shown]
        lines.append(("Comfortable room across the {}." if steps == 0 else "Comfortable across the {} too.").format(_join(names)))
    else:
        wanted = f"too_{direction}" if verdict == "poor" else f"a_little_{direction}"
        names = [_AREAS[k][1] for k, v in shown if v["status"] == wanted]
        lines.append(_AREA_LINE[(verdict, direction or "")].format(_join(names)))
    return " ".join(lines)


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _bar(key: str, cell: dict[str, Any]) -> dict[str, Any]:
    """Position by label first: "a little" 0.60-0.75 and "too" 0.80-0.95 from the centre,
    so a long bar always means a bigger problem; z only places it inside its range."""
    status, z = cell["status"], cell["z"]
    if status == "in":
        tone, position = "good", 0.5
    elif status.startswith("too_"):
        tone, offset = "poor", 0.30 + 0.15 * min(max(z - 2.0, 0.0), 3.0) / 3.0
    else:
        tone, offset = "close", 0.10 + 0.15 * min(z, 2.0) / 2.0
    if status != "in":
        position = round(0.5 - offset if status.endswith(_LEFT) else 0.5 + offset, 2)
    label, _, kind = _AREAS[key]
    return {"label": label, "kind": kind, "text": _STATUS_TEXT[status], "tone": tone, "position": position}
