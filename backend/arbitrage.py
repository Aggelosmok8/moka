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

    b = stake / backup["odds"]           # backup returns the whole stake back
    a = stake - b
    if a <= 0:
        return None
    profit_main = a * main["odds"] - stake
    if profit_main <= 0:
        return None
    ev = probs[main_sel] * profit_main + probs[backup_sel] * (b * backup["odds"] - stake) \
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
             "profit": round(b * backup["odds"] - stake, 2)},
            {"selection": lose_sel, "label": label(lose_sel), "probability": round(probs[lose_sel] * 100),
             "profit": round(-stake, 2), "odds": (lose or {}).get("odds")},
        ],
        "risk": round(probs[lose_sel] * 100),
        "expected_profit": round(ev, 2),
        "max_profit": round(profit_main, 2),
    }


def _plan(plays: list, stake: float):
    """One capital, three matches: every combination of results priced out, so
    the user can see the best case, the likely case and the worst case."""
    import itertools
    picked = sorted(plays, key=lambda p: -p["expected_profit"])[:3]
    if len(picked) < 2:
        return None
    share = stake
    capital = stake * len(picked)
    bets, per_play = [], []
    for p in picked:
        f = share / p["total_stake"]
        legs = [{**l, "stake": round(l["stake"] * f, 2)} for l in p["legs"]]
        outs = [{**o, "profit": round(o["profit"] * f, 2)} for o in p["outcomes"]]
        bets.append({"id": p["id"], "match_id": p["match_id"], "home": p["home"], "away": p["away"],
                     "league": p["league"], "kickoff": p["kickoff"], "stake": round(share, 2),
                     "legs": legs, "outcomes": outs})
        per_play.append(outs)

    scenarios = []
    for combo in itertools.product(*per_play):
        prob = 1.0
        for o in combo:
            prob *= (o["probability"] or 0) / 100
        scenarios.append({"profit": round(sum(o["profit"] for o in combo), 2),
                          "probability": round(prob * 100, 1),
                          "results": [o["label"] for o in combo]})
    scenarios.sort(key=lambda s: -s["profit"])
    profit_chance = round(sum(s["probability"] for s in scenarios if s["profit"] > 0), 1)
    likely = max(scenarios, key=lambda s: s["probability"])
    return {"capital": round(capital, 2), "bets": bets,
            "best": scenarios[0], "likely": likely, "worst": scenarios[-1],
            "profit_chance": profit_chance,
            "scenarios": scenarios[:8]}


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
           "plan": _plan(covered, stake),
           "default_stake": stake, "matches_scanned": len(matches),
           "odds_snapshot_at": await stox.snapshot_at(),
           "generated_at": datetime.now(timezone.utc).isoformat()}
    af._c_set(ck, out, ttl=CACHE_TTL)
    return out


def locked() -> dict:
    """Arbitrage is a Pro feature: a free account sees that the scan ran, never
    which bookmakers or how much to stake."""
    return {"opportunities": [], "near_misses": [], "covered": [], "plan": None,
            "count": 0, "locked": True, "pro_only": True,
            "default_stake": DEFAULT_STAKE}
