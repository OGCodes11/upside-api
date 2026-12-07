"""GET /v1/drafts/{year}/picks: each pick next to how PSI ranked the same players."""

import pytest


@pytest.fixture
def draft_client(db, client):
    """The 2024 class from conftest, plus an unscored international pick, with PSI ranks set so they differ."""
    with db:
        db.execute("UPDATE prospects SET draft_round = 1 WHERE id IN (1, 2)")
        db.execute("UPDATE prospects SET draft_round = 2 WHERE id = 4")
        db.execute("INSERT INTO prospects (id, nba_person_id, name, draft_year, draft_round, draft_pick, school)"
                   " VALUES (5, 902, 'Overseas Pick', 2024, 1, 10, 'Some Club')")
        # PSI prefers the later pick: Bravo (pick 20) first, Alpha (pick 3) second.
        db.execute("UPDATE prospect_scores SET psi_rank = 2 WHERE prospect_id = 1")
        db.execute("UPDATE prospect_scores SET psi_rank = 1 WHERE prospect_id = 2")
    return client


def test_picks_in_order_with_ranks_and_gap(draft_client):
    body = draft_client.get("/v1/drafts/2024/picks").json()
    assert (body["total"], body["limit"], body["offset"]) == (3, 60, 0)
    alpha, _, bravo = body["items"]
    assert alpha == {"pick": 3, "round": 1, "prospect_id": 1, "name": "Alpha Guard", "school": "Duke",
                     "conference": "ACC", "psi": 58.2, "psi_rank": 2, "pick_rank": 1, "rank_gap": -1}
    assert (bravo["pick"], bravo["psi_rank"], bravo["pick_rank"], bravo["rank_gap"]) == (20, 1, 2, 1)


def test_unscored_pick_is_listed_without_ranks(draft_client):
    overseas = draft_client.get("/v1/drafts/2024/picks").json()["items"][1]
    assert (overseas["pick"], overseas["name"]) == (10, "Overseas Pick")
    assert overseas["psi"] is None and overseas["psi_rank"] is None
    assert overseas["pick_rank"] is None and overseas["rank_gap"] is None


def test_pick_rank_skips_unscored_picks(draft_client):
    # Pick 20 is the second scored pick, not the third pick overall.
    bravo = draft_client.get("/v1/drafts/2024/picks").json()["items"][2]
    assert bravo["pick_rank"] == 2


def test_paging(draft_client):
    body = draft_client.get("/v1/drafts/2024/picks", params={"limit": 1, "offset": 1}).json()
    assert (body["total"], body["limit"], body["offset"]) == (3, 1, 1)
    assert [p["pick"] for p in body["items"]] == [10]


def test_single_pick_class(draft_client):
    body = draft_client.get("/v1/drafts/2013/picks").json()
    assert body["total"] == 1
    assert body["items"][0] == {"pick": 40, "round": 2, "prospect_id": 4, "name": "Older Pick",
                                "school": "Kansas", "conference": "Big 12", "psi": 51.5, "psi_rank": 1,
                                "pick_rank": 1, "rank_gap": 0}


def test_unknown_year_404(draft_client):
    response = draft_client.get("/v1/drafts/2030/picks")
    assert response.status_code == 404
    assert response.json() == {"detail": "No draft for that year"}


def test_bad_input_422(draft_client):
    for path in ("/v1/drafts/1999/picks", "/v1/drafts/2101/picks", "/v1/drafts/abc/picks"):
        assert draft_client.get(path).status_code == 422, path
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        assert draft_client.get("/v1/drafts/2024/picks", params=params).status_code == 422, params


def test_serves_no_raw_stats(draft_client):
    item = draft_client.get("/v1/drafts/2024/picks").json()["items"][0]
    assert not {"pts", "reb", "ast", "minutes", "games", "height_in", "wingspan_in"} & set(item)


def test_open_in_public_mode(draft_client, monkeypatch):
    monkeypatch.setenv("PUBLIC_MODE", "1")
    monkeypatch.setenv("UPSIDE_API_KEY", "test-key")
    assert draft_client.get("/v1/drafts/2024/picks").status_code == 200
