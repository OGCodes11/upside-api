# Feature results — v3 exploration

**Append-only.** Each tested family gets a dated section, added by `python -m scoring.feature_eval --family NAME`.
Earlier sections are never edited or removed, and features that fail stay listed.

**Every result here is exploratory, dev data, needs holdout confirmation.** These tests don't change PSI v2:
its inputs, penalty grid and arms stay as fixed in `docs/PSI_V2_PREREG.md`. A feature marked "adds" becomes a
candidate for v3, which needs its own pre-registration and a holdout check.

## How to read a section

- **Players:** 2012–2021 classes, prereg population (linked to a D1 college career), with a value over slot.
  2022–2023 (the PSI v2 holdout) are refused by the guard before any outcome is read.
- **Target:** value over slot = log(1 + Year-3 minutes) minus M0's prediction from log(pick), so draft slot is
  already taken out.
- **Baseline:** value over slot ~ age at draft (June 25). Each test adds one feature (or a whole family) to it.
- **CV:** leave-one-class-out. Missing values get the training classes' mean plus a missing indicator.
- **Columns:**
  - *Coverage:* share of players with a value. *Small-sample:* share of those values flagged small_sample.
  - *Spearman:* the feature's plain Spearman with value over slot (single features only).
  - *ΔSpearman (95% CI):* out-of-fold Spearman of baseline + feature minus baseline alone. Interval from
    2,000 paired bootstrap resamples of players (seed 2027). It's shown but doesn't decide: it holds the
    predictions fixed, so it can clear 0 for pure noise.
  - *Noise level:* the median ΔSpearman when the feature is shuffled within each class (2,000 shuffles,
    seed 2027). It isn't always 0: the age-only baseline ranks players a little worse than random
    out of fold, so scrambling its ranks can raise Spearman.
  - *ΔR² (95% CI):* the same comparison on out-of-fold R².
  - *p raw:* the permutation test: how often a shuffled feature lands as far from the noise level.
  - *q (BH):* Benjamini–Hochberg over **every test so far** (all families, all runs; ledger in
    `docs/feature_tests.json`). An earlier section's q was computed with the tests up to its date.
  - *Δρ power / other:* ΔSpearman inside power-conference (ACC, Big 12, Big Ten, Pac-12, SEC, as in
    `scoring/inputs.P5_CONFERENCES`) and other D1 players: the mid-major audit.
  - *Verdict:* **adds** (q ≤ 0.10 and above the noise level), **hurts** (q ≤ 0.10 and below it), or
    **no evidence**.

## Results

No families tested yet.

## 2026-12-19 — family `free_throws`: defined, not yet run

**Status: defined, not yet run.** Written before any feature value was computed or compared with an outcome.
Once committed, these definitions are fixed; a later fix gets a dated addendum, a new feature name, and both
results stay in the ledger.

**Why it might add to slot and age:** free throw percentage is a common college sign of shooting touch that may
carry to NBA shooting, and free throw rate is a sign of getting to the rim. Scouts see both, so slot may
already price them in; this tests whether anything is left over.

**Population:** the 2012–2021 prereg population (drafted, linked to a D1 college career with a pre-draft season
with minutes): 486 players.

**Data:** `college_player_seasons` (CBBD season totals, D1 teams only), seasons with ending year ≤ draft year
and minutes > 0. A player with two rows in one season (a mid-season transfer) has them summed. Season totals
don't depend on box scores, so the seasons with box-score gaps (2012, 2013, 2021) don't affect these features.
The earliest college season in the database is 2006, before any 2012 player's first season.
`data_through` = April 30 of the final season's ending year (D1 seasons end in early April), before draft day.

**Features** (5, so 6 tests with the whole-family test):

