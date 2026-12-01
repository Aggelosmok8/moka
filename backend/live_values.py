"""Live value-match builder.

Real upcoming fixtures + real bookmaker odds + real team stats, all from
API-Football (Pro). Emitted in the value-engine schema so the existing
rank_value_matches() produces real "Moka values". The Moka probability / value
/ EV model itself is UNCHANGED — this only feeds it real data.

Why API-Football only: The Odds API free tier (500 req/month) gets exhausted
mid-month, which left matches empty (and the app fell back to mock team names).
API-Football Pro (7500 req/day) covers fixtures, odds and stats for every
league in one place, so it's the single reliable source.

Call efficiency (all cached, all through apifootball._get which enforces the
daily budget):
  * standings  -> 1 call/league (team stats), cached 24h
  * fixtures   -> 1 call/league (nearest upcoming),      cached 6h
  * odds       -> 1 call per near match-date/league,      cached 12h
No per-match calls, no polling, no per-render calls.
"""
import re
import time
import asyncio
import logging
import unicodedata

import apifootball as af
import odds_api_io as oaio
import rapid_books as stox

logger = logging.getLogger(__name__)

# Football leagues surfaced on the Matches page (ids/names from af.CATALOG).
LIVE_LEAGUES = [
    "epl", "laliga", "seriea", "bundesliga", "ligue1",
    "eredivisie", "primeira", "championship", "superleague",
    "denmark", "scotland", "brasileirao", "argentina", "saudi", "ucl", "uel", "uecl",
    "facup", "eflcup", "copadelrey", "coppaitalia", "dfbpokal", "coupedefrance", "greekcup",
    "portugalcup", "knvbbeker", "scottishcup", "danishcup",
    # National teams — idle tournaments cost one cached fixtures call per 6h.
    "worldcup", "nationsleague", "euro", "euroqual",
    "wcq_europe", "wcq_sa", "wcq_asia", "wcq_africa", "wcq_concacaf", "wcq_oceania", "wcq_playoffs",
    "copaamerica", "afcon", "afcon_qual", "asiancup", "goldcup", "concacafnl",
]

STATS_TTL = 24 * 3600
MATCHES_TTL = 4 * 3600  # pre-match value list changes slowly; long cache saves quota
_STARTED = time.time()
MAX_PER_LEAGUE = 14      # full matchday per competition (was 6 -> matches were lost)
_BUILD_CONCURRENCY = 6    # cap simultaneous league builds (API rate-limit safety)

_cache: dict = {}
_build_lock = asyncio.Lock()


def _cache_get(k):
    e = _cache.get(k)
    if e and time.monotonic() < e[1]:
        return e[0]
    return None


def _cache_set(k, v, ttl):
    _cache[k] = (v, time.monotonic() + ttl)


def _norm(name: str) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def _form_num(form_list) -> float:
    """W/D/L list -> 0-10 form number (the scale the model expects)."""
    recent = (form_list or [])[-5:]
    if not recent:
        return 5.0
    pts = sum(2 if c == "W" else 1 if c == "D" else 0 for c in recent)
    return round(pts / (len(recent) * 2) * 10, 1)


def _team_obj(name: str, st: dict) -> dict:
    st = st or {}
    form = st.get("formNum")
    return {
        "name": name,
        "form": form if form is not None else _form_num(st.get("form")),
        "goalsScored": st.get("goalsPerGame") or 1.2,
        "goalsConceded": st.get("concededPerGame") or 1.1,
        "possession": None,
    }


# European competitions: a club's scoring level is mostly set by its domestic
# season (bigger sample), so stats are blended 70% domestic / 30% competition.
EURO_SLUGS = {"ucl", "uel", "uecl"}
DOMESTIC_WEIGHT = 0.7


def _blend_stats(dom: dict, comp: dict) -> dict:
    """70% domestic (league/cup table) + 30% European-competition numbers."""
    if not dom:
        return comp
    if not comp:
        return dom
    out = dict(comp)
    w = DOMESTIC_WEIGHT
    for k in ("goalsPerGame", "concededPerGame"):
        a, b = dom.get(k), comp.get(k)
        if a is not None and b is not None:
            out[k] = round(a * w + b * (1 - w), 2)
        elif a is not None:
            out[k] = a
    out["formNum"] = round(_form_num(dom.get("form")) * w + _form_num(comp.get("form")) * (1 - w), 1)
    return out


async def _domestic_index() -> dict:
    """Normalised team name -> stats across every domestic league/cup we cover."""
    ck = "domestic_stats_idx"
    hit = _cache_get(ck)
    if hit is not None:
        return hit
    idx = {}
    for slug in LIVE_LEAGUES:
        if slug in EURO_SLUGS:
            continue
        try:
            teams = await af.teams_for_league(slug)
        except Exception as e:
            logger.warning("domestic idx %s: %s", slug, e)
            continue
        for t in teams or []:
            k = _norm(t.get("name"))
            if k and k not in idx:
                idx[k] = t
    _cache_set(ck, idx, STATS_TTL)
    return idx


