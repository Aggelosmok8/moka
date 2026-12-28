import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, Lock, Target, Repeat, Goal, Shuffle, Trophy, ChevronRight } from "lucide-react";
import Header from "../components/Header";
import { bookmakerUrl } from "../lib/bookmakers";
import { fetchTopSpecificBets } from "../lib/catalogApi";
import { UpgradeButton } from "../components/Gating";

const ICON_FOR = (key) => {
  if (key.startsWith("btts")) return Repeat;
  if (key.includes("over") || key.includes("under")) return Goal;
  if (key.includes("_or_")) return Shuffle;
  if (key === "home" || key === "away") return Trophy;
  return Target;
};

const fmtKo = (iso) => (iso
  ? new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  : "");

const Row = ({ r }) => {
  const url = r.bookmaker ? bookmakerUrl(r.bookmaker) : null;
  return (
    <div className="flex items-center gap-3 px-3 py-2.5 border-t border-white/5 hover:bg-white/[0.03] transition-colors"
      data-testid={`sbt-row-${r.pick}-${r.match_id}`}>
      <Link to={`/specific-bets/${r.match_id}`} className="min-w-0 flex-1 group">
        <div className="text-[13px] font-bold text-white truncate group-hover:text-[#39FF14] transition-colors">
          {r.home} <span className="text-zinc-600">vs</span> {r.away}
        </div>
        <div className="text-[10px] text-zinc-500 truncate">{r.league} · {fmtKo(r.kickoff)}</div>
      </Link>

      <div className="text-right shrink-0">
        <div className="text-[13px] font-black font-mono-num text-[#39FF14]" data-testid={`sbt-prob-${r.pick}-${r.match_id}`}>
          {r.probability}%
        </div>
        <div className="text-[9px] uppercase tracking-wider text-zinc-500">LION</div>
      </div>

      {r.odds ? (
        <div className="text-right shrink-0 w-14">
          <div className="text-[13px] font-bold font-mono-num text-white">{r.odds.toFixed(2)}</div>
          <div className="text-[9px] text-zinc-500 truncate">{r.bookmaker}</div>
        </div>
      ) : <div className="w-14 shrink-0 text-right text-[10px] text-zinc-600">no price</div>}

      {url ? (
        <a href={url} target="_blank" rel="noopener noreferrer" title={`Bet with ${r.bookmaker}`}
          data-testid={`sbt-bet-${r.pick}-${r.match_id}`}
          className="shrink-0 inline-flex items-center gap-1 rounded-full px-3 py-1.5 bg-[#39FF14] text-black text-[10px] font-black uppercase tracking-wider hover:brightness-110 transition">
          Bet <ExternalLink className="w-3 h-3" />
        </a>
      ) : (
        <Link to={`/specific-bets/${r.match_id}`} data-testid={`sbt-open-${r.pick}-${r.match_id}`}
          className="shrink-0 inline-flex items-center gap-1 rounded-full px-3 py-1.5 bg-white/5 text-zinc-300 text-[10px] font-black uppercase tracking-wider hover:bg-white/10 transition">
          Open <ChevronRight className="w-3 h-3" />
        </Link>
      )}
    </div>
  );
};

const Panel = ({ p }) => {
  const Icon = ICON_FOR(p.key);
  return (
    <section className="bg-[#161b22] border border-[#30363d] rounded-xl overflow-hidden" data-testid={`sbt-panel-${p.key}`}>
      <header className="px-3 py-2.5 flex items-center gap-2">
        <Icon className="w-4 h-4 text-[#39FF14] shrink-0" />
        <div className="min-w-0">
          <h2 className="font-display font-black uppercase tracking-wide text-base text-white truncate">{p.title}</h2>
          <p className="text-[10px] text-zinc-500 truncate">{p.subtitle}</p>
        </div>
        <span className="ml-auto text-[10px] font-black font-mono-num text-zinc-400 shrink-0">{p.rows.length}</span>
      </header>
      {p.rows.map((r) => <Row key={`${p.key}-${r.match_id}`} r={r} />)}
    </section>
  );
};

export default function SpecificBetsTopPage() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let on = true;
    fetchTopSpecificBets()
      .then((d) => on && setData(d))
      .catch(() => on && setErr("Could not load the Specific Bets board — try again in a moment."));
    return () => { on = false; };
  }, []);

  const panels = data?.panels || [];

  return (
    <div className="min-h-screen bg-[#0d1117]">
      <Header />
      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <h1 className="font-display font-black uppercase tracking-tight text-3xl sm:text-4xl text-white">Specific Bets</h1>
        <p className="text-zinc-400 mt-1 mb-6 text-sm">
          Every market as its own table — the matches most likely to land it, ranked by LION's model.
        </p>

        {err && <div className="text-center py-16 text-zinc-400" data-testid="sbt-error">{err}</div>}

        {!data && !err && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {[0, 1, 2, 3].map((i) => <div key={i} className="h-72 bg-[#161b22] border border-[#30363d] rounded-xl animate-pulse" />)}
          </div>
        )}

        {data?.pro_only && (
          <div className="bg-[#161b22] border border-[#39FF14]/30 rounded-xl p-8 text-center" data-testid="sbt-locked">
            <Lock className="w-7 h-7 text-[#39FF14] mx-auto mb-3" />
            <h2 className="font-display font-black uppercase text-xl text-white">Specific Bets is a Pro feature</h2>
            <p className="text-sm text-zinc-400 mt-2 max-w-xl mx-auto">
              {data.total_panels} market tables — both teams to score, goal lines, cards, corners, team goals, double
              chance and the result — each with the matches most likely to land it, their price and the bookmaker.
            </p>
            <div className="mt-5"><UpgradeButton /></div>
          </div>
        )}

        {data && !data.pro_only && panels.length === 0 && !err && (
          <div className="text-center py-16 text-zinc-400" data-testid="sbt-empty">
            No market is strong enough to list right now — check back closer to kick-off.
          </div>
        )}

        {panels.length > 0 && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4" data-testid="sbt-grid">
            {panels.map((p) => <Panel key={p.key} p={p} />)}
          </div>
        )}

        {data?.locked && !data.pro_only && (
          <div className="mt-6 flex flex-col items-center gap-2 text-center" data-testid="sbt-upgrade">
            <div className="flex items-center gap-1.5 text-zinc-300 text-sm font-semibold">
              <Lock className="w-4 h-4" />
              {data.locked_panels > 0
                ? `${data.locked_panels} more markets and the full top 10 of each are Pro`
                : "The full top 10 of every market is Pro"}
            </div>
            <UpgradeButton />
          </div>
        )}
      </main>
    </div>
  );
}