| Feature | Formula | Seasons | Small sample (flagged, value kept) | Missing when | Expected direction |
| --- | --- | --- | --- | --- | --- |
| `ft_pct_career` | Σ FTM ÷ Σ FTA | all pre-draft D1 seasons | career FTA < 100 | career FTA = 0 | + |
| `ft_pct_final` | FTM ÷ FTA | final pre-draft season (latest season ≤ draft year with minutes > 0) | FTA < 50 | FTA = 0 that season | + |
| `ft_pct_shrunk` | (Σ FTM + 100 × 0.698) ÷ (Σ FTA + 100) | all pre-draft D1 seasons | career FTA < 100 | never (no FTA → 0.698) | + |
| `ft_rate_career` | Σ FTA ÷ Σ FGA | all pre-draft D1 seasons | career FGA < 200 | career FGA = 0 | + (weaker) |
| `fta_per40_career` | 40 × Σ FTA ÷ Σ minutes | all pre-draft D1 seasons | career minutes < 500 | career minutes = 0 | + (expect little added) |

- **Expected directions, stated before any result:**
  - FT% features (`ft_pct_career`, `ft_pct_final`, `ft_pct_shrunk`): + for shooting touch. Slot may underrate it
    for low-volume shooters.
  - `ft_rate_career`: + for rim pressure and craft. This is a weaker expectation, because bigs who get fouled a lot
    can inflate it.
  - `fta_per40_career`: + for contact creation. Expect heavy overlap with usage, so little added value.
- + means players higher on this feature outperform their draft slot (value_over_slot), not just that they're better players.
- Directions are expectations only. The BH test stays two-sided, and the direction isn't changed afterward.
- **Sign column:** each result also reports the fitted sign: the sign of the feature's coefficient in
  value_over_slot ~ age + feature (+ missing indicator) fit on all 486 players, plus how many of the 10
  leave-one-class-out folds give the same sign. A sign opposite to the expected direction is marked
  "against expected direction". The sign doesn't change the verdict (adds / hurts / no evidence): a feature
  can add with the opposite sign, and that is reported as is.
- **Shrinkage constants, fixed now:** 0.698 is the D1 free throw percentage over all player-seasons
  2008–2021 in the database (69.77%, 2.98M attempts); 100 is the prior's weight in attempts, chosen up front,
  not tuned. It pulls low-volume shooters toward the D1 average rather than trusting 8-for-9.
- **Coverage from inputs only:** 485 of 486 have career FTA > 0 (and final-season FTA > 0). Small-sample counts:
  62 under 100 career FTA, 28 under 50 final-season FTA, 32 under 200 career FGA, 16 under 500 career minutes.
- **Evaluated by** `scoring/feature_eval.py` as fixed on Dec 17, 2026: baseline value over slot ~ age,
  leave-one-class-out, training-fold mean fill plus a missing indicator, permutation test and BH at 10% over
  the whole ledger. Exploratory, dev data, needs holdout confirmation.

## 2026-12-20 — family `free_throws`

**exploratory, dev data, needs holdout confirmation.** 486 players, 2012–2021 classes, leave-one-class-out. Baseline: value_over_slot ~ age. BH at 10% over 6 tests so far (all families).

