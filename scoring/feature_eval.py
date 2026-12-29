"""Does a pre-draft feature add anything beyond draft slot and age? Exploration for a future v3.

Run from the project root:  python -m scoring.feature_eval --family NAME

**This does not change PSI v2.** Everything docs/PSI_V2_PREREG.md fixed (its inputs, the ridge penalty grid,
the two arms, the holdout run) stays as fixed. Nothing here feeds PSI v1 or v2. A feature that looks good here
becomes a v3 candidate, which needs its own pre-registration and a holdout check.

Data: draft classes 2012-2021 only, the prereg population (`player_outcomes.in_prereg_population = 1`).
The holdout guard from scoring/outcomes.py runs before any outcome is read, so asking for 2022 or 2023 raises.

Method (logged in docs/PROJECT_LOG.md, Dec 17, 2026):
- Target: value_over_slot (log Year-3 minutes minus M0's slot prediction), so draft slot is already removed.
- Baseline B: value_over_slot ~ age at draft (June 25). Test: B + the feature, or B + every feature in a family.
- Leave-one-class-out: each class is predicted by a least-squares fit on the other nine classes.
- Missing values: the training folds' mean, plus a 0/1 missing indicator. The test class's values are never
  used for the fill.
- Score: Spearman and R² of the out-of-fold predictions with value_over_slot; report the change vs B.
- 95% interval: 2,000 paired bootstrap resamples of players (seed 2027) over the fixed out-of-fold predictions.
  Reported, but it doesn't decide anything: with fixed predictions it can clear 0 for pure noise.
- p-value: a permutation test. The feature is shuffled within each draft class 2,000 times (seed 2027) and the
  whole CV rerun; that shows what ΔSpearman noise gets ("noise level"), which isn't always 0.
- Multiple testing: Benjamini-Hochberg at 10% over every test in the ledger so far (all families, all runs).
- Fitted sign (single-feature tests): the sign of the feature's coefficient in y ~ age + feature fit on all
  players, and how many leave-one-class-out folds agree. A sign opposite to the family's stated EXPECTED
  direction is marked "against expected direction". It's reported only; the verdict doesn't use it.
- Every result is labeled "exploratory, dev data, needs holdout confirmation".

Framework v2 (docs/FRAMEWORK_V2_PREREG.md, approved Dec 22, 2026): one change, the baseline becomes
value_over_slot ~ log(pick) + age (and the fitted-sign fit includes log(pick)). Everything else is the same. v2 has
its own ledger (docs/feature_tests_v2.json) and BH runs over it alone. The v2 run (Dec 22) is done, and since
Dec 23, 2026 v2 is the default (docs/BLUEPRINT.md). v1 is the published record: the command line no longer writes
to it, but framework="v1" in code still reproduces it exactly.

  python -m scoring.feature_eval --family <name>   test one new family under v2 (once; a retest needs
                                                    --rerun-reason, which is recorded and counts for BH)
  python -m scoring.feature_eval --family all      the pre-registered v2 run (done; same rerun rule)

The pure functions (fill, CV, metrics, bootstrap, BH, verdict, markdown) take arrays and dicts. Only
`load_population`, `main` and the ledger/results file helpers touch the database or disk.
"""
import argparse
import importlib
import json
import sqlite3
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from scoring import outcomes
from scoring.build_outcomes import latest_loaded_season
from scoring.features import store
from scoring.inputs import P5_CONFERENCES, age_on_draft_day

