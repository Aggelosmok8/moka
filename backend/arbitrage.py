"""Arbitrage (surebets): outcome combinations whose prices, taken at DIFFERENT
bookmakers, cover every result for less than they pay back.

Reads the SAME cached match + bookmaker snapshots as the rest of the app — no
extra provider call is ever made here.
"""
import logging
from datetime import datetime, timezone

import apifootball as af
import rapid_books as stox
from src.services.probability_engine import full_prediction

logger = logging.getLogger(__name__)

CACHE_TTL = 15 * 60
DEFAULT_STAKE = 100.0
MIN_MARGIN = 0.004        # below ~0.4% the commission/limits eat it
MAX_MARGIN = 0.15         # above 15% a price is stale or plain wrong, not a gift
MAX_ROWS = 30
MIN_LEG_PROFIT = 0.02     # the backup result must clear the stake by 2%, not just break even
PLAN_MAX_BETS = 5         # more matches = one loss no longer wipes out the winners
PLAN_SAMPLES = 400
MIN_BET = 20.0            # the smallest single bet a suggested capital should allow        # random weight vectors tried on top of the heuristics

# Combinations that cover every possible result exactly once.
COMBOS = [
    ("1x2",       ("home", "draw", "away")),
    ("dc_home",   ("home_or_draw", "away")),        # 1X  + 2
    ("dc_away",   ("away_or_draw", "home")),        # X2  + 1
    ("dc_nodraw", ("home_or_away", "draw")),        # 12  + X
    ("ou_1.5",    ("over_1.5", "under_1.5")),
    ("ou_2.5",    ("over_2.5", "under_2.5")),
    ("ou_3.5",    ("over_3.5", "under_3.5")),
    ("btts",      ("btts_yes", "btts_no")),
]

LABELS = {
    "home": "{home}", "draw": "Draw", "away": "{away}",
    "home_or_draw": "{home} or Draw", "away_or_draw": "{away} or Draw",
    "home_or_away": "{home} or {away}",
    "over_1.5": "Over 1.5 goals", "under_1.5": "Under 1.5 goals",
    "over_2.5": "Over 2.5 goals", "under_2.5": "Under 2.5 goals",
    "over_3.5": "Over 3.5 goals", "under_3.5": "Under 3.5 goals",
    "btts_yes": "Both teams score", "btts_no": "Both teams do NOT score",
}
COMBO_TITLES = {
    "1x2": "1 / X / 2", "dc_home": "Double chance 1X + 2", "dc_away": "Double chance X2 + 1",
    "dc_nodraw": "Double chance 12 + X", "ou_1.5": "Over / Under 1.5",
    "ou_2.5": "Over / Under 2.5", "ou_3.5": "Over / Under 3.5", "btts": "Both teams to score",
}


def _started(kickoff: str) -> bool:
    if not kickoff:
        return False
    try:
        return datetime.fromisoformat(kickoff.replace("Z", "+00:00")) <= datetime.now(timezone.utc)
    except ValueError:
        return False


def _book_prices(m: dict, prices: dict) -> dict:
    """pick id -> {bookmaker: price} from both snapshots, 1X2 included."""
    out: dict = {}
    for e in m.get("odds") or []:
        book = (e.get("bookmaker") or "").strip()
        if not book:
            continue
        for sel, price in (e.get("odds") or {}).items():
            if sel in ("home", "draw", "away") and price and price > 1:
                out.setdefault(sel, {})[book] = float(price)
    for pick, v in (prices or {}).items():
        for book, price in (v.get("books") or {}).items():
            if price and price > 1:
                cur = out.setdefault(pick, {})
                if price > cur.get(book, 0):
                    cur[book] = float(price)
    return out


def _best_two(books: dict) -> list:
    """Best price per selection, and the runner-up at a different bookmaker —
    needed because the best price of two legs can sit at the SAME book."""
    return sorted(books.items(), key=lambda kv: -kv[1])[:3]


