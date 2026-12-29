"""PSI v2, Arm 2: a ridge model fit once on 2012-2021, then frozen (docs/PSI_V2_PREREG.md, sections 5 and 8).

    python -m scoring.psi_v2 --fit      fit on 2012-2021 and write the frozen model (refuses if one exists)

Target: log(1 + Year-3 minutes). Inputs: the 15 pre-registered pre-draft numbers below plus a "no combine"
indicator, each standardized. No draft slot or other market information, ever (core rule).

- Missing inputs -> the 2012-2021 mean (size also sets no_combine = 1).
- Ridge: the intercept isn't penalized. Penalty from PENALTIES by leave-one-class-out cross-validation; ties go to
  the larger penalty.
- Inside cross-validation, the means and standard deviations come from the training classes only, so the left-out
  class never shapes its own prediction. The frozen model uses all ten classes.
- Out-of-fold predictions for 2012-2021 at the chosen penalty are kept for section 6's M1.
- PSI v2 = the model's prediction, shown as a 0-100 percentile against the 2012-2021 prospects' fitted values.

Outcomes are read only through the holdout guard (2022 and 2023 refused).
"""

import argparse
import hashlib
import json
import math
import sqlite3
from datetime import date
from pathlib import Path

import numpy as np

from scoring import outcomes, team_srs
from scoring.build_outcomes import latest_loaded_season
from scoring.inputs import age_on_draft_day, build_inputs

DEV_YEARS = range(2012, 2022)
# Birth dates for players NBA.com lacks (pre-reg addendum, Dec 25, 2026). Arm 2's age input only; v1 and the
# feature ledgers keep reading prospects.birth_date, which this file never changes.
BIRTH_DATES_PATH = Path(__file__).with_name("psi_v2_birth_dates.json")
PENALTIES = (0.1, 1, 10, 100, 1000)
MSE_DIGITS = 6  # cross-validated errors equal to this many decimals count as a tie
MODEL_PATH = Path(__file__).with_name("psi_v2_model.json")
OOF_PATH = Path("data/psi_v2_oof.json")  # per-player, so it stays in data/ (never committed)

# The pre-registered inputs (section 5), in a fixed order.
INPUTS = (
    "age",                    # age on June 25 of the draft year
    "height_in",              # combine height without shoes
    "wingspan_minus_height",  # combine wingspan - height
    "pts_per40", "ts_pct", "usage",
    "three_rate", "ft_pct",   # 3PA per FGA, FT%
    "ast_pct", "stl_pct", "blk_pct", "ast_tov",
    "reb_per40",
    "team_srs", "games_played_share",
)
INDICATORS = ("no_combine",)
COLUMNS = INPUTS + INDICATORS
SIZE_INPUTS = ("height_in", "wingspan_minus_height")


# --- inputs ---------------------------------------------------------------------------------------------------

def _ratio(num, den):
    return num / den if num is not None and den else None


def addendum_birth_dates(path: Path | None = None) -> dict[int, dict]:
    """The addendum's birth dates, by prospect id."""
    return {e["prospect_id"]: e for e in json.loads((path or BIRTH_DATES_PATH).read_text())["players"]}


def open_birth_dates(entries: dict[int, dict]) -> list[str]:
    """Addendum rows still marked for checking. The fit refuses while any are left."""
    return [f"{e['name']}: {e['open_question']}" for e in entries.values() if e.get("open_question")]


def arm2_inputs(conn: sqlite3.Connection, prospect_id: int, srs_by_season: dict | None = None,
                birth_dates: dict[int, dict] | None = None) -> dict | None:
    """The raw Arm 2 inputs for one prospect (None where missing), from the same season row as v1 plus the
    pre-registered fixes. None when the prospect has no college season (outside the population).
    Age: NBA.com's birth date first, else the addendum's, else missing."""
    inp = build_inputs(conn, prospect_id, version="v1.1")
    if inp is None:
        return None
    if birth_dates is None:
        birth_dates = addendum_birth_dates()
    age = inp.age if inp.age_source != "none" else None  # Arm 2: missing age is missing, not 19.5
    if age is None and prospect_id in birth_dates:
        age = age_on_draft_day(birth_dates[prospect_id]["birth_date"], inp.draft_year)
    s = conn.execute(
        """SELECT points, reb, minutes, fga, fg3a, fta, ftm FROM college_player_seasons
           WHERE athlete_id = (SELECT cbbd_athlete_id FROM prospects WHERE id = ?) AND season = ? AND team = ?""",
        (prospect_id, inp.final_season, inp.team)).fetchone()
    c = conn.execute(
        """SELECT height_in, wingspan_in FROM combine WHERE prospect_id = ? AND combine_year <= ?
           ORDER BY combine_year DESC LIMIT 1""", (prospect_id, inp.draft_year)).fetchone()
    height = c["height_in"] if c else None
    wingspan = c["wingspan_in"] if c else None
    if srs_by_season is None:
        srs_by_season = {}
    if inp.final_season not in srs_by_season:
        srs_by_season[inp.final_season] = team_srs.season_srs(conn, inp.final_season)
    no_team_count = any("no team game count" in n for n in inp.notes)
    adv = inp.advanced
    return {
        "prospect_id": prospect_id, "draft_year": inp.draft_year,
        "age": age,
        "height_in": height,
        "wingspan_minus_height": wingspan - height if height is not None and wingspan is not None else None,
        "pts_per40": _ratio(40 * s["points"], s["minutes"]) if s["points"] is not None else None,
        "ts_pct": adv.ts,
        "usage": adv.usg,
        "three_rate": _ratio(s["fg3a"], s["fga"]),
        "ft_pct": _ratio(s["ftm"], s["fta"]),
        "ast_pct": adv.ast_pct, "stl_pct": adv.stl_pct, "blk_pct": adv.blk_pct,
        "ast_tov": adv.ast_tov,
        "reb_per40": _ratio(40 * s["reb"], s["minutes"]) if s["reb"] is not None else None,
        "team_srs": srs_by_season[inp.final_season].get(inp.team),
        "games_played_share": None if no_team_count else inp.games_played_pct,
    }