DEV_YEARS = range(2012, 2022)
LABEL = "exploratory, dev data, needs holdout confirmation"
N_BOOT = 2000
SEED = 2027
BH_LEVEL = 0.10
TEST_ONLY_FAMILIES = frozenset({"dummy"})
RESULTS_PATH = Path("docs/FEATURE_RESULTS.md")
LEDGER_PATH = Path("docs/feature_tests.json")
FRAMEWORKS = ("v1", "v2")
DEFAULT_FRAMEWORK = "v2"  # since Dec 23, 2026; v1 is the published record
LEDGER_PATHS = {"v1": LEDGER_PATH, "v2": Path("docs/feature_tests_v2.json")}
BASELINE_LABELS = {"v1": "value_over_slot ~ age", "v2": "value_over_slot ~ log(pick) + age"}
V2_FAMILIES = ("free_throws", "shot_creation", "defense_activity")  # the pre-registered order
V2_VOLUME_TESTS = (("shot_creation", "pts_per40"), ("shot_creation", "fga_per40"), ("free_throws", "fta_per40_career"))
# Power / other split for feature tests (by final pre-draft conference). The Big East was added Dec 21, 2026,
# before shot_creation ran; free_throws (Dec 20) was run with P5 only and its results stay as they are.
# PSI's own P5_CONFERENCES (scoring/inputs.py) doesn't change.
POWER_CONFERENCES = frozenset(P5_CONFERENCES | {"Big East"})


# --- data -------------------------------------------------------------------------------------------------

def check_dev_years(years, latest_finished: int) -> list[int]:
    """The holdout guard from player_outcomes, plus: development classes only."""
    years = outcomes.check_years(years, latest_finished)  # raises on 2022/2023 and unfinished classes
    outside = [y for y in years if y not in DEV_YEARS]
    if outside:
        raise ValueError(f"{outside}: feature tests use the 2012-2021 development classes only")
    return years


def load_population(conn: sqlite3.Connection, years=DEV_YEARS, today: date | None = None) -> list[dict]:
    """The evaluation players: prereg population with a value over slot. The guard runs before any read."""
    latest = outcomes.latest_finished_season(today or date.today(), latest_loaded_season(conn))
    years = check_dev_years(years, latest)
    marks = ", ".join("?" for _ in years)
    rows = conn.execute(
        f"""SELECT o.prospect_id, o.draft_year, o.pick, o.value_over_slot, p.birth_date,
                   (SELECT c.conference FROM college_player_seasons c
                    WHERE c.athlete_id = p.cbbd_athlete_id AND c.season <= p.draft_year AND c.minutes > 0
                    ORDER BY c.season DESC, c.minutes DESC LIMIT 1) AS final_conference
            FROM player_outcomes o JOIN prospects p ON p.id = o.prospect_id
            WHERE o.draft_year IN ({marks}) AND o.in_prereg_population = 1 AND o.value_over_slot IS NOT NULL
            ORDER BY o.draft_year, o.pick""", years).fetchall()
    return [{"prospect_id": r["prospect_id"], "draft_year": r["draft_year"], "pick": r["pick"], "y": r["value_over_slot"],
             "age": age_on_draft_day(r["birth_date"], r["draft_year"]),
             "conf_group": "power" if r["final_conference"] in POWER_CONFERENCES else "other"} for r in rows]


def feature_matrix(population: list[dict], feature_rows: list[dict]) -> tuple[dict, dict]:
    """Feature rows (long) -> {feature: array aligned with population, NaN when missing} and
    {feature: share of non-missing values flagged small_sample}."""
    index = {p["prospect_id"]: i for i, p in enumerate(population)}
    values, small = {}, {}
    for r in feature_rows:
        i = index.get(r["prospect_id"])
        if i is None:
            continue
        col = values.setdefault(r["feature"], np.full(len(population), np.nan))
        flags = small.setdefault(r["feature"], np.zeros(len(population)))
        if r["value"] is not None:
            col[i] = r["value"]
            flags[i] = r["small_sample"]
    small_share = {f: float(small[f][~np.isnan(values[f])].mean()) if (~np.isnan(values[f])).any() else 0.0
                   for f in values}
    return values, small_share


# --- pure statistics --------------------------------------------------------------------------------------

