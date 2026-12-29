"""Estimated SF or PF for forwards labeled only "F".

v1 (height_weight_v1), fixed Dec 11, 2026: combine height and weight leans.
v2 (height_weight_role_v2), fixed Dec 11, 2026: adds a role lean from college box scores, with cutoffs
in scoring/position_cutoffs.py computed once before any prospect was scored. Both are logged in
docs/PROJECT_LOG.md. Don't tune either: a change is a new version with its own source label.

The estimate never replaces the raw label and never feeds PSI v1. Every lean is stored on its own,
so a split stays visible instead of hiding in one score.
"""
import sqlite3
from datetime import date
from typing import NamedTuple

import pandas as pd

VERSION = "height_weight_v1"
BAREFOOT_CUTOFF = 79.25  # inches, combine height without shoes
SHOES_CUTOFF = 80.5  # inches, used only when there is no barefoot height
HEIGHT_BAND = 0.75  # within this of the cutoff (edges included) the height lean is neutral
WEIGHT_PF = 230  # lb and up leans PF
WEIGHT_SF = 220  # lb and down leans SF


class PositionEstimate(NamedTuple):
    position_est: str | None  # 'SF', 'PF', 'F-ambiguous', or None when the label isn't a bare F
    position_est_source: str | None
    height_lean: str | None  # 'SF', 'PF', 'neutral', or None when there is no height
    weight_lean: str | None  # 'SF', 'PF', 'neutral' (missing weight counts as neutral)


NOT_ESTIMATED = PositionEstimate(None, None, None, None)


def _height_lean(height: float, cutoff: float) -> str:
    if abs(height - cutoff) <= HEIGHT_BAND:
        return "neutral"
    return "PF" if height > cutoff else "SF"


def _weight_lean(weight: float | None) -> str:
    if weight is None:
        return "neutral"
    if weight >= WEIGHT_PF:
        return "PF"
    if weight <= WEIGHT_SF:
        return "SF"
    return "neutral"


def estimate_forward_position(label: str | None, height_in: float | None, height_shoes_in: float | None,
                              weight_lb: float | None) -> PositionEstimate:
    """Pure function: no database. Only a bare "F" label gets an estimate; combos like G-F and F-C,
    and every other label, return all None."""
    if label is None or label.strip().upper() != "F":
        return NOT_ESTIMATED
    weight_lean = _weight_lean(weight_lb)
    if height_in is not None:
        height_lean, source = _height_lean(height_in, BAREFOOT_CUTOFF), VERSION
    elif height_shoes_in is not None:
        height_lean, source = _height_lean(height_shoes_in, SHOES_CUTOFF), f"{VERSION}_in_shoes"
    else:
        return PositionEstimate("F-ambiguous", f"{VERSION}_no_height", None, weight_lean)

    leans = {height_lean, weight_lean} - {"neutral"}
    estimate = leans.pop() if len(leans) == 1 else "F-ambiguous"  # disagree, or both neutral
    return PositionEstimate(estimate, source, height_lean, weight_lean)


def best_label(combine_label: str | None, cbbd_label: str | None) -> str | None:
    """The label PSI v1 would start from: the combine's if there is one, else the college one."""
    for label in (combine_label, cbbd_label):
        if label and label.strip():
            return label.strip()
    return None


# --- v2: role leans from college box scores (fixed Dec 11, 2026; docs/PROJECT_LOG.md) ---

VERSION_V2 = "height_weight_role_v2"
ROLE_MIN_MINUTES = 300  # fewer box-score minutes, or fewer games, is a small sample: role lean neutral
ROLE_MIN_GAMES = 10
ROLE_CUTOFF_SEASONS = (2010, 2024)
ROLE_PERCENTILES = (0.40, 0.60)
# Which position a HIGH value points to. Low values point the other way.
ROLE_STATS = {"orb_per40": "PF", "blk_per40": "PF", "three_rate": "SF", "ast_per40": "SF"}


class RoleLeans(NamedTuple):
    orb_lean: str
    blk_lean: str
    three_lean: str
    ast_lean: str
    role_lean: str
    role_small_sample: int


def role_rates(minutes: float, oreb: float, blk: float, ast: float, fg3a: float, fga: float) -> dict:
    """Per-40 rates and 3PA/FGA from box-score totals. None where the denominator is 0."""
    per40 = 40 / minutes if minutes else None
    return {"orb_per40": oreb * per40 if per40 else None, "blk_per40": blk * per40 if per40 else None,
            "ast_per40": ast * per40 if per40 else None, "three_rate": fg3a / fga if fga else None}


