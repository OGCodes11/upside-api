"""defense_activity family: formulas, small samples, transfers, pre-draft rows. Fixture data only."""
import pytest

from scoring.features import defense_activity as da, free_throws as ft, store


def season(season, minutes=800, stl=30, blk=20, pf=70, pid=1, draft_year=2016, team_id=1):
    return {"prospect_id": pid, "draft_year": draft_year, "season": season, "team_id": team_id,
            "minutes": minutes, "stl": stl, "blk": blk, "pf": pf, "fga": 0, "fta": 0, "ftm": 0}


def values(rows, pid=1):
    return {r["feature"]: (r["value"], r["small_sample"]) for r in rows if r["prospect_id"] == pid}


def test_career_per40_formulas():
    v = values(da.build([season(2015, minutes=600, stl=20, blk=10, pf=50), season(2016)]))
    assert v["stl_per40"] == (pytest.approx(40 * 50 / 1400), 0)
    assert v["blk_per40"] == (pytest.approx(40 * 30 / 1400), 0)
    assert v["pf_per40"] == (pytest.approx(40 * 120 / 1400), 0)


def test_mid_season_transfer_rows_are_summed():
    v = values(da.build([season(2016, team_id=1, minutes=250, stl=10), season(2016, team_id=2, minutes=250, stl=5)]))
    assert v["stl_per40"] == (pytest.approx(40 * 15 / 500), 0)  # 500 minutes: not small


def test_small_sample_is_under_500_career_minutes():
    assert {s for _, s in values(da.build([season(2016, minutes=499)])).values()} == {1}
    assert {s for _, s in values(da.build([season(2016, minutes=500)])).values()} == {0}


def test_zero_steals_is_a_value_not_missing():
    assert values(da.build([season(2016, stl=0)]))["stl_per40"] == (0.0, 0)


def test_post_draft_and_zero_minute_seasons_are_left_out():
    rows = da.build([season(2015), season(2016, minutes=0, stl=99), season(2017, stl=99)])
    assert values(rows)["stl_per40"] == (pytest.approx(40 * 30 / 800), 0)
    assert {r["data_through"] for r in rows} == {"2015-04-30"}
    store.validate(rows)


def test_null_stats_raise():
    with pytest.raises(ValueError, match="null"):
        da.build([season(2016, blk=None)])


def test_directions_are_omars_and_cover_every_feature():
    assert da.EXPECTED == {"stl_per40": 1, "blk_per40": 1, "pf_per40": -1}
    assert sorted(r["feature"] for r in da.build([season(2016)])) == sorted(da.EXPECTED)


def test_free_throws_still_builds_the_same_with_the_shared_helper():
    rows = ft.build([{**season(2016), "fga": 300, "fta": 100, "ftm": 70}])
    assert values(rows)["ft_pct_career"] == (0.7, 0)