| Test | Coverage | Small-sample | Spearman | ΔSpearman (95% CI) | Noise level | ΔR² (95% CI) | p raw | q (BH) | Δρ power / other | Fitted sign | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ft_pct_career` | 100% | 13% | +0.025 | +0.031 (-0.022 to +0.080) | +0.042 | -0.001 (-0.004 to +0.002) | 0.908 | 0.908 | +0.040 (n=365) / +0.009 (n=121) | + (10/10 folds; expected +) | no evidence |
| `ft_pct_final` | 100% | 6% | +0.022 | +0.027 (-0.036 to +0.082) | +0.046 | -0.000 (-0.004 to +0.004) | 0.834 | 0.908 | +0.034 (n=365) / +0.017 (n=121) | + (10/10 folds; expected +) | no evidence |
| `ft_pct_shrunk` | 100% | 13% | +0.024 | +0.013 (-0.029 to +0.053) | +0.043 | -0.001 (-0.003 to +0.001) | 0.754 | 0.908 | +0.027 (n=365) / -0.016 (n=121) | + (10/10 folds; expected +) | no evidence |
| `ft_rate_career` | 100% | 7% | -0.043 | +0.022 (-0.023 to +0.067) | +0.041 | -0.002 (-0.005 to +0.001) | 0.830 | 0.908 | +0.012 (n=365) / +0.048 (n=121) | − (9/10 folds; expected +), **against expected direction** | no evidence |
| `fta_per40_career` | 100% | 3% | -0.104 | +0.193 (+0.091 to +0.300) | +0.047 | +0.003 (-0.012 to +0.018) | 0.038 | 0.231 | +0.164 (n=365) / +0.285 (n=121) | − (10/10 folds; expected +), **against expected direction** | no evidence |
| `free_throws` (whole family) | 100% | 8% | — | +0.234 (+0.124 to +0.345) | +0.118 | +0.001 (-0.026 to +0.029) | 0.094 | 0.283 | +0.228 (n=365) / +0.263 (n=121) | — | no evidence |

## 2026-12-21 — family `shot_creation`: defined, not yet run

**Status: defined, not yet run.** Written before any feature value was computed or compared with an outcome.
Once committed, these definitions are fixed; a later fix gets a dated addendum, a new feature name, and both
results stay in the ledger.

**Why it might add to slot and age:** players who carry a big scoring load efficiently, without turning it over,
may be showing self-creation that translates. Slot may overrate high-volume, low-efficiency scorers and
underrate efficient high-load ones.

**Population:** the 2012–2021 prereg population, the same 486 players as `free_throws`.

**Data:** box scores (`player_game_stats`) from the final pre-draft season: the latest season ≤ draft year with
minutes > 0 in `college_player_seasons`, the same rule as `free_throws`. Only regular-season and conference-tournament
games with a box score count (`games.game_type`, `has_box_score = 1`); NCAA, NIT and other postseason games
are left out. A mid-season transfer's games for both teams count. `data_through` = the date of his last counted
game, before draft day.
- **Team totals** for usage and AST% are the sum of every player row for his team in that game. A game is used
  for them only when those rows add to ≥ 190 team minutes (an incomplete box score otherwise). 99.5% of
  team-games in 2008–2021 pass. Games that fail still count for the features that don't need team totals.
- **Usage** (input only) = 100 × (FGA + 0.44 × FTA + TOV) × (team MIN ÷ 5) ÷ (MIN × (team FGA + 0.44 × team
  FTA + team TOV)), summed over the usable games.
- **AST%** (input only) = 100 × AST ÷ ((MIN ÷ (team MIN ÷ 5)) × team FGM − FGM), summed over the usable games.
- **TS%** = PTS ÷ (2 × (FGA + 0.44 × FTA)). **D1 season-mean TS%** = the same ratio pooled over every D1 player
  row in that season's counted games, all teams.
- Usage, AST% and FT rate are not features here. Usage and AST% are only inputs to `load_efficiency` and
  `scorer_passer`.

**Features** (6, so 7 tests with the whole-family test):

| Feature | Formula | Small sample (flagged, value kept) | Missing when | Expected direction |
| --- | --- | --- | --- | --- |
| `pts_per40` | PTS × 40 ÷ MIN | MIN < 300 | MIN = 0 | + |
| `fga_per40` | FGA × 40 ÷ MIN | MIN < 300 | MIN = 0 | none |
| `tov_pct` | TOV ÷ (FGA + 0.44 × FTA + TOV) | plays (FGA + 0.44 × FTA + TOV) < 150 | plays = 0 | − |
| `load_efficiency` | (TS% − D1 season-mean TS%) × usage | MIN < 300 | no usable team-total game, or FGA + 0.44 × FTA = 0 | + |
| `scorer_passer` | AST% ÷ usage | MIN < 300 | no usable team-total game, or usage = 0 | none |
| `two_pt_rate` | (FGA − 3PA) ÷ FGA | FGA < 100 | FGA = 0 | none |

- **Expected directions, stated before any result:** `pts_per40` + and `load_efficiency` +, for efficient
  self-creation slot may underrate. `tov_pct` −, since fewer turnovers per play is better. No direction for
  `fga_per40`, `scorer_passer` or `two_pt_rate`.
- + means players higher on this feature outperform their draft slot (value_over_slot), not just that they're
  better players; − means players higher on it underperform their slot.
- Directions are expectations only. The BH test stays two-sided, and the direction isn't changed afterward.
- **Sign column:** as for `free_throws`. Each single-feature result reports the sign of its coefficient in
  value_over_slot ~ age + feature on all players and how many of the 10 folds agree. A sign opposite to a
  stated direction is marked "against expected direction"; "none" is never marked. The verdict doesn't use it.
- **Power / other split, from this family on:** power = ACC, Big 12, Big Ten, Pac-12, SEC and Big East, by the
  conference of his final pre-draft season. The Big East was added Dec 21, 2026, before this family's run. The
  `free_throws` results keep the split they were run with. PSI's own `P5_CONFERENCES` doesn't change.
- **Coverage from inputs only:** all 486 have counted box-score games in their final season, and all have at
  least one usable team-total game (6 have some games without one). Small-sample counts: 10 under 300 minutes,
  10 under 150 plays, 8 under 100 FGA.
- **Evaluated by** `scoring/feature_eval.py` as fixed on Dec 17, 2026, with the Dec 20 sign column: baseline
  value over slot ~ age, leave-one-class-out, training-fold mean fill plus a missing indicator, permutation test
  and BH at 10% over the whole ledger (6 tests so far, 13 after this family). Exploratory, dev data, needs
  holdout confirmation.

## 2026-12-21 — family `shot_creation`

**exploratory, dev data, needs holdout confirmation.** 486 players, 2012–2021 classes, leave-one-class-out. Baseline: value_over_slot ~ age. BH at 10% over 13 tests so far (all families).

| Test | Coverage | Small-sample | Spearman | ΔSpearman (95% CI) | Noise level | ΔR² (95% CI) | p raw | q (BH) | Δρ power / other | Fitted sign | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `pts_per40` | 100% | 2% | -0.109 | +0.210 (+0.108 to +0.315) | +0.044 | -0.002 (-0.019 to +0.015) | 0.022 | 0.250 | +0.194 (n=401) / +0.290 (n=85) | − (10/10 folds; expected +), **against expected direction** | no evidence |
| `fga_per40` | 100% | 2% | -0.070 | +0.154 (+0.060 to +0.254) | +0.048 | -0.002 (-0.014 to +0.012) | 0.121 | 0.393 | +0.135 (n=401) / +0.241 (n=85) | − (10/10 folds; expected none) | no evidence |
| `tov_pct` | 100% | 2% | -0.026 | +0.080 (+0.005 to +0.152) | +0.047 | -0.001 (-0.007 to +0.004) | 0.733 | 0.903 | +0.081 (n=401) / +0.116 (n=85) | − (10/10 folds; expected −) | no evidence |
| `load_efficiency` | 100% | 2% | -0.052 | +0.100 (+0.023 to +0.172) | +0.046 | -0.003 (-0.009 to +0.003) | 0.509 | 0.903 | +0.115 (n=401) / +0.000 (n=85) | − (10/10 folds; expected +), **against expected direction** | no evidence |
| `scorer_passer` | 100% | 2% | +0.043 | -0.033 (-0.076 to +0.010) | +0.041 | -0.006 (-0.010 to -0.002) | 0.294 | 0.638 | -0.042 (n=401) / -0.006 (n=85) | + (7/10 folds; expected none) | no evidence |
| `two_pt_rate` | 100% | 2% | -0.019 | -0.002 (-0.049 to +0.044) | +0.051 | -0.004 (-0.007 to -0.001) | 0.563 | 0.903 | -0.007 (n=401) / +0.029 (n=85) | − (8/10 folds; expected none) | no evidence |
| `shot_creation` (whole family) | 100% | 2% | — | +0.202 (+0.099 to +0.311) | +0.120 | -0.011 (-0.035 to +0.013) | 0.210 | 0.546 | +0.158 (n=401) / +0.370 (n=85) | — | no evidence |

## 2026-12-21 — family `defense_activity`: defined, not yet run

**Status: defined, not yet run.** Written before any feature value was computed or compared with an outcome.
Once committed, these definitions are fixed; a later fix gets a dated addendum, a new feature name, and both
results stay in the ledger.

**Why it might add to slot and age:** steals and blocks per minute are signs of anticipation, quickness and
length that box scores catch before scouts fully price them in. Foul rate is a sign of discipline and
positioning. Scouts see all three, so slot may already price them in; this tests whether anything is left over.

**Population:** the 2012–2021 prereg population, the same 486 players as `free_throws`.

**Data:** `college_player_seasons` (CBBD season totals, D1 teams only), using the same rules as `free_throws`:
seasons with ending year ≤ draft year and minutes > 0, a mid-season transfer's two rows summed, and
`data_through` = April 30 of the final season's ending year. Season totals don't depend on box scores, so the
2012, 2013 and 2021 box-score gaps don't matter here.

**Features** (3, so 4 tests with the whole-family test):

| Feature | Formula | Seasons | Small sample (flagged, value kept) | Missing when | Expected direction |
| --- | --- | --- | --- | --- | --- |
| `stl_per40` | 40 × Σ STL ÷ Σ minutes | all pre-draft D1 seasons | career minutes < 500 | career minutes = 0 | + |
| `blk_per40` | 40 × Σ BLK ÷ Σ minutes | all pre-draft D1 seasons | career minutes < 500 | career minutes = 0 | + |
| `pf_per40` | 40 × Σ PF ÷ Σ minutes | all pre-draft D1 seasons | career minutes < 500 | career minutes = 0 | − |

- **Expected directions, stated by Omar before any result:** steals +, blocks +, fouls −.
- + means players higher on this feature outperform their draft slot (value_over_slot), not just that they're
  better players; − means players higher on it underperform their slot.
- Directions are expectations only. The BH test stays two-sided, and the direction isn't changed afterward.
- **Sign column and power split:** as for `shot_creation`. Fitted sign with fold agreement, marked when it goes
  against a stated direction. Power = ACC, Big 12, Big Ten, Pac-12, SEC and Big East.
- **Known overlap:** blocks and fouls both run high for bigs, and steals for guards. Position isn't in the
  baseline, so a result may partly be a position effect. That's reported, not adjusted.
- **Coverage from inputs only:** all 486 have career minutes, with no missing steals, blocks or fouls.
  16 are under 500 career minutes. 1 has 0 career steals and 1 has 0 career blocks (values of 0, not missing).
- **Evaluated by** `scoring/feature_eval.py` as fixed on Dec 17, 2026, with the Dec 20 sign column and the
  Dec 21 power split: baseline value over slot ~ age, leave-one-class-out, training-fold mean fill plus a
  missing indicator, permutation test and BH at 10% over the whole ledger (13 tests so far, 17 after this
  family). Exploratory, dev data, needs holdout confirmation.

## 2026-12-21 — family `defense_activity`

**exploratory, dev data, needs holdout confirmation.** 486 players, 2012–2021 classes, leave-one-class-out. Baseline: value_over_slot ~ age. BH at 10% over 17 tests so far (all families).

| Test | Coverage | Small-sample | Spearman | ΔSpearman (95% CI) | Noise level | ΔR² (95% CI) | p raw | q (BH) | Δρ power / other | Fitted sign | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `stl_per40` | 100% | 3% | -0.004 | +0.019 (-0.034 to +0.074) | +0.047 | -0.003 (-0.006 to +0.001) | 0.752 | 0.945 | +0.010 (n=401) / +0.079 (n=85) | − (9/10 folds; expected +), **against expected direction** | no evidence |
| `blk_per40` | 100% | 3% | -0.049 | +0.086 (+0.017 to +0.152) | +0.039 | -0.002 (-0.008 to +0.005) | 0.564 | 0.945 | +0.099 (n=401) / +0.007 (n=85) | − (10/10 folds; expected +), **against expected direction** | no evidence |
| `pf_per40` | 100% | 3% | -0.017 | +0.088 (+0.004 to +0.170) | +0.042 | -0.002 (-0.010 to +0.007) | 0.575 | 0.945 | +0.089 (n=401) / +0.126 (n=85) | − (10/10 folds; expected −) | no evidence |
| `defense_activity` (whole family) | 100% | 3% | — | +0.095 (+0.005 to +0.183) | +0.096 | -0.008 (-0.019 to +0.002) | 0.993 | 0.993 | +0.100 (n=401) / +0.127 (n=85) | — | no evidence |

## 2026-12-21 — power check (not a ledger test)

Synthetic features planted in the real dev population (486 players, 2012–2021), each run through the same leave-one-class-out fit and permutation test (100 tries per size, 500 permutations each). **Not counted in BH.** The BH bar for a lone feature with 17 tests in the ledger is p ≤ 0.0056.

| Planted correlation with value_over_slot | Median Spearman seen | Median ΔSpearman above noise | Caught at p ≤ 0.05 | Caught at the BH bar |
| --- | --- | --- | --- | --- |
| 0.00 | +0.000 | +0.002 | 4% | 0% |
| 0.05 | +0.049 | +0.073 | 23% | 4% |
| 0.10 | +0.095 | +0.148 | 62% | 24% |
| 0.15 | +0.146 | +0.206 | 83% | 54% |
| 0.20 | +0.185 | +0.251 | 99% | 88% |
| 0.30 | +0.281 | +0.351 | 100% | 100% |

## 2026-12-22 — family `free_throws` (framework v2)

**exploratory, dev data, needs holdout confirmation.** 486 players, 2012–2021 classes, leave-one-class-out. Baseline: value_over_slot ~ log(pick) + age. BH at 10% over 6 tests so far (v2 ledger only).

| Test | Coverage | Small-sample | Spearman | ΔSpearman (95% CI) | Noise level | ΔR² (95% CI) | p raw | q (BH) | Δρ power / other | Fitted sign | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ft_pct_career` | 100% | 13% | +0.025 | -0.011 (-0.035 to +0.010) | -0.010 | -0.001 (-0.004 to +0.003) | 0.913 | 0.953 | -0.009 (n=401) / -0.012 (n=85) | + (10/10 folds; expected +) | no evidence |
| `ft_pct_final` | 100% | 6% | +0.022 | -0.011 (-0.038 to +0.016) | -0.010 | -0.000 (-0.005 to +0.004) | 0.953 | 0.953 | -0.011 (n=401) / +0.003 (n=85) | + (10/10 folds; expected +) | no evidence |
| `ft_pct_shrunk` | 100% | 13% | +0.024 | -0.013 (-0.030 to +0.004) | -0.009 | -0.001 (-0.004 to +0.001) | 0.828 | 0.953 | -0.009 (n=401) / -0.025 (n=85) | + (10/10 folds; expected +) | no evidence |
| `ft_rate_career` | 100% | 7% | -0.043 | -0.011 (-0.026 to +0.003) | -0.010 | -0.002 (-0.004 to -0.000) | 0.944 | 0.953 | -0.013 (n=401) / -0.001 (n=85) | − (6/10 folds; expected +), **against expected direction** | no evidence |
| `fta_per40_career` | 100% | 3% | -0.104 | +0.013 (-0.055 to +0.080) | -0.010 | +0.001 (-0.011 to +0.014) | 0.230 | 0.861 | -0.040 (n=401) / +0.244 (n=85) | − (10/10 folds; expected +), **against expected direction** | no evidence |
| `free_throws` (whole family) | 100% | 8% | — | +0.019 (-0.074 to +0.114) | -0.022 | -0.001 (-0.027 to +0.024) | 0.287 | 0.861 | -0.029 (n=401) / +0.230 (n=85) | — | no evidence |

