# Result: college scoring volume per minute vs value over slot

Pre-registration: `docs/VOLUME_PREREG.md` (commit 7e9fde8). Run on 2026-12-22, once.

## Primary result

- Players: 99 (2010 and 2011 classes). Dropped for missing `volume_per40`: 0. Small sample (under 500 career minutes, kept): 3.
- Spearman ρ(volume_per40, value over slot) = **-0.063**
- One-sided permutation p (ρ < 0, 10,000 shuffles within class, seed 2027) = **0.2117**
- Verdict: **DOES NOT PASS** (needs ρ < 0 and p ≤ 0.05)

## Also reported (not deciding)

- 95% bootstrap interval for ρ (2,000 resamples, seed 2027): -0.228 to +0.121
- 2010 class: ρ = -0.123 (n = 53)
- 2011 class: ρ = -0.072 (n = 46)
- power conferences: ρ = +0.021 (n = 76)
- other conferences: ρ = -0.237 (n = 23)
- Components alone: points per 40 ρ = -0.040, FGA per 40 ρ = +0.031, FTA per 40 ρ = -0.105

No age adjustment (birth dates aren't loaded for these classes; see the pre-reg, section 4).
Power for a true ρ of −0.10 was about 25%, so a fail doesn't rule the idea out (pre-reg, section 5).
