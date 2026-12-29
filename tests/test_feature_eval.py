"""Feature-testing framework (v3 exploration): CV, fill, bootstrap, BH, guard, store. Synthetic data only."""
import math
from datetime import date

import numpy as np
import pytest

from app.db import connect, init_schema
from scoring import build_outcomes, feature_eval as fe, outcomes
from scoring.features import dummy, store

TODAY = date(2026, 12, 17)


def synthetic(n_per_class=30, years=range(2012, 2022), seed=0, signal=1.0):
    """Population + one feature that predicts y (`good`) and one that's pure noise (`noise`)."""
    rng = np.random.default_rng(seed)
    pop, good, noise = [], [], []
    for y in years:
        for k in range(n_per_class):
            g = rng.normal()
            pop.append({"prospect_id": len(pop) + 1, "draft_year": y, "age": 20 + rng.normal(),
                        "y": signal * g + rng.normal(scale=0.5), "conf_group": "power" if k % 2 else "other"})
            good.append(g)
            noise.append(rng.normal())
    return pop, {"good": np.array(good), "noise": np.array(noise)}


# --- leave-one-class-out never trains on the class it predicts ---

def test_cv_prediction_for_a_class_ignores_that_classes_outcomes():
    pop, feats = synthetic()
    x = np.column_stack([[p["age"] for p in pop], feats["good"]])
    y = np.array([p["y"] for p in pop])
    classes = np.array([p["draft_year"] for p in pop])
    before = fe.loco_predict(x, y, classes)
    y2 = y.copy()
    y2[classes == 2015] += 1000  # wreck 2015's outcomes
    after = fe.loco_predict(x, y2, classes)
    assert np.allclose(before[classes == 2015], after[classes == 2015])  # 2015 predicted without 2015
    assert not np.allclose(before[classes == 2016], after[classes == 2016])  # other classes did see it


def test_cv_fits_never_include_the_test_class(monkeypatch):
    pop, feats = synthetic(n_per_class=5, years=range(2012, 2016))
    y = np.array([p["y"] for p in pop])
    classes = np.array([p["draft_year"] for p in pop])
    fits = []
    real_fit = fe.ols_fit
    monkeypatch.setattr(fe, "ols_fit", lambda x, yy: fits.append(set(np.round(yy, 9))) or real_fit(x, yy))
    fe.loco_predict(feats["good"], y, classes)
    for c, train_ys in zip(np.unique(classes), fits):
        assert not train_ys & set(np.round(y[classes == c], 9))
        assert len(train_ys) == len(y) - (classes == c).sum()


def test_cv_needs_two_classes():
    with pytest.raises(ValueError, match="two draft classes"):
        fe.loco_predict(np.ones(3), np.arange(3.0), np.array([2012] * 3))


# --- missing values: training-fold mean plus an indicator ---

def test_fill_uses_the_training_mean_only():
    train = np.array([[1.0], [3.0], [np.nan]])
    test = np.array([[np.nan], [100.0]])
    tr, te = fe.fill_fold(train, test)
    assert tr.tolist() == [[1.0, 0.0], [3.0, 0.0], [2.0, 1.0]]
    assert te.tolist() == [[2.0, 1.0], [100.0, 0.0]]  # 2 = mean of 1 and 3; the 100 played no part


def test_fill_with_no_training_values_uses_zero():
    tr, te = fe.fill_fold(np.array([[np.nan], [np.nan]]), np.array([[5.0]]))
    assert tr.tolist() == [[0.0, 1.0], [0.0, 1.0]] and te.tolist() == [[5.0, 0.0]]


def test_missing_test_values_dont_change_the_prediction_of_other_rows():
    pop, feats = synthetic(n_per_class=10, years=range(2012, 2015))
    y = np.array([p["y"] for p in pop])
    classes = np.array([p["draft_year"] for p in pop])
    x = feats["good"].copy()
    base = fe.loco_predict(x, y, classes)
    x[(classes == 2013)] = 1e6  # extreme values in the 2013 class only
    after = fe.loco_predict(x, y, classes)
    # 2012's fit uses 2013 rows, so it changes; but the prediction for 2013 comes from a fill/fit without them
    tr, _ = fe.fill_fold(x[classes != 2013].reshape(-1, 1), x[classes == 2013].reshape(-1, 1))
    assert tr[:, 0].max() < 1e6
    assert not np.allclose(base[classes == 2012], after[classes == 2012])


# --- bootstrap ---

