"""Team SRS: PSI v2 input fix 4 (docs/PSI_V2_PREREG.md, section 4). Used only by Arm 2.

SRS (simple rating system) is a team's average scoring margin adjusted for its opponents. For each game,
rating(team) - rating(opponent) should equal the margin; with hundreds of teams and thousands of games that can't
hold exactly, so the ratings are the least-squares answer. Home court isn't modeled, so which team is listed
first doesn't matter.

Ratings are only defined up to a constant (add 5 to every team and every margin stays the same), so the
minimum-norm least-squares answer is used: it makes the ratings average 0 within each group of teams connected by
games. D1 in a season is one connected group, so a rating of +10 means 10 points per game better than an average
D1 team.

Games: that season's D1-vs-D1 games with a box score, every game type (the pre-registration says "that season's D1
games with box scores"). Each team's points are the sum of its player rows. A game whose rows name only one team
is against a non-D1 school (the source has box rows only for the D1 side) and is left out; so is a game whose
rows name more than two teams (a mis-tagged game).
"""

import sqlite3

import numpy as np

ALL_GAME_TYPES = None  # every game type


def solve(games: list[tuple[str, str, float]]) -> dict[str, float]:
    """games: (team, opponent, team's points minus opponent's). Returns {team: rating}, least squares,
    minimum norm, so ratings average 0 within each connected group of teams."""
    teams = sorted({t for a, b, _ in games for t in (a, b)})
    if not teams:
        return {}
    index = {t: i for i, t in enumerate(teams)}
    design = np.zeros((len(games), len(teams)))
    margin = np.empty(len(games))
    for row, (a, b, m) in enumerate(games):
        design[row, index[a]], design[row, index[b]] = 1.0, -1.0
        margin[row] = m
    ratings = np.linalg.lstsq(design, margin, rcond=None)[0]
    return {t: float(ratings[index[t]]) for t in teams}


def season_games(conn: sqlite3.Connection, season: int, game_types=ALL_GAME_TYPES) -> dict:
    """{'games': [(team, opponent, margin)], 'one_team': n, 'more_than_two': n} for one season."""
    where, params = "", [season]
    if game_types is not None:
        where = f"AND g.game_type IN ({', '.join('?' for _ in game_types)})"
        params += list(game_types)
    rows = conn.execute(
        f"""SELECT s.game_id, s.team, SUM(s.pts) AS pts
            FROM player_game_stats s JOIN games g ON g.league = s.league AND g.game_id = s.game_id
            WHERE s.league = 'ncaa_d1' AND g.season = ? AND g.has_box_score = 1 {where}
            GROUP BY s.game_id, s.team ORDER BY s.game_id, s.team""", params).fetchall()
    by_game: dict[str, list] = {}
    for r in rows:
        if r["pts"] is None:
            raise ValueError(f"game {r['game_id']}: {r['team']} has null points; not filling with 0")
        by_game.setdefault(r["game_id"], []).append((r["team"], r["pts"]))
    games, one, more = [], 0, 0
    for sides in by_game.values():
        if len(sides) == 1:
            one += 1
        elif len(sides) > 2:
            more += 1
        else:
            (a, pa), (b, pb) = sides
            games.append((a, b, float(pa - pb)))
    return {"games": games, "one_team": one, "more_than_two": more}


def season_srs(conn: sqlite3.Connection, season: int, game_types=ALL_GAME_TYPES) -> dict[str, float]:
    """{team: SRS} for one season."""
    return solve(season_games(conn, season, game_types)["games"])
