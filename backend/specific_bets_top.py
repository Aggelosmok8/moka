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
import specific_bets as sb
from src.services.probability_engine import full_prediction

logger = logging.getLogger(__name__)

CACHE_TTL = 20 * 60
MAX_ROWS = 10
MIN_PROB = 0.50          # "most likely to happen" — never a coin flip or worse
MAX_GRID = 9
# Corners/cards/fouls do not come from the match snapshot: each team needs its
# own statistics (cards = 1 request, corners/fouls = 4). We therefore use what
# is ALREADY cached and top it up with a hard budget per rebuild, nearest
# kick-off first, so these tables fill up without burning the provider quota.
STATS_BUDGET = 12
FIXTURE_STATS_BUDGET = 4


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


def _cached(key):
    return af._c_get(key)


async def _extra_markets(m: dict, budget: dict) -> dict:
    """Cards / corners / fouls probabilities for one match, from team stats."""
    slug = m.get("leagueId")
    c = af.CATALOG.get(slug) or {}
    lid, season = c.get("league_id"), af.season_for(slug)
    hid, aid = m.get("home_id"), m.get("away_id")
    if not (lid and hid and aid):
        return {}
    out = {}

    hs = _cached(f"sb_ts_{hid}_{lid}_{season}")
    as_ = _cached(f"sb_ts_{aid}_{lid}_{season}")
    if (hs is None or as_ is None) and budget["stats"] > 0:
        budget["stats"] -= 1
        hs = await sb._stats_for(hid, lid, season)
        as_ = await sb._stats_for(aid, lid, season)
    if hs and as_ and hs.get("cards_per_game") and as_.get("cards_per_game"):
        lam_c = hs["cards_per_game"] + as_["cards_per_game"]
        for ln in (3.5, 4.5, 5.5):
            out[f"cards_over_{ln:g}"] = sb._p_over(ln, lam_c)
            out[f"cards_under_{ln:g}"] = 1 - sb._p_over(ln, lam_c)

    hc = _cached(f"sb_fxstats_{hid}")
    ac = _cached(f"sb_fxstats_{aid}")
    if (hc is None or ac is None) and budget["fixtures"] > 0:
        budget["fixtures"] -= 1
        hc = await sb._fixture_stats(hid)
        ac = await sb._fixture_stats(aid)
    if hc and ac:
        lam_corn = ((hc["corners"] + ac["corners_against"]) / 2
                    + (ac["corners"] + hc["corners_against"]) / 2)
        if lam_corn > 0:
            for ln in (8.5, 9.5, 10.5, 11.5):
                out[f"corners_over_{ln:g}"] = sb._p_over(ln, lam_corn)
                out[f"corners_under_{ln:g}"] = 1 - sb._p_over(ln, lam_corn)
        lam_f = (hc.get("fouls") or 0) + (ac.get("fouls") or 0)
        if lam_f > 0:
            for ln in (19.5, 21.5, 23.5):
                out[f"fouls_over_{ln:g}"] = sb._p_over(ln, lam_f)
                out[f"fouls_under_{ln:g}"] = 1 - sb._p_over(ln, lam_f)
    return out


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
    ("cards_over_3.5",    "Over 3.5 Cards",     "A card-heavy referee night"),
    ("cards_over_4.5",    "Over 4.5 Cards",     "5+ cards in the match"),
    ("cards_under_4.5",   "Under 4.5 Cards",    "A quiet afternoon for the referee"),
    ("corners_over_8.5",  "Over 8.5 Corners",   "9+ corners in the match"),
    ("corners_over_9.5",  "Over 9.5 Corners",   "10+ corners in the match"),
    ("corners_under_9.5", "Under 9.5 Corners",  "9 corners or fewer"),
    ("fouls_over_21.5",   "Over 21.5 Fouls",    "A scrappy, stop-start game"),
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
    budget = {"stats": STATS_BUDGET, "fixtures": FIXTURE_STATS_BUDGET}
    buckets = defaultdict(list)
    for m in sorted(matches, key=lambda x: x.get("commence_time") or ""):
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
        if _tier(hours) == 0:          # only the matches the board actually shows
            probs.update(await _extra_markets(m, budget))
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


def locked() -> dict:
    """The Specific Bets board is a Pro feature: a free account gets the shape of
    the answer (how many tables exist) but none of the picks."""
    return {"panels": [], "locked": True, "pro_only": True,
            "total_panels": len(PANELS)}