def _legs_for(combo: tuple, by_pick: dict):
    """Best bookmaker per selection. The top price of two legs often sits at the
    SAME book, which is no surebet, so the top three per selection are tried
    against each other and the best combination using at least two books wins."""
    import itertools
    choices = []
    for sel in combo:
        books = by_pick.get(sel) or {}
        if not books:
            return None
        choices.append([(sel, b, p) for b, p in _best_two(books)])
    best, best_inv = None, None
    for picks in itertools.product(*choices):
        if len({p[1] for p in picks}) < 2:
            continue
        inv = sum(1 / p[2] for p in picks)
        if best_inv is None or inv < best_inv:
            best_inv, best = inv, picks
    if not best:
        return None
    return [{"selection": s, "bookmaker": b, "odds": p} for s, b, p in best]


def _solve(legs: list, stake: float = DEFAULT_STAKE) -> dict:
    inv = sum(1 / leg["odds"] for leg in legs)
    payout = stake / inv
    out = []
    for leg in legs:
        s = round(stake * (1 / leg["odds"]) / inv, 2)
        out.append({**leg, "stake": s, "returns": round(s * leg["odds"], 2)})
    return {"legs": out, "total_stake": round(stake, 2),
            "guaranteed_return": round(payout, 2),
            "guaranteed_profit": round(payout - stake, 2),
            "margin": round((1 / inv - 1) * 100, 2)}


def _best(by_pick: dict, sel: str):
    books = by_pick.get(sel) or {}
    if not books:
        return None
    book, price = max(books.items(), key=lambda kv: kv[1])
    return {"selection": sel, "bookmaker": book, "odds": price}


def _covered_play(m: dict, by_pick: dict, stake: float):
    """Low risk, not no risk: the main stake goes on the likeliest result and a
    smaller backup on the second likeliest, sized so that if the backup lands you
    get your money back. You only lose if the LEAST likely result happens."""
    best = {k: _best(by_pick, k) for k in ("home", "draw", "away")}
    if not all(best.values()):
        return None
    # How likely each result is according to the BOOKMAKERS (margin removed) —
    # that is what sizes the risk. The model only decides whether the main bet is
    # worth backing at all, so an over-confident model cannot invent a "safe" bet.
    inv = {k: 1 / v["odds"] for k, v in best.items()}
    tot = sum(inv.values())
    market = {k: v / tot for k, v in inv.items()}
    try:
        pred = full_prediction(m["home"], m["away"])
    except Exception:
        return None
    model = {"home": pred.get("home") or 0, "draw": pred.get("draw") or 0, "away": pred.get("away") or 0}
    probs = {k: (market[k] + model.get(k, 0)) / 2 for k in market}

    order = sorted(market, key=lambda k: -market[k])
    main_sel, backup_sel, lose_sel = order
    # The uncovered result must be genuinely unlikely in the market's eyes, and
    # the model has to rate the main bet higher than its price implies.
    if market[lose_sel] > 0.25 or model.get(main_sel, 0) <= market[main_sel]:
        return None
    main, backup, lose = best[main_sel], best[backup_sel], best[lose_sel]
    if backup["odds"] <= 1.01:
        return None

    # BOTH covered results must pay, not just the main one: the backup is sized
    # to clear the whole stake by at least MIN_LEG_PROFIT, and everything left
    # goes on the main bet. That turns the backup result from a break-even into
    # a win, so the play is profitable in two of the three results.
    b = stake * (1 + MIN_LEG_PROFIT) / backup["odds"]
    a = stake - b
    if a <= 0:
        return None
    profit_main = a * main["odds"] - stake
    profit_backup = b * backup["odds"] - stake
    if profit_main <= 0 or profit_backup <= 0:
        return None
    # If the main bet pays so much better that equalising costs little, keep the
    # tilt; the check above already guarantees the backup is in profit.
    ev = probs[main_sel] * profit_main + probs[backup_sel] * profit_backup \
        + probs[lose_sel] * (-stake)
    if ev <= 0:
        return None

    label = lambda sel: LABELS.get(sel, sel).format(home=m["home"]["name"], away=m["away"]["name"])  # noqa: E731
    return {
        "id": f"{m['id']}:covered",
        "match_id": m["id"], "home": m["home"]["name"], "away": m["away"]["name"],
        "league": m.get("leagueName"), "kickoff": m.get("commence_time"),
        "market_title": "Main bet + backup",
        "total_stake": round(stake, 2),
        "legs": [
            {**main, "label": label(main_sel), "role": "main",
             "stake": round(a, 2), "returns": round(a * main["odds"], 2),
             "probability": round(probs[main_sel] * 100)},
            {**backup, "label": label(backup_sel), "role": "backup",
             "stake": round(b, 2), "returns": round(b * backup["odds"], 2),
             "probability": round(probs[backup_sel] * 100)},
        ],
        # What you walk away with for EVERY possible result of the match.
        "outcomes": [
            {"selection": main_sel, "label": label(main_sel), "probability": round(probs[main_sel] * 100),
             "profit": round(profit_main, 2)},
            {"selection": backup_sel, "label": label(backup_sel), "probability": round(probs[backup_sel] * 100),
             "profit": round(profit_backup, 2)},
            {"selection": lose_sel, "label": label(lose_sel), "probability": round(probs[lose_sel] * 100),
             "profit": round(-stake, 2), "odds": (lose or {}).get("odds")},
        ],
        "risk": round(probs[lose_sel] * 100),
        "win_chance": round((probs[main_sel] + probs[backup_sel]) * 100),
        "expected_profit": round(ev, 2),
        "max_profit": round(profit_main, 2),
        "min_profit": round(profit_backup, 2),
    }


