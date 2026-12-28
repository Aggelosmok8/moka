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


def _play(pid, win, main_profit, backup_profit, stake=100.0):
    """A covered play: profits on two results, loses the stake on the third."""
    main_p = round(win * 0.7)
    backup_p = win - main_p
    return {
        "id": pid, "match_id": pid, "home": f"H{pid}", "away": f"A{pid}",
        "league": "L", "kickoff": "2030-01-01T12:00:00+00:00",
        "total_stake": stake, "win_chance": win, "risk": 100 - win,
        "expected_profit": 2.0,
        "legs": [{"selection": "home", "bookmaker": "A", "odds": 2.0, "label": "main",
                  "role": "main", "stake": 80.0, "returns": 160.0, "probability": main_p},
                 {"selection": "draw", "bookmaker": "B", "odds": 5.0, "label": "backup",
                  "role": "backup", "stake": 20.0, "returns": 102.0, "probability": backup_p}],
        "outcomes": [{"selection": "home", "label": "main", "probability": main_p, "profit": main_profit},
                     {"selection": "draw", "label": "backup", "probability": backup_p, "profit": backup_profit},
                     {"selection": "away", "label": "lose", "probability": 100 - win, "profit": -stake}],
    }


def test_plan_beats_an_equal_split_at_ending_in_profit():
    plays = [_play("p1", 85, 25, 2), _play("p2", 70, 40, 2), _play("p3", 60, 60, 2)]
    plan = arb._plan(plays, 100)
    assert plan is not None
    n = len(plan["bets"])
    equal_chance, _ = arb._score([1 / n] * n, sorted(
        plays, key=lambda p: (-p["win_chance"], -p["expected_profit"]))[:n])
    assert plan["profit_chance"] >= round(equal_chance * 100, 1) - 0.01
    assert plan["winning_scenarios"] >= 1
    assert sum(b["share"] for b in plan["bets"]) in range(98, 103)


def test_plan_suggests_a_usable_capital_and_stakes_add_up():
    plays = [_play("p1", 85, 25, 2), _play("p2", 80, 20, 2)]
    plan = arb._plan(plays, 100)
    assert plan["recommended_capital"] == plan["capital"] >= 50
    assert min(b["stake"] for b in plan["bets"]) >= 10
    assert abs(sum(b["stake"] for b in plan["bets"]) - plan["capital"]) < 0.05


def test_every_result_combination_is_priced_and_probabilities_close():
    plays = [_play("p1", 85, 25, 2), _play("p2", 70, 40, 2)]
    plan = arb._plan(plays, 100)
    assert plan["total_scenarios"] == 3 ** len(plan["bets"])
    weights = [b["share"] / 100 for b in plan["bets"]]
    total = sum(p for p, _, _ in arb._scenarios(weights, plays[:len(plan["bets"])]))
    assert abs(total - 1.0) < 0.03
    assert plan["worst"]["profit"] < 0 < plan["best"]["profit"]


def test_a_single_play_is_not_a_plan():
    assert arb._plan([_play("p1", 85, 25, 2)], 100) is None


def test_medium_risk_trades_hit_rate_for_a_bigger_win():
    plays = [_play("p1", 85, 25, 2), _play("p2", 70, 40, 2), _play("p3", 75, 30, 2)]
    low = arb._plan(plays, 100, "low")
    tilted = [t for t in (arb._tilt_play(p) for p in plays) if t]
    medium = arb._plan(tilted, 100, "medium")
    assert low and medium
    assert medium["best"]["profit"] > low["best"]["profit"]
    assert medium["profit_chance"] <= low["profit_chance"]
    assert low["mode"] == "low" and medium["mode"] == "medium"


def test_tilting_moves_money_from_the_backup_to_the_main_bet():
    p = _play("p1", 85, 25, 2)
    t = arb._tilt_play(p)
    assert t["legs"][1]["stake"] < p["legs"][1]["stake"]
    assert t["legs"][0]["stake"] > p["legs"][0]["stake"]
    assert t["max_profit"] > p["outcomes"][0]["profit"]      # main pays more
    assert t["outcomes"][1]["profit"] < 0                    # backup now softens a loss
    assert t["outcomes"][2]["profit"] == p["outcomes"][2]["profit"]   # worst case unchanged
