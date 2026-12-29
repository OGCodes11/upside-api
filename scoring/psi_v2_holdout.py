"""PSI v2 holdout run: both frozen arms on the 2022 and 2023 classes, once (docs/PSI_V2_PREREG.md, section 6).

    python -m scoring.psi_v2_holdout --check   holdout inputs only, no outcomes: counts and missing inputs
    python -m scoring.psi_v2_holdout --run     the one run: writes docs/PSI_V2_RESULT.md (refuses if it exists)

Judged per arm: Delta = Spearman(M1, Year-3 minutes) - Spearman(M0, Year-3 minutes) on the holdout, with a 95%
interval from 2,000 paired bootstrap resamples of holdout players (seed 2027). "Adds information" only if the
interval's lower end is above 0.

- M0 = log(pick), the frozen fit in scoring/m0_coefficients.json (checked against a refit before use).
- M1 = log(pick) + PSI (standardized), fit here on 2012-2021. Arm 1's PSI is v1.1 as is; Arm 2's is its
  out-of-fold prediction (data/psi_v2_oof.json, checked against the hash in the frozen model).
- PSI is standardized with its own 2012-2021 mean and sd, and the holdout uses those same numbers.
- Every holdout PSI is built before any holdout outcome is read. Holdout outcomes are computed in memory with
  holdout_run=True and never written to player_outcomes; per-player rows go to data/ (never committed).
"""

import argparse
import hashlib
import json
import math
import sqlite3
import subprocess
from datetime import date
from pathlib import Path

import numpy as np

from scoring import outcomes, psi_v2
from scoring.build_outcomes import IN_POPULATION_SQL, M0_PATH, latest_loaded_season
from scoring.feature_eval import POWER_CONFERENCES, spearman
from scoring.inputs import build_inputs
from scoring.score_prospect import score_prospect

HOLDOUT = (2022, 2023)
ARMS = ("arm1", "arm2")
ARM_LABELS = {"arm1": "Arm 1 (PSI v1.1)", "arm2": "Arm 2 (PSI v2, ridge)"}
BOOTSTRAPS = 2000
SEED = 2027
PICK_BANDS = ((1, 14), (15, 30), (31, 60))
SMALL_N = 20  # a pick band or conference group under this many players is flagged as a small sample
ADDS = "Adds information"
NO_EVIDENCE = "No evidence PSI adds to draft slot"  # the pre-reg's words
RESULT_PATH = Path("docs/PSI_V2_RESULT.md")
PLAYERS_PATH = Path("data/psi_v2_holdout_players.json")  # names and outcomes: stays in data/


# --- database: PSI first, outcomes after ------------------------------------------------------------------------

def holdout_population(conn: sqlite3.Connection, years=HOLDOUT) -> list[dict]:
    """Drafted, NBA-linked picks in the prereg population (the same rule as build_outcomes). No outcome read."""
    marks = ", ".join("?" for _ in years)
    return [dict(r) for r in conn.execute(
        f"""SELECT p.id AS prospect_id, p.nba_person_id, p.name, p.draft_year, p.draft_pick AS pick
            FROM prospects p WHERE p.draft_year IN ({marks}) AND p.draft_pick IS NOT NULL
              AND p.nba_person_id IS NOT NULL AND {IN_POPULATION_SQL}
            ORDER BY p.draft_year, p.draft_pick""", list(years))]


def score_both_arms(conn: sqlite3.Connection, people: list[dict], model: dict) -> list[dict]:
    """Arm 1 (v1.1 PSI) and Arm 2 (frozen-model prediction) for each player, plus the counts section 6 asks for."""
    srs: dict = {}
    births = psi_v2.addendum_birth_dates()
    out = []
    for p in people:
        inp = build_inputs(conn, p["prospect_id"], version="v1.1")
        if inp is None:
            raise ValueError(f"prospect {p['prospect_id']} is in the population but has no inputs")
        arm2 = psi_v2.predict(model, psi_v2.arm2_inputs(conn, p["prospect_id"], srs, births))
        out.append({**p, "psi": {"arm1": score_prospect(inp).psi, "arm2": arm2["prediction"]},
                    "psi_v2_percentile": arm2["psi_v2"], "conference": inp.conference,
                    "missing_box_flag": int(inp.missing_box_flag), "age_source": inp.age_source})
    return out


