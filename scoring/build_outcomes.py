"""Build the player_outcomes table: how each drafted player's NBA career turned out.

Run from the project root:  python -m scoring.build_outcomes --from 2012 --to 2021

Reads prospects and player_season_stats already in data/upside.db (no pulls), writes player_outcomes and
scoring/m0_coefficients.json. The 2022-2023 classes are the PSI v2 holdout and are refused (see
scoring/outcomes.py). Pure logic lives in scoring/outcomes.py; this file only reads and writes.
"""
import argparse
import json
import math
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

from app.db import connect, db_path, init_schema
from scoring import outcomes

M0_PATH = Path(__file__).with_name("m0_coefficients.json")
DEV_YEARS = range(2012, 2022)  # the prereg's development classes; M0 is only ever fit on these

# The prereg population (same rule as scoring/inputs.build_inputs): a linked CBBD athlete with a college
# season with minutes, up to his draft year.
IN_POPULATION_SQL = """
    p.cbbd_athlete_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM college_player_seasons c
        WHERE c.athlete_id = p.cbbd_athlete_id AND c.season <= p.draft_year AND c.minutes > 0)
"""


def latest_loaded_season(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT MAX(CAST(substr(season_id, 1, 4) AS INTEGER)) FROM player_season_stats").fetchone()[0]


def build(conn: sqlite3.Connection, years, holdout_run: bool = False, today: date | None = None,
          m0_path: Path | None = M0_PATH) -> dict:
    """Build outcome rows for `years`. The holdout check runs before any row is read."""
    latest = outcomes.latest_finished_season(today or date.today(), latest_loaded_season(conn))
    years = outcomes.check_years(years, latest, holdout_run)
    marks = ", ".join("?" for _ in years)
    picks = conn.execute(
        f"""SELECT p.id, p.nba_person_id, p.draft_year, p.draft_pick, ({IN_POPULATION_SQL}) AS in_pop
            FROM prospects p WHERE p.draft_year IN ({marks}) AND p.draft_pick IS NOT NULL
              AND p.nba_person_id IS NOT NULL ORDER BY p.draft_year, p.draft_pick""", years).fetchall()

    rows = []
    for pk in picks:
        seasons = [{"start_year": int(r["season_id"][:4]), "gp": r["gp"], "min": r["min"],
                    "plus_minus": r["plus_minus"]}
                   for r in conn.execute("SELECT season_id, gp, min, plus_minus FROM player_season_stats"
                                         " WHERE player_id = ?", (pk["nba_person_id"],))]
        row = outcomes.outcome_row(pk["draft_year"], pk["draft_pick"], seasons, latest)
        row.update(player_id=pk["nba_person_id"], prospect_id=pk["id"], in_prereg_population=int(pk["in_pop"]))
        rows.append(row)

    # M0: dev classes, prereg population only, leave-one-class-out. Holdout rows get no value over slot here.
    fit_rows = [r for r in rows if r["draft_year"] in DEV_YEARS and r["in_prereg_population"]]
    m0 = None
    for r in rows:
        r.update(y3_expected_log=None, y3_expected_min=None, value_over_slot=None, value_over_slot_min=None)
    if len({r["draft_year"] for r in fit_rows}) >= 2:
        preds, fold_coefs = outcomes.loco_m0(fit_rows)
        for i, r in enumerate(fit_rows):
            pred = preds[i]
            r.update(y3_expected_log=round(pred, 4), y3_expected_min=round(math.expm1(pred), 1),
                     value_over_slot=round(math.log1p(r["y3_min"]) - pred, 4),
                     value_over_slot_min=round(r["y3_min"] - math.expm1(pred), 1))
        full = outcomes.fit_m0([r["pick"] for r in fit_rows], [r["y3_min"] for r in fit_rows])
        m0 = {
            "model": "log(1 + y3_min) = intercept + slope * log(pick)",
            "fit_on": f"{min(r['draft_year'] for r in fit_rows)}-{max(r['draft_year'] for r in fit_rows)}, "
                      "prereg population",
            "players": len(fit_rows),
            "fitted": date.today().isoformat(),
            "outcomes_as_of": outcomes.season_id(latest),
            "all_classes": {"intercept": round(full[0], 4), "slope": round(full[1], 4)},
            "leave_one_class_out": {str(c): {"intercept": round(a, 4), "slope": round(b, 4)}
                                    for c, (a, b) in fold_coefs.items()},
        }

    built_at = datetime.now(UTC).isoformat(timespec="seconds")
    cols = ["player_id", "prospect_id", "draft_year", "pick", "in_prereg_population", "y1_min", "y2_min",
            "y3_min", "y1_3_min", "years_in_league", "in_league_y5", "best_season_quality", "quality_stat",
            "quality_small_sample", "seasons_observed", "outcomes_as_of", "y3_expected_log", "y3_expected_min",
            "value_over_slot", "value_over_slot_min"]
    with conn:
        conn.execute(f"DELETE FROM player_outcomes WHERE draft_year IN ({marks})", years)
        conn.executemany(
            f"INSERT INTO player_outcomes ({', '.join(cols)}, built_at) VALUES ({', '.join('?' for _ in cols)}, ?)",
            [(*[r[c] for c in cols], built_at) for r in rows])
    if m0 is not None and m0_path is not None:
        m0_path.write_text(json.dumps(m0, indent=2) + "\n")
    return {"rows": rows, "m0": m0, "latest": latest}


def summary(rows: list[dict], m0: dict | None) -> str:
    y3_zero = sum(1 for r in rows if r["y3_min"] == 0)
    years = sorted(r["years_in_league"] for r in rows)
    median = (years[(len(years) - 1) // 2] + years[len(years) // 2]) / 2 if years else None
    lines = [
        f"Rows built: {len(rows)} ({min(r['draft_year'] for r in rows)}-{max(r['draft_year'] for r in rows)})",
        f"0 Year-3 minutes: {y3_zero}",
        f"Median years_in_league: {median}",
        f"best_season_quality NULL: {sum(1 for r in rows if r['best_season_quality'] is None)}",
        f"In the prereg population (used for M0): {sum(r['in_prereg_population'] for r in rows)}",
    ]
    if m0:
        a = m0["all_classes"]
        lines.append(f"M0 (all dev classes): log(1 + y3_min) = {a['intercept']} + {a['slope']} * log(pick)")
        lines.append("M0 leave-one-class-out slopes: " + ", ".join(
            f"{c}: {v['slope']}" for c, v in m0["leave_one_class_out"].items()))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="first", type=int, default=2012)
    parser.add_argument("--to", dest="last", type=int, default=2021)
    args = parser.parse_args()
    conn = connect(db_path())
    init_schema(conn)
    result = build(conn, range(args.first, args.last + 1))  # no holdout flag from the command line
    print(summary(result["rows"], result["m0"]))
    conn.close()


if __name__ == "__main__":
    main()
