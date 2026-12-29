"""AST%, STL% and BLK% from per-game box scores: PSI v2 input fix 2 (docs/PSI_V2_PREREG.md, section 4).

Used by Arm 1 (PSI v1.1, through build_inputs(..., version="v1.1")) and Arm 2. PSI v1 never calls this, so its
published scores don't change.

Games: the prospect's final pre-draft season and team, the same season row v1 uses, regular season and
conference tournament, games with a box score. His totals and his team's and opponent's totals are summed over
those games, then the formulas are applied once:

    AST% = 100 x AST / ((MIN / (team MIN / 5)) x team FGM - FGM)
    STL% = 100 x STL x (team MIN / 5) / (MIN x opponent possessions)
    BLK% = 100 x BLK x (team MIN / 5) / (MIN x (opponent FGA - opponent 3PA))
    possessions = FGA - OREB + TOV + 0.44 x FTA   (summed from player rows)

The pre-registration writes the formulas without the 100; the scorers read them as percentages (e.g. STL% >= 3),
so they're stored that way. Fewer than MIN_GAMES box-score games -> all three missing.
"""

import sqlite3

COUNTED_GAME_TYPES = ("regular_season", "conference_tournament")
MIN_GAMES = 10


def possessions(fga, oreb, tov, fta) -> float:
    return fga - oreb + tov + 0.44 * fta


def ast_pct(p: dict, t: dict) -> float | None:
    """Share of his teammates' baskets he assisted while on the floor."""
    if t["min"] <= 0:
        return None
    den = (p["min"] / (t["min"] / 5)) * t["fgm"] - p["fgm"]
    return 100 * p["ast"] / den if den > 0 else None


def stl_pct(p: dict, t: dict, o: dict) -> float | None:
    """Share of opponent possessions, while he was on the floor, that ended in his steal."""
    den = p["min"] * possessions(o["fga"], o["oreb"], o["tov"], o["fta"])
    return 100 * p["stl"] * (t["min"] / 5) / den if den > 0 else None


def blk_pct(p: dict, t: dict, o: dict) -> float | None:
    """Share of opponent two-point attempts, while he was on the floor, that he blocked."""
    den = p["min"] * (o["fga"] - o["fg3a"])
    return 100 * p["blk"] * (t["min"] / 5) / den if den > 0 else None


def rates(games: list[dict]) -> dict:
    """games: one dict per game with his line (min, fgm, ast, stl, blk), his team's totals (tm_min, tm_fgm) and
    the opponent's totals (op_fga, op_fg3a, op_oreb, op_tov, op_fta). Returns the three rates and the game count;
    the rates are None with fewer than MIN_GAMES games."""
    out = {"games": len(games), "ast_pct": None, "stl_pct": None, "blk_pct": None}
    if len(games) < MIN_GAMES:
        return out
    for g in games:
        if any(v is None for v in g.values()):
            raise ValueError(f"game {g.get('game_id')}: a box-score total is null; not filling it with 0")
    total = lambda key: sum(g[key] for g in games)  # noqa: E731
    p = {k: total(k) for k in ("min", "fgm", "ast", "stl", "blk")}
    t = {"min": total("tm_min"), "fgm": total("tm_fgm")}
    o = {k: total(f"op_{k}") for k in ("fga", "fg3a", "oreb", "tov", "fta")}
    out.update(ast_pct=ast_pct(p, t), stl_pct=stl_pct(p, t, o), blk_pct=blk_pct(p, t, o))
    return out


def season_games(conn: sqlite3.Connection, athlete_id: int, season: int, team: str) -> list[dict]:
    """His box-score games for one season and team, each with team and opponent totals. The opponent is the
    `opponent` on his own row; a game with no opponent rows is left out."""
    types = ", ".join("?" for _ in COUNTED_GAME_TYPES)
    return [dict(r) for r in conn.execute(
        f"""WITH mine AS (
                SELECT s.game_id, s.team, s.opponent, s.minutes AS min, s.fgm, s.ast, s.stl, s.blk
                FROM player_game_stats s JOIN games g ON g.league = s.league AND g.game_id = s.game_id
                WHERE s.league = 'ncaa_d1' AND s.player_id = ? AND s.team = ? AND g.season = ?
                  AND g.has_box_score = 1 AND g.game_type IN ({types})),
            totals AS (
                SELECT s.game_id, s.team, SUM(s.minutes) AS min, SUM(s.fgm) AS fgm, SUM(s.fga) AS fga,
                       SUM(s.fg3a) AS fg3a, SUM(s.oreb) AS oreb, SUM(s.tov) AS tov, SUM(s.fta) AS fta
                FROM player_game_stats s
                WHERE s.league = 'ncaa_d1' AND s.game_id IN (SELECT game_id FROM mine)
                GROUP BY s.game_id, s.team)
            SELECT m.game_id, m.min, m.fgm, m.ast, m.stl, m.blk,
                   t.min AS tm_min, t.fgm AS tm_fgm,
                   o.fga AS op_fga, o.fg3a AS op_fg3a, o.oreb AS op_oreb, o.tov AS op_tov, o.fta AS op_fta
            FROM mine m
            JOIN totals t ON t.game_id = m.game_id AND t.team = m.team
            JOIN totals o ON o.game_id = m.game_id AND o.team = m.opponent
            ORDER BY m.game_id""", (athlete_id, team, season, *COUNTED_GAME_TYPES))]


def prospect_rates(conn: sqlite3.Connection, athlete_id: int, season: int, team: str) -> dict:
    return rates(season_games(conn, athlete_id, season, team))
