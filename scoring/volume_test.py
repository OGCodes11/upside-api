"""The pre-registered scoring-volume test on the 2010-2011 classes (docs/VOLUME_PREREG.md, commit 7e9fde8).

Run from the project root, once:  python -m scoring.volume_test

Everything here follows the pre-registration; nothing in it is a choice made after seeing a result.
- Population: 2010 and 2011 draft picks in the prereg population (linked D1 career with a pre-draft season).
- Outcome: value over slot = log(1 + Year-3 minutes) minus the FROZEN M0 (scoring/m0_coefficients.json,
  `all_classes`, fit on 2012-2021). M0 is never refit here.
- Feature: volume_per40 = mean of three career per-40 rates (points, FGA, FTA), each standardized with the
  constants fixed in the pre-reg (dev means and SDs).
- Test: Spearman, one-sided for rho < 0, 10,000 permutations within each draft class (seed 2027).
  Pass: p <= 0.05 and rho < 0. Not part of the exploratory BH ledger.
- Also reported (not deciding): a 95% bootstrap interval (2,000 resamples, seed 2027), rho per class, rho for
  power vs other conference players, and each component rate's rho.

The result is written to docs/VOLUME_RESULT.md. A second run refuses unless a reason is given (a code fix),
and that reason goes into the file, so a rerun is always on record.
"""
import argparse
import json
import math
from datetime import date
from pathlib import Path

import numpy as np

from scoring import outcomes
from scoring.feature_eval import POWER_CONFERENCES, spearman
from scoring.features.free_throws import seasons_by_prospect

CONFIRM_YEARS = (2010, 2011)
CONSTANTS = {  # fixed in docs/VOLUME_PREREG.md section 3: dev means and SDs (ddof 1), 486 players
    "pts": (18.154, 3.446),
    "fga": (13.374, 2.524),
    "fta": (5.300, 1.805),
}
SMALL_CAREER_MIN = 500
N_PERM = 10_000
N_BOOT = 2_000
SEED = 2027
ALPHA = 0.05
M0_PATH = Path(__file__).with_name("m0_coefficients.json")
RESULT_PATH = Path("docs/VOLUME_RESULT.md")
STATS = ("minutes", "points", "fga", "fta")


# --- guard ---

def check_confirm_years(years, latest_finished: int) -> list[int]:
    """Only the two confirmation classes. The holdout guard from scoring/outcomes.py still runs."""
    years = outcomes.check_years(years, latest_finished)  # refuses 2022/2023 and unfinished classes
    other = [y for y in years if y not in CONFIRM_YEARS]
    if other:
        raise ValueError(f"{other}: the volume test uses the 2010 and 2011 classes only (docs/VOLUME_PREREG.md)")
    return years


# --- pure pieces ---

def frozen_m0(path: Path = M0_PATH) -> tuple[float, float]:
    """(intercept, slope) of the stored all-classes M0. Read, never refit."""
    m0 = json.loads(Path(path).read_text())
    if m0.get("fit_on") != "2012-2021, prereg population":
        raise ValueError(f"M0 file isn't the 2012-2021 fit the pre-reg names: {m0.get('fit_on')!r}")
    return m0["all_classes"]["intercept"], m0["all_classes"]["slope"]


def value_over_slot(y3_min: float, pick: int, intercept: float, slope: float) -> float:
    return math.log1p(y3_min) - (intercept + slope * math.log(pick))


def career_rates(records: list[dict]) -> dict[int, dict]:
    """{prospect_id: {"minutes", "pts40", "fga40", "fta40"}} from pre-draft season totals."""
    out = {}
    for pid, p in seasons_by_prospect(records, STATS).items():
        c = {s: sum(v[s] for v in p["seasons"].values()) for s in STATS}
        if c["minutes"] <= 0:
            continue
        out[pid] = {"minutes": c["minutes"], "pts40": 40 * c["points"] / c["minutes"],
                    "fga40": 40 * c["fga"] / c["minutes"], "fta40": 40 * c["fta"] / c["minutes"]}
    return out


def volume_per40(rates: dict) -> float:
    z = [(rates[k] - CONSTANTS[c][0]) / CONSTANTS[c][1]
         for k, c in (("pts40", "pts"), ("fga40", "fga"), ("fta40", "fta"))]
    return sum(z) / 3


def permutation_p_one_sided(x, y, classes, n_perm: int = N_PERM, seed: int = SEED) -> tuple[float, float]:
    """(observed rho, p) for H1: rho < 0. x is shuffled within each class."""
    x, y, classes = np.asarray(x, float), np.asarray(y, float), np.asarray(classes)
    observed = spearman(x, y)
    rng = np.random.default_rng(seed)
    groups = [np.flatnonzero(classes == c) for c in np.unique(classes)]
    hits = 0
    for _ in range(n_perm):
        xs = x.copy()
        for g in groups:
            xs[g] = x[rng.permutation(g)]
        hits += spearman(xs, y) <= observed
    return observed, (hits + 1) / (n_perm + 1)


def bootstrap_interval(x, y, n_boot: int = N_BOOT, seed: int = SEED) -> tuple[float, float]:
    x, y = np.asarray(x, float), np.asarray(y, float)
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(n_boot):
        i = rng.integers(0, len(x), len(x))
        draws.append(spearman(x[i], y[i]))
    draws = np.array(draws)
    draws = draws[~np.isnan(draws)]
    return float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5))


def passes(rho: float, p: float) -> bool:
    return rho < 0 and p <= ALPHA


