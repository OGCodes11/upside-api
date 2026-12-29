# Pre-registration: feature framework v2 (draft slot in the baseline)

**Status: approved by Omar Dec 22, 2026. Not built, not run.** Once it's committed,
nothing below changes. A fix would be a dated addendum, and the original stays.

Written Dec 22, 2026. "v2" here means version 2 of the feature framework (`scoring/feature_eval.py`). It has
nothing to do with PSI v2, which stays exactly as `docs/PSI_V2_PREREG.md` fixed it.

## 1. Why: the residual problem

The v1 framework (logged Dec 17, 2026) works in two steps:

1. The target, value over slot, is log(1 + Year-3 minutes) minus M0's prediction from log(pick). M0 is fit
   leave-one-class-out, so each class's slot prediction comes from the other classes.
2. A feature is tested against the baseline **value_over_slot ~ age**. Draft slot doesn't appear in step 2.

If M0's log(pick) curve is slightly off (too steep or too flat), what's left over still depends on pick. Most
college stats that matter also depend on pick: high-volume scorers go early. So in step 2 a feature can pick up
M0's error instead of anything the slot missed, and the sign can go either way. Testing the feature next to
pick in the same model fixes this. That's the standard way to ask "does this add anything beyond the slot",
and an outside review of the project (Dec 22) made the same point.

