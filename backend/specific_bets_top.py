"""Specific Bets, league-wide: for each market, the matches most likely to land.

Everything here is read from the SAME cached match snapshot and the SAME cached
bookmaker snapshots the rest of the app uses — no extra provider call is made.
The probabilities come from the same model as the match cards, so a row can
never disagree with the match it points at.
"""
import logging
import math
from collections import defaultdict
from datetime import datetime, timezone

import apifootball as af
import rapid_books as stox
from src.services.probability_engine import full_prediction

logger = logging.getLogger(__name__)

CACHE_TTL = 20 * 60
MAX_ROWS = 10
MIN_PROB = 0.50          # "most likely to happen" — never a coin flip or worse
MAX_GRID = 9


def _pmf(k: int, lam: float) -> float:
    return math.exp(-lam) * lam ** k / math.factorial(k)


def _market_probs(lam_h: float, lam_a: float) -> dict:
    grid = [[_pmf(i, lam_h) * _pmf(j, lam_a) for j in range(MAX_GRID)] for i in range(MAX_GRID)]
    tot = defaultdict(float)
    for i in range(MAX_GRID):
        for j in range(MAX_GRID):
            tot[i + j] += grid[i][j]
    over = lambda ln: sum(p for g, p in tot.items() if g > ln)          # noqa: E731
    home = sum(grid[i][j] for i in range(MAX_GRID) for j in range(MAX_GRID) if i > j)
    draw = sum(grid[i][i] for i in range(MAX_GRID))
    away = sum(grid[i][j] for i in range(MAX_GRID) for j in range(MAX_GRID) if i < j)
    return {
        "btts_yes": (1 - _pmf(0, lam_h)) * (1 - _pmf(0, lam_a)),
        "over_1.5": over(1.5),
        "over_2.5": over(2.5),
        "over_3.5": over(3.5),
        "under_2.5": 1 - over(2.5),
        "under_3.5": 1 - over(3.5),
        "home_over_0.5": 1 - _pmf(0, lam_h),
        "away_over_0.5": 1 - _pmf(0, lam_a),
        "home_over_1.5": 1 - _pmf(0, lam_h) - _pmf(1, lam_h),
        "home_or_draw": home + draw,
        "away_or_draw": away + draw,
        "home": home,
        "away": away,
    }


# The panels ("pinakakia") shown on the Specific Bets tab, in display order.
PANELS = [
    ("btts_yes",      "Both Teams To Score", "Both teams score"),
    ("over_1.5",      "Over 1.5 Goals",      "2+ goals in the match"),
    ("over_2.5",      "Over 2.5 Goals",      "3+ goals in the match"),
    ("over_3.5",      "Over 3.5 Goals",      "4+ goals in the match"),
    ("under_2.5",     "Under 2.5 Goals",     "2 goals or fewer"),
    ("under_3.5",     "Under 3.5 Goals",     "3 goals or fewer"),
    ("home_over_0.5", "Home Team To Score",  "The home side finds the net"),
    ("away_over_0.5", "Away Team To Score",  "The away side finds the net"),
    ("home_over_1.5", "Home Team Over 1.5",  "The home side scores twice"),
    ("home_or_draw",  "Home Or Draw (1X)",   "The home side does not lose"),
    ("away_or_draw",  "Away Or Draw (X2)",   "The away side does not lose"),
    ("home",          "Home Win",            "The home side wins"),
    ("away",          "Away Win",            "The away side wins"),
]
_PANEL_TITLES = {k: (t, s) for k, t, s in PANELS}


# Near matches come first: a 92% market three weeks away is useless today, and
# it will reach the board on its own once its kick-off gets close. Far matches
# are only used to fill a table that would otherwise be short.
NEAR_HOURS = 72
MID_HOURS = 168


def _hours_to(kickoff: str) -> float:
    try:
        d = datetime.fromisoformat((kickoff or "").replace("Z", "+00:00"))
    except ValueError:
        return 10_000.0
    return (d - datetime.now(timezone.utc)).total_seconds() / 3600


def _tier(hours: float) -> int:
    return 0 if hours <= NEAR_HOURS else 1 if hours <= MID_HOURS else 2


def _started(kickoff: str) -> bool:
    if not kickoff:
        return False
    try:
        return datetime.fromisoformat(kickoff.replace("Z", "+00:00")) <= datetime.now(timezone.utc)
    except ValueError:
        return False


def _best_book(odds: list) -> str:
    """Fallback bookmaker for the "bet now" link when the market itself is not
    priced in our snapshots: the book that prices the match at all."""
    for o in odds or []:
        if o.get("bookmaker"):
            return o["bookmaker"]
    return ""


async def build(limit: int = MAX_ROWS) -> dict:
    ck = f"sb_top_{limit}"
    hit = af._c_get(ck)
    if hit is not None:
        return hit

    import live_values as lv
    matches = await lv.build_live_matches()
    buckets = defaultdict(list)
    for m in matches:
        if (m.get("sport") or "football") != "football":
            continue
        ko = m.get("commence_time")
        if _started(ko):                      # a kicked-off match is not a tip
            continue
        try:
            pred = full_prediction(m["home"], m["away"])
        except Exception:
            continue
        lam_h, lam_a = pred.get("xg_home") or 0, pred.get("xg_away") or 0
        if lam_h <= 0 or lam_a <= 0:
            continue
        hours = _hours_to(ko)
        probs = _market_probs(lam_h, lam_a)
        prices = await stox.pick_prices(m["home"]["name"], m["away"]["name"])
        fallback = _best_book(m.get("odds"))
        for pick, p in probs.items():
            if p < MIN_PROB:
                continue
            pr = prices.get(pick) or {}
            odds = pr.get("odds") or 0
            buckets[pick].append({
                "match_id": m["id"],
                "hours_to_kickoff": round(hours, 1),
                "home": m["home"]["name"],
                "away": m["away"]["name"],
                "league": m.get("leagueName"),
                "kickoff": ko,
                "pick": pick,
                "probability": min(95, round(p * 100)),
                "odds": round(odds, 2) if odds else None,
                "bookmaker": pr.get("bookmaker") or fallback,
                # Positive = our model rates it higher than the price implies.
                "edge": round(p * 100 - (100 / odds)) if odds else None,
            })

    panels = []
    for key, title, sub in PANELS:
        rows = sorted(
            buckets.get(key, []),
            key=lambda r: (_tier(r["hours_to_kickoff"]), -r["probability"], r["kickoff"] or ""),
        )[:limit]
        if rows:
            panels.append({"key": key, "title": title, "subtitle": sub, "pick": key, "rows": rows})

    out = {"panels": panels, "matches_scanned": len(matches),
           "generated_at": datetime.now(timezone.utc).isoformat()}
    af._c_set(ck, out, ttl=CACHE_TTL)
    return out


def limit_free(out: dict, panels: int = 3, rows: int = 3) -> dict:
    """Free accounts see the first few panels in full-ish; Pro sees everything."""
    kept = [{**p, "rows": p["rows"][:rows]} for p in (out.get("panels") or [])[:panels]]
    return {**out, "panels": kept, "locked": True,
            "locked_panels": max(0, len(out.get("panels") or []) - panels)}
