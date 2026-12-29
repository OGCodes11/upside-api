"""GET /v1/prospects/{id}/availability: private, locked like the raw endpoints, and never for excluded programs.

Made-up players and a made-up excluded program only: no real injury or private-program data in the repo.
"""
import pytest

from app import main

TEST_KEY = "test-key-not-a-secret"
PRIVATE_PROGRAM = "Excluded U"
# Bravo Forward (prospect 2, college id 501): season, team, start, end, games, short, reason
RUNS = [
    (2024, "Gonzaga", "2024-01-10", "2024-01-20", 4, 0, "injury"),
    (2024, "Gonzaga", "2024-02-01", "2024-02-01", 1, 1, "unknown"),
    (2023, "Gonzaga", "2023-02-05", "2023-02-12", 3, 0, "unknown"),
]


@pytest.fixture
def exclusions(tmp_path, monkeypatch):
    path = tmp_path / "excluded_teams.txt"
    path.write_text(f"# private programs\n{PRIVATE_PROGRAM}\n")
    monkeypatch.setenv("UPSIDE_EXCLUSIONS_PATH", str(path))
    return path


@pytest.fixture
def availability_db(db, exclusions):
    with db:
        db.executemany(
            "INSERT INTO player_absences (player_id, season, level, team, start_date, end_date, team_games_missed,"
            " short, reason, built_at) VALUES (501, ?, 'college', ?, ?, ?, ?, ?, ?, 'x')", RUNS)
        db.execute(
            "INSERT INTO player_absence_seasons (player_id, season, level, team, team_games, games_played,"
            " first_game, last_game, games_after_last, ended_early, built_at)"
            " VALUES (501, 2024, 'college', 'Gonzaga', 32, 25, '2023-11-06', '2024-03-20', 0, 0, 'x')")
        db.execute(
            "INSERT INTO injury_history (player_id, level, name, date, season, body_part, injury_type, side,"
            " surgery, games_missed, source, notes, absence_season, absence_start_date, source_file, loaded_at)"
            " VALUES (501, 'college', 'Bravo Forward', '2024-01-09', NULL, 'ankle', 'ankle_sprain', 'L', 'no', 4,"
            " 'https://example.com/report', NULL, 2024, '2024-01-10', '501.json', 'x')")
    return db


def test_availability_for_a_prospect(client, availability_db):
    body = client.get("/v1/prospects/2/availability").json()
    assert (body["prospect_id"], body["name"], body["college_id"]) == (2, "Bravo Forward", 501)
    runs = body["absences"]
    assert (runs["total"], runs["limit"], runs["offset"]) == (3, 25, 0)
    assert [r["start_date"] for r in runs["items"]] == ["2023-02-05", "2024-01-10", "2024-02-01"]
    assert runs["items"][1]["reason"] == "injury" and runs["items"][2]["short"] is True
    assert body["seasons"][0]["ended_early"] is False and body["seasons"][0]["team_games"] == 32
    injury = body["injuries"][0]
    assert (injury["body_part"], injury["source"], injury["absence_start_date"]) == (
        "ankle", "https://example.com/report", "2024-01-10")
    assert body["reinjury_highest"] == "prior"
    assert body["reinjury_flags"] == [{"body_part": "ankle", "flag": "prior", "injuries": 1}]


def test_absences_are_paged(client, availability_db):
    runs = client.get("/v1/prospects/2/availability?limit=2&offset=2").json()["absences"]
    assert runs["total"] == 3 and [r["start_date"] for r in runs["items"]] == ["2024-02-01"]


def test_nothing_recorded_is_none_known(client, availability_db):
    # Alpha Guard has no college id: no absences can be built, and no injuries are recorded
    body = client.get("/v1/prospects/1/availability").json()
    assert body["college_id"] is None and body["absences"]["total"] == 0
    assert body["seasons"] == [] and body["injuries"] == [] and body["reinjury_flags"] == []
    assert body["reinjury_highest"] == "none_known"


def test_unknown_prospect_is_404(client, availability_db):
    assert client.get("/v1/prospects/999/availability").status_code == 404