async def _stats_index(slug: str) -> dict:
    """Normalised team-name -> standings stats for a league (API-Football)."""
    ck = f"stats_idx_{slug}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit
    idx = {}
    try:
        teams = await af.teams_for_league(slug)
        for t in teams or []:
            idx[_norm(t.get("name"))] = t
    except Exception as e:
        logger.warning("live_values stats %s: %s", slug, e)
    _cache_set(ck, idx, STATS_TTL)
    return idx


def _lookup(idx: dict, name: str):
    n = _norm(name)
    if not n:
        return None
    if n in idx:
        return idx[n]
    for k, v in idx.items():
        if len(n) >= 4 and (n in k or k in n):
            return v
    return None


def _league_stats(tier_idx: list, name: str, cup_st):
    """A cup club's own league numbers + which division it plays in (0 = top).
    A club we do not cover at all is treated as one division below the lowest
    one we do."""
    for i, idx in enumerate(tier_idx):
        st = _lookup(idx, name)
        if st:
            return st, i
    return cup_st, len(tier_idx)


def _tier_adjust(st: dict, steps: int) -> dict:
    """`steps` = how many divisions this side is BELOW its opponent. Each step
    takes 40% off its attack, adds the same to what it concedes and pulls its
    form back towards average — a perfect record two divisions down must not
    make the model favour it."""
    if steps <= 0:
        return st
    f = af.TIER_FACTOR ** min(steps, 3)
    # A club from a division we do not cover has no stats at all: start from the
    # league average instead of leaving it on a par with a top-flight side.
    out = dict(st or {"goalsPerGame": 1.2, "concededPerGame": 1.1, "formNum": 5.0})
    out["goalsPerGame"] = round((out.get("goalsPerGame") or 1.2) * f, 2)
    out["concededPerGame"] = round((out.get("concededPerGame") or 1.1) / f, 2)
    fn = out.get("formNum")
    fn = _form_num(out.get("form")) if fn is None else fn
    out["formNum"] = round(5 + (fn - 5) * f, 1)
    out["tierSteps"] = min(steps, 3)
    return out


async def _nation_stats(st):
    """National teams play 6-10 games a cycle, so the group table is a thin
    sample. Replace it with the opponent- and recency-weighted record of the
    last 12 matches across seasons and competitions (cached, no extra call)."""
    if not st or not st.get("id") or (st.get("played") or 0) >= 8:
        return st
    try:
        f = await af.nation_form(st["id"], st.get("name"))
    except Exception as e:
        logger.warning("nation form %s: %s", st.get("name"), e)
        return st
    if not f:
        return st
    out = dict(st)
    out.update({"played": f["played"], "goalsPerGame": f["gf"], "concededPerGame": f["ga"],
                "form": f["form"], "winPct": f["winPct"]})
    return out


async def _build_one_league(slug: str) -> list:
    """Build the value-match list for a single league (stats + fixtures + odds)."""
    c = af.CATALOG.get(slug, {})
    lid, lname = slug, c.get("name", slug)

    idx = await _stats_index(slug)
    dom_idx = await _domestic_index() if slug in EURO_SLUGS else None
    # Domestic cup: the standings of each division in that country (cached), so
    # both clubs are priced on their league form and the gap in level is known.
    tier_idx = [await _stats_index(s) for s in af.CUP_TIER_SLUGS.get(slug, [])]

    try:
        fixtures = await af.upcoming_fixtures_raw(slug, MAX_PER_LEAGUE * 2)
    except Exception as e:
        logger.warning("fixtures %s: %s", slug, e)
        fixtures = []
    if not fixtures:
        return []

    # Odds for the 1-2 nearest match dates (bookmakers price near-term games).
    dates = []
    for f in fixtures:
        dd = (f.get("kickoff") or "")[:10]
        if dd and dd not in dates:
            dates.append(dd)
    try:
        odds_map = await af.odds_for_dates(slug, dates[:3])
    except Exception as e:
        logger.warning("odds %s: %s", slug, e)
        odds_map = {}

    # Greek-market odds (Stoiximan/Novibet/Pamestoixima) via odds-api.io — only
    # when ODDS_API_IO_KEY is set; otherwise this is an empty {} (no behaviour
    # change). Shared 12h cache means one fetch covers every league.
    greek_idx = await oaio.greek_odds_index("football")
    # Greek-market books (Stoiximan/Novibet/bwin/Pame Stoixima/Elabet) from the
    # RapidAPI snapshots — one shared 12h fetch per provider.
    stox_idx = await stox.provider_indexes()

    league_matches = []
    count = 0
    for f in fixtures:
        if count >= MAX_PER_LEAGUE:
            break
        home, away = f["home"], f["away"]
        # One unified, de-duplicated odds list from both providers.
        book_odds = oaio.lookup(greek_idx, home, away)
        for bidx in stox_idx:
            book_odds += oaio.lookup(bidx, home, away)
        odds = oaio.merge_odds(odds_map.get(f["id"]) or [], book_odds)
        if not odds:                     # no odds -> skip (never show empty odds)
            continue
        hs = _lookup(idx, home)
        as_ = _lookup(idx, away)
        if c.get("national"):
            hs = await _nation_stats(hs)
            as_ = await _nation_stats(as_)
        if dom_idx is not None:
            hs = _blend_stats(_lookup(dom_idx, home), hs)
            as_ = _blend_stats(_lookup(dom_idx, away), as_)
        if tier_idx:
            hs, h_tier = _league_stats(tier_idx, home, hs)
            as_, a_tier = _league_stats(tier_idx, away, as_)
            # Same division (e.g. Olympiacos - Panathinaikos in the Greek Cup):
            # nothing is scaled, both sides simply use their league numbers.
            hs = _tier_adjust(hs, h_tier - a_tier)
            as_ = _tier_adjust(as_, a_tier - h_tier)
        league_matches.append({
            "id": f"live_af_{f['id']}",
            "leagueId": lid,
            "leagueName": lname,
            "sport": "football",
            "status": "upcoming",
            "commence_time": f.get("kickoff"),
            "home": _team_obj(home, hs),
            "away": _team_obj(away, as_),
            "home_id": (hs or {}).get("id"),
            "away_id": (as_ or {}).get("id"),
            "odds": odds,
            "dataSource": "apifootball",
        })
        count += 1
    return league_matches