**v2 change, the only one:** the baseline becomes **value_over_slot ~ log(pick) + age**, and each test becomes
that baseline plus the feature (or the family's features).

Because value over slot already subtracts a × log(pick), adding log(pick) to step 2 lets each training fold
correct M0's slope. It can only reduce the pick-related leftover, never add to it.

## 2. What we've already seen (exposure statement)

All of v1 has been seen: the 17 tests in `docs/feature_tests.json`, their results in `docs/FEATURE_RESULTS.md`,
the power check, and the pre-registered volume test on 2010–2011 (`docs/VOLUME_RESULT.md`, did not pass).

The reason for v2 came partly from those results. The strongest v1 features (points per 40, FTA per 40, about
−0.10) were negative, and volume correlates with pick, so part of that sign could come from M0's error. That
idea was formed after seeing the results. So v2 is still **exploratory, on dev data**, and a v2 result can't
confirm anything without new data.

**Expectation, written down so the comparison is honest (it doesn't decide anything):** tests whose features
correlate with pick (the volume features: `pts_per40`, `fga_per40`, `fta_per40_career`) move toward zero or
change sign. Tests whose features barely correlate with pick change little.

**Omar's exposure statement (Dec 22, 2026), verbatim:** "haven't compared". Recorded to mean that apart from the
v1 results listed above, he hasn't compared features against draft position or against v2-style fits.

## 3. Fixed: what stays exactly as in v1

- **Data:** draft classes 2012–2021, the prereg population (`player_outcomes.in_prereg_population = 1`), 486
  players. The holdout guard runs before any outcome is read: asking for 2022 or 2023 raises. 2010–2011 aren't
  used (they were the volume test's confirmation classes).
- **Target:** `player_outcomes.value_over_slot` as stored, with M0 not refit.
- **Feature values:** the stored `prospect_features` rows, as built for v1. No feature is rebuilt, changed or
  added.
- **Cross-validation:** leave-one-class-out, with an OLS fit on the other nine classes.
- **Missing values:** the training folds' mean plus a 0/1 missing indicator, as in v1. log(pick) and age are
  filled the same way; pick is never missing in this population.
- **Score:** Spearman and R² of the out-of-fold predictions with value over slot, reported as the change against
  the v2 baseline.
- **Interval:** 2,000 paired bootstrap resamples of players, seed 2027. Reported only.
- **p-value:** the same permutation test. The feature block is shuffled among players of the same draft class
  2,000 times (seed 2027) and the whole fit is rerun. log(pick) and age are **not** shuffled.
  - *Known limit, accepted up front:* shuffling breaks the feature's link to pick. A feature that only repeats
    pick adds about nothing in both the real and the shuffled fits, so it still gets no credit. An exact
    version (shuffling the part of the feature that pick doesn't explain) isn't used, so v1 and v2 stay
    comparable and only one p-value is ever computed.
- **Verdict:** "adds" or "hurts" needs BH q ≤ 0.10 in that direction from the noise level, otherwise "no
  evidence". It's the same `verdict()` function.
- **Fitted sign column:** the feature's coefficient sign in y ~ log(pick) + age + feature on all players, plus how
  many folds agree, marked when it's opposite to the family's EXPECTED direction. It's reported only.
- Every result is labeled "exploratory, dev data, needs holdout confirmation".

## 4. Fixed: what gets run

- **The same 17 tests**, in the same family groupings and the same order:
  - free_throws: 5 single features + the family.
  - shot_creation: 6 single features + the family.
  - defense_activity: 3 single features + the family.
- **Run once**, after the code passes its tests. A rerun needs a written reason, which is appended to the
  results. The first numbers are the ones reported.
- **No new features or families** in this run. Anything new goes into the v2 ledger later, under v2 rules.
- **The volume test is not rerun.** Rerunning it on 2010–2011 under a different model would be fitting after
  the fact. Its result stays as published.

## 5. Fixed: separate ledger and multiple testing

- **New ledger file:** `docs/feature_tests_v2.json`. The v1 ledger (`docs/feature_tests.json`) and the v1
  results stay as they are. They aren't edited, re-scored or deleted.
- **BH at 10% runs over the v2 ledger only:** the 17 reruns now, plus any later v2 tests. That's the same bar
  the 17 v1 tests faced together.
- v1 and v2 are two views of the same question, so neither can count as confirming the other.

## 6. Fixed: what gets reported

A new section in `docs/FEATURE_RESULTS.md`, "Framework v2 (draft slot in the baseline)":

1. **Baseline check:** the v2 baseline's out-of-fold Spearman next to v1's (age only). Also the log(pick)
   coefficient fit on all players, with how many folds agree on its sign. A clearly non-zero coefficient means
   M0's slope was off in dev.
2. **How much each feature tracks pick:** the Spearman of each feature with log(pick), on the 486 players.
3. **The results table:** same columns as v1, plus v1's ΔSpearman, p and verdict next to v2's, test by test.
4. **The expectation from section 2, scored plainly:** did the volume features move toward zero or not?

Then a project log entry. A v2 "adds" still only makes a feature a v3 candidate. A v3 candidate needs its own
pre-registration and a check on new data.

## 7. Code changes (planned, not written yet)

- `scoring/feature_eval.py`: a `--framework v1|v2` option. **v1 stays the default**, so the published v1
  results can still be reproduced exactly. v2 adds log(pick) to the baseline columns (and the fitted-sign fit)
  and writes to `docs/feature_tests_v2.json`.
- `load_population` already reads pick, so no new query is needed.
- Tests (fixtures only):
  - v1 output is unchanged by the new code;
  - v2 puts log(pick) in the baseline and in every test;
  - on made-up data where the target depends on pick through a mis-specified slope, v2 removes a feature's
    fake signal that v1 shows;
  - the v2 ledger is separate from the v1 ledger;
  - the holdout guard still raises for 2022 and 2023.

## 8. Approval

- [x] Omar's exposure line (section 2): "haven't compared"
- [x] Omar approves this document as written (Dec 22, 2026)
- [ ] Committed alone, before any v2 code is written or run

## Addendum (Dec 22, 2026, after the run)

Section 6, item 1 said a clearly non-zero log(pick) coefficient "means M0's slope was off". That reading is
wrong. After the run: log(pick) alone has slope +0.002 against value over slot (M0's slope fits). The v2
coefficient (+0.26, 10/10 folds) appears only alongside age, because age and log(pick) correlate (ρ = 0.49) and
M0 has no age term. No method, run or verdict changes; only the interpretation of that one number. The original
text above stays as written.
