"""PSI v2 input fix 4: team SRS (docs/PSI_V2_PREREG.md, section 4). Synthetic data only."""
import itertools

import numpy as np
import pytest

from app.db import connect, init_schema
from scoring import team_srs


def test_a_consistent_schedule_is_solved_exactly():
    # A beats B by 10, B beats C by 10, A beats C by 20: A +10, B 0, C -10
    r = team_srs.solve([("A", "B", 10), ("B", "C", 10), ("A", "C", 20)])
    assert r == pytest.approx({"A": 10, "B": 0, "C": -10})


def test_which_team_is_listed_first_does_not_matter():
    games = [("A", "B", 7), ("C", "B", -3), ("A", "C", 12), ("D", "A", -1)]
    flipped = [(b, a, -m) for a, b, m in games]
    assert team_srs.solve(games) == pytest.approx(team_srs.solve(flipped))


def test_round_robin_rating_is_the_scaled_average_margin():
    """When everyone plays everyone once, opponents even out: least squares gives sum of margins / n."""
    rng = np.random.default_rng(3)
    teams = list("ABCDEF")
    games = [(a, b, float(rng.integers(-20, 21))) for a, b in itertools.combinations(teams, 2)]
    r = team_srs.solve(games)
    for t in teams:
        total = sum(m if a == t else -m for a, b, m in games if t in (a, b))
        assert r[t] == pytest.approx(total / len(teams))


def test_strength_of_schedule_counts():
    """X and Y both win every game by 10, but X beat the stronger teams, so X rates higher."""
    games = [("S1", "S2", 0), ("W1", "W2", 0), ("S1", "W1", 20), ("S2", "W2", 20),
             ("X", "S1", 10), ("X", "S2", 10), ("Y", "W1", 10), ("Y", "W2", 10)]
    r = team_srs.solve(games)
    assert r["X"] > r["Y"]


def test_ratings_average_zero_in_each_connected_group():
    r = team_srs.solve([("A", "B", 6), ("B", "C", 2), ("P", "Q", 30)])  # two groups that never met
    assert r["A"] + r["B"] + r["C"] == pytest.approx(0)
    assert r["P"] + r["Q"] == pytest.approx(0) and r["P"] == pytest.approx(15)


def test_no_games_gives_no_ratings():
    assert team_srs.solve([]) == {}


# --- the database query ---

@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "srs.db")
    init_schema(c)
    yield c
    c.close()


def game(conn, game_id, sides, season=2018, game_type="regular_season", has_box=1):
    conn.execute("INSERT INTO games (league, game_id, season, start_date, game_type, has_box_score) "
                 "VALUES ('ncaa_d1', ?, ?, '2018-01-01', ?, ?)", (game_id, season, game_type, has_box))
    for k, (team, pts) in enumerate(sides):
        for j, share in enumerate((pts // 2, pts - pts // 2)):  # two players per team
            conn.execute("INSERT INTO player_game_stats (league, game_id, player_id, name, team, pts, stats_as_of) "
                         "VALUES ('ncaa_d1', ?, ?, 'P', ?, ?, '2026-01-01')", (game_id, k * 10 + j, team, share))


def test_season_games_sums_points_and_keeps_only_d1_vs_d1(conn):
    game(conn, "g1", [("Duke", 80), ("UNC", 70)])
    game(conn, "g2", [("Duke", 75), ("UVA", 77)], game_type="ncaa_tournament")   # postseason counts
    game(conn, "g3", [("Duke", 101)])                                             # non-D1 opponent: left out
    game(conn, "g4", [("Duke", 60), ("UNC", 50), ("Kansas", 3)])                  # mis-tagged: left out
    game(conn, "g5", [("Duke", 90), ("UNC", 50)], has_box=0)                      # no box score: left out
    game(conn, "g6", [("Duke", 90), ("UNC", 50)], season=2017)                    # other season: left out
    out = team_srs.season_games(conn, 2018)
    assert sorted(out["games"]) == [("Duke", "UNC", 10.0), ("Duke", "UVA", -2.0)]
    assert (out["one_team"], out["more_than_two"]) == (1, 1)
    only_regular = team_srs.season_games(conn, 2018, game_types=("regular_season",))
    assert only_regular["games"] == [("Duke", "UNC", 10.0)]


def test_season_srs_end_to_end(conn):
    game(conn, "g1", [("A", 80), ("B", 70)])
    game(conn, "g2", [("B", 70), ("C", 60)])
    game(conn, "g3", [("A", 90), ("C", 70)])
    assert team_srs.season_srs(conn, 2018) == pytest.approx({"A": 10, "B": 0, "C": -10})


def test_null_points_are_refused(conn):
    game(conn, "g1", [("A", 80), ("B", 70)])
    conn.execute("UPDATE player_game_stats SET pts = NULL WHERE team = 'B'")
    with pytest.raises(ValueError, match="null points"):
        team_srs.season_games(conn, 2018)
