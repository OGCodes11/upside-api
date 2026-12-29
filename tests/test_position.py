"""Rule v1 for estimating SF/PF from a bare "F" label (scoring/position.py)."""
import pytest

from scoring.position import PositionEstimate, best_label, estimate_forward_position as est

V1 = "height_weight_v1"


# --- height band, barefoot cutoff 79.25 in, neutral within 0.75 in (edges included) ---

@pytest.mark.parametrize("height, lean", [
    (79.25, "neutral"),  # the cutoff itself
    (78.5, "neutral"),  # lower edge, included
    (80.0, "neutral"),  # upper edge, included
    (78.49, "SF"),  # just below the band
    (80.01, "PF"),  # just above the band
    (76.0, "SF"),
    (82.0, "PF"),
])
def test_height_band_edges(height, lean):
    assert est("F", height, None, 225).height_lean == lean  # 225 lb is a neutral weight


@pytest.mark.parametrize("weight, lean", [(230, "PF"), (229.9, "neutral"), (220.1, "neutral"), (220, "SF"),
                                          (None, "neutral")])
def test_weight_lean(weight, lean):
    assert est("F", 79.25, None, weight).weight_lean == lean


def test_both_lean_the_same_way():
    assert est("F", 81.0, None, 240) == PositionEstimate("PF", V1, "PF", "PF")
    assert est("F", 77.0, None, 210) == PositionEstimate("SF", V1, "SF", "SF")


def test_one_neutral_lean_follows_the_other():
    assert est("F", 81.0, None, 225) == PositionEstimate("PF", V1, "PF", "neutral")
    assert est("F", 79.0, None, 215) == PositionEstimate("SF", V1, "neutral", "SF")
    assert est("F", 77.0, None, None).position_est == "SF"  # missing weight is neutral


def test_disagreement_is_ambiguous_and_both_leans_stay_visible():
    assert est("F", 81.0, None, 210) == PositionEstimate("F-ambiguous", V1, "PF", "SF")
    assert est("F", 77.0, None, 240) == PositionEstimate("F-ambiguous", V1, "SF", "PF")


def test_both_neutral_is_ambiguous():
    assert est("F", 79.25, None, 225) == PositionEstimate("F-ambiguous", V1, "neutral", "neutral")


def test_missing_height_is_ambiguous_even_with_a_clear_weight():
    assert est("F", None, None, 250) == PositionEstimate("F-ambiguous", f"{V1}_no_height", None, "PF")


# --- in-shoe fallback: cutoff 80.5 in, same band ---

@pytest.mark.parametrize("shoes, lean", [(80.5, "neutral"), (79.75, "neutral"), (81.25, "neutral"),
                                         (79.7, "SF"), (81.3, "PF")])
def test_in_shoe_fallback(shoes, lean):
    e = est("F", None, shoes, 225)
    assert (e.height_lean, e.position_est_source) == (lean, f"{V1}_in_shoes")


def test_barefoot_height_wins_over_in_shoe():
    e = est("F", 77.0, 82.0, 225)  # barefoot leans SF; in-shoe alone would lean PF
    assert (e.position_est, e.position_est_source) == ("SF", V1)


# --- labels ---

@pytest.mark.parametrize("label", ["G-F", "F-C", "SF", "PF", "G", "C", "SF-PF", "", None, "ATH"])
def test_only_a_bare_f_gets_an_estimate(label):
    assert est(label, 81.0, None, 240) == PositionEstimate(None, None, None, None)


def test_f_label_is_trimmed_and_case_blind():
    assert est(" f ", 81.0, None, 240).position_est == "PF"


def test_best_label_prefers_the_combine():
    assert best_label("PF", "F") == "PF"  # combine already splits it: no estimate
    assert best_label(None, "F") == "F"
    assert best_label("  ", "F") == "F"
    assert best_label(None, None) is None


# --- v2: role leans (height_weight_role_v2) ---

from scoring.position import (RoleLeans, combine_v2, majority_lean, position_conflict, role_leans, role_rates,
                              stat_lean)
from scoring.position_cutoffs import ROLE_CUTOFFS

CUT = {"orb_per40": (2.0, 3.0), "blk_per40": (0.5, 1.0), "three_rate": (0.10, 0.30), "ast_per40": (1.0, 2.0)}


