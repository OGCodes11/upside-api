"""PSI v2 input fix 3 (Arm 1): SF or PF for a bare "F" label (docs/PSI_V2_PREREG.md, section 4)."""
import pytest

from app.db import connect, init_schema
from scoring.inputs import build_inputs, forward_position_v1_1


@pytest.mark.parametrize("label, height, shoes, weight, expected", [
    ("SG", 76, None, 200, None),                  # not a forward: no change
    ("F-C", 82, None, 240, None),                 # combo labels aren't bare "F"
    ("G-F", 78, None, 210, None),
    ("F", 82, None, 240, "PF"),                   # position_est_v1 says PF
    ("F", 77, None, 210, "SF"),                   # position_est_v1 says SF
    ("F", 79.5, None, 225, "PF"),                 # F-ambiguous (both neutral), barefoot >= 79.25
    ("F", 79.0, None, 225, "SF"),                 # F-ambiguous, barefoot < 79.25
    ("F", 79.25, None, 225, "PF"),                # exactly the cutoff counts as PF
    ("F", 82, None, 210, "PF"),                   # leans disagree -> F-ambiguous -> barefoot 82 -> PF
    ("F", 77, None, 240, "SF"),                   # disagree the other way -> barefoot 77 -> SF
    ("F", None, 83, 240, "PF"),                   # shoes-only height: position_est_v1 still decides
    ("F", None, 80.6, 225, "SF"),                 # shoes-only, F-ambiguous, no barefoot height -> SF
    ("F", None, None, 250, "SF"),                 # no height at all -> SF
    (" f ", 82, None, 240, "PF"),                 # same label rule as position_est_v1
])
def test_forward_rule(label, height, shoes, weight, expected):
    result = forward_position_v1_1(label, height, shoes, weight)
    assert (result[0] if result else None) == expected


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "pf.db")
    init_schema(c)
    yield c
    c.close()


def add(conn, cbbd_label="F", combine_label=None, height=82.0, weight=240.0, combine=True, combine_year=2018):
    conn.execute("INSERT INTO prospects (id, nba_person_id, name, draft_year, draft_pick, cbbd_athlete_id, "
                 "birth_date, position) VALUES (1, 500, 'P', 2018, 20, 77, '1998-06-25', ?)", (combine_label,))
    conn.execute("INSERT INTO college_player_seasons (athlete_id, season, team_id, team, conference, name, position, "
                 "games, minutes, points, fgm, fga, fg3m, fg3a, ftm, fta, reb, ast, stl, blk, tov, usage, ts_pct) "
                 "VALUES (77, 2018, 1, 'Duke', 'ACC', 'P', ?, 30, 900, 400, 150, 320, 30, 90, 70, 90, 220, 40, 20, "
                 "30, 40, 20.0, 0.56)", (cbbd_label,))
    if combine:
        conn.execute("INSERT INTO combine (prospect_id, combine_year, height_in, weight_lb, wingspan_in) "
                     "VALUES (1, ?, ?, ?, 86)", (combine_year, height, weight))


def test_v1_keeps_sf_and_v1_1_applies_the_rule(conn):
    add(conn)
    v1 = build_inputs(conn, 1)
    assert (v1.position, v1.position_source) == ("SF", "cbbd")  # v1 as published
    v11 = build_inputs(conn, 1, version="v1.1")
    assert (v11.position, v11.position_source) == ("PF", "cbbd+f_rule")
    assert v11.per40.position == "PF"  # the scorers see the fixed position
    assert any('bare "F"' in n for n in v11.notes)


def test_combine_label_comes_first(conn):
    add(conn, cbbd_label="G", combine_label="F")
    v11 = build_inputs(conn, 1, version="v1.1")
    assert (v11.position, v11.position_source) == ("PF", "combine+f_rule")


def test_a_non_forward_label_is_untouched(conn):
    add(conn, cbbd_label="F", combine_label="SG-SF")
    assert build_inputs(conn, 1, version="v1.1").position == build_inputs(conn, 1).position == "SG"


def test_no_combine_means_sf(conn):
    add(conn, combine=False)
    v11 = build_inputs(conn, 1, version="v1.1")
    assert (v11.position, v11.position_source) == ("SF", "cbbd+f_rule")


def test_a_post_draft_combine_is_not_used(conn):
    add(conn, combine_year=2019)  # after his 2018 draft: v1 ignores it, so the rule does too
    v11 = build_inputs(conn, 1, version="v1.1")
    assert v11.position == "SF" and v11.combine is None
