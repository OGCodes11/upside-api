"""How each drafted player's NBA career turned out: pure functions, no database.

Season rows in -> one outcome row out (`outcome_row`); picks + Year-3 minutes in -> M0 fit (`fit_m0`,
`loco_m0`). The database side is scoring/build_outcomes.py. Definitions are logged in docs/PROJECT_LOG.md
(Dec 17, 2026) and follow docs/PSI_V2_PREREG.md.

Holdout rule: the 2022 and 2023 classes are the PSI v2 holdout. `check_years` refuses them unless
holdout_run=True, which is only for the frozen v2 run. Classes whose Year-3 season isn't finished are
refused always.
"""
import math
from datetime import date

import numpy as np

HOLDOUT_YEARS = frozenset({2022, 2023})
QUALITY_MIN_MINUTES = 500  # a season counts for best_season_quality only with this many minutes
QUALITY_STAT = "plus_minus_per36"  # PIE, net rating and BPM aren't in the database (Dec 17, 2026)


def season_id(start_year: int) -> str:
    """2024 -> '2024-25'."""
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def latest_finished_season(today: date, latest_loaded: int) -> int:
    """Start year of the latest finished NBA season: one that started in year Y is over by July 1 of Y+1.
    Never later than the latest season in the database."""
    finished = today.year - 1 if (today.month, today.day) >= (7, 1) else today.year - 2
    return min(finished, latest_loaded)


def check_years(years, latest_finished: int, holdout_run: bool = False) -> list[int]:
    """Raise before anything is read if a class may not be built. Returns the years sorted."""
    years = sorted(set(years))
    held = [y for y in years if y in HOLDOUT_YEARS]
    if held and not holdout_run:
        raise ValueError(f"{held} are the PSI v2 holdout (docs/PSI_V2_PREREG.md): their outcomes are not "
                         "computed before the frozen v2 run. Pass holdout_run=True only for that run.")
    incomplete = [y for y in years if y + 2 > latest_finished]
    if incomplete:
        raise ValueError(f"{incomplete}: Year-3 season not finished (latest finished: {season_id(latest_finished)}).")
    return years


def outcome_row(draft_year: int, pick: int, seasons: list[dict], latest_finished: int) -> dict:
    """One player's outcome from his NBA season rows.

    seasons: dicts with start_year, gp, min (minutes per game) and plus_minus (per game). A season may have
    more than one row (a trade split by team); rows are summed, so minutes always add up across teams.
    Seasons before the draft or after `latest_finished` are ignored.
    """
    totals: dict[int, dict] = {}
    for s in seasons:
        y = s["start_year"]
        if y < draft_year or y > latest_finished:
            continue
        gp = s.get("gp") or 0
        mpg = s.get("min") or 0.0
        t = totals.setdefault(y, {"gp": 0, "min": 0.0, "pm": 0.0, "pm_known": True})
        t["gp"] += gp
        t["min"] += gp * mpg
        if s.get("plus_minus") is None:
            t["pm_known"] = False
        else:
            t["pm"] += gp * s["plus_minus"]

    def minutes(k: int) -> float | None:  # Year k = season draft_year + k - 1
        y = draft_year + k - 1
        if y > latest_finished:
            return None  # not finished: unknown, not 0
        return round(totals[y]["min"], 1) if y in totals else 0.0

    y1, y2, y3 = minutes(1), minutes(2), minutes(3)
    y5_season = draft_year + 4
    quality = [t["pm"] * 36 / t["min"] for t in totals.values()
               if t["min"] >= QUALITY_MIN_MINUTES and t["pm_known"]]
    return {
        "draft_year": draft_year,
        "pick": pick,
        "y1_min": y1, "y2_min": y2, "y3_min": y3,
        "y1_3_min": None if None in (y1, y2, y3) else round(y1 + y2 + y3, 1),
        "years_in_league": sum(1 for t in totals.values() if t["gp"] >= 1),
        "in_league_y5": None if y5_season > latest_finished else int(totals.get(y5_season, {}).get("gp", 0) >= 1),
        "best_season_quality": round(max(quality), 2) if quality else None,
        "quality_stat": QUALITY_STAT,
        "quality_small_sample": int(not any(t["min"] >= QUALITY_MIN_MINUTES for t in totals.values())),
        "seasons_observed": max(0, latest_finished - draft_year + 1),
        "outcomes_as_of": season_id(latest_finished),
    }


def fit_m0(picks, y3_minutes) -> tuple[float, float]:
    """M0 from the prereg: least squares of log(1 + Year-3 minutes) on log(pick). Returns (intercept, slope)."""
    x = np.log(np.asarray(picks, dtype=float))
    y = np.log1p(np.asarray(y3_minutes, dtype=float))
    slope, intercept = np.polyfit(x, y, 1)
    return float(intercept), float(slope)


def predict_m0(coef: tuple[float, float], pick: int) -> float:
    """M0's prediction on the log(1 + minutes) scale."""
    return coef[0] + coef[1] * math.log(pick)


def loco_m0(rows: list[dict]) -> tuple[dict[int, float], dict[int, tuple[float, float]]]:
    """Leave-one-class-out M0: each class is predicted by a fit on every other class.

    rows: dicts with draft_year, pick, y3_min. Returns (prediction for each row index, coefficients per
    held-out class). Needs at least two classes.
    """
    classes = sorted({r["draft_year"] for r in rows})
    if len(classes) < 2:
        raise ValueError("leave-one-class-out needs at least two draft classes")
    preds, coefs = {}, {}
    for c in classes:
        train = [r for r in rows if r["draft_year"] != c]
        coef = fit_m0([r["pick"] for r in train], [r["y3_min"] for r in train])
        coefs[c] = coef
        for i, r in enumerate(rows):
            if r["draft_year"] == c:
                preds[i] = predict_m0(coef, r["pick"])
    return preds, coefs