def stat_lean(value: float | None, low: float, high: float, high_means: str) -> str:
    """Above the high cutoff leans high_means, below the low cutoff the other way, otherwise neutral.
    A value exactly on a cutoff is neutral."""
    if value is None:
        return "neutral"
    other = "SF" if high_means == "PF" else "PF"
    if value > high:
        return high_means
    if value < low:
        return other
    return "neutral"


def majority_lean(leans: list[str]) -> str:
    """SF or PF only if it beats the other by at least 2 votes; neutral votes count for neither."""
    pf, sf = leans.count("PF"), leans.count("SF")
    if pf - sf >= 2:
        return "PF"
    if sf - pf >= 2:
        return "SF"
    return "neutral"


def role_leans(rates: dict, games: int, minutes: float, cutoffs: dict) -> RoleLeans:
    """Pure: the four stat leans and their majority. A small sample is neutral everywhere, and flagged."""
    small = int(games < ROLE_MIN_GAMES or minutes < ROLE_MIN_MINUTES)
    if small:
        return RoleLeans("neutral", "neutral", "neutral", "neutral", "neutral", 1)
    leans = {k: stat_lean(rates.get(k), *cutoffs[k], high_means=d) for k, d in ROLE_STATS.items()}
    return RoleLeans(leans["orb_per40"], leans["blk_per40"], leans["three_rate"], leans["ast_per40"],
                     majority_lean(list(leans.values())), 0)


def combine_v2(height_lean: str | None, weight_lean: str | None, role_lean: str | None) -> str:
    """All non-neutral leans agree -> that position; any disagreement, or none at all -> F-ambiguous.
    A missing lean (None, e.g. no height) is no lean."""
    votes = {lean for lean in (height_lean, weight_lean, role_lean) if lean in ("SF", "PF")}
    return votes.pop() if len(votes) == 1 else "F-ambiguous"


def position_conflict(height_lean: str | None, role_lean: str | None, role_small_sample: int | None) -> int | None:
    """1 when height and role point opposite ways, 0 when checked and they don't, None when it can't be
    checked (no height, no role stats, or a small sample). A visible flag, never a penalty."""
    if height_lean is None or role_lean is None or role_small_sample:
        return None
    return int({height_lean, role_lean} == {"SF", "PF"})


ROLE_TOTALS_SQL = """
    SELECT s.player_id, g.season, s.team, COUNT(*) AS games, SUM(s.minutes) AS minutes,
           SUM(s.oreb) AS oreb, SUM(s.blk) AS blk, SUM(s.ast) AS ast, SUM(s.fg3a) AS fg3a, SUM(s.fga) AS fga
    FROM player_game_stats s JOIN games g ON g.league = s.league AND g.game_id = s.game_id
    WHERE s.league = 'ncaa_d1' AND s.minutes > 0 {where}
    GROUP BY s.player_id, g.season, s.team
"""


def compute_role_cutoffs(conn: sqlite3.Connection) -> dict:
    """The 40th and 60th percentiles of each role stat over every D1 player-season labeled "F" with
    300+ box-score minutes, seasons 2010-2024 pooled. Run once; the result lives in position_cutoffs.py."""
    totals = pd.read_sql_query(ROLE_TOTALS_SQL.format(where="AND g.season BETWEEN ? AND ?"), conn,
                               params=ROLE_CUTOFF_SEASONS)
    labels = pd.read_sql_query("SELECT athlete_id AS player_id, season, team FROM college_player_seasons"
                               " WHERE position = 'F'", conn)
    f = totals.merge(labels, on=["player_id", "season", "team"])
    f = f[f.minutes >= ROLE_MIN_MINUTES]
    rates = pd.DataFrame([role_rates(r.minutes, r.oreb, r.blk, r.ast, r.fg3a, r.fga) for r in f.itertuples()])
    cutoffs = {k: tuple(round(float(rates[k].quantile(q)), 4) for q in ROLE_PERCENTILES) for k in ROLE_STATS}
    return {"cutoffs": cutoffs, "player_seasons": len(f), "computed_on": date.today().isoformat()}


