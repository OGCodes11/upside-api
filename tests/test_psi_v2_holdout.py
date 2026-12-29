"""PSI v2 holdout run: the statistics, the verdict words, the run-once guards. Synthetic data only."""
import json
from datetime import date

import numpy as np
import pytest

from app.db import connect, init_schema
from scoring import outcomes, psi_v2_holdout as h
from scoring.feature_eval import spearman

TODAY = date(2026, 12, 25)


def fake_rows(n=90, seed=0, psi_signal=0.0, conference_split=True):
    """Picks 1-60; minutes fall with pick. psi_signal > 0 makes Arm 1's PSI carry information beyond pick."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        pick = i % 60 + 1
        extra = rng.normal()
        y = max(0.0, np.expm1(9.8 - 1.5 * np.log(pick) + psi_signal * extra + rng.normal(scale=1.0)))
        rows.append({"prospect_id": i + 1, "draft_year": 2022 + i % 2, "pick": pick, "y3_min": float(round(y, 1)),
                     "y1_3_min": float(round(2.5 * y, 1)), "years_in_league": int(rng.integers(0, 5)),
                     "conference": ("ACC" if i % 2 else "WCC") if conference_split else "ACC",
                     "psi": {"arm1": float(50 + 10 * extra), "arm2": float(rng.normal())}})
    return rows


def setup_arms(rows):
    scale, m1 = h.fit_arms(rows)
    return (9.7788, -1.5152), m1, scale


def test_m1_recovers_its_coefficients():
    rng = np.random.default_rng(1)
    lp, z = rng.normal(size=300), rng.normal(size=300)
    y = 2 - 1.5 * lp + 0.4 * z
    assert h.fit_m1(lp, z, y) == pytest.approx((2, -1.5, 0.4))


def test_same_predictions_give_zero_delta_and_no_evidence():
    rows = fake_rows()
    y = [r["y3_min"] for r in rows]
    m0 = [-r["pick"] for r in rows]
    idx = h.resample_indices(len(rows), reps=200)
    assert h.delta(y, m0, m0) == 0
    low, high = h.bootstrap_interval(y, m0, m0, idx)
    assert low == high == 0
    assert h.verdict(low) == "No evidence PSI adds to draft slot"


def test_verdict_needs_the_lower_end_above_zero():
    assert h.verdict(0.0001) == "Adds information"
    assert h.verdict(0.0) == h.NO_EVIDENCE
    assert h.verdict(-0.2) == h.NO_EVIDENCE


def test_resamples_are_fixed_by_the_seed_and_shared():
    a, b = h.resample_indices(89), h.resample_indices(89)
    assert a.shape == (2000, 89) and (a == b).all()


def test_partial_spearman():
    rng = np.random.default_rng(2)
    z = rng.normal(size=2000)
    x = z + rng.normal(scale=0.01, size=2000)  # x is just z
    y = z + rng.normal(size=2000)
    assert abs(h.partial_spearman(x, y, z)) < 0.1
    w, v = rng.normal(size=2000), rng.normal(size=2000)  # both unrelated to z
    assert h.partial_spearman(w + v, v, z) == pytest.approx(spearman(w + v, v), abs=0.03)


def test_quintiles_cover_everyone_once():
    groups = h.quintile_groups(np.arange(89.0))
    assert [len(g) for g in groups] == [18, 18, 18, 18, 17]
    assert sorted(np.concatenate(groups).tolist()) == list(range(89))
    assert groups[0].max() < groups[-1].min()  # lowest PSI first


def test_signal_beyond_slot_is_found_and_none_is_not():
    rows = fake_rows(n=600, psi_signal=1.5)
    m0, m1, scale = setup_arms(rows)
    out = h.evaluate(rows, m0, m1, scale, h.resample_indices(len(rows), reps=300))
    assert out["arms"]["arm1"]["verdict"] == h.ADDS and out["arms"]["arm1"]["partial"] > 0.2
    assert out["arms"]["arm2"]["verdict"] == h.NO_EVIDENCE  # arm2 is noise here


def test_evaluate_reports_every_section_6_number():
    rows = fake_rows()
    m0, m1, scale = setup_arms(rows)
    out = h.evaluate(rows, m0, m1, scale, h.resample_indices(len(rows), reps=100))
    assert out["n"] == 90 and out["m0_rho"] == pytest.approx(out["slot_rho"])  # M0 is monotone in pick
    a = out["arms"]["arm1"]
    for key in ("delta", "low", "high", "verdict", "psi_rho", "partial", "psi_rho_y1_3", "years_rho",
                "years_partial", "bands", "quintiles", "conference_rho"):
        assert key in a
    assert [b["band"] for b in a["bands"]] == ["1-14", "15-30", "31-60"]
    assert sum(b["n"] for b in a["bands"]) == 90 and sum(q["n"] for q in a["quintiles"]) == 90
    assert out["conference"]["power"]["n"] == 45 and out["conference"]["other"]["n"] == 45


def test_small_groups_are_flagged():
    rows = fake_rows(n=40)
    m0, m1, scale = setup_arms(fake_rows())
    out = h.evaluate(rows, m0, m1, scale, None)
    assert all(b["small_sample"] for b in out["arms"]["arm1"]["bands"])
    assert "low" not in out["arms"]["arm1"]  # no interval without resamples (in-sample section)


def test_holdout_psi_is_standardized_with_the_dev_numbers():
    dev = fake_rows(seed=3)
    scale, _ = h.fit_arms(dev)
    psi = [r["psi"]["arm1"] for r in dev]
    assert scale["arm1"] == pytest.approx((np.mean(psi), np.std(psi)))


def test_render_uses_the_prereg_words_and_labels_in_sample():
    rows = fake_rows()
    m0, m1, scale = setup_arms(rows)
    hold = h.evaluate(rows, m0, m1, scale, h.resample_indices(len(rows), reps=100))
    dev = h.evaluate(rows, m0, m1, scale, None)
    meta = {"run_date": "2026-12-25", "model_sha256": "0" * 64, "outcomes_as_of": "2025-26",
            "by_class": "2022: 45, 2023: 45", "missing_box": 1, "age_none": 0, "m1": m1}
    text = h.render(hold, dev, meta)
    assert "in-sample" in text and "95% interval" in text
    assert hold["arms"]["arm1"]["verdict"] in text
    assert "draft_pick" not in text


def test_check_frozen_refuses_a_changed_oof_file():
    model = {"oof_sha256": "not-a-hash"}
    with pytest.raises(SystemExit, match="hash"):
        h.check_frozen(model, {"1": 5.0}, {"all_classes": {"intercept": 0, "slope": 0}}, fake_rows())


def test_check_frozen_refuses_an_m0_that_does_not_refit():
    oof = {"1": 5.0}
    model = {"oof_sha256": h.psi_v2.oof_hash({1: 5.0})}
    with pytest.raises(SystemExit, match="M0"):
        h.check_frozen(model, oof, {"all_classes": {"intercept": 1.0, "slope": 2.0}}, fake_rows())


def test_run_refuses_when_the_result_exists(tmp_path):
    done = tmp_path / "result.md"
    done.write_text("already run")
    with pytest.raises(SystemExit, match="run once"):
        h.run(None, TODAY, result_path=done)


def test_cli_run_refuses_uncommitted_code_or_model(monkeypatch, tmp_path):
    monkeypatch.setattr(h, "RESULT_PATH", tmp_path / "not_yet.md")
    monkeypatch.setattr(h, "committed_unchanged", lambda path: False)
    monkeypatch.setattr("app.db.connect", lambda *a: pytest.fail("connected before the guard"))
    monkeypatch.setattr("sys.argv", ["psi_v2_holdout", "--run"])
    with pytest.raises(SystemExit, match="committed and unchanged"):
        h.main()


def test_cli_needs_a_mode(monkeypatch):
    monkeypatch.setattr("sys.argv", ["psi_v2_holdout"])
    with pytest.raises(SystemExit):
        h.main()


# --- database: the population and the holdout outcomes ---

@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "h.db")
    init_schema(c)
    c.execute("INSERT INTO teams (id, abbreviation, name) VALUES (1, 'AAA', 'Team A')")
    for y in range(2012, 2026):
        c.execute("INSERT INTO seasons VALUES (?, ?)", (outcomes.season_id(y), y))
    c.execute("INSERT INTO players (id, name) VALUES (500, 'P'), (501, 'Q')")
    c.execute("INSERT INTO prospects (id, nba_person_id, name, draft_year, draft_pick, cbbd_athlete_id) VALUES "
              "(1, 500, 'P', 2022, 10, 77), (2, 501, 'Q', 2023, 40, NULL)")  # Q has no college link
    c.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference, name, games, "
              "minutes) VALUES (77, 2022, 1, 'Duke', 'ACC', 'P', 30, 900)")
    for season, gp, mpg in (("2022-23", 50, 10.0), ("2024-25", 70, 30.0), ("2025-26", 60, 25.0)):
        c.execute("INSERT INTO player_season_stats (player_id, season_id, team_id, gp, min) VALUES (500, ?, 1, ?, ?)",
                  (season, gp, mpg))
    yield c
    c.close()


def test_holdout_population_uses_the_prereg_rule(conn):
    people = h.holdout_population(conn)
    assert [p["prospect_id"] for p in people] == [1]


def test_holdout_outcomes_are_built_in_memory_only(conn):
    people = h.holdout_population(conn)
    result = h.holdout_outcomes(conn, people, TODAY)
    assert result[1]["y3_min"] == 2100.0 and result[1]["years_in_league"] == 3
    assert conn.execute("SELECT COUNT(*) FROM player_outcomes").fetchone()[0] == 0


def test_the_normal_guard_still_refuses_the_holdout(conn):
    with pytest.raises(ValueError, match="holdout"):
        outcomes.check_years([2022], 2025)
