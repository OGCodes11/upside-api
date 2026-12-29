"""Absences from box scores: pure functions, no database. The database side is scoring/build_absences.py.

An absence is a run of his team's games (with box scores) where he didn't appear, between his first and last
appearance of the season. It is NOT an injury: a player can sit for coaching, discipline, illness or personal
reasons, so every absence starts with reason 'unknown'. Only a sourced injury in injury_history can explain
one (ingest/injuries.py). Absences never feed PSI or any talent score.

Rules (docs/PROJECT_LOG.md, Dec 19, 2026):
- Appeared: a box-score row with minutes > 0 or any counting stat. A 0-minute row with no stats is a DNP.
- Games before his first or after his last appearance are not absences (he may have arrived late, left, been
  hurt, or the season may be cut off). If more than 5 team games come after his last one, the season is
  flagged ended_early instead.
- Runs of 1-2 games are kept but flagged short.
- A team-season where more than 10% of the team's games have no box score is skipped (we can't tell who
  played), and counted. Otherwise games with no box score are left out of the schedule.
- Stray team-seasons (Dec 22, 2026): CBBD sometimes tags a player with his opponent's team for a game, so he
  shows 1-2 games at a school he never played for. A team where he appeared in 2 or fewer games, in a season
  where he appeared in 10 or more for another team, is skipped and counted. No real in-season college move
  looks like that.
"""
SHORT_MAX_GAMES = 2
ENDED_EARLY_GAMES = 5
MISSING_BOX_SKIP_SHARE = 0.10
STRAY_MAX_GAMES = 2  # games at the stray team
STRAY_OTHER_MIN_GAMES = 10  # games at another team the same season
STAT_COLUMNS = ("pts", "fga", "fta", "reb", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf")


def appeared(row: dict) -> bool:
    """Did he play in this game? Minutes, or any counting stat when minutes are missing."""
    if (row.get("minutes") or 0) > 0:
        return True
    return any((row.get(c) or 0) > 0 for c in STAT_COLUMNS)


def skip_team_season(team_games: int, games_without_box: int) -> bool:
    """True when more than 10% of the team's games that season have no box score."""
    total = team_games + games_without_box
    return total > 0 and games_without_box / total > MISSING_BOX_SKIP_SHARE


def stray_teams(games_by_team: dict[str, int]) -> set[str]:
    """Teams that are stray for one player and season: {team: games he appeared in} -> teams to skip."""
    if not games_by_team or max(games_by_team.values()) < STRAY_OTHER_MIN_GAMES:
        return set()
    return {team for team, n in games_by_team.items()
            if n <= STRAY_MAX_GAMES and any(m >= STRAY_OTHER_MIN_GAMES for t, m in games_by_team.items() if t != team)}


def find_absences(schedule: list[tuple[str, str]], played: set[str]) -> tuple[list[dict], dict | None]:
    """Absence runs for one player, one team, one season.

    schedule: the team's games with box scores as (date, game_id), in any order.
    played: game_ids he appeared in.
    Returns (runs, season summary). The summary is None if he didn't appear at all.
    """
    games = sorted(schedule)
    idx = [i for i, (_, gid) in enumerate(games) if gid in played]
    if not idx:
        return [], None
    first, last = idx[0], idx[-1]
    runs, current = [], []
    for d, gid in games[first:last + 1]:
        if gid in played:
            if current:
                runs.append(current)
            current = []
        else:
            current.append(d)
    after = len(games) - 1 - last
    summary = {"team_games": len(games), "games_played": len(idx), "first_game": games[first][0],
               "last_game": games[last][0], "games_after_last": after,
               "ended_early": int(after > ENDED_EARLY_GAMES)}
    return [{"start_date": r[0], "end_date": r[-1], "team_games_missed": len(r),
             "short": int(len(r) <= SHORT_MAX_GAMES)} for r in runs], summary