def _scenarios(weights: list, plays: list):
    """Every combination of results for the chosen matches, with its probability
    and its profit per 1 unit of capital."""
    import itertools
    legs = [[( (o["probability"] or 0) / 100, o["profit"] / p["total_stake"], o["label"])
             for o in p["outcomes"]] for p in plays]
    out = []
    for combo in itertools.product(*(range(3) for _ in plays)):
        prob, profit, labels = 1.0, 0.0, []
        for i, k in enumerate(combo):
            pr, ratio, label = legs[i][k]
            prob *= pr
            profit += weights[i] * ratio
            labels.append(label)
        out.append((prob, profit, labels))
    return out


def _score(weights: list, plays: list):
    """How good a capital split is: first how often it ends in profit, then how
    much it makes on average. Maximising the profitable share of outcomes is
    exactly what "make money in most scenarios" means."""
    chance, ev = 0.0, 0.0
    for prob, profit, _ in _scenarios(weights, plays):
        ev += prob * profit
        if profit > 0:
            chance += prob
    return chance, ev


def _normalise(w: list) -> list:
    t = sum(w) or 1.0
    return [x / t for x in w]


def _tilt_play(p: dict, keep: float = 0.45):
    """Medium risk: shrink the backup and push the money onto the main bet. The
    main result pays a lot more, the backup result turns into a small loss
    instead of a small win, and the worst case is unchanged."""
    main, backup = p["legs"][0], p["legs"][1]
    stake = p["total_stake"]
    b = backup["stake"] * keep
    a = stake - b
    profit_main = a * main["odds"] - stake
    profit_backup = b * backup["odds"] - stake
    if profit_main <= 0:
        return None
    pm = (main.get("probability") or 0) / 100
    pb = (backup.get("probability") or 0) / 100
    pl = max(0.0, 1 - pm - pb)
    ev = pm * profit_main + pb * profit_backup + pl * (-stake)
    if ev <= 0:
        return None
    out = dict(p)
    out["id"] = f"{p['id']}:medium"
    out["legs"] = [{**main, "stake": round(a, 2), "returns": round(a * main["odds"], 2)},
                   {**backup, "stake": round(b, 2), "returns": round(b * backup["odds"], 2)}]
    out["outcomes"] = [{**p["outcomes"][0], "profit": round(profit_main, 2)},
                       {**p["outcomes"][1], "profit": round(profit_backup, 2)},
                       p["outcomes"][2]]
    out["win_chance"] = round(pm * 100)
    out["max_profit"] = round(profit_main, 2)
    out["min_profit"] = round(profit_backup, 2)
    out["expected_profit"] = round(ev, 2)
    return out


