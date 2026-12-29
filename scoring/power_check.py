"""Power check for the feature framework: how big a real effect would scoring/feature_eval.py catch?

Run from the project root:  python -m scoring.power_check

It plants synthetic features with a known correlation to value_over_slot in the real 2012-2021 dev population
(same players, ages, classes and outcomes), runs each through the same leave-one-class-out fit and permutation
test as a real family, and counts how often it's caught. Nothing is written to the ledger or the database:
these aren't tests of real features, so they don't count toward BH.

A planted feature is  r * z(y) + sqrt(1 - r^2) * noise,  so its correlation with the outcome is about r.
"Caught" is reported two ways: raw p <= 0.05, and p <= the bar a lone feature needs to pass BH at 10% with
the current ledger (0.10 / (tests in ledger + 1)).
"""
import argparse
from datetime import date

import numpy as np

from scoring import feature_eval as fe

EFFECTS = (0.0, 0.05, 0.10, 0.15, 0.20, 0.30)
REPS = 100
N_PERM = 500
SEED = 2027


def planted(y: np.ndarray, r: float, rng: np.random.Generator) -> np.ndarray:
    z = (y - y.mean()) / y.std()
    return r * z + np.sqrt(1 - r * r) * rng.normal(size=len(y))


def power_curve(population: list[dict], effects=EFFECTS, reps: int = REPS, n_perm: int = N_PERM,
                bh_bar: float = 0.05, seed: int = SEED) -> list[dict]:
    """For each effect size: the share of reps caught at p <= 0.05 and at p <= bh_bar, plus the median
    plain Spearman and ΔSpearman of the planted feature."""
    y = np.array([p["y"] for p in population], dtype=float)
    rng = np.random.default_rng(seed)
    out = []
    for r in effects:
        ps, rhos, deltas = [], [], []
        for _ in range(reps):
            x = planted(y, r, rng)
            res = fe.evaluate(population, {"planted": x}, {}, n_boot=10, n_perm=n_perm,
                              seed=int(rng.integers(1 << 31)))[0]
            ps.append(res["p"])
            rhos.append(res["spearman_plain"])
            deltas.append(res["d_spearman"] - res["null_center"])
        ps = np.array(ps)
        out.append({"r": r, "reps": reps, "caught_05": float((ps <= 0.05).mean()),
                    "caught_bh": float((ps <= bh_bar).mean()), "median_spearman": float(np.median(rhos)),
                    "median_d_over_noise": float(np.median(deltas))})
    return out


def render(results: list[dict], bh_bar: float, n_ledger: int, n_players: int, tested_on: str) -> str:
    lines = [
        f"## {tested_on} — power check (not a ledger test)",
        "",
        f"Synthetic features planted in the real dev population ({n_players} players, 2012–2021), each run through "
        f"the same leave-one-class-out fit and permutation test ({results[0]['reps']} tries per size, "
        f"{N_PERM} permutations each). **Not counted in BH.** The BH bar for a lone feature with {n_ledger} tests "
        f"in the ledger is p ≤ {bh_bar:.4f}.",
        "",
        "| Planted correlation with value_over_slot | Median Spearman seen | Median ΔSpearman above noise "
        "| Caught at p ≤ 0.05 | Caught at the BH bar |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(f"| {r['r']:.2f} | {r['median_spearman']:+.3f} | {r['median_d_over_noise']:+.3f} "
                     f"| {r['caught_05']:.0%} | {r['caught_bh']:.0%} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reps", type=int, default=REPS)
    parser.add_argument("--append", action="store_true", help="append the table to docs/FEATURE_RESULTS.md")
    args = parser.parse_args()
    from app.db import connect, db_path
    conn = connect(db_path())
    population = fe.load_population(conn)  # holdout guard runs first
    conn.close()
    n_ledger = len(fe.load_ledger(fe.LEDGER_PATH))
    bar = fe.BH_LEVEL / (n_ledger + 1)
    text = render(power_curve(population, reps=args.reps, bh_bar=bar), bar, n_ledger, len(population),
                  date.today().isoformat())
    print(text)
    if args.append:
        fe.append_section(fe.RESULTS_PATH, text)


if __name__ == "__main__":
    main()