def load_training(conn: sqlite3.Connection, years=DEV_YEARS, today: date | None = None) -> list[dict]:
    """2012-2021 prereg population with Year-3 minutes, plus y = log(1 + Year-3 minutes). The holdout guard
    runs before any outcome is read."""
    years = list(years)
    latest = outcomes.latest_finished_season(today or date.today(), latest_loaded_season(conn))
    years = outcomes.check_years(years, latest)  # raises on 2022/2023 and unfinished classes
    outside = [y for y in years if y not in DEV_YEARS]
    if outside:
        raise ValueError(f"{outside}: Arm 2 is fit on the 2012-2021 classes only")
    marks = ", ".join("?" for _ in years)
    people = conn.execute(
        f"""SELECT prospect_id, y3_min FROM player_outcomes
            WHERE draft_year IN ({marks}) AND in_prereg_population = 1 AND y3_min IS NOT NULL
            ORDER BY draft_year, pick""", years).fetchall()
    srs: dict = {}
    births = addendum_birth_dates()
    rows = []
    for r in people:
        x = arm2_inputs(conn, r["prospect_id"], srs, births)
        if x is None:
            raise ValueError(f"prospect {r['prospect_id']} is in the prereg population but has no inputs")
        rows.append({**x, "y": math.log1p(r["y3_min"])})
    return rows


# --- pure statistics -------------------------------------------------------------------------------------------

def fit_scaler(rows: list[dict]) -> dict:
    """Mean and standard deviation of each input over these rows (missing values skipped). The no_combine
    indicator is standardized like any column. A constant column gets sd 1."""
    filled = [_with_indicator(r) for r in rows]
    out = {}
    for col in COLUMNS:
        vals = np.array([r[col] for r in filled if r[col] is not None], dtype=float)
        mean = float(vals.mean()) if len(vals) else 0.0
        sd = float(vals.std()) if len(vals) > 1 else 0.0
        out[col] = {"mean": mean, "sd": sd if sd > 0 else 1.0}
    return out


def _with_indicator(row: dict) -> dict:
    return {**row, "no_combine": int(any(row[k] is None for k in SIZE_INPUTS))}


def design(rows: list[dict], scaler: dict) -> np.ndarray:
    """Standardized design matrix; a missing value becomes the mean, i.e. 0 after standardizing."""
    out = np.zeros((len(rows), len(COLUMNS)))
    for i, r in enumerate(_with_indicator(r) for r in rows):
        for j, col in enumerate(COLUMNS):
            v = r[col]
            out[i, j] = 0.0 if v is None else (v - scaler[col]["mean"]) / scaler[col]["sd"]
    return out


def ridge_fit(x: np.ndarray, y: np.ndarray, penalty: float) -> tuple[float, np.ndarray]:
    """Ridge with an unpenalized intercept: center, solve (X'X + penalty I) b = X'y, then intercept = mean(y) - mean(X) b."""
    x_mean, y_mean = x.mean(axis=0), y.mean()
    xc, yc = x - x_mean, y - y_mean
    beta = np.linalg.solve(xc.T @ xc + penalty * np.eye(x.shape[1]), xc.T @ yc)
    return float(y_mean - x_mean @ beta), beta


