"""Role cutoffs for position_est v2 (height_weight_role_v2). Fixed: never tuned after results.

Computed once on 2026-12-11 by `python -m scoring.position` (compute_role_cutoffs), before any
prospect was scored with them: the 40th and 60th percentiles (pandas linear interpolation) of each
stat over every D1 player-season whose CBBD label is "F" with 300+ box-score minutes, seasons
2010-2024 pooled, all game types with box scores. 15,191 player-seasons.
"""

COMPUTED_ON = "2026-12-11"
PLAYER_SEASONS = 15191

# stat: (40th percentile, 60th percentile)
ROLE_CUTOFFS = {
    "orb_per40": (2.4922, 3.0858),
    "blk_per40": (0.7601, 1.1193),
    "three_rate": (0.0738, 0.2402),
    "ast_per40": (1.3072, 1.7098),
}
