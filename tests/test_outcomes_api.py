"""GET /v1/drafts/{year}/outcomes: raw-derived, so locked like the raw endpoints, and never for the holdout."""
import pytest

from app import main
from scoring import outcomes

TEST_KEY = "test-key-not-a-secret"
# pick, player_id, prospect_id, in_pop, y1, y2, y3, y1_3, years, y5, quality, small, observed, y3_exp, vos, vos_min
ROWS = [
    (40, 901, 4, 1, 300.0, 0.0, 0.0, 300.0, 1, 0, None, 1, 13, 410.5, -6.02, -410.5),
]


@pytest.fixture
def outcomes_db(db):
    with db:
        db.executemany(
            "INSERT INTO player_outcomes (draft_year, pick, player_id, prospect_id, in_prereg_population, y1_min,"
            " y2_min, y3_min, y1_3_min, years_in_league, in_league_y5, best_season_quality, quality_small_sample,"
            " seasons_observed, y3_expected_min, value_over_slot, value_over_slot_min, quality_stat,"
            " outcomes_as_of, built_at) VALUES (2013, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " 'plus_minus_per36', '2025-26', 'x')", ROWS)
    return db


def test_outcomes_for_a_class(client, outcomes_db):
    body = client.get("/v1/drafts/2013/outcomes").json()
    assert (body["total"], body["limit"], body["offset"]) == (1, 60, 0)
    item = body["items"][0]
    assert (item["pick"], item["name"], item["player_id"]) == (40, "Older Pick", 901)
    assert (item["y3_min"], item["in_league_y5"], item["quality_small_sample"]) == (0.0, False, True)
    assert item["best_season_quality"] is None and item["value_over_slot_min"] == -410.5


def test_outcomes_page(client, outcomes_db):
    body = client.get("/v1/drafts/2013/outcomes?limit=1&offset=1").json()
    assert body["items"] == [] and body["total"] == 1


def test_confirmation_class_is_served_with_value_over_slot_empty(client, outcomes_db):
    # 2010-2011 rows come from the volume test's build, which leaves value over slot empty in the table
    with outcomes_db:
        outcomes_db.execute(
            "INSERT INTO player_outcomes (draft_year, pick, player_id, prospect_id, in_prereg_population, y1_min,"
            " y2_min, y3_min, y1_3_min, years_in_league, in_league_y5, quality_small_sample, seasons_observed,"
            " quality_stat, outcomes_as_of, built_at) VALUES (2010, 40, 902, 4, 1, 300.0, 0.0, 0.0, 300.0, 1, 0, 1,"
            " 16, 'plus_minus_per36', '2025-26', 'x')")
    item = client.get("/v1/drafts/2010/outcomes").json()["items"][0]
    assert item["in_prereg_population"] is True
    assert item["value_over_slot"] is None and item["y3_expected_min"] is None


def test_outcomes_unknown_year_is_404(client, outcomes_db):
    assert client.get("/v1/drafts/2015/outcomes").status_code == 404


@pytest.mark.parametrize("year", [2022, 2023])
def test_outcomes_never_served_for_the_holdout(client, outcomes_db, year):
    outcomes_db.execute("UPDATE player_outcomes SET draft_year = ?", (year,))  # even if rows exist
    response = client.get(f"/v1/drafts/{year}/outcomes")
    assert response.status_code == 403 and "holdout" in response.json()["detail"]


def test_api_holdout_years_match_the_builder():
    assert main.HOLDOUT_YEARS == outcomes.HOLDOUT_YEARS


def test_outcomes_locked_in_public_mode(client, outcomes_db, monkeypatch):
    monkeypatch.setenv("PUBLIC_MODE", "1")
    monkeypatch.setenv("UPSIDE_API_KEY", TEST_KEY)
    assert client.get("/v1/drafts/2013/outcomes").status_code == 401
    assert client.get("/v1/drafts/2013/outcomes", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/v1/drafts/2013/outcomes", headers={"X-API-Key": TEST_KEY}).status_code == 200


def test_outcomes_hidden_from_public_docs(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_MODE", "1")
    main.app.openapi_schema = None
    try:
        assert "/v1/drafts/{year}/outcomes" not in client.get("/openapi.json").json()["paths"]
    finally:
        main.app.openapi_schema = None


def test_outcomes_503_without_the_table(client, db):
    db.execute("DROP TABLE player_outcomes")
    assert client.get("/v1/drafts/2013/outcomes").status_code == 503
