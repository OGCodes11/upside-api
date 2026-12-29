"""A dummy feature family, used only by the tests. Never written to the real database or results file.

Input records: dicts with prospect_id, draft_year, x (float or None), n (games behind x), last_game (date).
Output: two features per prospect, `dummy_x` (x as given) and `dummy_neg_x` (-x).
"""
FAMILY = "dummy"
SMALL_SAMPLE_GAMES = 10


def build(records: list[dict]) -> list[dict]:
    rows = []
    for r in records:
        small = int((r.get("n") or 0) < SMALL_SAMPLE_GAMES)
        for name, value in (("dummy_x", r["x"]), ("dummy_neg_x", None if r["x"] is None else -r["x"])):
            rows.append({"prospect_id": r["prospect_id"], "draft_year": r["draft_year"], "feature": name,
                         "value": value, "small_sample": small, "source": "test fixture",
                         "data_through": r["last_game"]})
    return rows
