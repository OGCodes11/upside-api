"""free_throws family: formulas, small-sample flags, missing values, transfers, pre-draft dates."""
import pytest

from scoring.features import free_throws as ft, store


def season(season, minutes=800, fga=300, fta=100, ftm=70, pid=1, draft_year=2016, team_id=1):
    return {"prospect_id": pid, "draft_year": draft_year, "season": season, "team_id": team_id,
            "minutes": minutes, "fga": fga, "fta": fta, "ftm": ftm}


def values(rows, pid=1):
    return {r["feature"]: (r["value"], r["small_sample"]) for r in rows if r["prospect_id"] == pid}


def test_career_and_final_formulas():
    v = values(ft.build([season(2015, fta=80, ftm=60), season(2016, fta=120, ftm=90, fga=400, minutes=1000)]))
    assert v["ft_pct_career"] == (150 / 200, 0)
    assert v["ft_pct_final"] == (90 / 120, 0)
    assert v["ft_pct_shrunk"][0] == pytest.approx((150 + 100 * 0.698) / 300)
    assert v["ft_rate_career"] == (200 / 700, 0)
    assert v["fta_per40_career"] == (40 * 200 / 1800, 0)


def test_one_family_row_per_feature_and_expected_covers_them_all():
    rows = ft.build([season(2016)])
    assert sorted(r["feature"] for r in rows) == sorted(ft.EXPECTED)
    assert all(d == 1 for d in ft.EXPECTED.values())


def test_mid_season_transfer_rows_are_summed_into_one_season():
    v = values(ft.build([season(2016, team_id=1, fta=30, ftm=20, minutes=300),
                         season(2016, team_id=2, fta=30, ftm=25, minutes=300)]))
    assert v["ft_pct_final"] == (45 / 60, 0)  # 60 FTA in the season, not two 30-FTA seasons
    assert v["ft_pct_career"] == (45 / 60, 1)  # 60 career FTA < 100


def test_small_sample_thresholds():
    v = values(ft.build([season(2016, fta=49, ftm=40, fga=199, minutes=499)]))
    assert v["ft_pct_career"][1] == v["ft_pct_final"][1] == v["ft_pct_shrunk"][1] == 1
    assert v["ft_rate_career"][1] == v["fta_per40_career"][1] == 1
    v = values(ft.build([season(2015, fta=50, ftm=40, fga=100, minutes=250),
                         season(2016, fta=50, ftm=40, fga=100, minutes=250)]))
    assert v["ft_pct_final"][1] == 0 and v["ft_pct_career"][1] == 0  # 50 final, 100 career: not small
    assert v["ft_rate_career"][1] == 0 and v["fta_per40_career"][1] == 0


def test_no_free_throws_is_missing_except_the_shrunk_value():
    v = values(ft.build([season(2016, fta=0, ftm=0)]))
    assert v["ft_pct_career"] == (None, 1) and v["ft_pct_final"] == (None, 1)
    assert v["ft_pct_shrunk"] == (pytest.approx(0.698), 1)
    assert v["ft_rate_career"][0] == 0


def test_no_field_goal_attempts_makes_ft_rate_missing():
    assert values(ft.build([season(2016, fga=0)]))["ft_rate_career"] == (None, 1)


def test_final_season_ignores_post_draft_and_zero_minute_rows():
    rows = ft.build([season(2015, fta=60, ftm=30), season(2016, minutes=0, fta=0, ftm=0),
                     season(2017, fta=100, ftm=100)], )
    v = values(rows)
    assert v["ft_pct_final"] == (30 / 60, 0) and v["ft_pct_career"] == (30 / 60, 1)
    assert {r["data_through"] for r in rows} == {"2015-04-30"}


def test_rows_are_pre_draft_and_pass_the_store():
    rows = ft.build([season(2016), season(2015, pid=2, draft_year=2015)])
    store.validate(rows)
    assert {r["source"] for r in rows} == {ft.SOURCE}


def test_null_stats_raise_instead_of_becoming_zero():
    with pytest.raises(ValueError, match="null"):
        ft.build([season(2016, fta=None)])


def test_prospect_with_no_pre_draft_minutes_gets_no_rows():
    assert ft.build([season(2016, minutes=0), season(2017, draft_year=2016)]) == []