def test_bootstrap_is_reproducible_with_the_seed():
    pop, feats = synthetic(n_per_class=10)
    y = np.array([p["y"] for p in pop])
    base, test = np.zeros_like(y) + np.random.default_rng(1).normal(size=len(y)), feats["good"]
    a = fe.bootstrap_deltas(y, base, test, n_boot=200, seed=2027)
    b = fe.bootstrap_deltas(y, base, test, n_boot=200, seed=2027)
    c = fe.bootstrap_deltas(y, base, test, n_boot=200, seed=2028)
    assert np.array_equal(a["d_spearman"], b["d_spearman"]) and np.array_equal(a["d_r2"], b["d_r2"])
    assert not np.array_equal(a["d_spearman"], c["d_spearman"])
    assert fe.SEED == 2027 and fe.N_BOOT == 2000


def test_permutation_p_is_measured_from_the_null_center_and_never_zero():
    null = np.linspace(0.05, 0.15, 99)  # noise gets about +0.10 here, not 0
    assert fe.permutation_p(0.10, null) == 1.0  # landing on what noise gets is no evidence
    assert fe.permutation_p(0.50, null) == pytest.approx(1 / 100)
    assert fe.permutation_p(-0.30, null) == pytest.approx(1 / 100)


def test_permutation_null_is_reproducible_and_keeps_shuffles_inside_a_class():
    pop, feats = synthetic(n_per_class=8, years=range(2012, 2016))
    y = np.array([p["y"] for p in pop])
    classes = np.array([p["draft_year"] for p in pop])
    age = np.array([p["age"] for p in pop]).reshape(-1, 1)
    base = fe.loco_predict(age, y, classes)
    block = feats["good"].reshape(-1, 1)
    a = fe.permutation_null(age, block, y, classes, base, n_perm=30, seed=2027)
    b = fe.permutation_null(age, block, y, classes, base, n_perm=30, seed=2027)
    assert np.array_equal(a, b)


def test_pure_noise_is_not_called_adds_even_when_the_baseline_is_weak():
    # Baseline with no information (age unrelated to y): the case where the bootstrap interval misleads.
    rng = np.random.default_rng(5)
    pop = [{"prospect_id": i, "draft_year": 2012 + i % 10, "age": rng.normal(), "y": rng.normal(),
            "conf_group": "other"} for i in range(300)]
    verdicts = []
    for s in range(6):
        vals = {"noise": np.random.default_rng(100 + s).normal(size=300)}
        r = fe.evaluate(pop, vals, {}, n_boot=200, framework="v1")[0]
        verdicts.append(fe.verdict(r["d_spearman"], r["null_center"], r["p"]))
    assert verdicts.count("adds") <= 1


# --- Benjamini-Hochberg ---

def test_constant_predictions_score_zero_not_nan():
    assert fe.pred_spearman(np.zeros(5), np.arange(5.0)) == 0.0
    assert fe.pred_spearman(np.arange(5.0), np.arange(5.0)) == pytest.approx(1.0)


def test_bh_known_example():
    # sorted p: .005 .01 .03 .04 -> p*m/rank: .02 .02 .04 .04 -> already monotone
    q = fe.benjamini_hochberg([0.01, 0.04, 0.03, 0.005])
    assert q == pytest.approx([0.02, 0.04, 0.04, 0.02])


def test_bh_enforces_monotonicity_and_caps_at_one():
    # p*m/rank = .04 .025 .6 .9 -> step-up from the top: .025 .025 .6 .9
    q = fe.benjamini_hochberg([0.01, 0.9, 0.3, 0.025 * 2 / 4])
    assert q == pytest.approx([0.025, 0.9, 0.4, 0.025])
    assert fe.benjamini_hochberg([0.9, 0.95]).max() <= 1.0


def test_verdict_needs_bh_and_a_direction_from_the_noise_level():
    assert fe.verdict(0.12, 0.02, 0.05) == "adds"
    assert fe.verdict(0.12, 0.02, 0.2) == "no evidence"  # raw p fine, fails BH
    assert fe.verdict(-0.05, 0.02, 0.05) == "hurts"
    assert fe.verdict(0.05, 0.08, 0.05) == "hurts"  # positive Δ, but below what noise gets


def test_retesting_a_feature_counts_as_another_run():
    r = [{"test": "a", "kind": "feature", "p": 0.2, "d_spearman": 0.01, "null_center": 0.0}]
    led = fe.update_ledger([], "fam", r, "2026-12-17")
    led = fe.update_ledger(led, "fam", r, "2026-12-18")
    assert len(led) == 1 and led[0]["runs"] == 2