async def build_live_matches() -> list:
    cached = _cache_get("live_matches")
    if cached is not None:
        return cached
    # Single-flight: if two callers race on a cold cache (e.g. startup prewarm +
    # first visitor), only one builds; the other reuses the freshly cached result.
    async with _build_lock:
        cached = _cache_get("live_matches")
        if cached is not None:
            return cached
        # A restart or a redeploy used to mean a ~600-call cold rebuild. Reuse
        # the DB snapshot while it is inside its TTL — and for the first minutes
        # after a restart accept an older one too, so deploys cost nothing.
        snap, age = await _load_snapshot_aged()
        window = MATCHES_TTL if time.time() - _STARTED > 600 else max(MATCHES_TTL, 6 * 3600)
        if snap and age < window:
            _cache_set("live_matches", snap, max(60, int(MATCHES_TTL - min(age, MATCHES_TTL - 60))))
            _cache_set("live_matches_last", snap, 12 * 3600)
            logger.info("live matches served from DB snapshot (%.0f min old) — no provider calls",
                        age / 60)
            return snap
        return await _do_build_live_matches()


async def _save_snapshot(matches: list):
    """Keep the last good match list in the DB. In-memory stale copies die with
    the pod, which is exactly why a fresh deploy (or an API-Football daily-quota
    block) showed an empty Matches page."""
    try:
        from database import Database
        import json as _json
        await Database().odds_cache.update_one(
            {"slug": "live_matches"},
            {"$set": {"data": _json.dumps(matches), "fetched_at": str(time.time()),
                      "month": "", "calls": 0}}, upsert=True)
    except Exception as e:
        logger.warning("live snapshot save: %s", type(e).__name__)


async def _load_snapshot_aged() -> tuple:
    """(matches, age_seconds) of the DB snapshot."""
    try:
        from database import Database
        import json as _json
        row = await Database().odds_cache.find_one({"slug": "live_matches"})
        data = (row or {}).get("data")
        if isinstance(data, str):
            data = _json.loads(data)
        if not isinstance(data, list):
            return [], 1e9
        return data, max(0.0, time.time() - float((row or {}).get("fetched_at") or 0))
    except Exception as e:
        logger.warning("live snapshot load: %s", type(e).__name__)
        return [], 1e9


async def _load_snapshot() -> list:
    try:
        from database import Database
        import json as _json
        row = await Database().odds_cache.find_one({"slug": "live_matches"})
        data = (row or {}).get("data")
        if isinstance(data, str):
            data = _json.loads(data)
        return data if isinstance(data, list) else []
    except Exception as e:
        logger.warning("live snapshot load: %s", type(e).__name__)
        return []


async def _do_build_live_matches() -> list:
    # Build all leagues concurrently so a cold cache loads in a few seconds
    # instead of ~1min (per-league calls are independent; each is still cached).
    sem = asyncio.Semaphore(_BUILD_CONCURRENCY)

    async def _guarded(slug):
        async with sem:
            return await _build_one_league(slug)

    results = await asyncio.gather(
        *(_guarded(slug) for slug in LIVE_LEAGUES),
        return_exceptions=True,
    )
    matches = []
    for r in results:
        if isinstance(r, list):
            matches.extend(r)
        elif isinstance(r, Exception):
            logger.warning("build league failed: %s", r)

    if matches:
        _cache_set("live_matches", matches, MATCHES_TTL)
        _cache_set("live_matches_last", matches, 12 * 3600)  # stale fallback
        await _save_snapshot(matches)
        return matches
    # Build produced nothing (quota exhausted / API errors / cold-start race).
    # Serve the last known-good set instead of an empty page, and retry soon.
    stale = _cache_get("live_matches_last")
    if stale is None:
        stale = await _load_snapshot() or None   # survives restarts and redeploys
    if stale is not None:
        _cache_set("live_matches", stale, 60)
        return stale
    _cache_set("live_matches", matches, 60)
    return matches


def has_live_data() -> bool:
    return bool(_cache_get("live_matches") or _cache_get("live_matches_last"))
