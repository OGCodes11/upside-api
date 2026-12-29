"""Defensive activity family: steals, blocks and fouls per 40 minutes, from CBBD college season totals.

Definitions fixed in docs/FEATURE_RESULTS.md ("2026-12-21 — family `defense_activity`: defined, not yet run").
Don't change a formula or threshold here without a dated addendum and a new feature name.

Input records: `college_player_seasons` rows (store.college_seasons). Same season rules as free_throws:
pre-draft seasons with minutes, a mid-season transfer's rows summed, dated April 30 of the final season.
"""
from scoring.features.free_throws import seasons_by_prospect

FAMILY = "defense_activity"
SOURCE = "CBBD college season totals (college_player_seasons)"
SMALL_CAREER_MIN = 500

# Stated by Omar before any result. +1 / -1: higher is expected to beat / trail draft slot.
EXPECTED = {"stl_per40": 1, "blk_per40": 1, "pf_per40": -1}

STATS = ("minutes", "stl", "blk", "pf")


def build(records: list[dict]) -> list[dict]:
    rows = []
    for pid, p in sorted(seasons_by_prospect(records, STATS).items()):
        seasons = p["seasons"]
        career = {s: sum(v[s] for v in seasons.values()) for s in STATS}
        small = int(career["minutes"] < SMALL_CAREER_MIN)
        for feature, stat in (("stl_per40", "stl"), ("blk_per40", "blk"), ("pf_per40", "pf")):
            value = 40 * career[stat] / career["minutes"] if career["minutes"] > 0 else None
            rows.append({"prospect_id": pid, "draft_year": p["draft_year"], "feature": feature, "value": value,
                         "small_sample": small, "source": SOURCE, "data_through": f"{max(seasons)}-04-30"})
    return rows


def main() -> None:
    """Build the family for the 2012-2021 classes from data already in the database and store it."""
    from app.db import connect, db_path
    from scoring.feature_eval import DEV_YEARS
    from scoring.features import store
    conn = connect(db_path())
    rows = build(store.college_seasons(conn, DEV_YEARS))
    n = store.write_family(conn, FAMILY, rows)
    conn.close()
    print(f"{FAMILY}: wrote {n} rows for {len({r['prospect_id'] for r in rows})} prospects")


if __name__ == "__main__":
    main()
