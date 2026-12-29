"""PSI v2 Arm 2: inputs, ridge, cross-validation, frozen model, holdout guard. Synthetic data only."""
import json

from datetime import date

import numpy as np
import pytest

from app.db import connect, init_schema
from scoring import outcomes, psi_v2

TODAY = date(2026, 12, 25)


def fake_rows(n_per_class=25, years=range(2012, 2022), seed=0, missing_share=0.0):
    """Rows with every input; y depends on age and pts_per40 only."""
    rng = np.random.default_rng(seed)
    rows = []
    for year in years:
        for _ in range(n_per_class):
            r = {"prospect_id": len(rows) + 1, "draft_year": year}
            for col in psi_v2.INPUTS:
                r[col] = None if rng.random() < missing_share else float(rng.normal())
            age, pts = (r["age"] or 0.0), (r["pts_per40"] or 0.0)
            r["y"] = 6 - 0.8 * age + 0.5 * pts + rng.normal(scale=0.5)
            rows.append(r)
    return rows


def test_no_market_information_in_the_inputs():
    banned = ("pick", "slot", "rank", "mock", "market", "draft_pick")
    assert not [c for c in psi_v2.COLUMNS if any(b in c for b in banned)]
    assert len(psi_v2.INPUTS) == 15 and psi_v2.INDICATORS == ("no_combine",)


def test_ridge_with_no_penalty_is_least_squares():
    rng = np.random.default_rng(1)
    x = rng.normal(size=(200, 4))
    y = 2 + x @ np.array([1.0, -0.5, 0.0, 0.25]) + rng.normal(scale=0.1, size=200)
    b0, beta = psi_v2.ridge_fit(x, y, 0.0)
    ols = np.linalg.lstsq(np.hstack([np.ones((200, 1)), x]), y, rcond=None)[0]
    assert b0 == pytest.approx(ols[0]) and beta == pytest.approx(ols[1:])


def test_a_bigger_penalty_shrinks_slopes_but_not_the_intercept():
    rng = np.random.default_rng(2)
    x = rng.normal(size=(300, 3))
    y = 5 + x @ np.array([1.0, 1.0, 1.0]) + rng.normal(size=300)
    norms = [np.linalg.norm(psi_v2.ridge_fit(x, y, lam)[1]) for lam in (0.1, 10, 1000, 1e9)]
    assert norms == sorted(norms, reverse=True) and norms[-1] < 1e-5
    assert psi_v2.ridge_fit(x, y, 1e9)[0] == pytest.approx(y.mean())  # all slopes ~0: intercept = mean


def test_missing_values_become_the_mean_and_size_sets_no_combine():
    rows = fake_rows(n_per_class=5)
    rows[0]["height_in"] = None
    rows[1]["ft_pct"] = None
    scaler = psi_v2.fit_scaler(rows)
    x = psi_v2.design(rows, scaler)
    cols = list(psi_v2.COLUMNS)
    assert x[0, cols.index("height_in")] == 0.0 and x[1, cols.index("ft_pct")] == 0.0
    flag = cols.index("no_combine")
    assert x[0, flag] > 0 > x[1, flag]  # standardized indicator: 1 above the mean, 0 below
    present = [r["ft_pct"] for r in rows if r["ft_pct"] is not None]
    assert scaler["ft_pct"]["mean"] == pytest.approx(np.mean(present))  # mean over present values only


def test_cv_never_uses_the_left_out_class():
    rows = fake_rows()
    before = psi_v2.loco_cv(rows, penalties=(10,))[10]["oof"]
    wrecked = [dict(r, y=r["y"] + 1000) if r["draft_year"] == 2015 else r for r in rows]
    after = psi_v2.loco_cv(wrecked, penalties=(10,))[10]["oof"]
    in_2015 = [i for i, r in enumerate(rows) if r["draft_year"] == 2015]
    assert np.allclose([before[i] for i in in_2015], [after[i] for i in in_2015])  # 2015 predicted without 2015
    assert not np.allclose(before, after)  # other classes did train on the wrecked 2015


def test_cv_scaler_comes_from_the_training_classes(monkeypatch):
    rows = fake_rows(n_per_class=4)
    seen = []
    real = psi_v2.fit_scaler
    monkeypatch.setattr(psi_v2, "fit_scaler", lambda rs: seen.append({r["draft_year"] for r in rs}) or real(rs))
    psi_v2.loco_cv(rows, penalties=(1,))
    assert len(seen) == 10 and all(len(s) == 9 for s in seen)


def test_penalty_choice_takes_the_smallest_error_and_ties_go_larger():
    assert psi_v2.choose_penalty({0.1: {"mse": 0.5}, 1: {"mse": 0.4}, 10: {"mse": 0.45}}) == 1
    assert psi_v2.choose_penalty({1: {"mse": 0.4000001}, 10: {"mse": 0.4000004}, 100: {"mse": 0.41}}) == 10


def test_cv_finds_the_signal():
    cv = psi_v2.loco_cv(fake_rows())
    y = np.array([r["y"] for r in fake_rows()])
    assert min(v["mse"] for v in cv.values()) < np.var(y) * 0.6


def test_percentile():
    ref = [1.0, 2.0, 3.0, 4.0]
    assert psi_v2.percentile(0.5, ref) == 0 and psi_v2.percentile(2.0, ref) == 50 and psi_v2.percentile(9, ref) == 100


