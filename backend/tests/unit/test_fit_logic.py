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


def test_outcome_success_keeps_verdict():
    out = fl.outcome_from_result(
        {"size": "L", "confidence": 0.61, "sizes": {"L": {"verdict": "poor", "direction": "tight"}}}
    )
    assert (out.size, out.confidence, out.verdict, out.direction) == ("L", 0.61, "poor", "tight")
    payload = fl.fit_payload(out)
    assert payload["recommended"] == "L"
    assert payload["headline"] == "We recommend L"
    assert payload["detail"] == "Based on your measurements."
    assert "caution" not in payload  # the per-size block says it now (issue #2)


def test_outcome_no_shared_is_no_chart():
    out = fl.outcome_from_result({"error": "no_shared_measurements", "detail": "..."})
    assert out.size is None and out.reason == "no_chart"


@pytest.mark.parametrize("reason", ["no_body", "photo_expired", "no_chart", "unavailable", "not_clothing"])
def test_payload_non_success_has_no_size(reason):
    payload = fl.fit_payload(SizeOutcome(size=None, reason=reason))
    assert payload == {"recommended": None, "reason": reason}


def test_default_labels():
    assert fl.DEFAULT_SIZE_LABELS == ("S", "M", "L")


def test_photo_shoulder_width_fills_my_profile():
    """Since tailor-swift v11, shoulder_length_cm is the width across the shoulders (~42 cm)."""
    out = fl.profile_from_api({"shoulder_length_cm": {"mu": 42.1, "sigma": 2.4}, "chest_girth_cm": {"mu": 93, "sigma": 9}})
    assert out == {"shoulders": 42, "chest": 93}


def test_typed_shoulder_width_is_still_sent():
    assert fl.typed_from_profile({"shoulders": 45}, {"shoulders": True}) == {"shoulder_length_cm": 45.0}


# ---- Issue #2: how every size fits -------------------------------------------------

def _cell(status, z=0.0):
    return {"band": [0, 1], "body": 0.5, "sigma": 1.0, "status": status, "z": z}


API_SIZES = {
    "S": {"recommended": False, "verdict": "poor", "direction": "tight",
          "fit": {"chest_girth_cm": _cell("too_tight", 3.4), "waist_girth_cm": _cell("too_tight", 2.6),
                  "hip_girth_cm": _cell("too_tight", 2.2)}},
    "M": {"recommended": False, "verdict": "close", "direction": "tight",
          "fit": {"chest_girth_cm": _cell("a_little_tight", 0.8), "waist_girth_cm": _cell("in"),
                  "hip_girth_cm": _cell("in")}},
    "L": {"recommended": True, "verdict": "good", "direction": None,
          "fit": {"chest_girth_cm": _cell("in"), "waist_girth_cm": _cell("in"), "hip_girth_cm": _cell("in")}},
    "XL": {"recommended": False, "verdict": "close", "direction": "loose",
           "fit": {"chest_girth_cm": _cell("a_little_loose", 1.1), "waist_girth_cm": _cell("a_little_loose", 0.4),
                   "hip_girth_cm": _cell("in")}},
}
LABELS = ["S", "M", "L", "XL", "XXL"]


def test_outcome_keeps_every_size_trimmed():
    out = fl.outcome_from_result({"size": "L", "confidence": 0.7, "sizes": API_SIZES})
    assert out.sizes["XL"] == {
        "verdict": "close", "direction": "loose",
        "fit": {"chest_girth_cm": {"status": "a_little_loose", "z": 1.1},
                "waist_girth_cm": {"status": "a_little_loose", "z": 0.4},
                "hip_girth_cm": {"status": "in", "z": 0.0}},
    }


def test_recommended_good_size():
    fits = fl.size_fits(fl.outcome_from_result({"size": "L", "sizes": API_SIZES}).sizes, "L", LABELS)
    assert fits["L"]["verdict"] == "good"
    assert fits["L"]["heading"] == "Your recommended size"
    assert fits["L"]["reason"] == "Comfortable room across the chest, waist and hips."
    assert [(b["label"], b["text"], b["tone"], b["position"]) for b in fits["L"]["bars"]] == [
        ("Chest", "Perfect", "good", 0.5), ("Waist", "Perfect", "good", 0.5), ("Hips", "Perfect", "good", 0.5)]