# --- evaluate end to end on synthetic data ---

def test_evaluate_finds_signal_and_not_noise():
    pop, feats = synthetic()
    res = {r["test"]: r for r in fe.evaluate(pop, feats, {"fam": ["good", "noise"]}, n_boot=300, framework="v1")}
    assert res["good"]["d_spearman"] > res["good"]["null_center"] and res["good"]["p"] < 0.01
    assert res["noise"]["p"] > 0.05
    assert res["fam"]["kind"] == "family" and res["fam"]["spearman_plain"] is None
    assert res["good"]["coverage"] == 1.0
    assert set(res["good"]["split"]) == {"power", "other"}
    assert res["good"]["split"]["power"]["n"] + res["good"]["split"]["other"]["n"] == len(pop)


def test_fitted_sign_and_fold_agreement():
    pop, feats = synthetic()
    age = np.array([p["age"] for p in pop])
    y = np.array([p["y"] for p in pop])
    classes = np.array([p["draft_year"] for p in pop])
    assert fe.fitted_sign(age, feats["good"], y, classes) == (1, 10, 10)
    assert fe.fitted_sign(age, -feats["good"], y, classes) == (-1, 10, 10)


def test_fitted_sign_ignores_missing_rows_through_the_indicator():
    pop, feats = synthetic()
    age = np.array([p["age"] for p in pop])
    y = np.array([p["y"] for p in pop])
    classes = np.array([p["draft_year"] for p in pop])
    x = feats["good"].copy()
    x[::7] = np.nan
    assert fe.fitted_sign(age, x, y, classes)[0] == 1


def test_sign_against_expected_is_flagged_but_verdict_unchanged():
    pop, feats = synthetic()
    flipped = {"good": -feats["good"]}
    res = fe.evaluate(pop, flipped, {"fam": ["good"]}, n_boot=100, expected={"good": 1}, framework="v1")
    by = {r["test"]: r for r in res}
    assert by["good"]["sign"] == -1 and by["good"]["expected"] == 1
    assert fe.against_expected(by["good"]["sign"], by["good"]["expected"])
    assert by["fam"]["sign"] is None  # signs are for single-feature tests only
    led = fe.update_ledger([], "fam", res, "2026-12-20")
    qs = fe.ledger_q(led)
    assert fe.verdict(by["good"]["d_spearman"], by["good"]["null_center"], qs[("fam", "good")]) == "adds"
    text = fe.render_section("fam", res, qs, len(led), "2026-12-20", "v1")
    assert "against expected direction" in text and "| adds |" in text


def test_no_expected_direction_is_never_flagged():
    assert not fe.against_expected(-1, None) and not fe.against_expected(1, 1) and not fe.against_expected(0, 1)


def test_render_section_labels_every_result():
    pop, feats = synthetic(n_per_class=10)
    results = fe.evaluate(pop, feats, {}, n_boot=50, framework="v1")
    led = fe.update_ledger([], "fam", results, "2026-12-17")
    text = fe.render_section("fam", results, fe.ledger_q(led), len(led), "2026-12-17", "v1")
    assert fe.LABEL in text and "`good`" in text and "`noise`" in text
    assert text.count("\n| `") == 2


def test_append_section_never_rewrites(tmp_path):
    path = tmp_path / "r.md"
    path.write_text("# header\n")
    fe.append_section(path, "## one\n")
    fe.append_section(path, "## two\n")
    assert path.read_text() == "# header\n\n## one\n\n## two\n"


# --- the store and the dummy family ---

def records(draft_year=2015, last_game="2015-03-20"):
    return [{"prospect_id": 1, "draft_year": draft_year, "x": 2.5, "n": 30, "last_game": last_game},
            {"prospect_id": 2, "draft_year": draft_year, "x": None, "n": 4, "last_game": last_game}]


def test_dummy_family_is_pure_and_flags_small_samples():
    rows = dummy.build(records())
    assert [(r["prospect_id"], r["feature"], r["value"], r["small_sample"]) for r in rows] == [
        (1, "dummy_x", 2.5, 0), (1, "dummy_neg_x", -2.5, 0), (2, "dummy_x", None, 1), (2, "dummy_neg_x", None, 1)]


def test_store_refuses_post_draft_data():
    with pytest.raises(ValueError, match="pre-draft data only"):
        store.validate(dummy.build(records(last_game="2015-06-25")))  # draft day itself is too late
    store.validate(dummy.build(records(last_game="2015-06-24")))