def final_season_totals(conn: sqlite3.Connection, prospect_id: int) -> dict | None:
    """Box-score totals for the prospect's final college season (the v1 order: last season up to his
    draft, the team he played the most games for), with its conference. None if there is none."""
    season = conn.execute(
        """SELECT s.athlete_id, s.season, s.team, s.conference FROM prospects p
           JOIN college_player_seasons s ON s.athlete_id = p.cbbd_athlete_id
           WHERE p.id = ? AND s.season <= COALESCE(p.draft_year, 9999)
           ORDER BY s.season DESC, s.games DESC LIMIT 1""", (prospect_id,)).fetchone()
    if season is None:
        return None
    row = conn.execute(ROLE_TOTALS_SQL.format(where="AND s.player_id = ? AND g.season = ? AND s.team = ?"),
                       (season["athlete_id"], season["season"], season["team"])).fetchone()
    base = {"season": season["season"], "conference": season["conference"]}
    if row is None:
        return {**base, "games": 0, "minutes": 0.0, "oreb": 0, "blk": 0, "ast": 0, "fg3a": 0, "fga": 0}
    return {**base, **{k: row[k] for k in ("games", "minutes", "oreb", "blk", "ast", "fg3a", "fga")}}


V2_COLUMNS = ["position_est_v1", "position_est", "position_est_source", "height_lean", "weight_lean",
              "role_season", "role_games", "role_minutes", "orb_per40", "blk_per40", "three_rate", "ast_per40",
              "orb_lean", "blk_lean", "three_lean", "ast_lean", "role_lean", "role_small_sample", "role_conf",
              "position_conflict"]


def update_position_estimates(conn: sqlite3.Connection, cutoffs: dict | None = None) -> dict[str, dict[str, int]]:
    """Fill v1 (kept in position_est_v1) and v2 (position_est) for every prospect. Raw labels untouched."""
    if cutoffs is None:
        from scoring.position_cutoffs import ROLE_CUTOFFS as cutoffs
    rows = conn.execute(
        """SELECT p.id, p.position AS combine_label,
                  (SELECT s.position FROM college_player_seasons s
                    WHERE s.athlete_id = p.cbbd_athlete_id AND s.season <= COALESCE(p.draft_year, 9999)
                    ORDER BY s.season DESC, s.games DESC LIMIT 1) AS cbbd_label,
                  c.height_in, c.height_shoes_in, c.weight_lb
           FROM prospects p
           LEFT JOIN combine c ON c.prospect_id = p.id AND c.combine_year =
                (SELECT MAX(c2.combine_year) FROM combine c2 WHERE c2.prospect_id = p.id)""").fetchall()
    updates, counts = [], {"v1": {}, "v2": {}}
    for r in rows:
        v1 = estimate_forward_position(best_label(r["combine_label"], r["cbbd_label"]),
                                       r["height_in"], r["height_shoes_in"], r["weight_lb"])
        values = dict.fromkeys(V2_COLUMNS)
        if v1.position_est is not None:  # same scope as v1: a bare "F" best label
            values.update(position_est_v1=v1.position_est, height_lean=v1.height_lean, weight_lean=v1.weight_lean)
            totals = final_season_totals(conn, r["id"])
            if totals is not None:
                rates = role_rates(totals["minutes"] or 0, totals["oreb"], totals["blk"], totals["ast"],
                                   totals["fg3a"], totals["fga"])
                leans = role_leans(rates, totals["games"], totals["minutes"] or 0, cutoffs)
                values.update(role_season=totals["season"], role_games=totals["games"],
                              role_minutes=totals["minutes"], role_conf=totals["conference"],
                              **{k: None if v is None else round(v, 4) for k, v in rates.items()},
                              **leans._asdict())
            values.update(position_est=combine_v2(v1.height_lean, v1.weight_lean, values["role_lean"]),
                          position_est_source=VERSION_V2,
                          position_conflict=position_conflict(v1.height_lean, values["role_lean"],
                                                              values["role_small_sample"]))
        updates.append((*[values[c] for c in V2_COLUMNS], r["id"]))
        for version, est in (("v1", values["position_est_v1"]), ("v2", values["position_est"])):
            key = est or "not estimated"
            counts[version][key] = counts[version].get(key, 0) + 1
    conn.executemany(f"UPDATE prospects SET {', '.join(c + ' = ?' for c in V2_COLUMNS)} WHERE id = ?", updates)
    # NBA players carry their prospect row's estimate, so player endpoints can show it without a join.
    conn.execute("""UPDATE players SET
                      position_est = (SELECT position_est FROM prospects WHERE nba_person_id = players.id),
                      position_est_source = (SELECT position_est_source FROM prospects
                                             WHERE nba_person_id = players.id)""")
    return counts


if __name__ == "__main__":
    import argparse
    import pprint

    from app.db import connect

    parser = argparse.ArgumentParser(description="Compute the v2 role cutoffs (once) and print them")
    parser.parse_args()
    pprint.pprint(compute_role_cutoffs(connect()))