def loco_cv(rows: list[dict], penalties=PENALTIES) -> dict:
    """Leave-one-class-out: for each class, scale and fit on the other classes, predict the class.
    Returns {penalty: {"mse": .., "oof": [prediction per row]}}."""
    y = np.array([r["y"] for r in rows])
    classes = np.array([r["draft_year"] for r in rows])
    out = {}
    for lam in penalties:
        oof = np.empty(len(rows))
        for c in np.unique(classes):
            train = [r for r, k in zip(rows, classes) if k != c]
            test = [r for r, k in zip(rows, classes) if k == c]
            scaler = fit_scaler(train)
            b0, beta = ridge_fit(design(train, scaler), y[classes != c], lam)
            oof[classes == c] = b0 + design(test, scaler) @ beta
        out[lam] = {"mse": float(np.mean((oof - y) ** 2)), "oof": oof.tolist()}
    return out


def choose_penalty(cv: dict) -> float:
    """Smallest cross-validated error; a tie (equal to MSE_DIGITS decimals) goes to the larger penalty."""
    best = min(round(v["mse"], MSE_DIGITS) for v in cv.values())
    return max(lam for lam, v in cv.items() if round(v["mse"], MSE_DIGITS) == best)


def percentile(value: float, reference: list[float]) -> float:
    """0-100: share of the reference (2012-2021 fitted values) at or below this value."""
    ref = np.sort(np.asarray(reference))
    return float(100 * np.searchsorted(ref, value, side="right") / len(ref))


# --- the frozen model ------------------------------------------------------------------------------------------

def fit_model(rows: list[dict], fitted_on: str, outcomes_as_of: str) -> tuple[dict, dict]:
    """Choose the penalty, fit on all rows, and return (model, out-of-fold predictions by prospect)."""
    cv = loco_cv(rows)
    lam = choose_penalty(cv)
    scaler = fit_scaler(rows)
    x = design(rows, scaler)
    b0, beta = ridge_fit(x, np.array([r["y"] for r in rows]), lam)
    fitted = (b0 + x @ beta).tolist()
    oof = {r["prospect_id"]: p for r, p in zip(rows, cv[lam]["oof"])}
    model = {
        "model": "ridge: log(1 + y3_min) ~ standardized pre-draft inputs (docs/PSI_V2_PREREG.md, section 5)",
        "fit_on": "2012-2021, prereg population", "players": len(rows), "fitted": fitted_on,
        "outcomes_as_of": outcomes_as_of, "columns": list(COLUMNS),
        "cv_mse": {str(k): round(v["mse"], MSE_DIGITS) for k, v in cv.items()}, "penalty": lam,
        "scaler": scaler, "intercept": b0, "coefficients": dict(zip(COLUMNS, beta.tolist())),
        "percentile_reference": sorted(fitted),
        "oof_sha256": oof_hash(oof),
    }
    return model, oof


def oof_hash(oof: dict) -> str:
    text = json.dumps({str(k): round(v, 10) for k, v in sorted(oof.items())}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def predict(model: dict, row: dict) -> dict:
    """Frozen-model prediction and PSI v2 percentile for one prospect's raw inputs."""
    x = design([row], model["scaler"])[0]
    pred = model["intercept"] + float(x @ np.array([model["coefficients"][c] for c in model["columns"]]))
    return {"prediction": pred, "psi_v2": percentile(pred, model["percentile_reference"])}


def write_model(model: dict, oof: dict, model_path: Path = MODEL_PATH, oof_path: Path = OOF_PATH) -> None:
    if model_path.exists():
        raise SystemExit(f"{model_path} exists: Arm 2 is fit once and frozen. Refitting needs a dated addendum.")
    model_path.write_text(json.dumps(model, indent=2) + "\n")
    oof_path.parent.mkdir(parents=True, exist_ok=True)
    oof_path.write_text(json.dumps({str(k): v for k, v in oof.items()}, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fit", action="store_true", help="fit on 2012-2021 and write the frozen model")
    args = parser.parse_args()
    if not args.fit:
        parser.error("nothing to do: pass --fit")
    if MODEL_PATH.exists():
        raise SystemExit(f"{MODEL_PATH} exists: Arm 2 is fit once and frozen.")
    unsettled = open_birth_dates(addendum_birth_dates())
    if unsettled:
        raise SystemExit("settle these addendum birth dates before the fit: " + "; ".join(unsettled))
    from app.db import connect, db_path
    conn = connect(db_path())
    today = date.today()
    rows = load_training(conn, today=today)
    latest = outcomes.latest_finished_season(today, latest_loaded_season(conn))
    model, oof = fit_model(rows, today.isoformat(), outcomes.season_id(latest))
    write_model(model, oof)
    conn.close()
    print(f"penalty {model['penalty']}; CV MSE {model['cv_mse']}; {model['players']} players")
    print(json.dumps({k: round(v, 4) for k, v in model["coefficients"].items()}, indent=2))


if __name__ == "__main__":
    main()
