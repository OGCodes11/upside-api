# PSI v2 — holdout result

**Run once on 2026-12-25** under `docs/PSI_V2_PREREG.md` (section 6), with the frozen Arm 2 model
(`scoring/psi_v2_model.json`, SHA-256 `faed7561e8e3f9bf…`) and M0 from `scoring/m0_coefficients.json`. Outcomes as of 2025-26.

**Holdout:** the 2022 and 2023 classes, 89 players (2022: 43, 2023: 46). Outcome: Year-3 regular-season NBA minutes.

## The test

Δ = Spearman(M1, minutes) − Spearman(M0, minutes). M0 = log(pick); M1 = log(pick) + PSI (standardized).
95% interval from 2,000 paired bootstrap resamples of holdout players (seed 2027). "Adds information" only if the lower end is above 0.

| Arm | M0 ρ | M1 ρ | Δ | 95% interval | Result |
| --- | --- | --- | --- | --- | --- |
| Arm 1 (PSI v1.1) | 0.463 | 0.462 | -0.001 | -0.009 to +0.008 | **No evidence PSI adds to draft slot** |
| Arm 2 (PSI v2, ridge) | 0.463 | 0.433 | -0.030 | -0.077 to +0.017 | **No evidence PSI adds to draft slot** |

M1 weights, fit on 2012–2021 (log-minutes per 1 sd of PSI): Arm 1 (PSI v1.1) -0.021; Arm 2 (PSI v2, ridge) +0.281.

## Also reported (not used to judge)

### Holdout

| Measure | Draft slot | Arm 1 (PSI v1.1) | Arm 2 (PSI v2, ridge) |
| --- | --- | --- | --- |
| Spearman with Year-3 minutes | 0.463 | 0.243 | 0.167 |
| Partial Spearman, holding log(pick) fixed | — | +0.148 | -0.135 |
| Spearman with Years 1–3 minutes | 0.594 | 0.265 | 0.279 |
| Partial, Years 1–3 minutes | — | +0.148 | -0.092 |
| Spearman with years in the NBA | 0.288 | 0.203 | 0.198 |
| Partial, years in the NBA | — | +0.141 | +0.042 |

Spearman of PSI with Year-3 minutes inside pick bands:

| Picks | Players | Arm 1 (PSI v1.1) | Arm 2 (PSI v2, ridge) |
| --- | --- | --- | --- |
| 1-14 | 20 | +0.385 | -0.206 |
| 15-30 | 30 | +0.430 | -0.065 |
| 31-60 | 39 | -0.071 | -0.053 |

Mid-major audit: residuals vs M0 (log(1 + minutes) minus M0's prediction), by final conference (power = P5 plus the Big East):

| Group | Players | Mean residual | Arm 1 (PSI v1.1): ρ(PSI, residual) | Arm 2 (PSI v2, ridge): ρ(PSI, residual) |
| --- | --- | --- | --- | --- |
| power | 70 | +0.535 | -0.074 | -0.205 |
| other | 19 (small sample) | +1.033 | +0.267 | -0.146 |

Value over slot by PSI quintile, Arm 1 (PSI v1.1) (Year-3 minutes minus M0's prediction):

| Quintile | Players | Avg pick | Avg Year-3 minutes | Avg value over slot (min) |
| --- | --- | --- | --- | --- |
| 1 (lowest) | 18 | 34.3 | 775 | +660 |
| 2 | 18 | 28.9 | 652 | +462 |
| 3 | 18 | 31.1 | 828 | -392 |
| 4 | 18 | 20.1 | 1447 | +627 |
| 5 (highest) | 17 | 28.6 | 909 | +293 |

Value over slot by PSI quintile, Arm 2 (PSI v2, ridge) (Year-3 minutes minus M0's prediction):

| Quintile | Players | Avg pick | Avg Year-3 minutes | Avg value over slot (min) |
| --- | --- | --- | --- | --- |
| 1 (lowest) | 18 | 43.5 | 763 | +688 |
| 2 | 18 | 29.0 | 924 | +760 |
| 3 | 18 | 30.6 | 852 | +297 |
| 4 | 18 | 21.8 | 1082 | -255 |
| 5 (highest) | 17 | 17.6 | 995 | +154 |

### 2012–2021 (in-sample: M1 was fit here, and these classes were seen)

Players: 486. Arm 2 uses out-of-fold predictions. Δ (in-sample): Arm 1 (PSI v1.1) +0.000; Arm 2 (PSI v2, ridge) -0.013.

| Measure | Draft slot | Arm 1 (PSI v1.1) | Arm 2 (PSI v2, ridge) |
| --- | --- | --- | --- |
| Spearman with Year-3 minutes | 0.594 | 0.149 | 0.361 |
| Partial Spearman, holding log(pick) fixed | — | -0.006 | +0.008 |
| Spearman with Years 1–3 minutes | 0.693 | 0.186 | 0.417 |
| Partial, Years 1–3 minutes | — | +0.009 | +0.004 |
| Spearman with years in the NBA | 0.591 | 0.196 | 0.373 |
| Partial, years in the NBA | — | +0.055 | +0.030 |

Spearman of PSI with Year-3 minutes inside pick bands:

| Picks | Players | Arm 1 (PSI v1.1) | Arm 2 (PSI v2, ridge) |
| --- | --- | --- | --- |
| 1-14 | 124 | +0.008 | +0.079 |
| 15-30 | 129 | -0.015 | -0.030 |
| 31-60 | 233 | +0.061 | +0.158 |

Mid-major audit: residuals vs M0 (log(1 + minutes) minus M0's prediction), by final conference (power = P5 plus the Big East):

| Group | Players | Mean residual | Arm 1 (PSI v1.1): ρ(PSI, residual) | Arm 2 (PSI v2, ridge): ρ(PSI, residual) |
| --- | --- | --- | --- | --- |
| power | 401 | +0.089 | -0.058 | -0.037 |
| other | 85 | -0.418 | +0.140 | +0.065 |

Value over slot by PSI quintile, Arm 1 (PSI v1.1) (Year-3 minutes minus M0's prediction):

| Quintile | Players | Avg pick | Avg Year-3 minutes | Avg value over slot (min) |
| --- | --- | --- | --- | --- |
| 1 (lowest) | 98 | 34.5 | 761 | +589 |
| 2 | 97 | 33.3 | 762 | +110 |
| 3 | 97 | 30.5 | 928 | +169 |
| 4 | 97 | 28.4 | 893 | +453 |
| 5 (highest) | 97 | 21.3 | 1130 | -687 |

Value over slot by PSI quintile, Arm 2 (PSI v2, ridge) (Year-3 minutes minus M0's prediction):

| Quintile | Players | Avg pick | Avg Year-3 minutes | Avg value over slot (min) |
| --- | --- | --- | --- | --- |
| 1 (lowest) | 98 | 43.7 | 517 | +430 |
| 2 | 97 | 35.7 | 761 | +584 |
| 3 | 97 | 30.2 | 832 | +414 |
| 4 | 97 | 22.9 | 1113 | -224 |
| 5 (highest) | 97 | 15.5 | 1254 | -568 |

## Counts

- Holdout players with `missing_box_flag`: 0
- Holdout players with `age_source = none` (no NBA.com birth date): 0

## Limits (stated in the pre-reg before the run)

- 89 holdout players is small. A real but modest gain (Δ around 0.05) would likely not clear the
  bar, so a null result is weak evidence that PSI adds nothing, not proof.
- The 2024, 2025 and 2027 classes add evidence later with the same frozen models, no refit.
- Draft slot already holds film, interviews and medicals.