def fill_fold(train: np.ndarray, test: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Fill NaNs with the TRAINING mean of each column and add one missing-indicator column per input
    column. The test rows' values never touch the means. A column with no training values fills with 0."""
    train = np.atleast_2d(np.asarray(train, dtype=float))
    test = np.atleast_2d(np.asarray(test, dtype=float))
    seen = ~np.isnan(train)
    counts = seen.sum(axis=0)
    sums = np.where(seen, train, 0.0).sum(axis=0)
    means = np.divide(sums, counts, out=np.zeros(train.shape[1]), where=counts > 0)
    out = []
    for m in (train, test):
        miss = np.isnan(m)
        out.append(np.hstack([np.where(miss, means, m), miss.astype(float)]))
    return out[0], out[1]


def ols_fit(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Least squares with an intercept. lstsq gives the minimum-norm answer when a column is constant (e.g. a
    missing indicator that is all 0 in the training folds), so that column gets weight 0."""
    design = np.hstack([np.ones((len(x), 1)), x])
    return np.linalg.lstsq(design, y, rcond=None)[0]


def ols_predict(coef: np.ndarray, x: np.ndarray) -> np.ndarray:
    return coef[0] + x @ coef[1:]


def loco_predict(x: np.ndarray, y: np.ndarray, classes: np.ndarray) -> np.ndarray:
    """Out-of-fold predictions: each draft class predicted by a fit on all the other classes."""
    x = np.asarray(x, dtype=float).reshape(len(y), -1)
    y = np.asarray(y, dtype=float)
    classes = np.asarray(classes)
    if len(np.unique(classes)) < 2:
        raise ValueError("leave-one-class-out needs at least two draft classes")
    pred = np.full(len(y), np.nan)
    for c in np.unique(classes):
        test = classes == c
        tr_x, te_x = fill_fold(x[~test], x[test])
        pred[test] = ols_predict(ols_fit(tr_x, y[~test]), te_x)
    return pred


def spearman(a, b) -> float:
    """Spearman correlation with average ranks for ties. NaN pairs are dropped."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    keep = ~(np.isnan(a) | np.isnan(b))
    if keep.sum() < 3:
        return float("nan")
    ra = pd.Series(a[keep]).rank().to_numpy()
    rb = pd.Series(b[keep]).rank().to_numpy()
    if ra.std() == 0 or rb.std() == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def pred_spearman(pred, y) -> float:
    """Spearman of predictions with the outcome. Predictions with no variation rank nobody above anybody, so
    they score 0 rather than NaN (a baseline with one constant age would otherwise break the comparison)."""
    pred = np.asarray(pred, dtype=float)
    if np.ptp(pred) < 1e-12:
        return 0.0
    return spearman(pred, y)


def r2(pred, y) -> float:
    pred, y = np.asarray(pred, dtype=float), np.asarray(y, dtype=float)
    return float(1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum())


def bootstrap_deltas(y, base_pred, test_pred, n_boot: int = N_BOOT, seed: int = SEED) -> dict:
    """Paired bootstrap over players: the same resample is scored with both sets of predictions.
    Returns the draws of ΔSpearman and ΔR²."""
    y, base_pred, test_pred = (np.asarray(v, dtype=float) for v in (y, base_pred, test_pred))
    rng = np.random.default_rng(seed)
    d_rho, d_r2 = np.empty(n_boot), np.empty(n_boot)
    for b in range(n_boot):
        i = rng.integers(0, len(y), len(y))
        d_rho[b] = pred_spearman(test_pred[i], y[i]) - pred_spearman(base_pred[i], y[i])
        d_r2[b] = r2(test_pred[i], y[i]) - r2(base_pred[i], y[i])
    return {"d_spearman": d_rho, "d_r2": d_r2}


def interval(draws: np.ndarray) -> tuple[float, float]:
    draws = draws[~np.isnan(draws)]
    if not len(draws):
        return float("nan"), float("nan")
    return float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5))


def permutation_null(base_cols: np.ndarray, block: np.ndarray, y, classes, base_pred,
                     n_perm: int = N_BOOT, seed: int = SEED) -> np.ndarray:
    """ΔSpearman a feature with NO relation to the outcome would get. The feature block (all of a family's
    columns together, missing values included) is shuffled among players of the same draft class, and the
    whole leave-one-class-out fit is rerun. The center of this null isn't always 0: when the baseline ranks
    players worse than random, any noise that scrambles its ranks raises Spearman."""
    y, classes = np.asarray(y, dtype=float), np.asarray(classes)
    rng = np.random.default_rng(seed)
    base_rho = pred_spearman(base_pred, y)
    groups = [np.flatnonzero(classes == c) for c in np.unique(classes)]
    null = np.empty(n_perm)
    for b in range(n_perm):
        order = np.arange(len(y))
        for g in groups:
            order[g] = rng.permutation(g)
        pred = loco_predict(np.column_stack([base_cols, block[order]]), y, classes)
        null[b] = pred_spearman(pred, y) - base_rho
    return null