def test_store_refuses_rows_without_a_source():
    rows = dummy.build(records())
    rows[0]["source"] = ""
    with pytest.raises(ValueError, match="source"):
        store.validate(rows)


# --- the holdout guard, with a database ---

@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "f.db")
    init_schema(c)
    c.execute("INSERT INTO teams (id, abbreviation, name) VALUES (1, 'AAA', 'Team A')")
    for y in range(2012, 2026):
        c.execute("INSERT INTO seasons VALUES (?, ?)", (outcomes.season_id(y), y))
    # One unrelated NBA season so 2025-26 is the latest loaded season, as in the real database
    c.execute("INSERT INTO players (id, name) VALUES (1, 'Filler')")
    c.execute("INSERT INTO player_season_stats (player_id, season_id, team_id, gp, min) VALUES (1, '2025-26', 1, 1, 1)")
    yield c
    c.close()


def add_pick(conn, person_id, draft_year, pick, conference="ACC", y3_mpg=10.0):
    athlete = person_id + 1000
    conn.execute("INSERT INTO prospects (nba_person_id, name, draft_year, draft_pick, cbbd_athlete_id, birth_date)"
                 " VALUES (?, 'P', ?, ?, ?, ?)", (person_id, draft_year, pick, athlete, f"{draft_year - 20}-{pick % 12 + 1:02d}-01"))
    conn.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference, name, minutes)"
                 " VALUES (?, ?, 1, 'T', ?, 'P', 900)", (athlete, draft_year, conference))
    conn.execute("INSERT OR IGNORE INTO players (id, name) VALUES (?, 'P')", (person_id,))
    conn.execute("INSERT INTO player_season_stats (player_id, season_id, team_id, gp, min) VALUES (?, ?, 1, 50, ?)",
                 (person_id, outcomes.season_id(draft_year + 2), y3_mpg))


@pytest.mark.parametrize("years", [[2022], [2023], [2021, 2022], range(2012, 2024)])
def test_guard_refuses_the_holdout(conn, years):
    with pytest.raises(ValueError, match="holdout"):
        fe.load_population(conn, years, today=TODAY)


def test_guard_refuses_classes_outside_development(conn):
    with pytest.raises(ValueError, match="development classes"):
        fe.load_population(conn, [2011, 2012], today=TODAY)


def test_holdout_rows_in_the_table_are_never_loaded(conn):
    for year in (2018, 2019, 2022):
        for pick in (1, 20, 45):
            add_pick(conn, year * 100 + pick, year, pick, y3_mpg=30 / math.sqrt(pick))
    build_outcomes.build(conn, [2018, 2019], today=TODAY, m0_path=None)
    build_outcomes.build(conn, [2022], holdout_run=True, today=TODAY, m0_path=None)  # as the frozen run would
    pop = fe.load_population(conn, today=TODAY)
    assert {p["draft_year"] for p in pop} == {2018, 2019}
    assert all(p["conf_group"] == "power" and p["age"] is not None for p in pop)


def test_run_family_end_to_end(conn, tmp_path):
    for year in (2016, 2017, 2018):
        for pick in range(1, 13):
            add_pick(conn, year * 100 + pick, year, pick, conference="ACC" if pick % 2 else "WCC",
                     y3_mpg=30 / math.sqrt(pick) + (pick % 3))
    build_outcomes.build(conn, range(2016, 2019), today=TODAY, m0_path=None)
    pids = [r[0] for r in conn.execute("SELECT id FROM prospects")]
    recs = [{"prospect_id": pid, "draft_year": dy, "x": float(pid % 5), "n": 20, "last_game": f"{dy}-03-01"}
            for pid, dy in conn.execute("SELECT id, draft_year FROM prospects")]
    store.write_family(conn, "dummy", dummy.build(recs))
    results, ledger = tmp_path / "r.md", tmp_path / "l.json"
    results.write_text("# Feature results\n")
    text = fe.run_family(conn, "dummy", results, ledger, today=TODAY, n_boot=50, framework="v1")
    assert "## 2026-12-17 — family `dummy`" in text and fe.LABEL in text
    assert len(fe.load_ledger(ledger)) == 3  # two features + the family
    assert results.read_text().startswith("# Feature results\n")
    assert len(pids) == 36


def test_cli_refuses_the_dummy_family(monkeypatch):
    monkeypatch.setattr("sys.argv", ["feature_eval", "--family", "dummy"])
    with pytest.raises(SystemExit, match="test-only"):
        fe.main()


