# PSI v2 — pre-registration

**Status: Fixed on Dec 17, 2026.** Drafted Dec 10, 2026; decisions settled by Omar on Dec 17, 2026. Nothing
below may change after a v2 result is seen. Any later change goes in a dated addendum at the end of this file,
and both versions (as fixed here and as changed) are reported.

## 1. The question

v1 lost clearly to draft slot (Spearman with Year-3 minutes 0.15–0.18 vs 0.58–0.62; `docs/PHASE2_RESULT.md`).
Beating slot outright isn't a realistic bar: slot already contains film, interviews and medicals.

**v2 asks: does PSI add anything on top of draft slot?** Among players picked in about the same place, do the
ones PSI rates higher play more in Year 3?

## 2. What has already been seen (why the test set is what it is)

- **2012–2021 classes:** v1 results are known: overall correlations, quintiles, and each component's
  correlation (Production 0.14, Risk 0.09, Skills 0.08, Physical 0.08). Anything tuned on these classes is
  tuned with that knowledge, so **2012–2021 is development data only**. Results there are reported as
  in-sample and never used to judge v2.
- **2022 and 2023 classes: the holdout.** v1 PSI exists for them (it's served by the public API), but PSI has
  never been compared with their NBA outcomes by this project. Their Year-3 seasons (2024-25 and 2025-26) are
  complete in the database. 89 picks are linked to a college career (43 and 46).
  **Holdout exposure, in Omar's words (Dec 17, 2026): "I have NOT compared 2022–2023 PSI ranks with how those
  players turned out."** No 2022–2023 outcome was computed or looked at while this file was written.
- **Later confirmations (same frozen model, no refit):** the 2024 class after the 2026-27 season ends
  (April 2027), the 2025 class after 2027-28. The 2027 class is scored and committed **before the June 2027
  draft**, and checked after its Year-3 season.

## 3. Outcome (unchanged from v1)

**Year-3 minutes:** total regular-season NBA minutes in the third season (draft year + 2), 0 if he didn't
play. Same population rule as v1: drafted, linked to a D1 college career, with a final pre-draft season.

**Also reported, not used to judge:** total minutes over Years 1–3 (less noisy than one season), plus the
secondary outcomes listed in section 6.

## 4. Input fixes allowed before the run

These fill holes in v1's inputs. They are built and tested **on 2012–2021 only**, after this document is
committed and before the holdout run; holdout inputs are built by the same code, but holdout outcomes are not
computed until the run.

1. **Birth dates for 2022 and later.** Run `python -m ingest.nba_bio --drafted 2022 --to 2027`. In Arm 1, v1's
   rule stays: no NBA.com birth date → class age 19.5 and `age_source = none`. Arm 2 handles a missing age
   like any other missing input (section 5).
2. **AST%, STL% and BLK%** from per-game box scores, over the same games v1 uses (final pre-draft season,
   through the conference tournament, games with box scores only):
   - AST% = AST ÷ ((MIN ÷ (team MIN ÷ 5)) × team FGM − FGM)
   - STL% = STL × (team MIN ÷ 5) ÷ (MIN × opponent possessions)
   - BLK% = BLK × (team MIN ÷ 5) ÷ (MIN × (opponent FGA − opponent 3PA))
   - Possessions = FGA − OREB + TOV + 0.44 × FTA (player rows only, as in the opponent report)
   - Fewer than 10 games with box scores in that season → missing (Arm 1: the scorer's neutral default;
     Arm 2: the 2012–2021 mean, section 5)
3. **Position for "F" with no combine position** (Arm 1 only; Arm 2 has no position input). One rule for the
   project: the existing estimate `position_est_v1` (rule `height_weight_v1`, `scoring/position.py`, logged
   Dec 11, 2026). It applies when a prospect's best label (combine first, else his final pre-draft CBBD season)
   is a bare "F". Its cutoff is 79.25 in barefoot combine height, neutral within ±0.75 in, combined with a
   weight lean (230 lb and up PF, 220 lb and down SF).
   - `position_est_v1` = SF or PF → that position.
   - `position_est_v1` = F-ambiguous (leans disagree or both neutral) → barefoot combine height ≥ 79.25 in → PF,
     otherwise SF.
   - No barefoot combine height → SF, as in v1.

   Uses only pre-draft information. The Dec 10 draft proposed 81 in; it was replaced by 79.25 in so the
   project has one forward cutoff. `position_est` v2 (with the college role lean) is not used here.
4. **Team strength.** Each college team's SRS for that season: average scoring margin adjusted for opponents,
   solved from that season's D1 games with box scores (least squares, home court not modeled). Used only by
   Arm 2 (section 5).

## 5. Two arms, both scored once on the holdout

Both are reported side by side, whichever looks better. Neither replaces the other.

**Arm 1 — PSI v1.1: v1 with fixed inputs.** The v1 scorers and weights, unchanged, with fixes 1–3 above.
Intangibles and Team Fit stay neutral at 50. This tests whether v1 lost because of missing inputs.

**Arm 2 — PSI v2: a fitted model.** Ridge regression of log(1 + Year-3 minutes) on these pre-draft inputs,
each standardized on 2012–2021:

| Group | Inputs |
| --- | --- |
| Age | age on June 25 of the draft year |
| Size | height without shoes, wingspan − height (missing → 2012–2021 mean, plus a "no combine" indicator) |
| Scoring | points per 40, TS%, usage |
| Shooting | 3PA per FGA, FT% |
| Passing and defense | AST%, STL%, BLK%, AST/TOV |
| Rebounding | rebounds per 40 |
| Context | team SRS, games-played share |

- **No draft slot or other market information** goes into PSI (core rule: market data never moves talent
  scores). Slot enters only in the evaluation below.
- Missing inputs other than size → the 2012–2021 mean for that input.
- Ridge penalty chosen by leave-one-class-out cross-validation within 2012–2021, from
  {0.1, 1, 10, 100, 1000}; ties go to the larger penalty.
- Fit once on 2012–2021, then frozen. PSI v2 = the model's prediction, shown as a 0–100 percentile against
  2012–2021 prospects.
- **Ridge only.** No XGBoost or other flexible model in v2. With about 490 training players (486 in Phase 2's
  Run A), a flexible model would mostly fit noise; a linear model is the honest first test.

## 6. How the holdout is judged

**Primary measure, per arm.** Two small linear models fit on 2012–2021, predicting log(1 + Year-3 minutes):

- M0: log(pick)
- M1: log(pick) + PSI (standardized)

For Arm 2, M1 is fit on out-of-fold PSI v2 for 2012–2021 (leave-one-class-out, the chosen penalty), because
in-sample predictions would overstate PSI's weight in M1. Arm 1 has no fitting, so its PSI is used as is.
Apply both to the holdout. **Δ = Spearman(M1, minutes) − Spearman(M0, minutes)**, with a 95% interval from
2,000 paired bootstrap resamples of holdout players (seed 2027).

- **"Adds information"** only if the interval's lower end is above 0.
- Otherwise the result is **"no evidence PSI adds to draft slot"**, reported in those words.

**Also reported, not used to judge:**

- Partial Spearman of PSI with minutes, holding log(pick) fixed
- Spearman of PSI with minutes inside pick bands 1–14, 15–30, 31–60
- PSI alone vs slot alone, comparable to v1's table
- The same numbers on 2012–2021, labeled in-sample
- Residuals (minutes vs M0) by power-conference vs other D1: the mid-major audit
- Players with `missing_box_flag` and `age_source = none`, counted
- **Years in the NBA** through the latest finished season (2025-26): seasons with at least one regular-season
  NBA game, from the draft season on. Spearman with PSI, overall and holding log(pick) fixed.
- **Value over slot:** Year-3 minutes minus M0's prediction (converted back to minutes: e^prediction − 1),
  averaged by PSI quintile within the holdout.

**Limits stated up front.** 89 holdout players is small. A real but modest gain (Δ around 0.05) would likely
not clear the bar, so a null result is weak evidence that PSI adds nothing, not proof. The 2024, 2025 and
2027 classes exist to add evidence without refitting.

## 7. Out of scope for v2

Each of these gets its own pre-registration later, so v2 stays one clean test:

- **Mental proxies:** splits by opponent strength, game-to-game consistency, bounce-back after poor games.
- **Injury history and reinjury risk.**
- **Team fit and opportunity controls** (depth chart, minutes available on the drafting team).
- **Athletic drill tests** (combine agility, sprint and vertical tests).

## 8. Order of work

1. Decisions settled and this file committed with a PROJECT_LOG entry (Dec 17, 2026).
   **Nothing is scored before that commit.**
2. Input fixes (section 4), with tests, checked on 2012–2021 only.
3. Arm 2 fit on 2012–2021; the frozen model and its coefficients committed before the holdout run.
4. One holdout run for both arms. Results written to `docs/PSI_V2_RESULT.md` as they come out.
5. The 2027 class scored with both frozen arms and committed before the draft.

## Addendum (Dec 25, 2026): birth dates for Arm 2's missing ages

Written before the Arm 2 fit (section 8, step 3). Nothing has been fit and no outcome has been read for it.

Twenty 2012–2021 prospects in Arm 2's training set have no NBA.com birth date. Under section 5 their age would
be the 2012–2021 mean. Instead, Arm 2 uses the birth dates below, gathered and checked by hand (no new pulls).

- **Arm 2 only.** The dates live in `scoring/psi_v2_birth_dates.json` and are read only by Arm 2's age input.
  `prospects.birth_date` is not changed, so v1, Arm 1 (v1's 19.5 rule, section 4.1) and the feature-test
  ledgers stay as published.
- **NBA.com first.** A date here is used only when NBA.com has none.
- **All 20 are 2012–2021 players.** No holdout player is affected.
- `scoring.psi_v2 --fit` refuses while any row is still marked for checking. Both flagged rows (Osby, Thames) were settled on Dec 25, 2026, before the fit.

| Class | Player | College (final season) | Birth date | Check |
| --- | --- | --- | --- | --- |
| 2012 | Marcus Denmon | Missouri (2012) | 1990-03-20 | |
| 2013 | Alex Oriakhi | Missouri (2013) | 1990-06-21 | |
| 2013 | Arsalan Kazemi | Oregon (2013) | 1990-04-22 | |
| 2013 | Colton Iverson | Colorado State (2013) | 1989-06-29 | |
| 2013 | Deshaun Thomas | Ohio State (2013) | 1991-08-29 | |
| 2013 | Romero Osby | Oklahoma (2013) | 1990-05-07 | Settled: was 1990-05-01 before checking his bio |
| 2014 | Alec Brown | Green Bay (2014) | 1992-07-23 | |
| 2014 | DeAndre Daniels | UConn (2014) | 1992-04-15 | |
| 2014 | Xavier Thames | San Diego State (2014) | 1991-01-19 | Settled: kept over Wikipedia's 1991-01-09 |
| 2015 | Aaron White | Iowa (2015) | 1992-09-10 | |
| 2015 | Cady Lalanne | Massachusetts (2015) | 1992-04-22 | |
| 2015 | JP Tokoto | North Carolina (2015) | 1993-09-15 | |
| 2015 | Marcus Thornton | William & Mary (2015) | 1993-02-09 | |
| 2015 | Olivier Hanlan | Boston College (2015) | 1993-02-15 | |
| 2015 | Sir'Dominic Pointer | St. John's (2015) | 1992-05-06 | |
| 2015 | Tyler Harvey | Eastern Washington (2015) | 1993-07-17 | |
| 2016 | Isaiah Cousins | Oklahoma (2016) | 1994-03-13 | |
| 2018 | Justin Jackson | Maryland (2018) | 1997-02-18 | |
| 2019 | Jaylen Hands | UCLA (2019) | 1999-02-12 | |
| 2020 | Justinian Jessup | Boise State (2020) | 1998-05-23 | |