def permutation_p(observed: float, null: np.ndarray) -> float:
    """Two-sided: how often a shuffled feature lands at least as far from the null's center as the real one."""
    center = np.median(null)
    return float((np.sum(np.abs(null - center) >= abs(observed - center)) + 1) / (len(null) + 1))


def benjamini_hochberg(pvals) -> np.ndarray:
    """BH-adjusted p-values (q-values). A test passes at level L when its q <= L."""
    p = np.asarray(pvals, dtype=float)
    m = len(p)
    if m == 0:
        return p
    order = np.argsort(p)
    scaled = p[order] * m / np.arange(1, m + 1)
    q_sorted = np.minimum.accumulate(scaled[::-1])[::-1]
    q = np.empty(m)
    q[order] = np.minimum(q_sorted, 1.0)
    return q


def verdict(d_spearman: float, null_center: float, q: float, level: float = BH_LEVEL) -> str:
    """'adds' / 'hurts' need the permutation test to pass BH, in that direction from what noise gets.
    The bootstrap interval is reported but doesn't decide: it holds the predictions fixed, so it can clear 0
    for a feature that is pure noise (see permutation_null)."""
    if q <= level and d_spearman > null_center:
        return "adds"
    if q <= level and d_spearman < null_center:
        return "hurts"
    return "no evidence"


def fitted_sign(base: np.ndarray, feature: np.ndarray, y, classes) -> tuple[int, int, int]:
    """Sign of the feature's coefficient in y ~ baseline + feature (same fill as the CV), on all players, plus
    how many leave-one-class-out training fits give that sign. Returns (sign, agreeing folds, folds).
    `base` is the baseline columns: age (v1) or log(pick) and age (v2). Design after fill: intercept, the k
    baseline columns, the feature, then the missing indicators -> the feature is coef[k + 1]."""
    y, classes = np.asarray(y, dtype=float), np.asarray(classes)
    base = np.asarray(base, dtype=float).reshape(len(y), -1)
    x = np.column_stack([base, feature])
    k = base.shape[1]

    def sign_of(rows):
        filled, _ = fill_fold(x[rows], x[rows])
        return int(np.sign(np.round(ols_fit(filled, y[rows])[k + 1], 12)))

    full = sign_of(np.ones(len(y), dtype=bool))
    folds = [sign_of(classes != c) for c in np.unique(classes)]
    return full, sum(f == full for f in folds), len(folds)


def against_expected(sign: int | None, expected: int | None) -> bool:
    return bool(sign and expected and sign != expected)


# --- one evaluation run -----------------------------------------------------------------------------------

def baseline_columns(population: list[dict], framework: str = DEFAULT_FRAMEWORK) -> np.ndarray:
    """The baseline's columns: age (v1), or log(pick) and age (v2)."""
    if framework not in FRAMEWORKS:
        raise ValueError(f"framework must be one of {FRAMEWORKS}, got {framework!r}")
    age = np.array([np.nan if p["age"] is None else p["age"] for p in population], dtype=float)
    if framework == "v1":
        return age.reshape(-1, 1)
    log_pick = np.array([np.nan if p.get("pick") is None else np.log(p["pick"]) for p in population], dtype=float)
    return np.column_stack([log_pick, age])


