"""Pre-draft feature families for v3 exploration, stored long in `prospect_features`.

Each family is one module in this package with a pure `build(records) -> list[dict]` function: data in,
feature rows out, no database. The database side (reading inputs, writing rows) is `store.py`.

A feature row is a dict with:
    prospect_id, draft_year, feature, value (float or None), small_sample (0/1), source,
    data_through: the last date (YYYY-MM-DD) of data the value uses. It must be before draft day
                  (June 25 of draft_year, the same day age is measured on), or the row is refused.
                  It's checked, not stored.

Rules for every family (docs/PROJECT_LOG.md, Dec 17, 2026):
- Pre-draft information only.
- Performance data only: no subjective or off-court inputs.
- This is exploration for a future v3. Nothing here changes what the PSI v2 prereg fixed
  (docs/PSI_V2_PREREG.md: inputs, penalty grid, arms).
"""