def holdout_outcomes(conn: sqlite3.Connection, people: list[dict], today: date) -> dict[int, dict]:
    """The holdout's outcomes, in memory only. The only call in the project with holdout_run=True."""
    latest = outcomes.latest_finished_season(today, latest_loaded_season(conn))
    outcomes.check_years(sorted({p["draft_year"] for p in people}), latest, holdout_run=True)
    result = {}
    for p in people:
        seasons = [{"start_year": int(r["season_id"][:4]), "gp": r["gp"], "min": r["min"],
                    "plus_minus": r["plus_minus"]}
                   for r in conn.execute("SELECT season_id, gp, min, plus_minus FROM player_season_stats"
                                         " WHERE player_id = ?", (p["nba_person_id"],))]
        result[p["prospect_id"]] = outcomes.outcome_row(p["draft_year"], p["pick"], seasons, latest)
    return result


def dev_rows(conn: sqlite3.Connection, oof: dict[str, float], today: date) -> list[dict]:
    """2012-2021: Arm 1 PSI (v1.1) and Arm 2's out-of-fold prediction, with outcomes from player_outcomes."""
    latest = outcomes.latest_finished_season(today, latest_loaded_season(conn))
    outcomes.check_years(list(psi_v2.DEV_YEARS), latest)
    rows = []
    for r in conn.execute(
            """SELECT prospect_id, draft_year, pick, y3_min, y1_3_min, years_in_league FROM player_outcomes
               WHERE draft_year BETWEEN 2012 AND 2021 AND in_prereg_population = 1 AND y3_min IS NOT NULL
               ORDER BY draft_year, pick""").fetchall():
        inp = build_inputs(conn, r["prospect_id"], version="v1.1")
        rows.append({**dict(r), "conference": inp.conference,
                     "psi": {"arm1": score_prospect(inp).psi, "arm2": oof[str(r["prospect_id"])]}})
    return rows


# --- pure statistics --------------------------------------------------------------------------------------------

def fit_m1(log_pick, psi_z, y) -> tuple[float, float, float]:
    """M1: least squares of log(1 + Year-3 minutes) on log(pick) and standardized PSI. (intercept, b_pick, b_psi)."""
    x = np.column_stack([np.ones(len(y)), log_pick, psi_z])
    coef, *_ = np.linalg.lstsq(x, np.asarray(y, dtype=float), rcond=None)
    return float(coef[0]), float(coef[1]), float(coef[2])


def standardizer(values) -> tuple[float, float]:
    v = np.asarray(values, dtype=float)
    return float(v.mean()), float(v.std())


def delta(y, m0, m1) -> float:
    return spearman(m1, y) - spearman(m0, y)


def resample_indices(n: int, reps: int = BOOTSTRAPS, seed: int = SEED) -> np.ndarray:
    """One set of resamples, shared by M0 and M1 (paired) and by both arms."""
    return np.random.default_rng(seed).integers(0, n, size=(reps, n))


def bootstrap_interval(y, m0, m1, idx: np.ndarray) -> tuple[float, float]:
    y, m0, m1 = (np.asarray(a, dtype=float) for a in (y, m0, m1))
    deltas = np.array([delta(y[i], m0[i], m1[i]) for i in idx])
    deltas = deltas[~np.isnan(deltas)]
    return float(np.percentile(deltas, 2.5)), float(np.percentile(deltas, 97.5))


def verdict(low: float) -> str:
    return ADDS if low > 0 else NO_EVIDENCE


