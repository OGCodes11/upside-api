"""shot_creation family: formulas, team-total gating, small samples, missing values, transfers. Fixture data only."""
import pytest

from app.db import connect, init_schema
from scoring import feature_eval as fe
from scoring.features import shot_creation as sc, store
from scoring.inputs import P5_CONFERENCES

TS = {2016: 0.53}


def game(n=1, pid=1, season=2016, draft_year=2016, team="Alpha", minutes=30, pts=20, fgm=7, fga=15, fg3a=5, fta=6,
         ast=3, tov=2, tm_min=200, tm_fgm=28, tm_fga=60, tm_fta=20, tm_tov=12):
    return {"prospect_id": pid, "draft_year": draft_year, "season": season, "game_id": f"g{n}",
            "start_date": f"2016-01-{n:02d}", "team": team, "minutes": minutes, "pts": pts, "fgm": fgm, "fga": fga,
            "fg3a": fg3a, "fta": fta, "ast": ast, "tov": tov, "tm_min": tm_min, "tm_fgm": tm_fgm, "tm_fga": tm_fga,
            "tm_fta": tm_fta, "tm_tov": tm_tov}


def values(rows, pid=1):
    return {r["feature"]: (r["value"], r["small_sample"]) for r in rows if r["prospect_id"] == pid}


def season_of(n, **kw):
    return [game(i + 1, **kw) for i in range(n)]


def test_formulas_on_a_full_season():
    v = values(sc.build(season_of(12), TS))  # 360 minutes
    assert v["pts_per40"] == (pytest.approx(40 * 240 / 360), 0)
    assert v["fga_per40"] == (pytest.approx(40 * 180 / 360), 0)
    plays = 180 + 0.44 * 72 + 24
    assert v["tov_pct"] == (pytest.approx(24 / plays), 0)
    assert v["two_pt_rate"] == (pytest.approx(120 / 180), 0)
    usage = 100 * plays * (2400 / 5) / (360 * (720 + 0.44 * 240 + 144))
    ts = 240 / (2 * (180 + 0.44 * 72))
    assert v["load_efficiency"] == (pytest.approx((ts - 0.53) * usage), 0)
    ast = 100 * 36 / ((360 / (2400 / 5)) * 336 - 84)
    assert v["scorer_passer"] == (pytest.approx(ast / usage), 0)


def test_usage_and_ast_pct_match_hand_numbers():
    p = {"minutes": 30, "fga": 15, "fta": 6, "tov": 2, "ast": 3, "fgm": 7}
    t = {"tm_min": 200, "tm_fga": 60, "tm_fta": 20, "tm_tov": 12, "tm_fgm": 28}
    assert sc.usage_pct(p, t) == pytest.approx(100 * 19.64 * 40 / (30 * 80.8))
    assert sc.ast_pct(p, t) == pytest.approx(100 * 3 / (0.75 * 28 - 7))


def test_games_with_incomplete_team_totals_dont_feed_usage_or_ast_pct():
    full = season_of(12)
    gappy = full + [game(13, tm_min=150, ast=20, fga=40, tm_fga=41)]  # an incomplete box: ignored for usage/AST%
    a, b = values(sc.build(full, TS)), values(sc.build(gappy, TS))
    assert b["fga_per40"][0] != a["fga_per40"][0]  # still counts for per-40 features
    ts_a = 240 / (2 * (180 + 0.44 * 72))
    ts_b = 260 / (2 * (220 + 0.44 * 78))
    assert b["load_efficiency"][0] == pytest.approx(a["load_efficiency"][0] / (ts_a - 0.53) * (ts_b - 0.53))
    assert b["scorer_passer"][0] == pytest.approx(a["scorer_passer"][0])


def test_no_usable_team_total_game_makes_team_share_features_missing():
    v = values(sc.build(season_of(12, tm_min=180), TS))
    assert v["load_efficiency"] == (None, 0) and v["scorer_passer"] == (None, 0)
    assert v["pts_per40"][0] is not None


def test_small_sample_thresholds():
    v = values(sc.build(season_of(9, fga=11, fta=0, tov=5), TS))  # 270 min, 99 FGA, 144 plays
    assert all(v[f][1] == 1 for f in sc.EXPECTED)
    v = values(sc.build(season_of(10, fga=10, fta=0, tov=5), TS))  # 300 min, 100 FGA, 150 plays
    assert all(v[f][1] == 0 for f in sc.EXPECTED)