@pytest.mark.parametrize("value, lean", [
    (3.0, "neutral"),  # exactly the 60th: neutral
    (2.0, "neutral"),  # exactly the 40th: neutral
    (3.0001, "PF"), (1.9999, "SF"), (2.5, "neutral"), (None, "neutral"),
])
def test_stat_lean_cutoff_edges_for_a_pf_stat(value, lean):
    assert stat_lean(value, 2.0, 3.0, high_means="PF") == lean


@pytest.mark.parametrize("value, lean", [(0.31, "SF"), (0.09, "PF"), (0.30, "neutral"), (0.10, "neutral")])
def test_three_rate_and_assists_run_the_other_way(value, lean):
    assert stat_lean(value, 0.10, 0.30, high_means="SF") == lean


def test_role_rates():
    r = role_rates(minutes=400, oreb=30, blk=10, ast=20, fg3a=40, fga=200)
    assert r == {"orb_per40": 3.0, "blk_per40": 1.0, "ast_per40": 2.0, "three_rate": 0.2}
    assert role_rates(0, 0, 0, 0, 0, 0) == dict.fromkeys(["orb_per40", "blk_per40", "ast_per40", "three_rate"])


@pytest.mark.parametrize("leans, result", [
    (["PF", "PF", "neutral", "neutral"], "PF"),  # 2-0
    (["PF", "PF", "PF", "SF"], "PF"),  # 3-1
    (["SF", "SF", "SF", "SF"], "SF"),
    (["PF", "PF", "SF", "neutral"], "neutral"),  # 2-1: margin of 1
    (["PF", "PF", "SF", "SF"], "neutral"),  # tie
    (["PF", "neutral", "neutral", "neutral"], "neutral"),  # 1-0
    (["neutral"] * 4, "neutral"),
])
def test_majority_needs_a_two_vote_margin(leans, result):
    assert majority_lean(leans) == result


def test_role_leans_by_stat():
    rates = {"orb_per40": 3.5, "blk_per40": 1.5, "three_rate": 0.05, "ast_per40": 1.5}  # big-man profile
    assert role_leans(rates, games=30, minutes=900, cutoffs=CUT) == RoleLeans("PF", "PF", "PF", "neutral", "PF", 0)


@pytest.mark.parametrize("games, minutes", [(9, 900), (30, 299.9), (0, 0)])
def test_small_sample_is_neutral_and_flagged(games, minutes):
    rates = {"orb_per40": 9.0, "blk_per40": 9.0, "three_rate": 0.0, "ast_per40": 0.0}  # would be PF everywhere
    assert role_leans(rates, games, minutes, CUT) == RoleLeans("neutral", "neutral", "neutral", "neutral", "neutral", 1)


def test_exactly_ten_games_and_300_minutes_is_enough():
    assert role_leans({"orb_per40": 9.0}, 10, 300, CUT).role_small_sample == 0


@pytest.mark.parametrize("height, weight, role, result", [
    ("PF", "PF", "PF", "PF"),  # all agree
    ("PF", "neutral", "neutral", "PF"),  # one lean, rest neutral
    (None, "neutral", "SF", "SF"),  # no height is no lean
    ("PF", "neutral", "SF", "F-ambiguous"),  # disagree
    ("SF", "PF", "SF", "F-ambiguous"),
    ("neutral", "neutral", "neutral", "F-ambiguous"),  # all neutral
    (None, "neutral", None, "F-ambiguous"),  # nothing at all
])
def test_v2_combination(height, weight, role, result):
    assert combine_v2(height, weight, role) == result


@pytest.mark.parametrize("height, role, small, flag", [
    ("SF", "PF", 0, 1), ("PF", "SF", 0, 1),  # opposite ways
    ("PF", "PF", 0, 0), ("PF", "neutral", 0, 0), ("neutral", "SF", 0, 0),
    (None, "PF", 0, None),  # no height: can't check
    ("SF", "neutral", 1, None),  # small sample: can't check
    ("SF", None, None, None),  # no role stats
])
def test_position_conflict(height, role, small, flag):
    assert position_conflict(height, role, small) == flag


def test_saved_cutoffs_are_ordered_and_complete():
    assert set(ROLE_CUTOFFS) == {"orb_per40", "blk_per40", "three_rate", "ast_per40"}
    assert all(low < high for low, high in ROLE_CUTOFFS.values())