def partial_spearman(x, y, z) -> float:
    """Spearman of x with y holding z fixed: the partial correlation formula on Spearman correlations."""
    rxy, rxz, ryz = spearman(x, y), spearman(x, z), spearman(y, z)
    den = math.sqrt((1 - rxz ** 2) * (1 - ryz ** 2))
    return (rxy - rxz * ryz) / den if den > 0 else float("nan")


def quintile_groups(values) -> list[np.ndarray]:
    """Five groups by rank (ties broken by order, lowest first), sizes as equal as possible."""
    order = np.argsort(np.asarray(values, dtype=float), kind="stable")
    return np.array_split(order, 5)


def evaluate(rows: list[dict], m0: tuple[float, float], m1: dict, scale: dict, idx: np.ndarray | None) -> dict:
    """Every section 6 number for one set of rows (holdout, or 2012-2021 labeled in-sample).

    rows need pick, y3_min, y1_3_min, years_in_league, conference and psi[arm]."""
    pick = np.array([r["pick"] for r in rows], dtype=float)
    log_pick = np.log(pick)
    y3 = np.array([r["y3_min"] for r in rows], dtype=float)
    y13 = np.array([np.nan if r["y1_3_min"] is None else r["y1_3_min"] for r in rows], dtype=float)
    years = np.array([r["years_in_league"] for r in rows], dtype=float)
    m0_pred = m0[0] + m0[1] * log_pick
    resid = np.log1p(y3) - m0_pred
    power = np.array([r["conference"] in POWER_CONFERENCES for r in rows])
    out = {"n": len(rows), "slot_rho": spearman(-pick, y3), "m0_rho": spearman(m0_pred, y3),
           "slot_rho_y1_3": spearman(-pick, y13), "slot_rho_years": spearman(-pick, years),
           "conference": {}, "arms": {}}
    for name, mask in (("power", power), ("other", ~power)):
        out["conference"][name] = {"n": int(mask.sum()), "mean_resid": float(resid[mask].mean()) if mask.any() else None,
                                   "small_sample": int(mask.sum()) < SMALL_N}
    for arm in ARMS:
        psi = np.array([r["psi"][arm] for r in rows], dtype=float)
        z = (psi - scale[arm][0]) / scale[arm][1]
        b = m1[arm]
        m1_pred = b[0] + b[1] * log_pick + b[2] * z
        d = delta(y3, m0_pred, m1_pred)
        a = {"m1_rho": spearman(m1_pred, y3), "delta": d,
             "psi_rho": spearman(psi, y3), "partial": partial_spearman(psi, y3, log_pick),
             "psi_rho_y1_3": spearman(psi, y13), "partial_y1_3": partial_spearman(psi, y13, log_pick),
             "years_rho": spearman(psi, years), "years_partial": partial_spearman(psi, years, log_pick),
             "bands": [], "quintiles": [], "conference_rho": {}}
        if idx is not None:
            low, high = bootstrap_interval(y3, m0_pred, m1_pred, idx)
            a.update(low=low, high=high, verdict=verdict(low))
        for lo, hi in PICK_BANDS:
            m = (pick >= lo) & (pick <= hi)
            a["bands"].append({"band": f"{lo}-{hi}", "n": int(m.sum()), "rho": spearman(psi[m], y3[m]),
                               "small_sample": int(m.sum()) < SMALL_N})
        vos = y3 - np.expm1(m0_pred)  # value over slot in minutes
        for q, g in enumerate(quintile_groups(psi), start=1):
            a["quintiles"].append({"quintile": q, "n": len(g), "avg_pick": float(pick[g].mean()),
                                   "avg_vos_min": float(vos[g].mean()), "avg_y3_min": float(y3[g].mean())})
        for name, mask in (("power", power), ("other", ~power)):
            a["conference_rho"][name] = spearman(psi[mask], resid[mask])
        out["arms"][arm] = a
    return out