def test_missing_values():
    v = values(sc.build(season_of(3, minutes=0, pts=0, fgm=0, fga=0, fg3a=0, fta=0, ast=0, tov=0), TS))
    assert all(v[f][0] is None for f in sc.EXPECTED)
    assert all(v[f][1] == 1 for f in sc.EXPECTED)


def test_zero_usage_makes_scorer_passer_missing_not_infinite():
    v = values(sc.build(season_of(12, pts=0, fgm=0, fga=0, fg3a=0, fta=0, tov=0, ast=4), TS))
    assert v["scorer_passer"][0] is None and v["load_efficiency"][0] is None and v["tov_pct"][0] is None


def test_mid_season_transfer_counts_both_teams_against_each_teams_totals():
    a = [game(i + 1, team="Alpha") for i in range(6)]
    b = [game(i + 7, team="Beta", tm_fga=90) for i in range(6)]
    v = values(sc.build(a + b, TS))
    assert v["pts_per40"] == (pytest.approx(40 * 240 / 360), 0)
    one_team = values(sc.build(season_of(12), TS))
    assert v["load_efficiency"][0] < one_team["load_efficiency"][0]  # Beta's bigger totals lower his share


def test_rows_are_pre_draft_dated_by_last_game_and_pass_the_store():
    rows = sc.build(season_of(12), TS)
    store.validate(rows)
    assert {r["data_through"] for r in rows} == {"2016-01-12"}
    assert sorted(r["feature"] for r in rows) == sorted(sc.EXPECTED)


def test_directions_are_the_stated_ones():
    assert sc.EXPECTED == {"pts_per40": 1, "fga_per40": None, "tov_pct": -1, "load_efficiency": 1,
                           "scorer_passer": None, "two_pt_rate": None}


def test_null_stats_raise_and_mixed_seasons_raise():
    with pytest.raises(ValueError, match="null"):
        sc.build([game(tov=None)], TS)
    with pytest.raises(ValueError, match="final season only"):
        sc.build([game(1), game(2, season=2015)], {**TS, 2015: 0.5})


def test_no_direction_is_never_marked_against():
    assert not fe.against_expected(-1, sc.EXPECTED["fga_per40"])
    assert fe.against_expected(1, sc.EXPECTED["tov_pct"])


def test_power_split_adds_the_big_east_without_touching_psi():
    assert fe.POWER_CONFERENCES == P5_CONFERENCES | {"Big East"}
    assert "Big East" not in P5_CONFERENCES and "Pac-12" in fe.POWER_CONFERENCES


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "s.db")
    init_schema(c)
    yield c
    c.close()


def test_loader_uses_final_season_counted_games_and_team_totals(conn):
    conn.execute("INSERT INTO prospects (nba_person_id, name, draft_year, draft_pick, cbbd_athlete_id)"
                 " VALUES (9001, 'P', 2016, 5, 77)")
    for season, mins in ((2015, 500), (2016, 600), (2017, 700)):
        conn.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference, name, minutes)"
                     " VALUES (77, ?, 1, 'Alpha', 'WCC', 'P', ?)", (season, mins))
    games = [("a", 2016, "regular_season", 1), ("b", 2016, "conference_tournament", 1),
             ("c", 2016, "ncaa_tournament", 1), ("d", 2016, "regular_season", 0), ("e", 2015, "regular_season", 1)]
    for gid, season, kind, box in games:
        conn.execute("INSERT INTO games (league, game_id, season, start_date, game_type, has_box_score)"
                     " VALUES ('ncaa_d1', ?, ?, '2016-01-01', ?, ?)", (gid, season, kind, box))
        for pid, mins in ((77, 30), (88, 170)):
            conn.execute("INSERT INTO player_game_stats (league, game_id, player_id, name, team, minutes, pts, fgm,"
                         " fga, fg3a, fta, ast, tov, stats_as_of) VALUES ('ncaa_d1', ?, ?, 'x', 'Alpha', ?, 10, 4, 8,"
                         " 2, 2, 1, 1, 'x')", (gid, pid, mins))
    rows = store.final_season_games(conn, [2016])
    assert sorted(r["game_id"] for r in rows) == ["a", "b"]  # final pre-draft season, counted types, box only
    assert all(r["tm_min"] == 200 and r["tm_fga"] == 16 for r in rows)
    assert store.d1_season_ts(conn, [2016])[2016] == pytest.approx(40 / (2 * (32 + 0.44 * 8)))
