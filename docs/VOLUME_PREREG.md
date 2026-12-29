# Pre-registration: college scoring volume per minute vs value over slot

**Status: approved by Omar Dec 22, 2026. Not run.** Once it's committed, nothing below
changes. A fix would be a dated addendum, and the original stays.

Written Dec 22, 2026, before any 2010 or 2011 outcome has been computed, printed or looked at.

## 1. Where the idea came from (exploratory, dev data)

Three feature families were tested on the 2012–2021 classes (`docs/FEATURE_RESULTS.md`, 17 tests, none passing
BH at 10%). The same pattern showed up in two families: per-minute volume had a **negative** sign in 10/10 folds.

| Dev feature | Plain Spearman with value over slot | Raw p | q |
| --- | --- | --- | --- |
| `fta_per40_career` (free_throws) | −0.104 | 0.038 | 0.231 |
| `pts_per40` (shot_creation, final season, box scores) | −0.109 | 0.022 | 0.250 |
| `fga_per40` (shot_creation) | −0.070 | 0.121 | 0.393 |

The power check (Dec 21) showed the framework catches effects of this size only about 1 time in 4. So the
pattern is a hypothesis to test on new data. It was found by looking, so the dev data can't confirm it.

**Hypothesis:** players who produce more scoring volume per minute in college do *worse* than their draft slot
predicts. Slot may overrate college scoring volume.

**Direction, stated before the test: − (negative).**

## 2. Data: the 2010 and 2011 classes

- **Untouched:** no outcome (Year-3 minutes or value over slot) has been built for 2010 or 2011.
  `player_outcomes` holds 2012–2021 only. Earlier uses of those classes were inputs only: PSI v1 scores, and
  2010 college seasons in the position cutoffs. *Omar to confirm in his own words that he hasn't compared
  2010–2011 NBA minutes with college scoring (see section 7).*
- **Not the PSI v2 holdout:** 2022 and 2023 stay reserved for the frozen v2 run and aren't used here.
- **Population:** 2010 and 2011 draft picks, using the same rule as `player_outcomes.in_prereg_population`:
  drafted and linked to a D1 college career with a pre-draft season with minutes. From inputs only, that's
  **99 players** (53 + 46). The exact count comes from the build.
- **Outcome:** value over slot, built the same way as for 2012–2021: log(1 + Year-3 minutes) minus M0's
  prediction. **M0 = the existing log(pick) model fit on all 2012–2021 classes** (`scoring/m0_coefficients.json`,
  `all_classes`: log(1 + Year-3 minutes) = 9.7788 − 1.5152 × log(pick)), applied as is and not refit. Year 3 is
  2012-13 for the 2010 class and 2013-14 for the 2011 class, both finished and both loaded.
- **College data** starts in 2005-06. The 2 players in the 2010 class with a season that early were freshmen
  then, so their careers are complete (see section 6).

## 3. The one feature