## 2026-12-22 — family `shot_creation` (framework v2)

**exploratory, dev data, needs holdout confirmation.** 486 players, 2012–2021 classes, leave-one-class-out. Baseline: value_over_slot ~ log(pick) + age. BH at 10% over 13 tests so far (v2 ledger only).

| Test | Coverage | Small-sample | Spearman | ΔSpearman (95% CI) | Noise level | ΔR² (95% CI) | p raw | q (BH) | Δρ power / other | Fitted sign | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `pts_per40` | 100% | 2% | -0.109 | +0.014 (-0.058 to +0.087) | -0.011 | -0.004 (-0.018 to +0.010) | 0.201 | 0.731 | -0.024 (n=401) / +0.193 (n=85) | − (10/10 folds; expected +), **against expected direction** | no evidence |
| `fga_per40` | 100% | 2% | -0.070 | +0.005 (-0.060 to +0.070) | -0.012 | -0.002 (-0.014 to +0.011) | 0.361 | 0.731 | -0.033 (n=401) / +0.172 (n=85) | − (10/10 folds; expected none) | no evidence |
| `tov_pct` | 100% | 2% | -0.026 | +0.003 (-0.033 to +0.038) | -0.011 | -0.001 (-0.007 to +0.005) | 0.450 | 0.731 | -0.008 (n=401) / +0.066 (n=85) | − (10/10 folds; expected −) | no evidence |
| `load_efficiency` | 100% | 2% | -0.052 | -0.008 (-0.028 to +0.012) | -0.010 | -0.003 (-0.005 to -0.000) | 0.938 | 0.953 | -0.008 (n=401) / -0.022 (n=85) | − (7/10 folds; expected +), **against expected direction** | no evidence |
| `scorer_passer` | 100% | 2% | +0.043 | -0.031 (-0.056 to -0.007) | -0.009 | -0.006 (-0.011 to -0.002) | 0.262 | 0.731 | -0.034 (n=401) / -0.014 (n=85) | + (8/10 folds; expected none) | no evidence |
| `two_pt_rate` | 100% | 2% | -0.019 | -0.025 (-0.046 to -0.005) | -0.011 | -0.004 (-0.008 to -0.001) | 0.424 | 0.731 | -0.027 (n=401) / -0.025 (n=85) | − (7/10 folds; expected none) | no evidence |
| `shot_creation` (whole family) | 100% | 2% | — | +0.006 (-0.076 to +0.091) | -0.028 | -0.013 (-0.036 to +0.008) | 0.391 | 0.731 | -0.059 (n=401) / +0.278 (n=85) | — | no evidence |