def evaluate(population: list[dict], values: dict, groups: dict, small_share: dict | None = None,
             n_boot: int = N_BOOT, seed: int = SEED, n_perm: int | None = None,
             expected: dict | None = None, framework: str = DEFAULT_FRAMEWORK) -> list[dict]:
    """Test each feature in `values` alone, and each group in `groups` ({name: [features]}) together, against
    the baseline (age in v1; log(pick) and age in v2). Returns one result dict per test, without BH (that's done
    over the framework's whole ledger)."""
    y = np.array([p["y"] for p in population], dtype=float)
    classes = np.array([p["draft_year"] for p in population])
    base_cols = baseline_columns(population, framework)
    conf = np.array([p["conf_group"] for p in population])
    base = loco_predict(base_cols, y, classes)
    small_share = small_share or {}
    expected = expected or {}

    tests = [(f, "feature", [f]) for f in values] + [(g, "family", fs) for g, fs in groups.items()]
    results = []
    for name, kind, feats in tests:
        x = np.column_stack([base_cols] + [values[f] for f in feats])
        pred = loco_predict(x, y, classes)
        draws = bootstrap_deltas(y, base, pred, n_boot, seed)
        d_rho = pred_spearman(pred, y) - pred_spearman(base, y)
        block = np.column_stack([values[f] for f in feats])
        null = permutation_null(base_cols, block, y, classes, base, n_perm or n_boot, seed)
        present = ~np.isnan(np.column_stack([values[f] for f in feats])).all(axis=1)
        split = {}
        for g in ("power", "other"):
            m = conf == g
            split[g] = {"n": int(m.sum()),
                        "d_spearman": pred_spearman(pred[m], y[m]) - pred_spearman(base[m], y[m])
                        if m.sum() >= 3
                        else float("nan")}
        sign = folds = n_folds = None
        if kind == "feature":
            sign, folds, n_folds = fitted_sign(base_cols, values[name], y, classes)
        results.append({
            "test": name, "kind": kind, "features": feats,
            "coverage": float(present.mean()),
            "small_sample_share": float(np.mean([small_share.get(f, 0.0) for f in feats])),
            "spearman_plain": spearman(values[feats[0]], y) if kind == "feature" else None,
            "d_spearman": d_rho,
            "d_spearman_ci": interval(draws["d_spearman"]),
            "null_center": float(np.median(null)),
            "d_r2": r2(pred, y) - r2(base, y),
            "d_r2_ci": interval(draws["d_r2"]),
            "p": permutation_p(d_rho, null),
            "split": split,
            "sign": sign, "sign_folds": folds, "n_folds": n_folds,
            "expected": expected.get(name) if kind == "feature" else None,
            "n": len(y),
        })
    return results


# --- ledger (every test so far, for BH) and the results file ----------------------------------------------

def update_ledger(ledger: list[dict], family: str, results: list[dict], tested_on: str) -> list[dict]:
    """Add this run's tests. A re-run of the same (family, test) replaces its entry but counts the run, so a
    feature can't escape the correction by being tested again."""
    by_key = {(e["family"], e["test"]): e for e in ledger}
    for r in results:
        old = by_key.get((family, r["test"]))
        by_key[(family, r["test"])] = {"family": family, "test": r["test"], "kind": r["kind"], "p": r["p"],
                                       "d_spearman": r["d_spearman"], "null_center": r["null_center"],
                                       "sign": r.get("sign"), "expected": r.get("expected"),
                                       "tested_on": tested_on,
                                       "runs": (old["runs"] + 1) if old else 1}
    return list(by_key.values())


def ledger_q(ledger: list[dict]) -> dict:
    """BH q-value for every (family, test) in the ledger."""
    q = benjamini_hochberg([e["p"] for e in ledger])
    return {(e["family"], e["test"]): float(v) for e, v in zip(ledger, q)}


def _fmt(v, digits=3):
    return "—" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:+.{digits}f}"


def _sign_cell(r: dict) -> str:
    if r.get("sign") is None:
        return "—"
    mark = {1: "+", -1: "−", 0: "0"}[r["sign"]]
    exp = {1: "+", -1: "−"}.get(r.get("expected"), "none")
    text = f"{mark} ({r['sign_folds']}/{r['n_folds']} folds; expected {exp})"
    return text + ", **against expected direction**" if against_expected(r["sign"], r.get("expected")) else text


