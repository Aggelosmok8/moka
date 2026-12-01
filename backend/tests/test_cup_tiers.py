"""Cup ties: level of division must beat raw stats.

A second-division club with a perfect record used to come out as the favourite
against a top-flight side, because a cup competition has no standings and its
2-3 ties are treated as a season. Each division below the opponent now costs
40% of the attack (and adds the same to what it concedes), while two clubs of
the same division are simply judged on their league season.
"""
import apifootball as af
import live_values as lv
from src.services.probability_engine import full_prediction

TOP = {"goalsPerGame": 1.8, "concededPerGame": 1.0, "formNum": 6.0}
LOWER_WITH_GREAT_STATS = {"goalsPerGame": 2.4, "concededPerGame": 0.6, "formNum": 9.0}


def _probs(home_st, away_st):
    p = full_prediction(lv._team_obj("H", home_st), lv._team_obj("A", away_st))
    return p


def test_every_domestic_cup_knows_its_divisions():
    for slug, tiers in af.CUP_TIER_SLUGS.items():
        assert slug in af.CATALOG, slug
        assert tiers and all(t in af.CATALOG for t in tiers), slug
    assert af.CATALOG["greekcup"]["league_id"] in af.DOMESTIC_CUP_LEAGUE_IDS
    assert af.CUP_SLUG_BY_LEAGUE_ID[af.CATALOG["facup"]["league_id"]] == "facup"


def test_lower_division_no_longer_favoured_on_stats_alone():
    before = _probs(TOP, LOWER_WITH_GREAT_STATS)
    after = _probs(TOP, lv._tier_adjust(dict(LOWER_WITH_GREAT_STATS), 1))
    assert before["away"] > before["home"]          # the bug
    assert after["home"] > after["away"]            # the fix
    # Its expected goals are roughly halved, not merely nudged.
    assert after["xg_away"] <= before["xg_away"] * 0.75


def test_two_divisions_down_costs_more_than_one():
    one = _probs(TOP, lv._tier_adjust(dict(LOWER_WITH_GREAT_STATS), 1))
    two = _probs(TOP, lv._tier_adjust(dict(LOWER_WITH_GREAT_STATS), 2))
    assert two["home"] > one["home"]
    assert two["xg_away"] < one["xg_away"]


def test_a_club_with_no_stats_is_not_treated_as_an_equal():
    unknown = lv._tier_adjust(None, 1)
    assert unknown["goalsPerGame"] < 1.2 and unknown["concededPerGame"] > 1.1
    assert _probs(TOP, unknown)["home"] > _probs(TOP, None)["home"]


def test_same_division_is_left_alone():
    # Olympiacos vs Panathinaikos in the Greek Cup: both are Super League, so
    # nothing is scaled and both use their league numbers.
    st = dict(TOP)
    assert lv._tier_adjust(st, 0) == st
    idx_top = {"olympiacos": {"name": "Olympiacos", "goalsPerGame": 2.1}}
    st_found, tier = lv._league_stats([idx_top], "Olympiacos", None)
    assert tier == 0 and st_found["goalsPerGame"] == 2.1
    # A club that is in none of the divisions we cover sits one below them.
    st_missing, tier_missing = lv._league_stats([idx_top], "Some B Division Club", None)
    assert tier_missing == 1 and st_missing is None
