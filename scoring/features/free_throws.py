"""Free throw family: FT%, FT rate and FTA per 40 from CBBD college season totals.

Definitions fixed in docs/FEATURE_RESULTS.md ("2026-12-19 — family `free_throws`: defined, not yet run",
commit 4de7243). Don't change a formula or threshold here without a dated addendum and a new feature name.

Input records: one dict per `college_player_seasons` row, with prospect_id, draft_year, season, minutes,
fga, fta, ftm. Rows after the draft year or with no minutes are dropped here. Two rows in one season (a
mid-season transfer) are summed into one season.
"""
from collections import defaultdict

FAMILY = "free_throws"
SOURCE = "CBBD college season totals (college_player_seasons)"

D1_FT_PCT = 0.698        # D1 FT% over all player-seasons 2008-2021 in the database (69.77%)
PRIOR_FTA = 100          # weight of the D1 average, in attempts; fixed up front, not tuned

SMALL_CAREER_FTA = 100
SMALL_FINAL_FTA = 50
SMALL_CAREER_FGA = 200
SMALL_CAREER_MIN = 500

# Stated before any result. +1: players higher on the feature are expected to beat their draft slot.
EXPECTED = {
    "ft_pct_career": 1,
    "ft_pct_final": 1,
    "ft_pct_shrunk": 1,
    "ft_rate_career": 1,
    "fta_per40_career": 1,
}

STATS = ("minutes", "fga", "fta", "ftm")


def _ratio(num: float, den: float) -> float | None:
    return num / den if den > 0 else None


def seasons_by_prospect(records: list[dict], stats: tuple = STATS) -> dict[int, dict]:
    """{prospect_id: {"draft_year": y, "seasons": {season: summed stats}}}, pre-draft seasons with minutes.
    Shared with other season-total families, which pass their own `stats`."""
    out: dict[int, dict] = {}
    for r in records:
        if r["season"] > r["draft_year"] or not (r["minutes"] or 0) > 0:
            continue
        missing = [s for s in stats if r[s] is None]
        if missing:
            raise ValueError(f"prospect {r['prospect_id']} season {r['season']}: {missing} is null; "
                             f"not filling it with 0")
        p = out.setdefault(r["prospect_id"], {"draft_year": r["draft_year"],
                                              "seasons": defaultdict(lambda: dict.fromkeys(stats, 0))})
        season = p["seasons"][r["season"]]
        for s in stats:
            season[s] += r[s]
    return out


def build(records: list[dict]) -> list[dict]:
    rows = []
    for pid, p in sorted(seasons_by_prospect(records).items()):
        seasons = p["seasons"]
        final_year = max(seasons)
        final = seasons[final_year]
        career = {s: sum(v[s] for v in seasons.values()) for s in STATS}
        through = f"{final_year}-04-30"

        values = {
            "ft_pct_career": (_ratio(career["ftm"], career["fta"]), career["fta"] < SMALL_CAREER_FTA),
            "ft_pct_final": (_ratio(final["ftm"], final["fta"]), final["fta"] < SMALL_FINAL_FTA),
            "ft_pct_shrunk": ((career["ftm"] + PRIOR_FTA * D1_FT_PCT) / (career["fta"] + PRIOR_FTA),
                              career["fta"] < SMALL_CAREER_FTA),
            "ft_rate_career": (_ratio(career["fta"], career["fga"]), career["fga"] < SMALL_CAREER_FGA),
            "fta_per40_career": (None if career["minutes"] <= 0 else 40 * career["fta"] / career["minutes"],
                                 career["minutes"] < SMALL_CAREER_MIN),
        }
        for feature, (value, small) in values.items():
            rows.append({"prospect_id": pid, "draft_year": p["draft_year"], "feature": feature,
                         "value": value, "small_sample": int(small), "source": SOURCE,
                         "data_through": through})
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