def test_one_size_up_a_little_roomy():
    fits = fl.size_fits(fl.outcome_from_result({"size": "L", "sizes": API_SIZES}).sizes, "L", LABELS)
    xl = fits["XL"]
    assert (xl["verdict"], xl["heading"]) == ("close", "A little roomy")
    assert xl["reason"] == "One size above your recommendation. Expect a little extra room through the chest and waist."
    chest = xl["bars"][0]
    assert (chest["text"], chest["tone"]) == ("A little loose", "close")
    assert 0.5 < chest["position"] < 1


def test_one_size_down_a_little_snug():
    m = fl.size_fits(fl.outcome_from_result({"size": "L", "sizes": API_SIZES}).sizes, "L", LABELS)["M"]
    assert m["heading"] == "A little snug"
    assert m["reason"] == "One size below your recommendation. Expect a snug feel across the chest."


def test_two_sizes_down_way_too_tight():
    s = fl.size_fits(fl.outcome_from_result({"size": "L", "sizes": API_SIZES}).sizes, "L", LABELS)["S"]
    assert (s["verdict"], s["heading"]) == ("poor", "Way too tight")
    assert s["reason"] == "Two sizes below your recommendation. Very restrictive across the chest, waist and hips."
    assert all(b["text"] == "Too tight" and b["tone"] == "poor" and b["position"] < 0.5 for b in s["bars"])


def test_size_without_chart_entry_is_not_judged():
    xxl = fl.size_fits(fl.outcome_from_result({"size": "L", "sizes": API_SIZES}).sizes, "L", LABELS)["XXL"]
    assert xxl == {"verdict": None, "heading": "We can’t judge this size",
                   "reason": "We have no measurements for this size.", "bars": []}


def test_every_label_in_chip_order():
    fits = fl.size_fits(fl.outcome_from_result({"size": "L", "sizes": API_SIZES}).sizes, "L", LABELS)
    assert list(fits) == LABELS


def test_recommended_but_poor_says_best_match():
    sizes = {"XL": {"verdict": "poor", "direction": "tight",
                    "fit": {"chest_girth_cm": {"status": "too_tight", "z": 2.5}}}}
    xl = fl.size_fits(sizes, "XL", ["L", "XL"])["XL"]
    assert xl["heading"] == "Way too tight"
    assert xl["reason"] == "Our best match for you. Very restrictive across the chest."


def test_lengths_and_shoulders():
    sizes = {"M": {"verdict": "poor", "direction": "short",
                   "fit": {"arm_length_cm": {"status": "too_short", "z": 2.4},
                           "shoulder_length_cm": {"status": "in", "z": 0.2}}}}
    m = fl.size_fits(sizes, "M", ["M"])["M"]
    assert m["heading"] == "Way too short"
    assert [(b["label"], b["kind"], b["text"]) for b in m["bars"]] == [
        ("Shoulders", "width", "Perfect"), ("Sleeve", "length", "Too short")]
    assert m["bars"][1]["position"] < 0.5
    assert m["reason"] == "Our best match for you. Much too short in the sleeves."


def test_tight_shoulders_are_named():
    out = _one({"chest_girth_cm": _cell("in"), "shoulder_length_cm": _cell("a_little_tight", 1.2)},
               verdict="close", direction="tight", label="M", labels=("M", "L"), recommended="L")
    assert out["heading"] == "A little snug"
    assert out["reason"] == "One size below your recommendation. Expect a snug feel across the shoulders."
    assert [b["label"] for b in out["bars"]] == ["Chest", "Shoulders"]


def test_old_cache_without_sizes_gives_no_detail():
    assert fl.size_fits(None, "L", LABELS) == {}