def test_excluded_program_by_school_looks_like_an_unknown_id(client, availability_db):
    unknown = client.get("/v1/prospects/999/availability")
    availability_db.execute("UPDATE prospects SET school = ? WHERE id = 2", (PRIVATE_PROGRAM,))
    private = client.get("/v1/prospects/2/availability")
    assert private.status_code == 404 and private.json() == unknown.json()


def test_excluded_program_by_college_season(client, availability_db):
    availability_db.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference,"
                            " name, games) VALUES (501, 2023, 8, ?, 'WCC', 'Bravo Forward', 20)", (PRIVATE_PROGRAM,))
    assert client.get("/v1/prospects/2/availability").status_code == 404


def test_excluded_program_by_absence_season(client, availability_db):
    availability_db.execute(
        "INSERT INTO player_absence_seasons (player_id, season, level, team, team_games, games_played, first_game,"
        " last_game, games_after_last, ended_early, built_at)"
        " VALUES (501, 2023, 'college', ?, 30, 20, '2022-11-07', '2023-03-01', 0, 0, 'x')", (PRIVATE_PROGRAM,))
    assert client.get("/v1/prospects/2/availability").status_code == 404


def test_excluded_program_by_name_with_no_college_link(client, availability_db):
    # An undrafted or unlinked row: no college id, no school, but his name matches a player there
    availability_db.execute("INSERT INTO prospects (id, nba_person_id, name) VALUES (5, 950, 'Echo Private Jr.')")
    availability_db.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference,"
                            " name, games) VALUES (777, 2023, 8, ?, 'WCC', 'Echo Private', 20)", (PRIVATE_PROGRAM,))
    assert client.get("/v1/prospects/5/availability").status_code == 404


def test_shared_college_id_gets_the_same_flags_as_its_injuries(client, availability_db):
    # An undrafted board row that carries the same college id must not show none_known next to his injury
    availability_db.execute("INSERT INTO prospects (id, nba_person_id, name, cbbd_athlete_id)"
                            " VALUES (6, 951, 'Bravo Board Row', 501)")
    body = client.get("/v1/prospects/6/availability").json()
    assert len(body["injuries"]) == 1 and body["reinjury_highest"] == "prior"


def test_surgery_makes_a_major_prior(client, availability_db):
    availability_db.execute("UPDATE injury_history SET surgery = 'yes'")
    body = client.get("/v1/prospects/2/availability").json()
    assert body["reinjury_highest"] == "major_prior"
    assert body["reinjury_flags"] == [{"body_part": "ankle", "flag": "major_prior", "injuries": 1}]


@pytest.mark.parametrize("contents", ["", "# only a comment\n\n"])
def test_fails_closed_with_an_empty_exclusions_file(client, availability_db, exclusions, contents):
    exclusions.write_text(contents)
    assert client.get("/v1/prospects/2/availability").status_code == 503


def test_fails_closed_without_the_exclusions_file(client, availability_db, exclusions):
    exclusions.unlink()
    response = client.get("/v1/prospects/2/availability")
    assert response.status_code == 503 and "exclusions" in response.json()["detail"]


def test_availability_locked_in_public_mode(client, availability_db, monkeypatch):
    monkeypatch.setenv("PUBLIC_MODE", "1")
    monkeypatch.setenv("UPSIDE_API_KEY", TEST_KEY)
    assert client.get("/v1/prospects/2/availability").status_code == 401
    assert client.get("/v1/prospects/2/availability", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/v1/prospects/2/availability", headers={"X-API-Key": TEST_KEY}).status_code == 200


def test_availability_hidden_from_public_docs(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_MODE", "1")
    main.app.openapi_schema = None
    try:
        assert "/v1/prospects/{prospect_id}/availability" not in client.get("/openapi.json").json()["paths"]
    finally:
        main.app.openapi_schema = None


def test_availability_503_without_the_tables(client, availability_db):
    availability_db.execute("DROP TABLE injury_history")
    assert client.get("/v1/prospects/2/availability").status_code == 503
