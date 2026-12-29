"""Write and read `prospect_features`. The builders stay pure; this is the only database code for features."""
import sqlite3
from datetime import UTC, date, datetime

from scoring.inputs import DRAFT_DAY

REQUIRED = ("prospect_id", "draft_year", "feature", "value", "small_sample", "source", "data_through")


def validate(rows: list[dict]) -> None:
    """Refuse rows that are malformed or use data from on or after draft day."""
    seen = set()
    for r in rows:
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            raise ValueError(f"feature row missing {missing}: {r}")
        if r["value"] is not None and not isinstance(r["value"], (int, float)):
            raise ValueError(f"{r['feature']}: value must be a number or None, got {r['value']!r}")
        if r["small_sample"] not in (0, 1):
            raise ValueError(f"{r['feature']}: small_sample must be 0 or 1")
        if not r["source"]:
            raise ValueError(f"{r['feature']}: source is required")
        draft_day = date(r["draft_year"], *DRAFT_DAY)
        if date.fromisoformat(r["data_through"]) >= draft_day:
            raise ValueError(f"{r['feature']} for prospect {r['prospect_id']} uses data through "
                             f"{r['data_through']}, not before draft day {draft_day}: pre-draft data only")
        key = (r["prospect_id"], r["feature"])
        if key in seen:
            raise ValueError(f"duplicate feature row {key}")
        seen.add(key)


def write_family(conn: sqlite3.Connection, family: str, rows: list[dict]) -> int:
    """Replace one family's rows. Returns how many were written."""
    validate(rows)
    built = datetime.now(UTC).isoformat(timespec="seconds")
    with conn:
        conn.execute("DELETE FROM prospect_features WHERE family = ?", (family,))
        conn.executemany(
            "INSERT INTO prospect_features (prospect_id, draft_year, family, feature, value, small_sample,"
            " source, built_as_of) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(r["prospect_id"], r["draft_year"], family, r["feature"], r["value"], r["small_sample"],
              r["source"], built) for r in rows])
    return len(rows)


def read_family(conn: sqlite3.Connection, family: str, years) -> list[dict]:
    """One family's rows for the given draft years, as dicts."""
    years = list(years)
    marks = ", ".join("?" for _ in years)
    return [dict(r) for r in conn.execute(
        f"SELECT prospect_id, draft_year, feature, value, small_sample FROM prospect_features"
        f" WHERE family = ? AND draft_year IN ({marks})", (family, *years))]


def college_seasons(conn: sqlite3.Connection, years) -> list[dict]:
    """College season-total rows for prospects drafted in `years` (input to season-total families).
    Only stats; no outcome columns are read."""
    years = list(years)
    marks = ", ".join("?" for _ in years)
    return [dict(r) for r in conn.execute(
        f"SELECT p.id AS prospect_id, p.draft_year, c.season, c.team_id, c.minutes, c.fga, c.fta, c.ftm,"
        f" c.stl, c.blk, c.pf, c.points"
        f" FROM prospects p JOIN college_player_seasons c ON c.athlete_id = p.cbbd_athlete_id"
        f" WHERE p.draft_year IN ({marks}) ORDER BY p.id, c.season, c.team_id", years)]


COUNTED_GAME_TYPES = ("regular_season", "conference_tournament")


def final_season_games(conn: sqlite3.Connection, years) -> list[dict]:
    """Box-score rows from each prospect's final pre-draft season (latest season <= draft year with minutes > 0
    in college_player_seasons): regular-season and conference-tournament games with a box score, both teams'
    games for a mid-season transfer. Each row carries his team's totals for that game (sum of all its rows)."""
    years = list(years)
    marks = ", ".join("?" for _ in years)
    return [dict(r) for r in conn.execute(
        f"""WITH pop AS (
                SELECT p.id AS prospect_id, p.draft_year, p.cbbd_athlete_id AS aid,
                       (SELECT max(c.season) FROM college_player_seasons c WHERE c.athlete_id = p.cbbd_athlete_id
                        AND c.season <= p.draft_year AND c.minutes > 0) AS final_season
                FROM prospects p WHERE p.draft_year IN ({marks}) AND p.cbbd_athlete_id IS NOT NULL),
            pg AS (
                SELECT pop.prospect_id, pop.draft_year, g.season, g.game_id, g.start_date, s.team,
                       s.minutes, s.pts, s.fgm, s.fga, s.fg3a, s.fta, s.ast, s.tov
                FROM pop JOIN player_game_stats s ON s.league = 'ncaa_d1' AND s.player_id = pop.aid
                JOIN games g ON g.league = s.league AND g.game_id = s.game_id AND g.season = pop.final_season
                WHERE g.game_type IN ({", ".join("?" for _ in COUNTED_GAME_TYPES)}) AND g.has_box_score = 1),
            tm AS (
                SELECT s.game_id, s.team, SUM(s.minutes) AS tm_min, SUM(s.fgm) AS tm_fgm, SUM(s.fga) AS tm_fga,
                       SUM(s.fta) AS tm_fta, SUM(s.tov) AS tm_tov
                FROM player_game_stats s WHERE s.league = 'ncaa_d1'
                AND s.game_id IN (SELECT game_id FROM pg) GROUP BY s.game_id, s.team)
            SELECT pg.*, tm.tm_min, tm.tm_fgm, tm.tm_fga, tm.tm_fta, tm.tm_tov
            FROM pg JOIN tm ON tm.game_id = pg.game_id AND tm.team = pg.team
            ORDER BY pg.prospect_id, pg.start_date""", (*years, *COUNTED_GAME_TYPES))]


def d1_season_ts(conn: sqlite3.Connection, seasons) -> dict[int, float]:
    """D1 TS% per season, pooled over every player row in that season's counted box-score games."""
    seasons = sorted(set(seasons))
    marks = ", ".join("?" for _ in seasons)
    return {r["season"]: r["ts"] for r in conn.execute(
        f"""SELECT g.season, SUM(s.pts) * 1.0 / (2 * (SUM(s.fga) + 0.44 * SUM(s.fta))) AS ts
            FROM player_game_stats s JOIN games g ON g.league = s.league AND g.game_id = s.game_id
            WHERE s.league = 'ncaa_d1' AND g.season IN ({marks}) AND g.has_box_score = 1
            AND g.game_type IN ({", ".join("?" for _ in COUNTED_GAME_TYPES)})
            GROUP BY g.season""", (*seasons, *COUNTED_GAME_TYPES))}