def render_section(family: str, results: list[dict], qs: dict, n_tests: int, tested_on: str,
                   framework: str = DEFAULT_FRAMEWORK) -> str:
    """One dated markdown section for FEATURE_RESULTS.md."""
    n = results[0]["n"] if results else 0
    title = f"## {tested_on} — family `{family}`" + (" (framework v2)" if framework == "v2" else "")
    scope = "all families" if framework == "v1" else "v2 ledger only"
    lines = [
        title,
        "",
        f"**{LABEL}.** {n} players, 2012–2021 classes, leave-one-class-out. Baseline: {BASELINE_LABELS[framework]}. "
        f"BH at {int(BH_LEVEL * 100)}% over {n_tests} tests so far ({scope}).",
        "",
        "| Test | Coverage | Small-sample | Spearman | ΔSpearman (95% CI) | Noise level | ΔR² (95% CI) | p raw "
        "| q (BH) | Δρ power / other | Fitted sign | Verdict |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        q = qs[(family, r["test"])]
        lo, hi = r["d_spearman_ci"]
        rlo, rhi = r["d_r2_ci"]
        name = f"`{r['test']}`" + (" (whole family)" if r["kind"] == "family" else "")
        sp = r["split"]
        lines.append(
            f"| {name} | {r['coverage']:.0%} | {r['small_sample_share']:.0%} | {_fmt(r['spearman_plain'])} "
            f"| {_fmt(r['d_spearman'])} ({_fmt(lo)} to {_fmt(hi)}) | {_fmt(r['null_center'])} "
            f"| {_fmt(r['d_r2'])} ({_fmt(rlo)} to {_fmt(rhi)}) "
            f"| {r['p']:.3f} | {q:.3f} "
            f"| {_fmt(sp['power']['d_spearman'])} (n={sp['power']['n']}) / {_fmt(sp['other']['d_spearman'])} "
            f"(n={sp['other']['n']}) | {_sign_cell(r)} | {verdict(r['d_spearman'], r['null_center'], q)} |")
    return "\n".join(lines) + "\n"


def append_section(path: Path, text: str) -> None:
    """Append only: earlier sections are never rewritten, so failed features stay listed."""
    with open(path, "a") as f:
        f.write("\n" + text)


def load_ledger(path: Path) -> list[dict]:
    return json.loads(path.read_text()) if path.exists() else []


def save_ledger(path: Path, ledger: list[dict]) -> None:
    path.write_text(json.dumps(ledger, indent=2) + "\n")


def run_family(conn: sqlite3.Connection, family: str, results_path: Path = RESULTS_PATH,
               ledger_path: Path | None = None, today: date | None = None, n_boot: int = N_BOOT,
               expected: dict | None = None, framework: str = DEFAULT_FRAMEWORK) -> str:
    """Evaluate one stored family, update the framework's ledger, append a section. Returns the section text."""
    ledger_path = ledger_path or LEDGER_PATHS[framework]
    population = load_population(conn, today=today)  # guard first
    rows = store.read_family(conn, family, DEV_YEARS)
    if not rows:
        raise ValueError(f"no rows for family {family!r} in prospect_features")
    values, small = feature_matrix(population, rows)
    results = evaluate(population, values, {family: sorted(values)}, small, n_boot=n_boot, expected=expected,
                       framework=framework)
    tested_on = (today or date.today()).isoformat()
    ledger = update_ledger(load_ledger(ledger_path), family, results, tested_on)
    save_ledger(ledger_path, ledger)
    section = render_section(family, results, ledger_q(ledger), len(ledger), tested_on, framework)
    append_section(results_path, section)
    return section


# --- framework v2 report (docs/FRAMEWORK_V2_PREREG.md, section 6) -------------------------------------------

def baseline_check(population: list[dict]) -> dict:
    """The v1 and v2 baselines' out-of-fold Spearman, and the log(pick) coefficient in the v2 baseline fit on
    all players with how many folds agree on its sign. A clearly non-zero coefficient means M0's slope was off."""
    y = np.array([p["y"] for p in population], dtype=float)
    classes = np.array([p["draft_year"] for p in population])
    v1, v2 = baseline_columns(population, "v1"), baseline_columns(population, "v2")

    def coef(rows):
        filled, _ = fill_fold(v2[rows], v2[rows])
        return float(ols_fit(filled, y[rows])[1])  # intercept, log(pick), age, then missing indicators

    full = coef(np.ones(len(y), dtype=bool))
    folds = [coef(classes != c) for c in np.unique(classes)]
    return {"v1_spearman": pred_spearman(loco_predict(v1, y, classes), y),
            "v2_spearman": pred_spearman(loco_predict(v2, y, classes), y),
            "log_pick_coef": full, "coef_folds": sum(np.sign(f) == np.sign(full) for f in folds),
            "n_folds": len(folds)}


def pick_tracking(population: list[dict], values: dict) -> dict:
    """Spearman of each feature with log(pick), over players with the feature."""
    log_pick = baseline_columns(population, "v2")[:, 0]
    return {f: spearman(v, log_pick) for f, v in values.items()}


def signal(entry: dict) -> float:
    """How far a test's ΔSpearman sits from its noise level."""
    return abs(entry["d_spearman"] - entry["null_center"])


def expectation_rows(v1_ledger: list[dict], v2_ledger: list[dict]) -> list[dict]:
    """The section-2 expectation for the volume features, scored: 'moved toward zero' when the ΔSpearman's
    distance from its noise level shrank in v2; 'sign changed' when the fitted sign differs."""
    v1 = {(e["family"], e["test"]): e for e in v1_ledger}
    v2 = {(e["family"], e["test"]): e for e in v2_ledger}
    out = []
    for key in V2_VOLUME_TESTS:
        if key not in v1 or key not in v2:
            continue
        a, b = v1[key], v2[key]
        out.append({"test": key[1], "v1_signal": signal(a), "v2_signal": signal(b),
                    "toward_zero": signal(b) < signal(a), "v1_sign": a.get("sign"), "v2_sign": b.get("sign"),
                    "sign_changed": a.get("sign") != b.get("sign")})
    return out


def render_v2_summary(check: dict, tracking: dict, v1_ledger: list[dict], v2_ledger: list[dict],
                      tested_on: str) -> str:
    """The summary section: baseline check, pick tracking, v1 vs v2 test by test, the expectation."""
    q1, q2 = ledger_q(v1_ledger), ledger_q(v2_ledger)
    v1 = {(e["family"], e["test"]): e for e in v1_ledger}
    sign = {1: "+", -1: "−", 0: "0", None: "—"}
    lines = [
        f"## {tested_on} — Framework v2 summary (draft slot in the baseline)",
        "",
        f"**{LABEL}.** Pre-registered in docs/FRAMEWORK_V2_PREREG.md. BH over the v2 ledger only "
        f"({len(v2_ledger)} tests). The v1 results above are unchanged.",
        "",
        "**1. Baseline check.** Out-of-fold Spearman: v1 (age) "
        f"{_fmt(check['v1_spearman'])}, v2 (log(pick) + age) {_fmt(check['v2_spearman'])}. "
        f"log(pick) coefficient on all players: {_fmt(check['log_pick_coef'])} "
        f"(same sign in {check['coef_folds']}/{check['n_folds']} folds).",
        "",
        "**2. How much each feature tracks pick** (Spearman with log(pick)):",
        "",
        "| Feature | ρ with log(pick) |",
        "| --- | --- |",
    ]
    lines += [f"| `{f}` | {_fmt(r)} |" for f, r in sorted(tracking.items())]
    lines += ["", "**3. v1 vs v2, test by test:**", "",
              "| Family | Test | v1 ΔSpearman | v1 p | v1 q | v1 verdict | v2 ΔSpearman | v2 p | v2 q | v2 verdict "
              "| Fitted sign v1 → v2 |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for e in v2_ledger:
        key = (e["family"], e["test"])
        a = v1.get(key)
        if a is None:
            continue
        lines.append(
            f"| {e['family']} | `{e['test']}` | {_fmt(a['d_spearman'])} | {a['p']:.3f} | {q1[key]:.3f} "
            f"| {verdict(a['d_spearman'], a['null_center'], q1[key])} | {_fmt(e['d_spearman'])} | {e['p']:.3f} "
            f"| {q2[key]:.3f} | {verdict(e['d_spearman'], e['null_center'], q2[key])} "
            f"| {sign[a.get('sign')]} → {sign[e.get('sign')]} |")
    lines += ["", "**4. The expectation from the pre-registration** (volume features move toward zero or change "
              "sign; distance of ΔSpearman from its noise level):", "",
              "| Test | v1 | v2 | Moved toward zero | Fitted sign v1 → v2 |", "| --- | --- | --- | --- | --- |"]
    for r in expectation_rows(v1_ledger, v2_ledger):
        lines.append(f"| `{r['test']}` | {r['v1_signal']:.3f} | {r['v2_signal']:.3f} | "
                     f"{'yes' if r['toward_zero'] else 'no'} | {sign[r['v1_sign']]} → {sign[r['v2_sign']]} |")
    return "\n".join(lines) + "\n"


def run_v2(conn: sqlite3.Connection, results_path: Path = RESULTS_PATH, v1_ledger_path: Path = LEDGER_PATH,
           v2_ledger_path: Path = LEDGER_PATHS["v2"], families=V2_FAMILIES, expected_by_family: dict | None = None,
           today: date | None = None, n_boot: int = N_BOOT, rerun_reason: str | None = None) -> str:
    """The pre-registered v2 run: each family in order, then the summary. Refuses a second run without a reason."""
    if load_ledger(v2_ledger_path) and not rerun_reason:
        raise SystemExit("The v2 run has already been done. A rerun needs --rerun-reason, which is appended.")
    expected_by_family = expected_by_family or {}
    sections = [run_family(conn, fam, results_path, v2_ledger_path, today, n_boot,
                           expected_by_family.get(fam), framework="v2") for fam in families]
    population = load_population(conn, today=today)
    values = {}
    for fam in families:
        values.update(feature_matrix(population, store.read_family(conn, fam, DEV_YEARS))[0])
    tested_on = (today or date.today()).isoformat()
    summary = render_v2_summary(baseline_check(population), pick_tracking(population, values),
                                load_ledger(v1_ledger_path), load_ledger(v2_ledger_path), tested_on)
    if rerun_reason:
        summary += f"\n**Rerun ({tested_on}).** Reason: {rerun_reason}\n"
    append_section(results_path, summary)
    return "\n".join(sections + [summary])


def run_new_family(conn: sqlite3.Connection, family: str, results_path: Path = RESULTS_PATH,
                   ledger_path: Path = LEDGER_PATHS["v2"], today: date | None = None, n_boot: int = N_BOOT,
                   expected: dict | None = None, rerun_reason: str | None = None) -> str:
    """Test one family under v2 and add it to the v2 ledger. A family already in the ledger needs a reason; the
    retest replaces its entries, counts as another run, and the reason is written under its section."""
    if any(e["family"] == family for e in load_ledger(ledger_path)) and not rerun_reason:
        raise SystemExit(f"{family!r} is already in the v2 ledger. A retest needs --rerun-reason, which is appended.")
    section = run_family(conn, family, results_path, ledger_path, today, n_boot, expected, framework="v2")
    if rerun_reason:
        note = f"\n**Rerun ({(today or date.today()).isoformat()}).** Reason: {rerun_reason}\n"
        with open(results_path, "a") as f:
            f.write(note)
        section += note
    return section


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--family", required=True, help="a family name, or 'all' for the v2 run")
    parser.add_argument("--framework", choices=FRAMEWORKS, default=DEFAULT_FRAMEWORK)
    parser.add_argument("--rerun-reason")
    args = parser.parse_args()
    if args.family in TEST_ONLY_FAMILIES:
        raise SystemExit(f"{args.family!r} is a test-only family; it is never written to the real results.")
    if args.framework == "v1":
        raise SystemExit("v1 is the published record and is no longer added to (docs/BLUEPRINT.md, Dec 23, 2026). "
                         "New feature tests use v2, the default.")
    from app.db import connect, db_path
    conn = connect(db_path())

    def expected_for(fam):
        return getattr(importlib.import_module(f"scoring.features.{fam}"), "EXPECTED", {})

    if args.family == "all":
        print(run_v2(conn, expected_by_family={f: expected_for(f) for f in V2_FAMILIES},
                     rerun_reason=args.rerun_reason))
    else:
        print(run_new_family(conn, args.family, expected=expected_for(args.family), rerun_reason=args.rerun_reason))
    conn.close()


if __name__ == "__main__":
    main()
