"""Pre-registered volume test: guard, frozen M0, feature, one-sided p, run-once rule. Fixture data only."""
import json
import math
from datetime import date

import numpy as np
import pytest

from app.db import connect, init_schema
from scoring import build_outcomes, outcomes, volume_test as vt

TODAY = date(2026, 12, 22)


@pytest.mark.parametrize("years", [[2012], [2022], [2010, 2023], [2009]])
def test_guard_allows_only_the_confirmation_classes(years):
    with pytest.raises(ValueError):
        vt.check_confirm_years(years, 2025)


def test_guard_still_names_the_holdout():
    with pytest.raises(ValueError, match="holdout"):
        vt.check_confirm_years([2022], 2025)
    assert vt.check_confirm_years([2011, 2010], 2025) == [2010, 2011]


def test_frozen_m0_reads_the_stored_all_classes_fit():
    assert vt.frozen_m0() == (9.7788, -1.5152)


def test_frozen_m0_refuses_a_file_fit_on_other_years(tmp_path):
    p = tmp_path / "m0.json"
    p.write_text(json.dumps({"fit_on": "2010-2021, prereg population", "all_classes": {"intercept": 1, "slope": 1}}))
    with pytest.raises(ValueError, match="2012-2021"):
        vt.frozen_m0(p)


def test_value_over_slot_uses_the_given_coefficients():
    assert vt.value_over_slot(1000.0, 10, 9.7788, -1.5152) == pytest.approx(
        math.log1p(1000) - (9.7788 - 1.5152 * math.log(10)))


def test_volume_per40_uses_the_fixed_constants():
    at_mean = {"pts40": 18.154, "fga40": 13.374, "fta40": 5.300}
    assert vt.volume_per40(at_mean) == pytest.approx(0.0)
    one_sd = {"pts40": 18.154 + 3.446, "fga40": 13.374 + 2.524, "fta40": 5.300 + 1.805}
    assert vt.volume_per40(one_sd) == pytest.approx(1.0)


def test_career_rates_sum_seasons_and_transfers_and_skip_post_draft():
    recs = [{"prospect_id": 1, "draft_year": 2010, "season": s, "team_id": t, "minutes": m, "points": pts,
             "fga": 0, "fta": 0} for s, t, m, pts in ((2009, 1, 500, 200), (2010, 1, 250, 100), (2010, 2, 250, 100),
                                                     (2011, 1, 900, 900))]
    r = vt.career_rates(recs)[1]
    assert r["minutes"] == 1000 and r["pts40"] == pytest.approx(40 * 400 / 1000)


def test_one_sided_p_is_small_for_negative_and_large_for_positive():
    rng = np.random.default_rng(0)
    y = rng.normal(size=100)
    cls = np.repeat([2010, 2011], 50)
    rho_neg, p_neg = vt.permutation_p_one_sided(-y + rng.normal(scale=0.5, size=100), y, cls, n_perm=500)
    rho_pos, p_pos = vt.permutation_p_one_sided(y + rng.normal(scale=0.5, size=100), y, cls, n_perm=500)
    assert rho_neg < 0 and p_neg < 0.01
    assert rho_pos > 0 and p_pos > 0.99
    assert vt.passes(rho_neg, p_neg) and not vt.passes(rho_pos, p_pos) and not vt.passes(-0.1, 0.06)


def test_permutations_stay_within_class():
    x = np.array([1.0, 2, 3, 100, 200, 300])
    y = np.array([1.0, 2, 3, 4, 5, 6])
    cls = np.array([1, 1, 1, 2, 2, 2])
    rho, p = vt.permutation_p_one_sided(x, y, cls, n_perm=200)
    assert rho == pytest.approx(1.0) and p > 0.9  # shuffling inside a class can't beat a perfect +1


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "v.db")
    init_schema(c)
    c.execute("INSERT INTO teams (id, abbreviation, name) VALUES (1, 'AAA', 'Team A')")
    for y in range(2010, 2026):
        c.execute("INSERT INTO seasons VALUES (?, ?)", (outcomes.season_id(y), y))
    yield c
    c.close()


def add(conn, n, year, pick, y3_mpg, pts, conf="ACC"):
    aid, nba = 5000 + n, 9000 + n
    conn.execute("INSERT INTO prospects (nba_person_id, name, draft_year, draft_pick, cbbd_athlete_id)"
                 " VALUES (?, 'Fake', ?, ?, ?)", (nba, year, pick, aid))
    conn.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference, name, minutes,"
                 " points, fga, fta) VALUES (?, ?, 1, 'T', ?, 'Fake', 1000, ?, 300, 120)", (aid, year, conf, pts))
    conn.execute("INSERT OR IGNORE INTO players (id, name) VALUES (?, 'Fake')", (nba,))
    conn.execute("INSERT INTO player_season_stats (player_id, season_id, team_id, gp, min) VALUES (?, ?, 1, 60, ?)",
                 (nba, outcomes.season_id(year + 2), y3_mpg))


def test_end_to_end_on_fixture_data_never_refits_m0(conn, monkeypatch, tmp_path):
    for i in range(20):
        add(conn, i, 2010 + i % 2, i + 1, y3_mpg=5 + i, pts=300 + 40 * (20 - i), conf="ACC" if i % 3 else "WCC")
    conn.execute("INSERT OR IGNORE INTO players (id, name) VALUES (1, 'Filler')")
    conn.execute("INSERT INTO player_season_stats (player_id, season_id, team_id, gp, min) VALUES (1, '2025-26', 1, 1, 1)")
    m0_file = vt.M0_PATH.read_text()
    monkeypatch.setattr(outcomes, "fit_m0", lambda *a: pytest.fail("M0 was refit"))
    players, dropped = vt.load_players(conn, today=TODAY)
    assert vt.M0_PATH.read_text() == m0_file  # the stored M0 is untouched
    assert len(players) == 20 and dropped == 0
    p0 = next(p for p in players if p["draft_year"] == 2010)
    assert p0["vos"] == pytest.approx(math.log1p(60 * 5) - (9.7788 - 1.5152 * math.log(1)))
    r = vt.analyze(players)
    assert set(r["by_class"]) == {2010, 2011} and r["by_conf"]["other"]["n"] == 7
    text = vt.render(r, dropped, "2026-12-22", None)
    assert "7e9fde8" in text and "Verdict" in text


def test_main_refuses_a_second_run_without_a_reason(tmp_path, monkeypatch):
    result = tmp_path / "VOLUME_RESULT.md"
    result.write_text("# first run\n")
    monkeypatch.setattr(vt, "RESULT_PATH", result)
    monkeypatch.setattr("sys.argv", ["volume_test"])
    with pytest.raises(SystemExit, match="runs once"):
        vt.main()