## 2026-12-22 — family `defense_activity` (framework v2)

**exploratory, dev data, needs holdout confirmation.** 486 players, 2012–2021 classes, leave-one-class-out. Baseline: value_over_slot ~ log(pick) + age. BH at 10% over 17 tests so far (v2 ledger only).

| Test | Coverage | Small-sample | Spearman | ΔSpearman (95% CI) | Noise level | ΔR² (95% CI) | p raw | q (BH) | Δρ power / other | Fitted sign | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `stl_per40` | 100% | 3% | -0.004 | -0.006 (-0.026 to +0.014) | -0.009 | -0.003 (-0.006 to -0.000) | 0.849 | 0.953 | -0.015 (n=401) / +0.055 (n=85) | − (9/10 folds; expected +), **against expected direction** | no evidence |
| `blk_per40` | 100% | 3% | -0.049 | -0.018 (-0.049 to +0.009) | -0.009 | -0.003 (-0.008 to +0.003) | 0.592 | 0.953 | -0.012 (n=401) / -0.051 (n=85) | − (10/10 folds; expected +), **against expected direction** | no evidence |
| `pf_per40` | 100% | 3% | -0.017 | +0.000 (-0.051 to +0.050) | -0.010 | -0.001 (-0.010 to +0.009) | 0.582 | 0.953 | -0.001 (n=401) / +0.021 (n=85) | − (10/10 folds; expected −) | no evidence |
| `defense_activity` (whole family) | 100% | 3% | — | -0.025 (-0.080 to +0.028) | -0.018 | -0.008 (-0.018 to +0.003) | 0.807 | 0.953 | -0.037 (n=401) / +0.035 (n=85) | — | no evidence |