def test_payload_has_every_size():
    out = fl.outcome_from_result({"size": "L", "sizes": API_SIZES})
    payload = fl.fit_payload(out, LABELS, fit_label="Regular fit")
    assert list(payload["bySize"]) == LABELS
    assert payload["fitLabel"] == "Regular fit"


@pytest.mark.parametrize("tags,label", [({"fit": "regular"}, "Regular fit"), ({"fit": "oversized"}, "Oversized fit"),
                                        ({}, None), (None, None), ({"fit": ""}, None)])
def test_fit_label_from_tags(tags, label):
    assert fl.fit_label(tags) == label


# ---- Review findings (2026-12-08): judge only what the shopper sees ------------------

def _one(fit, verdict="poor", direction="loose", label="L", recommended="L", labels=("L",)):
    sizes = fl.outcome_from_result({"size": recommended, "sizes": {label: {
        "verdict": verdict, "direction": direction, "fit": fit}}}).sizes
    return fl.size_fits(sizes, recommended, list(labels))[label]


def test_hidden_height_does_not_crash_or_drive_the_verdict():
    # The API grades height too, but height gets no bar.
    out = _one({"chest_girth_cm": _cell("in"), "height_cm": _cell("too_long", 19.0)})
    assert out["verdict"] == "good"
    assert out["heading"] == "Your recommended size"
    assert [b["label"] for b in out["bars"]] == ["Chest"]


def test_direction_comes_from_the_shown_areas():
    out = _one({"chest_girth_cm": _cell("a_little_tight", 0.5), "height_cm": _cell("a_little_long", 1.5)},
               verdict="close", direction="loose", label="M", labels=("M", "L"))
    assert out["heading"] == "A little snug"
    assert out["reason"] == "One size below your recommendation. Expect a snug feel across the chest."


def test_poor_names_only_the_areas_that_are_too_far():
    out = _one({"chest_girth_cm": _cell("too_tight", 2.5), "waist_girth_cm": _cell("a_little_tight", 0.5),
                "hip_girth_cm": _cell("a_little_loose", 0.5)}, direction="tight")
    assert out["heading"] == "Way too tight"
    assert out["reason"] == "Our best match for you. Very restrictive across the chest."


def test_recommended_with_no_shown_area_is_still_our_pick():
    out = _one({"height_cm": _cell("in")})
    assert out == {"verdict": None, "heading": "Our pick for you",
                   "reason": "Based on your measurements.", "bars": []}


def test_unknown_status_is_not_shown_as_perfect():
    out = _one({"chest_girth_cm": _cell("tight", 1.0), "waist_girth_cm": _cell("in")}, verdict="close")
    assert [b["label"] for b in out["bars"]] == ["Waist"]


def test_bar_position_follows_the_label_not_only_z():
    little = _one({"chest_girth_cm": _cell("a_little_loose", 2.0)}, verdict="close")["bars"][0]["position"]
    too = _one({"chest_girth_cm": _cell("too_loose", 2.1)})["bars"][0]["position"]
    assert 0.6 <= little <= 0.75 and 0.8 <= too <= 0.95
    tight = _one({"chest_girth_cm": _cell("too_tight", 9.0)}, direction="tight")["bars"][0]["position"]
    assert 0.05 <= tight <= 0.2


def test_bars_say_width_or_length():
    out = _one({"chest_girth_cm": _cell("in"), "arm_length_cm": _cell("a_little_short", 0.5)},
               verdict="close", direction="short")
    assert [(b["label"], b["kind"]) for b in out["bars"]] == [("Chest", "width"), ("Sleeve", "length")]


def test_payload_keeps_confidence_internal():
    payload = fl.fit_payload(fl.outcome_from_result({"size": "L", "confidence": 0.7, "sizes": API_SIZES}), LABELS)
    assert "confidence" not in payload


def test_stylist_view_has_no_per_size_blob():
    out = fl.outcome_from_result({"size": "L", "confidence": 0.7, "sizes": API_SIZES})
    view = fl.outcome_for_stylist(out)
    assert view == {"size": "L", "reason": None, "verdict": "good", "direction": None}