def analyze(players: list[dict]) -> dict:
    """players: dicts with draft_year, vos, volume, pts40, fga40, fta40, conf_group, small."""
    x = np.array([p["volume"] for p in players])
    y = np.array([p["vos"] for p in players])
    cls = np.array([p["draft_year"] for p in players])
    rho, p = permutation_p_one_sided(x, y, cls)
    lo, hi = bootstrap_interval(x, y)
    conf = np.array([p["conf_group"] for p in players])

    def rho_where(mask):
        return {"n": int(mask.sum()), "rho": spearman(x[mask], y[mask]) if mask.sum() >= 3 else float("nan")}

    return {
        "n": len(players), "rho": rho, "p": p, "ci": (lo, hi), "passes": passes(rho, p),
        "small_sample": sum(p["small"] for p in players),
        "by_class": {int(c): rho_where(cls == c) for c in np.unique(cls)},
        "by_conf": {g: rho_where(conf == g) for g in ("power", "other")},
        "components": {k: spearman([q[k] for q in players], y) for k in ("pts40", "fga40", "fta40")},
    }


def render(r: dict, dropped: int, run_on: str, rerun_reason: str | None) -> str:
    verdict = ("**PASS**: ρ < 0 and p ≤ 0.05" if r["passes"]
               else "**DOES NOT PASS** (needs ρ < 0 and p ≤ 0.05)")
    lines = [
        "# Result: college scoring volume per minute vs value over slot",
        "",
        f"Pre-registration: `docs/VOLUME_PREREG.md` (commit 7e9fde8). Run on {run_on}, once.",
    ]
    if rerun_reason:
        lines += ["", f"**Rerun.** Reason: {rerun_reason}"]
    lines += [
        "",
        "## Primary result",
        "",
        f"- Players: {r['n']} (2010 and 2011 classes). Dropped for missing `volume_per40`: {dropped}. "
        f"Small sample (under {SMALL_CAREER_MIN} career minutes, kept): {r['small_sample']}.",
        f"- Spearman ρ(volume_per40, value over slot) = **{r['rho']:+.3f}**",
        f"- One-sided permutation p (ρ < 0, {N_PERM:,} shuffles within class, seed {SEED}) = **{r['p']:.4f}**",
        f"- Verdict: {verdict}",
        "",
        "## Also reported (not deciding)",
        "",
        f"- 95% bootstrap interval for ρ ({N_BOOT:,} resamples, seed {SEED}): {r['ci'][0]:+.3f} to {r['ci'][1]:+.3f}",
    ]
    for c, v in r["by_class"].items():
        lines.append(f"- {c} class: ρ = {v['rho']:+.3f} (n = {v['n']})")
    for g, v in r["by_conf"].items():
        lines.append(f"- {g} conferences: ρ = {v['rho']:+.3f} (n = {v['n']})")
    comp = r["components"]
    lines.append(f"- Components alone: points per 40 ρ = {comp['pts40']:+.3f}, FGA per 40 ρ = {comp['fga40']:+.3f}, "
                 f"FTA per 40 ρ = {comp['fta40']:+.3f}")
    lines += ["", "No age adjustment (birth dates aren't loaded for these classes; see the pre-reg, section 4).",
              "Power for a true ρ of −0.10 was about 25%, so a fail doesn't rule the idea out (pre-reg, section 5).",
              ""]
    return "\n".join(lines)


# --- database ---

def load_players(conn, today: date | None = None, m0_path: Path = M0_PATH) -> tuple[list[dict], int]:
    from scoring import build_outcomes
    from scoring.features import store
    latest = outcomes.latest_finished_season(today or date.today(), build_outcomes.latest_loaded_season(conn))
    years = check_confirm_years(CONFIRM_YEARS, latest)  # guard first
    intercept, slope = frozen_m0(m0_path)
    built = build_outcomes.build(conn, years, today=today, m0_path=None)  # never touches the M0 file
    rates = career_rates(store.college_seasons(conn, years))
    conf = {r["id"]: r["c"] for r in conn.execute(
        f"""SELECT p.id, (SELECT c.conference FROM college_player_seasons c WHERE c.athlete_id = p.cbbd_athlete_id
            AND c.season <= p.draft_year AND c.minutes > 0 ORDER BY c.season DESC, c.minutes DESC LIMIT 1) AS c
            FROM prospects p WHERE p.draft_year IN ({", ".join("?" for _ in years)})""", years)}
    players, dropped = [], 0
    for row in built["rows"]:
        if not row["in_prereg_population"]:
            continue
        rt = rates.get(row["prospect_id"])
        if rt is None:
            dropped += 1
            continue
        players.append({"prospect_id": row["prospect_id"], "draft_year": row["draft_year"],
                        "vos": value_over_slot(row["y3_min"], row["pick"], intercept, slope),
                        "volume": volume_per40(rt), **{k: rt[k] for k in ("pts40", "fga40", "fta40")},
                        "conf_group": "power" if conf.get(row["prospect_id"]) in POWER_CONFERENCES else "other",
                        "small": int(rt["minutes"] < SMALL_CAREER_MIN)})
    return players, dropped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rerun-reason", help="required if docs/VOLUME_RESULT.md already exists")
    args = parser.parse_args()
    if RESULT_PATH.exists() and not args.rerun_reason:
        raise SystemExit(f"{RESULT_PATH} exists: the test runs once. Pass --rerun-reason only to fix a code error.")
    from app.db import connect, db_path
    conn = connect(db_path())
    players, dropped = load_players(conn)
    conn.close()
    text = render(analyze(players), dropped, date.today().isoformat(), args.rerun_reason)
    if RESULT_PATH.exists():
        text = RESULT_PATH.read_text() + "\n---\n\n" + text  # a rerun is appended, never replaces
    RESULT_PATH.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
