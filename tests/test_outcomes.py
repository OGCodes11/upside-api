"""player_outcomes: pure outcome rows, the M0 fit, the holdout guard, and the DB build. Fixture data only."""
import json
import math
from datetime import date

import pytest

from app.db import connect, init_schema
from scoring import build_outcomes, outcomes

LATEST = 2025  # 2025-26 is the latest finished season in these tests


def season(start_year, gp, mpg, pm=0.0):
    return {"start_year": start_year, "gp": gp, "min": mpg, "plus_minus": pm}


# --- outcome_row ---

def test_player_with_no_nba_games():
    row = outcomes.outcome_row(2015, 45, [], LATEST)
    assert (row["y1_min"], row["y2_min"], row["y3_min"], row["y1_3_min"]) == (0.0, 0.0, 0.0, 0.0)
    assert row["years_in_league"] == 0 and row["in_league_y5"] == 0
    assert row["best_season_quality"] is None and row["quality_small_sample"] == 1
    assert row["seasons_observed"] == 11 and row["outcomes_as_of"] == "2025-26"


def test_traded_player_minutes_are_summed_across_teams():
    # Two rows for 2016-17 (a trade split by team) and one combined row elsewhere.
    rows = [season(2015, 60, 20.0, 1.0), season(2016, 30, 10.0, 2.0), season(2016, 25, 20.0, -1.0),
            season(2017, 70, 25.0)]
    row = outcomes.outcome_row(2015, 10, rows, LATEST)
    assert row["y2_min"] == 800.0  # 30*10 + 25*20
    assert row["y1_3_min"] == 1200.0 + 800.0 + 1750.0
    assert row["years_in_league"] == 3


def test_short_career_shows_unfinished_seasons_as_null_not_zero():
    row = outcomes.outcome_row(2024, 5, [season(2024, 70, 30.0)], LATEST)
    assert row["seasons_observed"] == 2
    assert (row["y1_min"], row["y2_min"], row["y3_min"], row["y1_3_min"]) == (2100.0, 0.0, None, None)
    assert row["in_league_y5"] is None


def test_quality_uses_only_500_minute_seasons():
    # 2015: 499 minutes, huge plus-minus -> ignored. 2016: 600 minutes, +2 per game in 20 mpg -> +3.6 per 36.
    rows = [season(2015, 1, 499.0, 50.0), season(2016, 30, 20.0, 2.0)]
    row = outcomes.outcome_row(2015, 20, rows, LATEST)
    assert row["best_season_quality"] == 3.6 and row["quality_stat"] == "plus_minus_per36"
    assert row["quality_small_sample"] == 0
    only_short = outcomes.outcome_row(2015, 20, rows[:1], LATEST)
    assert only_short["best_season_quality"] is None and only_short["quality_small_sample"] == 1


def test_in_league_y5_null_until_that_season_is_finished():
    assert outcomes.outcome_row(2021, 1, [season(2025, 10, 10.0)], LATEST)["in_league_y5"] == 1
    assert outcomes.outcome_row(2021, 1, [], LATEST)["in_league_y5"] == 0
    assert outcomes.outcome_row(2022, 1, [season(2025, 10, 10.0)], LATEST)["in_league_y5"] is None


def test_seasons_after_the_latest_finished_one_are_ignored():
    row = outcomes.outcome_row(2023, 1, [season(2025, 82, 30.0), season(2026, 20, 30.0)], LATEST)
    assert row["years_in_league"] == 1 and row["y3_min"] == 2460.0


def test_latest_finished_season():
    assert outcomes.latest_finished_season(date(2026, 12, 17), 2025) == 2025
    assert outcomes.latest_finished_season(date(2026, 3, 1), 2025) == 2024  # 2025-26 still being played
    assert outcomes.latest_finished_season(date(2027, 8, 1), 2025) == 2025  # never past what's loaded


# --- holdout guard ---

@pytest.mark.parametrize("years", [[2022], [2021, 2023], range(2012, 2024)])
def test_guard_refuses_the_holdout(years):
    with pytest.raises(ValueError, match="holdout"):
        outcomes.check_years(years, LATEST)


def test_guard_refuses_unfinished_classes_even_in_a_holdout_run():
    with pytest.raises(ValueError, match="not finished"):
        outcomes.check_years([2024], LATEST, holdout_run=True)


def test_guard_allows_the_holdout_only_with_the_flag():
    assert outcomes.check_years([2023, 2022], LATEST, holdout_run=True) == [2022, 2023]


# --- M0 ---

def test_fit_m0_recovers_a_known_line():
    picks = [1, 2, 5, 10, 30]
    y3 = [math.expm1(8 - 1.5 * math.log(p)) for p in picks]
    a, b = outcomes.fit_m0(picks, y3)
    assert a == pytest.approx(8) and b == pytest.approx(-1.5)