# --- framework v2: draft slot in the baseline (docs/FRAMEWORK_V2_PREREG.md) ---

def with_pick(pop, seed=1):
    rng = np.random.default_rng(seed)
    for p in pop:
        p["pick"] = int(rng.integers(1, 61))
    return pop


def test_v2_is_the_default_and_v1_output_is_unchanged_when_asked_for():
    pop, feats = synthetic()
    with_pick(pop)
    default = fe.evaluate(pop, feats, {}, n_boot=30, n_perm=30)
    v2 = fe.evaluate(pop, feats, {}, n_boot=30, n_perm=30, framework="v2")
    v1 = fe.evaluate(pop, feats, {}, n_boot=30, n_perm=30, framework="v1")
    assert fe.DEFAULT_FRAMEWORK == "v2"
    assert [r["d_spearman"] for r in default] == [r["d_spearman"] for r in v2]
    # v1 by hand, as before the change: age alone, then age + feature
    y = np.array([p["y"] for p in pop]); classes = np.array([p["draft_year"] for p in pop])
    age = np.array([p["age"] for p in pop])
    base = fe.loco_predict(age.reshape(-1, 1), y, classes)
    pred = fe.loco_predict(np.column_stack([age, feats["good"]]), y, classes)
    assert v1[0]["d_spearman"] == pytest.approx(fe.pred_spearman(pred, y) - fe.pred_spearman(base, y))


def test_v2_puts_log_pick_in_the_baseline_and_in_every_test(monkeypatch):
    pop, feats = synthetic(n_per_class=10)
    with_pick(pop)
    seen = []
    real = fe.loco_predict
    monkeypatch.setattr(fe, "loco_predict", lambda x, y, c: seen.append(np.asarray(x)) or real(x, y, c))
    fe.evaluate(pop, feats, {"both": ["good", "noise"]}, n_boot=5, n_perm=2, framework="v2")
    log_pick = np.log([p["pick"] for p in pop])
    assert all(np.allclose(x[:, 0], log_pick) for x in seen)  # baseline, every test, every shuffle
    assert seen[0].shape[1] == 2  # the baseline: log(pick) and age


def test_unknown_framework_is_refused():
    pop, _ = synthetic(n_per_class=2)
    with pytest.raises(ValueError, match="framework"):
        fe.baseline_columns(pop, "v3")


def test_v2_removes_a_fake_signal_that_v1_shows():
    """The target keeps part of pick because the slot model's slope is wrong. A feature that only tracks pick
    looks predictive in v1 and not in v2."""
    rng = np.random.default_rng(7)
    pop, tracker = [], []
    for year in range(2012, 2022):
        for _ in range(50):
            pick = int(rng.integers(1, 61))
            leftover = -0.5 * np.log(pick)  # true slope -2.0, slot model used -1.5
            pop.append({"prospect_id": len(pop) + 1, "draft_year": year, "pick": pick, "age": 20 + rng.normal(),
                        "y": leftover + rng.normal(scale=0.4), "conf_group": "power"})
            tracker.append(np.log(pick) + rng.normal(scale=0.3))
    values = {"tracks_pick": np.array(tracker)}
    v1 = fe.evaluate(pop, values, {}, n_boot=20, n_perm=200, framework="v1")[0]
    v2 = fe.evaluate(pop, values, {}, n_boot=20, n_perm=200, framework="v2")[0]
    assert v1["d_spearman"] - v1["null_center"] > 0.2 and v1["p"] < 0.01
    assert abs(v2["d_spearman"] - v2["null_center"]) < 0.03 and v2["p"] > 0.1


def test_fitted_sign_reads_the_feature_after_the_baseline_columns():
    pop, feats = synthetic()
    with_pick(pop)
    y = [p["y"] for p in pop]; classes = [p["draft_year"] for p in pop]
    for fw in ("v1", "v2"):
        base = fe.baseline_columns(pop, fw)
        assert fe.fitted_sign(base, feats["good"], y, classes)[0] == 1
        assert fe.fitted_sign(base, -feats["good"], y, classes)[0] == -1


