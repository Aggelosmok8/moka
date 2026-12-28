import React, { useEffect, useMemo, useState } from "react";
import { useSearchParams, Link } from "react-router-dom";
import { Lock, Search, X, CalendarDays, Bookmark } from "lucide-react";
import Header from "../components/Header";
import { fetchValueMatches, fetchMatchById } from "../lib/catalogApi";
import { adaptValueMatches, adaptValue } from "../lib/valueEngine";
import ValueCard from "../components/ValueCard";
import { UpgradeButton } from "../components/Gating";
import { useEntitlements } from "../hooks/useEntitlements";
import { useLiveScores } from "../contexts/LiveScoresContext";
import { useChart } from "../contexts/ChartContext";
import { LEAGUE_CATALOG } from "../lib/sportsCatalog";

const VIEWS = {
  strong: { title: "Today's Best Opportunities", sub: "The strongest opportunities LION has identified today.", levels: ["HIGH"] },
  watching: { title: "Worth Watching", sub: "Interesting opportunities that are not as strong as the top picks.", levels: ["MEDIUM"] },
  all: { title: "All Matches", sub: "Browse every available match.", levels: null },
};

const Chip = ({ to, active, onClick, children }) => (
  <Link to={to} onClick={onClick} className={`px-3 py-1.5 rounded-full text-sm font-semibold transition-colors ${active ? "bg-[#39FF14] text-black" : "bg-white/5 text-zinc-300 hover:bg-white/10"}`}>{children}</Link>
);

const Skel = () => (
  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
    {[0, 1, 2].map((i) => <div key={i} className="h-56 bg-[#161b22] border border-[#30363d] rounded-xl animate-pulse" />)}
  </div>
);

function LiveValueCard({ id }) {
  const [entry, setEntry] = useState(null);
  useEffect(() => {
    let active = true;
    fetchMatchById(id)
      .then((d) => active && setEntry({ match: d, value: adaptValue(d.value) }))
      .catch(() => {});
    return () => { active = false; };
  }, [id]);
  if (!entry || !entry.value) return <div className="h-56 bg-[#161b22] border border-[#30363d] rounded-xl animate-pulse" />;
  return <ValueCard entry={entry} />;
}

