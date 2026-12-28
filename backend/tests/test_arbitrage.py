"""Arbitrage maths: cover every outcome for less than it pays back."""
import arbitrage as arb


def test_solve_splits_the_stake_so_every_outcome_pays_the_same():
    legs = [{"selection": "home_or_draw", "bookmaker": "A", "odds": 1.40},
            {"selection": "away", "bookmaker": "B", "odds": 4.00}]
    s = arb._solve(legs, 100)
    assert 3.6 < s["margin"] < 3.8
    assert s["guaranteed_profit"] > 0
    # Both legs return the same amount: that is what makes the profit certain.
    returns = [leg["returns"] for leg in s["legs"]]
    assert abs(returns[0] - returns[1]) < 0.05
    assert abs(sum(leg["stake"] for leg in s["legs"]) - 100) < 0.05
    assert abs(returns[0] - s["guaranteed_return"]) < 0.05


def test_a_normal_priced_market_is_not_an_arbitrage():
    legs = [{"selection": "home", "bookmaker": "A", "odds": 2.10},
            {"selection": "draw", "bookmaker": "A", "odds": 3.40},
            {"selection": "away", "bookmaker": "B", "odds": 3.30}]
    s = arb._solve(legs, 100)
    assert s["margin"] < 0 and s["guaranteed_profit"] < 0


def test_best_books_are_mixed_instead_of_stacking_on_one():
    # The top price of both legs sits at A; using A twice is no surebet, so the
    # best MIXED pair must be returned instead.
    by_pick = {"home_or_draw": {"A": 1.45, "B": 1.40},
               "away": {"A": 4.20, "B": 4.00}}
    legs = arb._legs_for(("home_or_draw", "away"), by_pick)
    assert len({leg["bookmaker"] for leg in legs}) == 2
    # Of the two mixed options it picks the one with the better combined price.
    assert arb._solve(legs, 100)["margin"] > arb._solve(
        [{"selection": "home_or_draw", "bookmaker": "B", "odds": 1.40},
         {"selection": "away", "bookmaker": "A", "odds": 4.20}], 100)["margin"] - 0.001


def test_missing_prices_never_produce_a_fake_opportunity():
    assert arb._legs_for(("over_2.5", "under_2.5"), {"over_2.5": {"A": 1.9}}) is None