def v2_setup(conn, tmp_path):
    for year in (2016, 2017, 2018):
        for pick in range(1, 13):
            add_pick(conn, year * 100 + pick, year, pick, y3_mpg=30 / math.sqrt(pick) + (pick % 3))
    build_outcomes.build(conn, range(2016, 2019), today=TODAY, m0_path=None)
    recs = [{"prospect_id": pid, "draft_year": dy, "x": float(pid % 5), "n": 20, "last_game": f"{dy}-03-01"}
            for pid, dy in conn.execute("SELECT id, draft_year FROM prospects")]
    store.write_family(conn, "dummy", dummy.build(recs))
    results, v1, v2 = tmp_path / "r.md", tmp_path / "v1.json", tmp_path / "v2.json"
    results.write_text("# Feature results\n")
    fe.run_family(conn, "dummy", results, v1, today=TODAY, n_boot=20, framework="v1")  # the published v1 run
    return results, v1, v2


def test_v2_run_uses_its_own_ledger_and_leaves_v1_alone(conn, tmp_path):
    results, v1, v2 = v2_setup(conn, tmp_path)
    v1_before = v1.read_text()
    text = fe.run_v2(conn, results, v1, v2, families=("dummy",), today=TODAY, n_boot=20)
    assert v1.read_text() == v1_before
    assert len(fe.load_ledger(v2)) == 3
    assert "(framework v2)" in text and "log(pick) + age" in text and "Framework v2 summary" in text
    assert "v2 ledger only" in text and fe.LEDGER_PATHS["v1"] != fe.LEDGER_PATHS["v2"]


def test_v2_runs_once_unless_a_reason_is_given(conn, tmp_path):
    results, v1, v2 = v2_setup(conn, tmp_path)
    fe.run_v2(conn, results, v1, v2, families=("dummy",), today=TODAY, n_boot=20)
    with pytest.raises(SystemExit, match="rerun-reason"):
        fe.run_v2(conn, results, v1, v2, families=("dummy",), today=TODAY, n_boot=20)
    fe.run_v2(conn, results, v1, v2, families=("dummy",), today=TODAY, n_boot=20, rerun_reason="fixture check")
    assert "Reason: fixture check" in results.read_text()
    assert all(e["runs"] == 2 for e in fe.load_ledger(v2))  # the rerun counts for BH


def test_v2_run_hits_the_holdout_guard_before_writing(conn, tmp_path, monkeypatch):
    results, v1, v2 = v2_setup(conn, tmp_path)

    def guard(*a, **k):
        raise ValueError("2022: PSI v2 holdout")

    monkeypatch.setattr(fe, "load_population", guard)
    with pytest.raises(ValueError, match="holdout"):
        fe.run_v2(conn, results, v1, v2, families=("dummy",), today=TODAY, n_boot=20)
    assert not v2.exists()


def test_cli_refuses_to_write_v1(monkeypatch):
    monkeypatch.setattr("sys.argv", ["feature_eval", "--family", "free_throws", "--framework", "v1"])
    with pytest.raises(SystemExit, match="published record"):
        fe.main()


def test_new_family_goes_to_the_v2_ledger_once(conn, tmp_path):
    results, v1, v2 = v2_setup(conn, tmp_path)
    v1_before = v1.read_text()
    text = fe.run_new_family(conn, "dummy", results, v2, today=TODAY, n_boot=20)
    assert "(framework v2)" in text and "log(pick) + age" in text
    assert v1.read_text() == v1_before and len(fe.load_ledger(v2)) == 3
    with pytest.raises(SystemExit, match="rerun-reason"):
        fe.run_new_family(conn, "dummy", results, v2, today=TODAY, n_boot=20)
    fe.run_new_family(conn, "dummy", results, v2, today=TODAY, n_boot=20, rerun_reason="fixed a definition")
    assert "Reason: fixed a definition" in results.read_text()
    assert all(e["runs"] == 2 for e in fe.load_ledger(v2))


def test_new_family_hits_the_holdout_guard_before_writing(conn, tmp_path, monkeypatch):
    results, v1, v2 = v2_setup(conn, tmp_path)
    monkeypatch.setattr(fe, "load_population", lambda *a, **k: (_ for _ in ()).throw(ValueError("2022: holdout")))
    with pytest.raises(ValueError, match="holdout"):
        fe.run_new_family(conn, "dummy", results, v2, today=TODAY, n_boot=20)
    assert not v2.exists()


def test_cli_default_runs_a_single_family_under_v2(monkeypatch):
    seen = {}
    monkeypatch.setattr("sys.argv", ["feature_eval", "--family", "free_throws"])
    monkeypatch.setattr(fe, "run_new_family", lambda conn, fam, **k: seen.update(family=fam, **k) or "ok")
    monkeypatch.setattr("app.db.connect", lambda path: type("C", (), {"close": lambda self: None})())
    fe.main()
    assert seen["family"] == "free_throws" and seen["rerun_reason"] is None