# --- the report -------------------------------------------------------------------------------------------------

def _f(v, digits=3) -> str:
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:+.{digits}f}"


def render(holdout: dict, dev: dict, meta: dict) -> str:
    h = holdout
    lines = [
        "# PSI v2 — holdout result",
        "",
        f"**Run once on {meta['run_date']}** under `docs/PSI_V2_PREREG.md` (section 6), with the frozen Arm 2 model",
        f"(`scoring/psi_v2_model.json`, SHA-256 `{meta['model_sha256'][:16]}…`) and M0 from "
        f"`scoring/m0_coefficients.json`. Outcomes as of {meta['outcomes_as_of']}.",
        "",
        f"**Holdout:** the 2022 and 2023 classes, {h['n']} players ({meta['by_class']}). "
        "Outcome: Year-3 regular-season NBA minutes.",
        "",
        "## The test",
        "",
        "Δ = Spearman(M1, minutes) − Spearman(M0, minutes). M0 = log(pick); M1 = log(pick) + PSI (standardized).",
        f"95% interval from {BOOTSTRAPS:,} paired bootstrap resamples of holdout players (seed {SEED}). "
        "\"Adds information\" only if the lower end is above 0.",
        "",
        "| Arm | M0 ρ | M1 ρ | Δ | 95% interval | Result |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for arm in ARMS:
        a = h["arms"][arm]
        lines.append(f"| {ARM_LABELS[arm]} | {h['m0_rho']:.3f} | {a['m1_rho']:.3f} | {_f(a['delta'])} "
                     f"| {_f(a['low'])} to {_f(a['high'])} | **{a['verdict']}** |")
    lines += ["", "M1 weights, fit on 2012–2021 (log-minutes per 1 sd of PSI): "
              + "; ".join(f"{ARM_LABELS[a]} {meta['m1'][a][2]:+.3f}" for a in ARMS) + ".", "",
              "## Also reported (not used to judge)", "", "### Holdout", ""]
    lines += _secondary(h)
    lines += ["", "### 2012–2021 (in-sample: M1 was fit here, and these classes were seen)", "",
              f"Players: {dev['n']}. Arm 2 uses out-of-fold predictions. Δ (in-sample): "
              + "; ".join(f"{ARM_LABELS[a]} {_f(dev['arms'][a]['delta'])}" for a in ARMS) + ".", ""]
    lines += _secondary(dev)
    lines += ["", "## Counts", "",
              f"- Holdout players with `missing_box_flag`: {meta['missing_box']}",
              f"- Holdout players with `age_source = none` (no NBA.com birth date): {meta['age_none']}",
              "", "## Limits (stated in the pre-reg before the run)", "",
              f"- {h['n']} holdout players is small. A real but modest gain (Δ around 0.05) would likely not clear the",
              "  bar, so a null result is weak evidence that PSI adds nothing, not proof.",
              "- The 2024, 2025 and 2027 classes add evidence later with the same frozen models, no refit.",
              "- Draft slot already holds film, interviews and medicals.", ""]
    return "\n".join(lines)


def _secondary(s: dict) -> list[str]:
    lines = ["| Measure | Draft slot | " + " | ".join(ARM_LABELS[a] for a in ARMS) + " |",
             "| --- | --- | --- | --- |",
             f"| Spearman with Year-3 minutes | {s['slot_rho']:.3f} | "
             + " | ".join(f"{s['arms'][a]['psi_rho']:.3f}" for a in ARMS) + " |",
             "| Partial Spearman, holding log(pick) fixed | — | "
             + " | ".join(_f(s['arms'][a]['partial']) for a in ARMS) + " |",
             f"| Spearman with Years 1–3 minutes | {s['slot_rho_y1_3']:.3f} | "
             + " | ".join(f"{s['arms'][a]['psi_rho_y1_3']:.3f}" for a in ARMS) + " |",
             "| Partial, Years 1–3 minutes | — | " + " | ".join(_f(s['arms'][a]['partial_y1_3']) for a in ARMS) + " |",
             f"| Spearman with years in the NBA | {s['slot_rho_years']:.3f} | "
             + " | ".join(f"{s['arms'][a]['years_rho']:.3f}" for a in ARMS) + " |",
             "| Partial, years in the NBA | — | " + " | ".join(_f(s['arms'][a]['years_partial']) for a in ARMS) + " |",
             "", "Spearman of PSI with Year-3 minutes inside pick bands:", "",
             "| Picks | Players | " + " | ".join(ARM_LABELS[a] for a in ARMS) + " |", "| --- | --- | --- | --- |"]
    for i, band in enumerate(s["arms"]["arm1"]["bands"]):
        flag = " (small sample)" if band["small_sample"] else ""
        lines.append(f"| {band['band']} | {band['n']}{flag} | "
                     + " | ".join(_f(s['arms'][a]['bands'][i]['rho']) for a in ARMS) + " |")
    lines += ["", "Mid-major audit: residuals vs M0 (log(1 + minutes) minus M0's prediction), by final conference "
              "(power = P5 plus the Big East):", "",
              "| Group | Players | Mean residual | " + " | ".join(f"{ARM_LABELS[a]}: ρ(PSI, residual)" for a in ARMS)
              + " |", "| --- | --- | --- | --- | --- |"]
    for g in ("power", "other"):
        c = s["conference"][g]
        flag = " (small sample)" if c["small_sample"] else ""
        lines.append(f"| {g} | {c['n']}{flag} | {_f(c['mean_resid'])} | "
                     + " | ".join(_f(s['arms'][a]['conference_rho'][g]) for a in ARMS) + " |")
    for a in ARMS:
        lines += ["", f"Value over slot by PSI quintile, {ARM_LABELS[a]} (Year-3 minutes minus M0's prediction):", "",
                  "| Quintile | Players | Avg pick | Avg Year-3 minutes | Avg value over slot (min) |",
                  "| --- | --- | --- | --- | --- |"]
        for q in s["arms"][a]["quintiles"]:
            label = {1: "1 (lowest)", 5: "5 (highest)"}.get(q["quintile"], str(q["quintile"]))
            lines.append(f"| {label} | {q['n']} | {q['avg_pick']:.1f} | {q['avg_y3_min']:.0f} | {q['avg_vos_min']:+.0f} |")
    return lines


# --- the run ----------------------------------------------------------------------------------------------------

def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_frozen(model: dict, oof: dict[str, float], m0_file: dict, dev: list[dict]) -> tuple[float, float]:
    """Refuse unless the OOF file matches the model's hash and M0 refits to the stored coefficients."""
    if psi_v2.oof_hash({int(k): v for k, v in oof.items()}) != model["oof_sha256"]:
        raise SystemExit("data/psi_v2_oof.json doesn't match the frozen model's hash")
    a, b = outcomes.fit_m0([r["pick"] for r in dev], [r["y3_min"] for r in dev])
    stored = m0_file["all_classes"]
    if (round(a, 4), round(b, 4)) != (stored["intercept"], stored["slope"]):
        raise SystemExit(f"M0 refit ({a:.4f}, {b:.4f}) doesn't match scoring/m0_coefficients.json")
    return stored["intercept"], stored["slope"]


def fit_arms(dev: list[dict]) -> tuple[dict, dict]:
    """Per arm: the 2012-2021 PSI mean and sd, and M1 fit on 2012-2021."""
    scale, m1 = {}, {}
    log_pick = np.log([r["pick"] for r in dev])
    y = np.log1p([r["y3_min"] for r in dev])
    for arm in ARMS:
        psi = np.array([r["psi"][arm] for r in dev])
        scale[arm] = standardizer(psi)
        m1[arm] = fit_m1(log_pick, (psi - scale[arm][0]) / scale[arm][1], y)
    return scale, m1


def committed_unchanged(path: Path) -> bool:
    out = subprocess.run(["git", "status", "--porcelain", "--", str(path)], capture_output=True, text=True)
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", str(path)], capture_output=True)
    return out.returncode == 0 and out.stdout.strip() == "" and tracked.returncode == 0


def run(conn: sqlite3.Connection, today: date, result_path: Path = RESULT_PATH,
        players_path: Path = PLAYERS_PATH) -> dict:
    if result_path.exists():
        raise SystemExit(f"{result_path} exists: the holdout is run once. Anything more needs a dated addendum.")
    model = json.loads(psi_v2.MODEL_PATH.read_text())
    oof = json.loads(psi_v2.OOF_PATH.read_text())
    m0_file = json.loads(M0_PATH.read_text())

    people = holdout_population(conn)
    scored = score_both_arms(conn, people, model)  # every holdout PSI exists before any outcome is read
    dev = dev_rows(conn, oof, today)
    m0 = check_frozen(model, oof, m0_file, dev)
    scale, m1 = fit_arms(dev)

    result = holdout_outcomes(conn, scored, today)
    holdout = [{**p, **{k: result[p["prospect_id"]][k] for k in ("y3_min", "y1_3_min", "years_in_league")}}
               for p in scored]
    h = evaluate(holdout, m0, m1, scale, resample_indices(len(holdout)))
    d = evaluate(dev, m0, m1, scale, None)
    meta = {"run_date": today.isoformat(), "model_sha256": file_sha256(psi_v2.MODEL_PATH),
            "outcomes_as_of": outcomes.season_id(outcomes.latest_finished_season(today, latest_loaded_season(conn))),
            "by_class": ", ".join(f"{y}: {sum(1 for p in holdout if p['draft_year'] == y)}" for y in HOLDOUT),
            "missing_box": sum(p["missing_box_flag"] for p in holdout),
            "age_none": sum(p["age_source"] == "none" for p in holdout), "m1": m1}
    result_path.write_text(render(h, d, meta))
    players_path.parent.mkdir(parents=True, exist_ok=True)
    players_path.write_text(json.dumps(holdout, indent=2) + "\n")
    return {"holdout": h, "dev": d, "meta": meta}


def check(conn: sqlite3.Connection) -> str:
    """Holdout inputs only: who is in, and what is missing. Reads no outcome."""
    model = json.loads(psi_v2.MODEL_PATH.read_text())
    scored = score_both_arms(conn, holdout_population(conn), model)
    lines = [f"holdout players: {len(scored)} ("
             + ", ".join(f"{y}: {sum(1 for p in scored if p['draft_year'] == y)}" for y in HOLDOUT) + ")",
             f"missing_box_flag: {sum(p['missing_box_flag'] for p in scored)}",
             f"age_source none: {sum(p['age_source'] == 'none' for p in scored)}",
             f"power conference: {sum(p['conference'] in POWER_CONFERENCES for p in scored)}"]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="holdout inputs only, no outcomes")
    group.add_argument("--run", action="store_true", help="the one holdout run")
    args = parser.parse_args()
    if args.run and RESULT_PATH.exists():
        raise SystemExit(f"{RESULT_PATH} exists: the holdout is run once.")
    for path in (psi_v2.MODEL_PATH, Path(__file__)):  # the frozen model and this code, as committed
        if args.run and not committed_unchanged(path):
            raise SystemExit(f"{path.name} must be committed and unchanged before the holdout run")
    from app.db import connect, db_path
    conn = connect(db_path())
    if args.check:
        print(check(conn))
    else:
        out = run(conn, date.today())
        for arm in ARMS:
            a = out["holdout"]["arms"][arm]
            print(f"{ARM_LABELS[arm]}: delta {a['delta']:+.3f} [{a['low']:+.3f}, {a['high']:+.3f}] -> {a['verdict']}")
    conn.close()


if __name__ == "__main__":
    main()