def test_fit_model_predict_and_freeze(tmp_path):
    rows = fake_rows(missing_share=0.05)
    model, oof = psi_v2.fit_model(rows, "2026-12-25", "2025-26")
    assert model["penalty"] in psi_v2.PENALTIES and model["players"] == len(rows)
    assert set(model["coefficients"]) == set(psi_v2.COLUMNS)
    assert model["coefficients"]["age"] < 0 < model["coefficients"]["pts_per40"]
    assert len(oof) == len(rows) and model["oof_sha256"] == psi_v2.oof_hash(oof)
    p = psi_v2.predict(model, rows[0])
    assert 0 <= p["psi_v2"] <= 100
    mp, op = tmp_path / "m.json", tmp_path / "data" / "oof.json"
    psi_v2.write_model(model, oof, mp, op)
    assert json.loads(mp.read_text())["penalty"] == model["penalty"] and op.exists()
    with pytest.raises(SystemExit, match="frozen"):
        psi_v2.write_model(model, oof, mp, op)  # fit once


# --- database: inputs and the holdout guard ---

@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "v2.db")
    init_schema(c)
    c.execute("INSERT INTO teams (id, abbreviation, name) VALUES (1, 'AAA', 'Team A')")
    for y in range(2012, 2026):
        c.execute("INSERT INTO seasons VALUES (?, ?)", (outcomes.season_id(y), y))
    c.execute("INSERT INTO players (id, name) VALUES (1, 'Filler')")
    c.execute("INSERT INTO player_season_stats (player_id, season_id, team_id, gp, min) VALUES (1, '2025-26', 1, 1, 1)")
    yield c
    c.close()


@pytest.mark.parametrize("years", [[2022], [2023], [2021, 2022]])
def test_training_load_refuses_the_holdout(conn, years):
    with pytest.raises(ValueError, match="holdout"):
        psi_v2.load_training(conn, years, today=TODAY)


def test_training_load_refuses_classes_outside_2012_2021(conn):
    with pytest.raises(ValueError, match="2012-2021"):
        psi_v2.load_training(conn, [2011, 2012], today=TODAY)


def add_prospect(conn, birth="1998-06-25", fta=50, combine=True):
    conn.execute("INSERT INTO prospects (id, nba_person_id, name, draft_year, draft_pick, cbbd_athlete_id, birth_date)"
                 " VALUES (1, 500, 'P', 2018, 12, 77, ?)", (birth,))
    conn.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference, name, position, "
                 "games, minutes, points, fgm, fga, fg3m, fg3a, ftm, fta, reb, ast, stl, blk, tov, usage, ts_pct) "
                 "VALUES (77, 2018, 1, 'Duke', 'ACC', 'P', 'G', 30, 1000, 500, 180, 400, 50, 100, ?, ?, 150, 100, "
                 "30, 10, 50, 24.0, 0.575)", (fta * 0.8, fta))
    if combine:
        conn.execute("INSERT INTO combine (prospect_id, combine_year, height_in, weight_lb, wingspan_in) "
                     "VALUES (1, 2018, 77, 205, 81.5)")


def test_arm2_inputs_from_the_database(conn):
    add_prospect(conn)
    x = psi_v2.arm2_inputs(conn, 1)
    assert x["age"] == 20.0 and x["height_in"] == 77 and x["wingspan_minus_height"] == 4.5
    assert x["pts_per40"] == 20 and x["reb_per40"] == 6 and x["three_rate"] == 0.25
    assert x["ft_pct"] == pytest.approx(0.8) and x["ast_tov"] == 2 and x["ts_pct"] == pytest.approx(57.5)
    assert x["ast_pct"] is None  # no box scores in this fixture: fewer than 10 games
    assert x["team_srs"] is None  # no games, no rating
    assert "draft_pick" not in x and "pick" not in x


def test_arm2_missing_age_and_free_throws_stay_missing(conn):
    add_prospect(conn, birth=None, fta=0, combine=False)
    x = psi_v2.arm2_inputs(conn, 1)
    assert x["age"] is None  # not v1's 19.5
    assert x["ft_pct"] is None and x["height_in"] is None and x["wingspan_minus_height"] is None


def test_addendum_birth_date_fills_a_missing_age(conn):
    add_prospect(conn, birth=None)
    x = psi_v2.arm2_inputs(conn, 1, birth_dates={1: {"name": "P", "birth_date": "1998-06-25"}})
    assert x["age"] == 20.0


def test_nba_birth_date_wins_over_the_addendum(conn):
    add_prospect(conn, birth="1998-06-25")
    x = psi_v2.arm2_inputs(conn, 1, birth_dates={1: {"name": "P", "birth_date": "1990-06-25"}})
    assert x["age"] == 20.0


def test_addendum_file_has_the_20_players_and_dates_parse():
    entries = psi_v2.addendum_birth_dates()
    assert len(entries) == 20
    for e in entries.values():
        date.fromisoformat(e["birth_date"])


def test_fit_refuses_while_an_addendum_date_is_open(monkeypatch, tmp_path):
    path = tmp_path / "births.json"
    path.write_text(json.dumps({"players": [{"prospect_id": 1, "name": "P", "birth_date": "1998-06-25",
                                             "open_question": "two sources disagree"}]}))
    monkeypatch.setattr(psi_v2, "BIRTH_DATES_PATH", path)
    monkeypatch.setattr(psi_v2, "MODEL_PATH", tmp_path / "model.json")
    monkeypatch.setattr("sys.argv", ["psi_v2", "--fit"])
    with pytest.raises(SystemExit, match="two sources disagree"):
        psi_v2.main()


def test_cli_needs_fit(monkeypatch):
    monkeypatch.setattr("sys.argv", ["psi_v2"])
    with pytest.raises(SystemExit):
        psi_v2.main()