def test_loco_m0_predicts_each_class_without_its_own_players():
    # Class 2012 follows one line, 2013 another: each must be predicted by the other class's line.
    rows = [{"draft_year": 2012, "pick": p, "y3_min": math.expm1(8 - 1.0 * math.log(p))} for p in (1, 5, 20)]
    rows += [{"draft_year": 2013, "pick": p, "y3_min": math.expm1(6 - 0.5 * math.log(p))} for p in (2, 10, 40)]
    preds, coefs = outcomes.loco_m0(rows)
    assert coefs[2012] == pytest.approx((6, -0.5)) and coefs[2013] == pytest.approx((8, -1.0))
    assert preds[0] == pytest.approx(6)  # pick 1 in 2012, from 2013's line
    assert preds[3] == pytest.approx(8 - math.log(2))  # pick 2 in 2013, from 2012's line


def test_loco_m0_needs_two_classes():
    with pytest.raises(ValueError):
        outcomes.loco_m0([{"draft_year": 2012, "pick": 1, "y3_min": 100}])


# --- the DB build ---

@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "o.db")
    init_schema(c)
    c.execute("INSERT INTO teams (id, abbreviation, name) VALUES (1, 'AAA', 'Team A')")
    for y in range(2012, 2026):
        c.execute("INSERT INTO seasons VALUES (?, ?)", (outcomes.season_id(y), y))
    yield c
    c.close()


def add_pick(conn, person_id, draft_year, pick, college=True, seasons=()):
    athlete = person_id + 1000 if college else None
    conn.execute("INSERT INTO prospects (nba_person_id, name, draft_year, draft_pick, cbbd_athlete_id)"
                 " VALUES (?, 'P', ?, ?, ?)", (person_id, draft_year, pick, athlete))
    if college:
        conn.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference, name,"
                     " minutes) VALUES (?, ?, 1, 'T', 'C', 'P', 900)", (athlete, draft_year))
    conn.execute("INSERT OR IGNORE INTO players (id, name) VALUES (?, 'P')", (person_id,))
    for start, gp, mpg in seasons:
        conn.execute("INSERT INTO player_season_stats (player_id, season_id, team_id, gp, min, plus_minus)"
                     " VALUES (?, ?, 1, ?, ?, 1.0)", (person_id, outcomes.season_id(start), gp, mpg))


def test_build_refuses_the_holdout_before_reading_anything(conn):
    add_pick(conn, 1, 2022, 1, seasons=[(2024, 70, 30.0)])
    with pytest.raises(ValueError, match="holdout"):
        build_outcomes.build(conn, [2021, 2022], today=date(2026, 12, 17), m0_path=None)
    assert conn.execute("SELECT COUNT(*) FROM player_outcomes").fetchone()[0] == 0


def test_build_holdout_run_works_and_gives_holdout_no_value_over_slot(conn):
    add_pick(conn, 1, 2022, 1, seasons=[(2024, 70, 30.0)])
    add_pick(conn, 2, 2023, 3, seasons=[(2025, 10, 5.0)])
    out = build_outcomes.build(conn, [2022, 2023], holdout_run=True, today=date(2026, 12, 17), m0_path=None)
    assert [r["y3_min"] for r in out["rows"]] == [2100.0, 50.0]
    assert out["m0"] is None  # M0 is only fit on the 2012-2021 dev classes
    assert conn.execute("SELECT COUNT(*) FROM player_outcomes WHERE value_over_slot IS NULL").fetchone()[0] == 2


def test_build_dev_classes_with_loco_m0(conn, tmp_path):
    for year in (2018, 2019, 2020):
        for pick in (1, 10, 40):
            add_pick(conn, year * 100 + pick, year, pick, seasons=[(year + 2, 50, 30.0 / math.sqrt(pick))])
    add_pick(conn, 999, 2019, 55, college=False)  # international pick: a row, but not in M0
    m0_path = tmp_path / "m0.json"
    out = build_outcomes.build(conn, range(2018, 2021), today=date(2026, 12, 17), m0_path=m0_path)
    assert len(out["rows"]) == 10
    saved = json.loads(m0_path.read_text())
    assert saved["players"] == 9 and set(saved["leave_one_class_out"]) == {"2018", "2019", "2020"}
    row = conn.execute("SELECT * FROM player_outcomes WHERE player_id = 201810").fetchone()
    fold = saved["leave_one_class_out"]["2018"]
    expected = fold["intercept"] + fold["slope"] * math.log(10)
    assert row["y3_expected_log"] == pytest.approx(expected, abs=1e-3)
    assert row["value_over_slot"] == pytest.approx(math.log1p(row["y3_min"]) - expected, abs=1e-3)
    intl = conn.execute("SELECT in_prereg_population, value_over_slot FROM player_outcomes WHERE player_id = 999")
    assert tuple(intl.fetchone()) == (0, None)
