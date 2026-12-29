"""Shot creation family: scoring load, efficiency on that load, turnovers and shot mix, from box scores.

Definitions fixed in docs/FEATURE_RESULTS.md ("2026-12-21 — family `shot_creation`: defined, not yet run",
commit 4e1813b). Don't change a formula or threshold here without a dated addendum and a new feature name.

Input: box-score rows from each prospect's final pre-draft season (regular season and conference tournament,
games with a box score; see store.final_season_games), each with his team's totals for that game, and the
D1 season-mean TS% ({season: ts}). Usage and AST% are inputs only, never features here.
"""
FAMILY = "shot_creation"
SOURCE = "CBBD box scores (player_game_stats), final pre-draft season, regular season + conference tournament"

MIN_TEAM_MINUTES = 190   # a game's rows must add to this many team minutes to be used for usage and AST%
SMALL_MIN = 300
SMALL_PLAYS = 150
SMALL_FGA = 100

# Stated before any result. +1 / -1: players higher on the feature are expected to beat / trail their slot.
# None: no direction stated.
EXPECTED = {
    "pts_per40": 1,
    "fga_per40": None,
    "tov_pct": -1,
    "load_efficiency": 1,
    "scorer_passer": None,
    "two_pt_rate": None,
}

PLAYER = ("minutes", "pts", "fgm", "fga", "fg3a", "fta", "ast", "tov")
TEAM = ("tm_min", "tm_fgm", "tm_fga", "tm_fta", "tm_tov")


def plays(fga, fta, tov) -> float:
    return fga + 0.44 * fta + tov


def usage_pct(p: dict, t: dict) -> float | None:
    """100 x (FGA + 0.44 FTA + TOV) x (team MIN / 5) / (MIN x (team FGA + 0.44 team FTA + team TOV))."""
    den = p["minutes"] * plays(t["tm_fga"], t["tm_fta"], t["tm_tov"])
    return 100 * plays(p["fga"], p["fta"], p["tov"]) * (t["tm_min"] / 5) / den if den > 0 else None


def ast_pct(p: dict, t: dict) -> float | None:
    """100 x AST / ((MIN / (team MIN / 5)) x team FGM - FGM): share of teammates' baskets he assisted."""
    if t["tm_min"] <= 0:
        return None
    den = (p["minutes"] / (t["tm_min"] / 5)) * t["tm_fgm"] - p["fgm"]
    return 100 * p["ast"] / den if den > 0 else None


def _sum(rows, keys):
    return {k: sum(r[k] for r in rows) for k in keys}


def build(games: list[dict], d1_ts: dict[int, float]) -> list[dict]:
    by_prospect: dict[int, list[dict]] = {}
    for g in games:
        missing = [k for k in PLAYER + TEAM if g[k] is None]
        if missing:
            raise ValueError(f"prospect {g['prospect_id']} game {g['game_id']}: {missing} is null; not filling "
                             f"it with 0")
        by_prospect.setdefault(g["prospect_id"], []).append(g)

    rows = []
    for pid, gs in sorted(by_prospect.items()):
        seasons = {g["season"] for g in gs}
        if len(seasons) != 1:
            raise ValueError(f"prospect {pid}: games from seasons {sorted(seasons)}; expected his final season only")
        season = seasons.pop()
        p = _sum(gs, PLAYER)
        usable = [g for g in gs if g["tm_min"] >= MIN_TEAM_MINUTES]
        pu, tu = _sum(usable, PLAYER), _sum(usable, TEAM)
        usage = usage_pct(pu, tu) if usable else None
        assists = ast_pct(pu, tu) if usable else None
        tsa = p["fga"] + 0.44 * p["fta"]
        ts = p["pts"] / (2 * tsa) if tsa > 0 else None
        n_plays = plays(p["fga"], p["fta"], p["tov"])
        small_min = p["minutes"] < SMALL_MIN

        values = {
            "pts_per40": (40 * p["pts"] / p["minutes"] if p["minutes"] > 0 else None, small_min),
            "fga_per40": (40 * p["fga"] / p["minutes"] if p["minutes"] > 0 else None, small_min),
            "tov_pct": (p["tov"] / n_plays if n_plays > 0 else None, n_plays < SMALL_PLAYS),
            "load_efficiency": ((ts - d1_ts[season]) * usage if ts is not None and usage is not None else None,
                                small_min),
            "scorer_passer": (assists / usage if assists is not None and usage else None, small_min),
            "two_pt_rate": ((p["fga"] - p["fg3a"]) / p["fga"] if p["fga"] > 0 else None, p["fga"] < SMALL_FGA),
        }
        through = max(g["start_date"] for g in gs)
        for feature, (value, small) in values.items():
            rows.append({"prospect_id": pid, "draft_year": gs[0]["draft_year"], "feature": feature,
                         "value": value, "small_sample": int(small), "source": SOURCE, "data_through": through})
    return rows


def main() -> None:
    """Build the family for the 2012-2021 classes from data already in the database and store it."""
    from app.db import connect, db_path
    from scoring.feature_eval import DEV_YEARS
    from scoring.features import store
    conn = connect(db_path())
    games = store.final_season_games(conn, DEV_YEARS)
    rows = build(games, store.d1_season_ts(conn, {g["season"] for g in games}))
    n = store.write_family(conn, FAMILY, rows)
    conn.close()
    print(f"{FAMILY}: wrote {n} rows for {len({r['prospect_id'] for r in rows})} prospects")


if __name__ == "__main__":
    main()