## 2026-12-22 — Framework v2 summary (draft slot in the baseline)

**exploratory, dev data, needs holdout confirmation.** Pre-registered in docs/FRAMEWORK_V2_PREREG.md. BH over the v2 ledger only (17 tests). The v1 results above are unchanged.

**1. Baseline check.** Out-of-fold Spearman: v1 (age) -0.082, v2 (log(pick) + age) +0.150. log(pick) coefficient on all players: +0.258 (same sign in 10/10 folds).

**2. How much each feature tracks pick** (Spearman with log(pick)):

| Feature | ρ with log(pick) |
| --- | --- |
| `blk_per40` | -0.128 |
| `fga_per40` | -0.016 |
| `ft_pct_career` | +0.050 |
| `ft_pct_final` | +0.088 |
| `ft_pct_shrunk` | +0.094 |
| `ft_rate_career` | -0.105 |
| `fta_per40_career` | -0.173 |
| `load_efficiency` | -0.152 |
| `pf_per40` | +0.041 |
| `pts_per40` | -0.118 |
| `scorer_passer` | +0.062 |
| `stl_per40` | -0.119 |
| `tov_pct` | -0.024 |
| `two_pt_rate` | -0.048 |

**3. v1 vs v2, test by test:**

| Family | Test | v1 ΔSpearman | v1 p | v1 q | v1 verdict | v2 ΔSpearman | v2 p | v2 q | v2 verdict | Fitted sign v1 → v2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| free_throws | `ft_pct_career` | +0.031 | 0.908 | 0.965 | no evidence | -0.011 | 0.913 | 0.953 | no evidence | + → + |
| free_throws | `ft_pct_final` | +0.027 | 0.834 | 0.945 | no evidence | -0.011 | 0.953 | 0.953 | no evidence | + → + |
| free_throws | `ft_pct_shrunk` | +0.013 | 0.754 | 0.945 | no evidence | -0.013 | 0.828 | 0.953 | no evidence | + → + |
| free_throws | `ft_rate_career` | +0.022 | 0.830 | 0.945 | no evidence | -0.011 | 0.944 | 0.953 | no evidence | − → − |
| free_throws | `fta_per40_career` | +0.193 | 0.038 | 0.327 | no evidence | +0.013 | 0.230 | 0.953 | no evidence | − → − |
| free_throws | `free_throws` | +0.234 | 0.094 | 0.514 | no evidence | +0.019 | 0.287 | 0.953 | no evidence | — → — |
| shot_creation | `pts_per40` | +0.210 | 0.022 | 0.327 | no evidence | +0.014 | 0.201 | 0.953 | no evidence | − → − |
| shot_creation | `fga_per40` | +0.154 | 0.121 | 0.514 | no evidence | +0.005 | 0.361 | 0.953 | no evidence | − → − |
| shot_creation | `tov_pct` | +0.080 | 0.733 | 0.945 | no evidence | +0.003 | 0.450 | 0.953 | no evidence | − → − |
| shot_creation | `load_efficiency` | +0.100 | 0.509 | 0.945 | no evidence | -0.008 | 0.938 | 0.953 | no evidence | − → − |
| shot_creation | `scorer_passer` | -0.033 | 0.294 | 0.834 | no evidence | -0.031 | 0.262 | 0.953 | no evidence | + → + |
| shot_creation | `two_pt_rate` | -0.002 | 0.563 | 0.945 | no evidence | -0.025 | 0.424 | 0.953 | no evidence | − → − |
| shot_creation | `shot_creation` | +0.202 | 0.210 | 0.714 | no evidence | +0.006 | 0.391 | 0.953 | no evidence | — → — |
| defense_activity | `stl_per40` | +0.019 | 0.752 | 0.945 | no evidence | -0.006 | 0.849 | 0.953 | no evidence | − → − |
| defense_activity | `blk_per40` | +0.086 | 0.564 | 0.945 | no evidence | -0.018 | 0.592 | 0.953 | no evidence | − → − |
| defense_activity | `pf_per40` | +0.088 | 0.575 | 0.945 | no evidence | +0.000 | 0.582 | 0.953 | no evidence | − → − |
| defense_activity | `defense_activity` | +0.095 | 0.993 | 0.993 | no evidence | -0.025 | 0.807 | 0.953 | no evidence | — → — |

**4. The expectation from the pre-registration** (volume features move toward zero or change sign; distance of ΔSpearman from its noise level):

| Test | v1 | v2 | Moved toward zero | Fitted sign v1 → v2 |
| --- | --- | --- | --- | --- |
| `pts_per40` | 0.165 | 0.026 | yes | − → − |
| `fga_per40` | 0.106 | 0.017 | yes | − → − |
| `fta_per40_career` | 0.146 | 0.023 | yes | − → − |

**Note on item 1 (added Dec 22, 2026, after the run; descriptive, changes no result).** The pre-registration read a
non-zero log(pick) coefficient as "M0's slope was off". A check after the run shows that reading is wrong. On its
own, log(pick) has slope +0.002 against value over slot: M0's slope fits. The +0.26 appears only next to age,
because age and log(pick) move together (ρ = 0.49; older players go later) and M0 has no age term. So the
pick-related leftover in v1 came through age, not through M0's slope. The conclusion is the same: in v1 a feature
tied to pick could stand in for it, and the volume features did (ρ with log(pick) −0.12 to −0.17). See the
addendum in docs/FRAMEWORK_V2_PREREG.md.
