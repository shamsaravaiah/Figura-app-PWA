"""Pure sizing decisions: key mapping, typed values, charts, outcomes, /fit payload."""

from __future__ import annotations

import pytest

from app.modules.sizing import fit_logic as fl
from app.modules.sizing.fit_logic import SizeOutcome


def test_profile_from_api_rounds_and_maps():
    out = fl.profile_from_api(
        {
            "chest_girth_cm": {"mu": 101.6, "sigma": 3},
            "arm_length_cm": {"mu": 63.2, "sigma": 2},
            "foo_cm": {"mu": 1.0, "sigma": 1},
        }
    )
    assert out == {"chest": 102, "sleeve": 63}


def test_typed_only_edited_fields():
    profile = {"chest": 96, "waist": 84, "hips": None}
    assert fl.typed_from_profile(profile, {"chest": True}) == {"chest_girth_cm": 96.0}
    assert fl.typed_from_profile(profile, True) == {}
    assert fl.typed_from_profile(profile, {"hips": True}) == {}
    assert fl.typed_from_profile(None, {"chest": True}) == {}
    assert fl.typed_from_profile(profile, {"chest": False, "waist": True}) == {"waist_girth_cm": 84.0}


def test_chart_generic_restricted_to_labels():
    chart = fl.chart_for_product(None, ["S", "M", "L"])
    assert list(chart) == ["S", "M", "L"]
    assert chart["M"]["chest_girth_cm"] == [93, 99]
    assert chart["L"]["hip_girth_cm"] == [105, 112]


def test_chart_no_matching_labels_is_none():
    assert fl.chart_for_product(None, ["38", "40"]) is None


def test_chart_own_chart_unwrapped():
    own = {
        "size_system": "alpha",
        "chart": {"M": {"chest_girth_cm": [96, 104]}},
        "confidence": 0.8,
        "warnings": [],
    }
    assert fl.chart_for_product(own, ["S", "M", "L"]) == {"M": {"chest_girth_cm": [96, 104]}}


def test_chart_own_chart_flat_still_read():
    assert fl.chart_for_product({"M": {"chest_girth_cm": [96, 104]}}, ["M"]) == {
        "M": {"chest_girth_cm": [96, 104]}
    }


def test_is_clothing():
    assert fl.is_clothing("Hem") is False
    assert fl.is_clothing("Man") is True
    assert fl.is_clothing(None) is True


def test_outcome_success_and_poor_caution():
    out = fl.outcome_from_result(
        {"size": "L", "confidence": 0.61, "sizes": {"L": {"verdict": "poor", "direction": "tight"}}}
    )
    assert out == SizeOutcome(size="L", reason=None, confidence=0.61, verdict="poor", direction="tight")
    payload = fl.fit_payload(out)
    assert payload["recommended"] == "L"
    assert payload["headline"] == "We recommend L"
    assert payload["detail"] == "Based on your measurements."
    assert payload["caution"] == "Heads up: it may still feel tight."
    assert payload["verdict"] == "poor"
    assert payload["direction"] == "tight"


def test_good_fit_has_no_caution():
    out = fl.outcome_from_result({"size": "M", "confidence": 0.9, "sizes": {"M": {"verdict": "good"}}})
    assert fl.fit_payload(out)["caution"] is None
    assert fl.fit_payload(out)["detail"] == "Based on your measurements."


def test_outcome_no_shared_is_no_chart():
    out = fl.outcome_from_result({"error": "no_shared_measurements", "detail": "..."})
    assert out.size is None and out.reason == "no_chart"


@pytest.mark.parametrize("reason", ["no_body", "photo_expired", "no_chart", "unavailable", "not_clothing"])
def test_payload_non_success_has_no_size(reason):
    payload = fl.fit_payload(SizeOutcome(size=None, reason=reason))
    assert payload == {"recommended": None, "reason": reason}


def test_default_labels():
    assert fl.DEFAULT_SIZE_LABELS == ("S", "M", "L")


def test_photo_shoulder_is_not_shown_as_shoulder_width():
    """The model's shoulder_length_cm is ~16 cm (neck to shoulder point), not the 30-70 cm
    width My profile shows and validates: copying it blocked every profile save."""
    out = fl.profile_from_api({"shoulder_length_cm": {"mu": 16.4, "sigma": 1}, "chest_girth_cm": {"mu": 93, "sigma": 9}})
    assert out == {"chest": 93}


def test_typed_shoulder_width_is_still_sent():
    assert fl.typed_from_profile({"shoulders": 45}, {"shoulders": True}) == {"shoulder_length_cm": 45.0}
