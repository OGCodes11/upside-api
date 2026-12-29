"""PSI v2 input fix 2: AST%, STL%, BLK% from box scores (docs/PSI_V2_PREREG.md, section 4). Synthetic data only."""
import pytest

from app.db import connect, init_schema
from scoring import box_rates
from scoring.inputs import build_inputs

# One game, the same line every game: his line, his team's totals, the opponent's totals.
GAME = {"min": 30, "fgm": 5, "ast": 4, "stl": 2, "blk": 1, "tm_min": 200, "tm_fgm": 30,
        "op_fga": 60, "op_fg3a": 20, "op_oreb": 10, "op_tov": 12, "op_fta": 20}
# By hand: AST% = 100 x 4 / ((30 / 40) x 30 - 5) = 400 / 17.5
#          possessions = 60 - 10 + 12 + 0.44 x 20 = 70.8; STL% = 100 x 2 x 40 / (30 x 70.8)
#          BLK% = 100 x 1 x 40 / (30 x (60 - 20))
EXPECTED = {"ast_pct": 400 / 17.5, "stl_pct": 8000 / (30 * 70.8), "blk_pct": 4000 / 1200}


def test_formulas_match_the_hand_calculation():
    r = box_rates.rates([dict(GAME, game_id=str(i)) for i in range(10)])
    assert r["games"] == 10
    for k, v in EXPECTED.items():
        assert r[k] == pytest.approx(v)


def test_rates_are_pooled_over_games_not_averaged():
    quiet = dict(GAME, min=10, ast=0, stl=0, blk=0)
    games = [dict(GAME, game_id=str(i)) for i in range(5)] + [dict(quiet, game_id=f"q{i}") for i in range(5)]
    r = box_rates.rates(games)
    p = {"min": 200, "fgm": 50, "ast": 20}  # summed
    t = {"min": 2000, "fgm": 300}
    assert r["ast_pct"] == pytest.approx(box_rates.ast_pct(p, t))


def test_fewer_than_ten_games_is_missing():
    r = box_rates.rates([dict(GAME, game_id=str(i)) for i in range(9)])
    assert r == {"games": 9, "ast_pct": None, "stl_pct": None, "blk_pct": None}


def test_a_null_total_is_refused_not_filled_with_zero():
    games = [dict(GAME, game_id=str(i)) for i in range(10)]
    games[3]["op_oreb"] = None
    with pytest.raises(ValueError, match="null"):
        box_rates.rates(games)


def test_zero_denominators_give_none():
    assert box_rates.ast_pct({"min": 0, "fgm": 0, "ast": 0}, {"min": 0, "fgm": 0}) is None
    zero = {"fga": 0, "fg3a": 0, "oreb": 0, "tov": 0, "fta": 0}
    assert box_rates.stl_pct({"min": 30, "stl": 1}, {"min": 200}, zero) is None
    assert box_rates.blk_pct({"min": 30, "blk": 1}, {"min": 200}, zero) is None


# --- the database query ---

@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "br.db")
    init_schema(c)
    yield c
    c.close()


def row(conn, game_id, player_id, team, opponent, **stats):
    cols = {"minutes": 0, "pts": 0, "fgm": 0, "fga": 0, "fg3m": 0, "fg3a": 0, "ftm": 0, "fta": 0, "oreb": 0,
            "dreb": 0, "reb": 0, "ast": 0, "stl": 0, "blk": 0, "tov": 0, "pf": 0} | stats
    conn.execute(f"INSERT INTO player_game_stats (league, game_id, player_id, name, team, opponent, stats_as_of, "
                 f"{', '.join(cols)}) VALUES ('ncaa_d1', ?, ?, 'P', ?, ?, '2026-01-01', "
                 f"{', '.join('?' for _ in cols)})", (game_id, player_id, team, opponent, *cols.values()))


def add_game(conn, game_id, season=2018, game_type="regular_season", has_box=1, team="Duke", opponent="UNC"):
    conn.execute("INSERT INTO games (league, game_id, season, start_date, game_type, has_box_score) "
                 "VALUES ('ncaa_d1', ?, ?, '2018-01-01', ?, ?)", (game_id, season, game_type, has_box))
    row(conn, game_id, 77, team, opponent, minutes=30, fgm=5, ast=4, stl=2, blk=1)
    row(conn, game_id, 78, team, opponent, minutes=170, fgm=25)          # teammates: team 200 min, 30 FGM
    row(conn, game_id, 90, opponent, team, minutes=200, fga=60, fg3a=20, oreb=10, tov=12, fta=20)


def test_query_uses_only_the_counted_games_of_that_season_and_team(conn):
    for i in range(10):
        add_game(conn, f"g{i}", game_type="conference_tournament" if i == 9 else "regular_season")
    add_game(conn, "ncaa", game_type="ncaa_tournament")       # after the conference tournament: left out
    add_game(conn, "nobox", has_box=0)                         # no box score: left out
    add_game(conn, "old", season=2017)                         # another season: left out
    add_game(conn, "other", team="Kansas", opponent="Baylor")  # his other team that season: left out
    games = box_rates.season_games(conn, 77, 2018, "Duke")
    assert sorted(g["game_id"] for g in games) == [f"g{i}" for i in range(10)]
    r = box_rates.rates(games)
    for k, v in EXPECTED.items():
        assert r[k] == pytest.approx(v)


def test_build_inputs_v1_is_unchanged_and_v1_1_adds_the_rates(conn):
    conn.execute("INSERT INTO prospects (id, nba_person_id, name, draft_year, draft_pick, cbbd_athlete_id, "
                 "birth_date) VALUES (1, 500, 'P', 2018, 10, 77, '1998-06-25')")
    conn.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference, name, games, "
                 "minutes, points, fgm, fga, fg3m, fg3a, ftm, fta, reb, ast, stl, blk, tov, usage, ts_pct) VALUES "
                 "(77, 2018, 1, 'Duke', 'ACC', 'P', 10, 300, 100, 50, 100, 10, 30, 20, 25, 40, 40, 20, 10, 15, "
                 "22.0, 0.55)")
    for i in range(10):
        add_game(conn, f"g{i}")
    v1 = build_inputs(conn, 1)
    assert (v1.advanced.ast_pct, v1.advanced.stl_pct, v1.advanced.blk_pct) == (None, None, None)
    assert build_inputs(conn, 1, version="v1") == v1
    v11 = build_inputs(conn, 1, version="v1.1")
    assert v11.advanced.ast_pct == pytest.approx(EXPECTED["ast_pct"])
    assert v11.advanced.stl_pct == pytest.approx(EXPECTED["stl_pct"])
    assert v11.advanced.blk_pct == pytest.approx(EXPECTED["blk_pct"])
    conn.execute("DELETE FROM player_game_stats WHERE game_id = 'g0'")
    short = build_inputs(conn, 1, version="v1.1")
    assert short.advanced.ast_pct is None and any("9 box-score games" in n for n in short.notes)


def test_unknown_input_version_is_refused(conn):
    with pytest.raises(ValueError, match="version"):
        build_inputs(conn, 1, version="v2")