def _plan(plays: list, stake: float, mode: str = "low"):
    """The capital plan, optimised: which matches to use and how to split the
    money so the plan is in profit in as many result combinations as possible.

    The maths that drives it: each play wins ~+20% of its own stake and loses
    100% of it. With one or two matches a single loss wipes out the winners, so
    spreading over more matches is what actually makes the plan profitable in
    most scenarios — the optimiser finds both the number of matches and the
    split, instead of always cutting the capital into equal pieces."""
    # Low risk ranks the safest plays first and is scored on how OFTEN it wins;
    # medium risk ranks by upside and is scored on how MUCH it makes.
    if mode == "medium":
        candidates = sorted(plays, key=lambda p: (-p["max_profit"], -p["expected_profit"]))[:PLAN_MAX_BETS + 3]
    else:
        candidates = sorted(plays, key=lambda p: (-p["win_chance"], -p["expected_profit"]))[:PLAN_MAX_BETS + 3]
    if len(candidates) < 2:
        return None

    import random
    rng = random.Random(7)          # deterministic: the same board gives the same plan
    best = None
    for n in range(2, min(PLAN_MAX_BETS, len(candidates)) + 1):
        picked = candidates[:n]
        # Heuristic splits: equal, by how safe each play is, by expected profit,
        # and by safety/return combined. Then a random search around them.
        heuristics = [
            [1.0] * n,
            [p["win_chance"] for p in picked],
            [max(p["expected_profit"], 0.01) for p in picked],
            [p["win_chance"] * max(p["expected_profit"], 0.01) for p in picked],
            [p["win_chance"] / max(100 - p["win_chance"], 1) for p in picked],
        ]
        tries = [_normalise(h) for h in heuristics]
        tries += [_normalise([rng.random() + 0.15 for _ in range(n)]) for _ in range(PLAN_SAMPLES // n)]
        for w in tries:
            chance, ev = _score(w, picked)
            key = (round(ev, 4), round(chance, 4)) if mode == "medium" else (round(chance, 4), round(ev, 4))
            if best is None or key > best[0]:
                best = (key, w, picked)
    if not best:
        return None

    _key, weights, picked = best
    chance, ev = _score(weights, picked)
    # A capital we can actually suggest: enough that every single bet is a
    # sensible amount at a bookmaker, rounded to something human.
    # Suggest a capital where even the smallest bet of the plan is an amount a
    # bookmaker will take, rounded to something human. The user can scale it.
    min_w = min(weights)
    capital = max(50.0, round((MIN_BET / max(min_w, 0.05)) / 10) * 10)
    capital = min(capital, 500.0)

    bets = []
    for w, p in zip(weights, picked):
        share = capital * w
        f = share / p["total_stake"]
        bets.append({
            "id": p["id"], "match_id": p["match_id"], "home": p["home"], "away": p["away"],
            "league": p["league"], "kickoff": p["kickoff"],
            "stake": round(share, 2), "share": round(w * 100),
            "win_chance": p["win_chance"], "risk": p["risk"],
            "legs": [{**leg, "stake": round(leg["stake"] * f, 2)} for leg in p["legs"]],
            "outcomes": [{**o, "profit": round(o["profit"] * f, 2)} for o in p["outcomes"]],
        })

    scenarios = sorted(
        ({"profit": round(profit * capital, 2), "probability": round(prob * 100, 1), "results": labels}
         for prob, profit, labels in _scenarios(weights, picked)),
        key=lambda x: -x["profit"])
    winners = [sc for sc in scenarios if sc["profit"] > 0]
    return {
        "mode": mode,
        "capital": round(capital, 2),
        "recommended_capital": round(capital, 2),
        "bets": bets,
        "best": scenarios[0],
        "likely": max(scenarios, key=lambda x: x["probability"]),
        "worst": scenarios[-1],
        "profit_chance": round(chance * 100, 1),
        "expected_profit": round(ev * capital, 2),
        "winning_scenarios": len(winners),
        "total_scenarios": len(scenarios),
        "scenarios": scenarios[:10],
    }


async def build(limit: int = MAX_ROWS, stake: float = DEFAULT_STAKE) -> dict:
    ck = f"arb_{limit}_{stake:g}"
    hit = af._c_get(ck)
    if hit is not None:
        return hit

    import live_values as lv
    matches = await lv.build_live_matches()
    found, near, covered = [], [], []
    for m in matches:
        if _started(m.get("commence_time")):
            continue
        prices = await stox.pick_prices(m["home"]["name"], m["away"]["name"])
        by_pick = _book_prices(m, prices)
        play = _covered_play(m, by_pick, stake)
        if play:
            covered.append(play)
        for key, combo in COMBOS:
            legs = _legs_for(combo, by_pick)
            if not legs:
                continue
            inv = sum(1 / leg["odds"] for leg in legs)
            margin = 1 / inv - 1
            if margin > MAX_MARGIN:
                continue
            # A surebet needs at least two different bookmakers: inside one book
            # the same combination is just a pricing error we cannot rely on.
            if len({leg["bookmaker"] for leg in legs}) < 2:
                continue
            if margin < -0.02:              # not even close — not worth listing
                continue
            sol = _solve(legs, stake)
            for leg in sol["legs"]:
                leg["label"] = LABELS.get(leg["selection"], leg["selection"]).format(
                    home=m["home"]["name"], away=m["away"]["name"])
            (found if margin >= MIN_MARGIN else near).append({
                "id": f"{m['id']}:{key}",
                "match_id": m["id"],
                "home": m["home"]["name"],
                "away": m["away"]["name"],
                "league": m.get("leagueName"),
                "kickoff": m.get("commence_time"),
                "market": key,
                "market_title": COMBO_TITLES.get(key, key),
                **sol,
            })

    def _dedupe(rows: list) -> list:
        """The same fixture can appear in two competitions of the snapshot; keep
        one row per match+market, the best priced one."""
        best = {}
        for r in rows:
            cur = best.get(r["id"])
            if not cur or r["margin"] > cur["margin"]:
                best[r["id"]] = r
        return sorted(best.values(), key=lambda r: -r["margin"])

    found = _dedupe(found)
    near = _dedupe(near)
    covered = sorted(covered, key=lambda r: -r["expected_profit"])[:limit]
    out = {"opportunities": found[:limit], "count": len(found),
           "near_misses": near[:5],
           "covered": covered,
           "plans": {"low": _plan(covered, stake, "low"),
                     "medium": _plan([t for t in (_tilt_play(p) for p in covered) if t], stake, "medium")},
           "default_stake": stake, "matches_scanned": len(matches),
           "odds_snapshot_at": await stox.snapshot_at(),
           "generated_at": datetime.now(timezone.utc).isoformat()}
    af._c_set(ck, out, ttl=CACHE_TTL)
    return out


def locked() -> dict:
    """Arbitrage is a Pro feature: a free account sees that the scan ran, never
    which bookmakers or how much to stake."""
    return {"opportunities": [], "near_misses": [], "covered": [], "plans": {},
            "count": 0, "locked": True, "pro_only": True,
            "default_stake": DEFAULT_STAKE}