export default function MatchesPage() {
  const [params, setParams] = useSearchParams();
  const view = VIEWS[params.get("view")] ? params.get("view") : "strong";
  const cfg = VIEWS[view];
  const { role, loading: entLoading } = useEntitlements();
  const isPro = role === "pro";
  const [entries, setEntries] = useState([]);
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  // Filters initialise from the URL so returning via Back restores them (#15).
  const [fLeague, setFLeague] = useState(params.get("league") || "");
  const [fTeam, setFTeam] = useState(params.get("team") || "");
  const [fDate, setFDate] = useState(params.get("date") || "");
  const [fSport, setFSport] = useState(params.get("sport") || "");
  const [liveMode, setLiveMode] = useState(params.get("live") === "1");
  const { list: liveList } = useLiveScores();
  const { items: saved } = useChart();
  const [savedMode, setSavedMode] = useState(params.get("saved") === "1");

  // Keep the URL in sync with the active filters (replace = no history spam).
  useEffect(() => {
    const next = new URLSearchParams();
    next.set("view", view);
    if (fSport) next.set("sport", fSport);
    if (fLeague) next.set("league", fLeague);
    if (fTeam) next.set("team", fTeam);
    if (fDate) next.set("date", fDate);
    if (liveMode) next.set("live", "1");
    if (savedMode) next.set("saved", "1");
    setParams(next, { replace: true });
    // Remember the filtered URL while we are still on this page (not on unmount —
    // by then the router has already switched the URL to the analysis page).
    sessionStorage.setItem("matches_return", `/matches?${next.toString()}`);
  }, [view, fSport, fLeague, fTeam, fDate, liveMode, savedMode, setParams]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    fetchValueMatches()
      .then((d) => {
        if (!active) return;
        setEntries(adaptValueMatches(d));
        setNotice(d?.notice || "");
      })
      // Keep the previous list on a failed/limited refresh instead of emptying the page.
      .catch(() => {
        if (active && !entries.length) {
          setNotice("Could not load today's matches — the server took too long to answer. Pull to refresh or try again in a moment.");
        }
      })
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, []);

  // Scroll restoration (#16): remember position + the filtered URL when leaving,
  // so "Back to matches" returns to the exact spot with the same filters.
  useEffect(() => {
    // Save while scrolling: on unmount the browser has already clamped scrollY to 0
    // for the new (shorter) page, so reading it there returns nothing useful.
    let t;
    const onScroll = () => {
      clearTimeout(t);
      t = setTimeout(() => {
        if (window.scrollY > 0) sessionStorage.setItem("matches_scroll", String(window.scrollY));
      }, 120);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => { window.removeEventListener("scroll", onScroll); clearTimeout(t); };
  }, []);
  useEffect(() => {
    if (loading) return;
    const y = parseInt(sessionStorage.getItem("matches_scroll") || "0", 10) || 0;
    if (!y) return;
    // Keep nudging until the target is reachable: the live rows/cards mount late,
    // so early scrollTo calls get clamped to a still-short page.
    let elapsed = 0;
    const iv = setInterval(() => {
      window.scrollTo(0, y);
      elapsed += 150;
      if (Math.abs(window.scrollY - y) < 4 || elapsed >= 3000) {
        clearInterval(iv);
        sessionStorage.removeItem("matches_scroll");
      }
    }, 150);
    window.scrollTo(0, y);
    return () => clearInterval(iv);
  }, [loading]);

  const list = useMemo(() => {
    if (!cfg.levels) return entries;
    // Pro-only competitions arrive as a teaser with no value score — they are
    // still listed so a free account can see the fixture and its date.
    return entries.filter((e) => e.locked || cfg.levels.includes(e.value?.valueLevel));
  }, [entries, cfg]);

  // Every competition is always selectable (catalog), even if it has no match
  // in the current window — plus anything present in the live/value lists.
  const leagues = useMemo(() => {
    const src = liveMode
      ? liveList.filter((m) => m.supported).map((m) => m.league)
      : entries.map((e) => e.match.leagueName);
    const catalog = LEAGUE_CATALOG.filter((l) => l.sport === "football" && !l.coming_soon).map((l) => l.name);
    return [...new Set([...catalog, ...src.filter(Boolean)])].sort();
  }, [entries, liveList, liveMode]);

  const filtered = useMemo(() => list.filter((e) => {
    const m = e.match;
    if (fSport && (m.sport || "football") !== fSport) return false;
    if (fLeague && m.leagueName !== fLeague) return false;
    if (fTeam) {
      const q = fTeam.toLowerCase();
      if (!`${m.home?.name || ""} ${m.away?.name || ""}`.toLowerCase().includes(q)) return false;
    }
    if (fDate && (m.commence_time || "").slice(0, 10) !== fDate) return false;
    return true;
  }).sort((a, b) => (Date.parse(a.match.commence_time) || Infinity) - (Date.parse(b.match.commence_time) || Infinity)),
  [list, fLeague, fTeam, fDate, fSport]);

  const liveFiltered = useMemo(() => liveList.filter((m) => {
    if (!m.supported) return false;
    if (fLeague && m.league !== fLeague) return false;
    if (fTeam) {
      const q = fTeam.toLowerCase();
      if (!`${m.home || ""} ${m.away || ""}`.toLowerCase().includes(q)) return false;
    }
    return true;
  }), [liveList, fLeague, fTeam]);

  const hasFilters = fLeague || fTeam || fDate || fSport;
  const clearFilters = () => { setFLeague(""); setFTeam(""); setFDate(""); setFSport(""); };

  // A match in play belongs in the "Live now" section only, never twice.
  const liveIds = useMemo(() => new Set(liveFiltered.map((m) => m.id)), [liveFiltered]);

  // Saved matches keep their own section (right after Live) and obey the same
  // filters. A live one shows its live panel there; a finished one is pruned by
  // the store itself, so it disappears on its own.
  const savedVisible = useMemo(() => saved.filter((e) => {
    const m = e?.match;
    if (!m?.id) return false;
    if (fSport && (m.sport || "football") !== fSport) return false;
    if (fLeague && m.leagueName !== fLeague) return false;
    if (fTeam && !`${m.home?.name || ""} ${m.away?.name || ""}`.toLowerCase().includes(fTeam.toLowerCase())) return false;
    if (fDate && (m.commence_time || "").slice(0, 10) !== fDate) return false;
    return true;
  }), [saved, fSport, fLeague, fTeam, fDate]);
  const upcoming = useMemo(() => filtered.filter((e) => !liveIds.has(e.match.id)), [filtered, liveIds]);

  // Free accounts see every match: the Pro-only competitions are already served
  // as teasers by the API, so there is nothing left to cap here.
  const savedIds = useMemo(() => new Set(savedVisible.map((e) => e.match.id)), [savedVisible]);
  const visible = useMemo(() => upcoming.filter((e) => !savedIds.has(e.match.id)), [upcoming, savedIds]);
  const hasTeasers = !isPro && upcoming.some((e) => e.locked);
  const busy = loading || entLoading;

  return (
    <div className="min-h-screen bg-[#0d1117]">
      <Header />
      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <div className="flex items-center gap-2 mb-5 flex-wrap">
          <Chip to="/matches?view=strong" active={view === "strong" && !liveMode} onClick={() => { setLiveMode(false); setSavedMode(false); }}>🟢 Strong</Chip>
          <Chip to="/matches?view=watching" active={view === "watching" && !liveMode} onClick={() => { setLiveMode(false); setSavedMode(false); }}>🟡 Worth Watching</Chip>
          <Chip to="/matches?view=all" active={view === "all" && !liveMode} onClick={() => { setLiveMode(false); setSavedMode(false); }}>All Matches</Chip>
          <button
            type="button"
            onClick={() => { setSavedMode(false); setLiveMode((v) => !v); }}
            data-testid="chip-live"
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-sm font-semibold transition-colors ${liveMode ? "bg-red-500 text-white" : "bg-white/5 text-zinc-300 hover:bg-white/10"}`}
          >
            <span className={`w-1.5 h-1.5 rounded-full ${liveMode ? "" : "animate-pulse"}`} style={{ background: liveMode ? "#fff" : "#ef4444" }} />
            Live{(() => { const n = liveList.filter((m) => m.supported).length; return n ? ` (${n})` : ""; })()}
          </button>
          <button
            type="button"
            onClick={() => { setLiveMode(false); setSavedMode((v) => !v); }}
            data-testid="chip-saved"
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-sm font-semibold transition-colors ${savedMode ? "bg-[#39FF14] text-black" : "bg-white/5 text-zinc-300 hover:bg-white/10"}`}
          >
            <Bookmark className="w-3.5 h-3.5" />
            Saved{saved.length ? ` (${saved.length})` : ""}
          </button>
        </div>

        <h1 className="font-display font-black uppercase tracking-tight text-3xl sm:text-4xl text-white">{liveMode ? "Live Now" : savedMode ? "Saved" : cfg.title}</h1>
        <p className="text-zinc-400 mt-1 mb-6 text-sm">{liveMode ? "Every match in play right now, across all leagues." : savedMode ? "The matches you saved. They leave this section by themselves once they are over." : cfg.sub}</p>

        {!busy && (liveMode ? liveList.length > 0 : entries.length > 0) && (
          <div className="flex flex-wrap items-center gap-2 mb-6" data-testid="matches-filters">
            {!liveMode && (
              <select value={fSport} onChange={(e) => setFSport(e.target.value)} data-testid="filter-sport"
                className="bg-[#161b22] border border-[#30363d] rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-[#39FF14]">
                <option value="">All sports</option>
                <option value="football">Football</option>
                <option value="basketball">Basketball</option>
              </select>
            )}
            <select value={fLeague} onChange={(e) => setFLeague(e.target.value)} data-testid="filter-league"
              className="bg-[#161b22] border border-[#30363d] rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-[#39FF14]">
              <option value="">All competitions</option>
              {leagues.map((l) => <option key={l} value={l}>{l}</option>)}
            </select>
            <div className="relative">
              <Search className="w-4 h-4 text-zinc-500 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input value={fTeam} onChange={(e) => setFTeam(e.target.value)} placeholder="Search team…" data-testid="filter-team"
                className="bg-[#161b22] border border-[#30363d] rounded-lg pl-8 pr-3 py-2 text-sm text-white placeholder:text-zinc-500 focus:outline-none focus:border-[#39FF14]" />
            </div>
            {!liveMode && (
              <div className="relative inline-flex items-center gap-1.5 bg-[#161b22] border border-[#30363d] rounded-lg px-3 py-2">
                <CalendarDays className="w-4 h-4 text-zinc-500" />
                <input type="date" value={fDate} onChange={(e) => setFDate(e.target.value)} data-testid="filter-date"
                  className="bg-transparent text-sm text-white focus:outline-none [color-scheme:dark]" />
              </div>
            )}
            {(fLeague || fTeam || (!liveMode && fDate)) && (
              <button onClick={clearFilters} data-testid="filter-clear" className="inline-flex items-center gap-1 text-xs font-bold text-zinc-400 hover:text-[#FF3B30] border border-white/10 rounded-lg px-3 py-2">
                <X className="w-3.5 h-3.5" /> Clear
              </button>
            )}
          </div>
        )}

        {!liveMode && !savedMode && savedVisible.length > 0 && (
          <div className="mb-6" data-testid="saved-section">
            <div className="text-[11px] font-black uppercase tracking-wider text-[#39FF14] mb-2 flex items-center gap-1.5">
              <Bookmark className="w-3.5 h-3.5" /> Saved ({saved.length})
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {savedVisible.map((e) => (liveIds.has(e.match.id)
                ? <LiveValueCard key={e.match.id} id={e.match.id} />
                : <ValueCard key={e.match.id} entry={e} />))}
            </div>
          </div>
        )}

        {savedMode ? (
          savedVisible.length === 0 ? (
            <div className="text-center py-16 text-zinc-400" data-testid="saved-empty">
              {saved.length === 0
                ? "Nothing saved yet — hit Save on any match panel and it lands here."
                : "No saved match matches your filters."}
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4" data-testid="saved-grid">
              {savedVisible.map((e) => (liveIds.has(e.match.id)
                ? <LiveValueCard key={e.match.id} id={e.match.id} />
                : <ValueCard key={e.match.id} entry={e} />))}
            </div>
          )
        ) : liveMode ? (
          liveFiltered.length === 0 ? (
            <div className="text-center py-16 text-zinc-400" data-testid="live-empty">
              {liveList.filter((m) => m.supported).length === 0 ? "No matches from the major leagues are live right now." : "No live matches match your filters."}
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4" data-testid="live-grid">
              {liveFiltered.map((m) => <LiveValueCard key={m.id} id={m.id} />)}
            </div>
          )
        ) : busy ? (
          <Skel />
        ) : visible.length === 0 && savedVisible.length === 0 ? (
          <div className="text-center py-16 text-zinc-400" data-testid="matches-empty">
            {hasFilters ? "No matches match your filters." : (notice || "No matches in this category right now.")}
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4" data-testid="matches-grid">
              {visible.map((e) => <ValueCard key={e.match.id} entry={e} />)}
            </div>
            {hasTeasers && (
              <div className="mt-6 flex flex-col items-center gap-2 text-center" data-testid="matches-upgrade">
                <div className="flex items-center gap-1.5 text-zinc-300 text-sm font-semibold">
                  <Lock className="w-4 h-4" /> Premier League and the European competitions are Pro
                </div>
                <UpgradeButton />
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}