**`volume_per40`** = the mean of three standardized career rates, from CBBD season totals (`college_player_seasons`),
all pre-draft D1 seasons (ending year ≤ draft year, minutes > 0, a mid-season transfer's rows summed):

- z₁ = (40 × Σ PTS ÷ Σ MIN − 18.154) ÷ 3.446
- z₂ = (40 × Σ FGA ÷ Σ MIN − 13.374) ÷ 2.524
- z₃ = (40 × Σ FTA ÷ Σ MIN − 5.300) ÷ 1.805

**volume_per40 = (z₁ + z₂ + z₃) ÷ 3.**

- **The constants are fixed now:** they're the means and SDs (ddof 1) of each rate over the 486 dev players,
  computed from inputs only on Dec 22. They aren't refit on 2010–2011.
- **Why a composite:** the three rates overlap heavily (pts–fga 0.83, pts–fta 0.61 in dev). They are one idea,
  so they get one test instead of three.
- **Why career season totals:** season totals have no box-score gaps, so 2010 and 2011 are covered evenly.
  This isn't the exact dev `pts_per40`, which used final-season box scores.
- **Small sample:** career minutes < 500 (3 of the 99). The value is kept and flagged; the count is reported.
- **Missing:** career minutes = 0 (none expected). A missing player is dropped from the test, and the number
  dropped is reported.

## 4. The test

- **Primary statistic:** Spearman correlation between `volume_per40` and value over slot, over the 2010–2011
  population.
- **No age adjustment:** birth dates were never pulled for 2010–2011, and pulling them would need new API
  calls, which aren't allowed. This is a limit stated up front: if volume tracks age, part of any result could
  be age.
- **p-value:** one-sided, for ρ < 0. 10,000 permutations of `volume_per40` within each draft class, seed 2027.
  p = (number of shuffles with ρ ≤ the observed ρ, plus 1) ÷ 10,001.
- **Pass rule:** **p ≤ 0.05 and ρ < 0.** This is one confirmatory test with its own α. It is not added to the
  exploratory BH ledger.
- **Also reported, not deciding:** ρ with a 95% interval from 2,000 bootstrap resamples of players (seed 2027),
  ρ for each class, ρ for power vs other conference players (ACC, Big 12, Big Ten, Pac-12, SEC, Big East), and
  the three component rates' Spearman each on its own.

## 5. Limits stated up front

**99 players is small.** For a true correlation of −0.10 (about the dev size), this test passes only about 1
time in 4. These are approximate one-sided power figures for Pearson, and Spearman is a little lower:

| True correlation | Power at p ≤ 0.05 |
| --- | --- |
| −0.10 | ~25% |
| −0.15 | ~44% |
| −0.20 | ~63% |

So:
- **A fail doesn't mean the idea is wrong.** It's the most likely result even if the effect is real.
- **A pass is real evidence**, since it's one pre-stated test on data that hasn't been touched.
- **A pass doesn't change PSI.** It makes `volume_per40` a candidate for a future v3, which needs its own
  pre-registration.
- **Later classes could be a second check:** 2024–2026, once each Year-3 season finishes. That would be a
  separate pre-registration, decided later, and it isn't part of this one.

## 6. Pre-run checks (Dec 22, 2026, inputs only)

None of these read a 2010 or 2011 player's NBA minutes or value over slot.

- **Draft links:** every 2010–2011 pick listed as College/University is linked to CBBD, except Enes Freedom
  (2011, Kentucky), who was ruled ineligible and never played a college game. He correctly has no D1 season.
  The other 20 unlinked picks are international or club players, left out by the population rule as in dev.
- **College season totals, 2005-06 to 2010-11:** 4,393–4,634 player rows a season from 325–346 teams, in line
  with later seasons. No nulls in minutes, points, FGA or FTA.
- **Careers:** the 99 players average 2.83 pre-draft seasons (dev: 2.45). 7 have a gap year (dev: 27 of 486),
  all sit-out or redshirt years: transfers such as Wesley Johnson, Ekpe Udoh and Jordan Crawford, and Andy
  Rautins's injury redshirt. These are real gaps, not missing data. Every player's last college season is his
  draft year.
- **The 2005-06 edge:** the 2 players with a 2005-06 season (Rautins, Magnum Rolle) were freshmen then, so
  nothing is cut off.
- **Conference labels:** CBBD labels the old Pac-10 "Pac-12" in every season, and the old Big East "Big East",
  so the power split works for 2010–2011. 76 of the 99 are power and 23 are other.
- **NBA seasons, checked season-wide only:** 2010-11 to 2016-17 each have 30 teams, 452–492 players and no nulls.
  The Year-3 seasons (2012-13, 2013-14) are full 82-game seasons. The 2011-12 lockout season (66 games) isn't a
  Year-3 season for either class.
- **Code:** `build_outcomes.build` accepts 2010–2011, but it only fits M0 on dev years, so it leaves value over slot
  empty for them and doesn't touch the M0 file. The run needs one added step that applies the frozen
  `all_classes` M0. That step gets a fixture test, written before the run, checking it uses the stored coefficients
  and never refits.

## 7. What happens after approval

1. Commit this file unchanged. Nothing about 2010–2011 outcomes is computed before that commit.
2. Code, with tests on fixture data: build the 2010–2011 outcomes (M0 from 2012–2021, not refit), build
   `volume_per40`, and run the test.
   - The outcome guard gets a third mode for the confirmation classes. The 2022–2023 holdout guard stays as it is.
3. One run. Results go to `docs/VOLUME_RESULT.md` as they come out, pass or fail. If code is wrong, the fix and
   the rerun are both logged.

## 8. Exposure statement and approval

- **Omar's statement on prior exposure to 2010–2011 outcomes (Dec 22, 2026), in his words:** "haven't compared."
- **Approval:** given by Omar, Dec 22, 2026 ("Approve it").
