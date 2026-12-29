"""Power check: planted features have the intended strength, and power rises with effect size."""
import numpy as np

from scoring import power_check as pc
from tests.test_feature_eval import synthetic


def test_planted_feature_has_about_the_asked_correlation():
    y = np.random.default_rng(1).normal(size=20000)
    x = pc.planted(y, 0.3, np.random.default_rng(2))
    assert abs(np.corrcoef(x, y)[0, 1] - 0.3) < 0.02


def test_power_rises_with_effect_and_null_stays_near_alpha():
    pop, _ = synthetic(n_per_class=20)
    res = pc.power_curve(pop, effects=(0.0, 0.6), reps=12, n_perm=60, bh_bar=0.05)
    null, strong = res
    assert null["caught_05"] <= 0.25
    assert strong["caught_05"] == 1.0 and strong["median_spearman"] > 0.4


def test_render_marks_it_outside_the_ledger():
    rows = [{"r": 0.1, "reps": 5, "caught_05": 0.4, "caught_bh": 0.2, "median_spearman": 0.1,
             "median_d_over_noise": 0.05}]
    text = pc.render(rows, 0.0056, 17, 486, "2026-12-21")
    assert "not a ledger test" in text and "Not counted in BH" in text and "0.0056" in text
