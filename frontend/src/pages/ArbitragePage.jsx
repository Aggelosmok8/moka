import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, Lock, Scale, ShieldCheck, TrendingUp, Info } from "lucide-react";
import Header from "../components/Header";
import { bookmakerUrl } from "../lib/bookmakers";
import { fetchArbitrage } from "../lib/catalogApi";
import { UpgradeButton } from "../components/Gating";

const fmtKo = (iso) => (iso
  ? new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  : "");

// Stakes are recomputed locally so the bankroll box reacts instantly: each leg
// takes the share of the bankroll that makes every outcome pay the same.
const solve = (legs, bankroll) => {
  const inv = legs.reduce((s, l) => s + 1 / l.odds, 0);
  const payout = bankroll / inv;
  return {
    inv,
    payout,
    profit: payout - bankroll,
    margin: (1 / inv - 1) * 100,
    legs: legs.map((l) => {
      const stake = (bankroll * (1 / l.odds)) / inv;
      return { ...l, stake, returns: stake * l.odds };
    }),
  };
};

const Card = ({ o, bankroll, sure }) => {
  const s = useMemo(() => solve(o.legs, bankroll), [o.legs, bankroll]);
  return (
    <article
      className={`bg-[#161b22] border rounded-xl overflow-hidden transition-colors ${
        sure ? "border-[#39FF14]/40 hover:border-[#39FF14]" : "border-[#30363d]"}`}
      data-testid={`arb-card-${o.id}`}
    >
      <header className="px-4 pt-3.5 pb-3 flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-[10px] uppercase tracking-wider text-zinc-500 truncate">{o.league} · {fmtKo(o.kickoff)}</div>
          <Link to={`/analysis/${o.match_id}`} className="block text-[15px] font-black text-white truncate hover:text-[#39FF14] transition-colors">
            {o.home} <span className="text-zinc-600 font-normal">vs</span> {o.away}
          </Link>
          <div className="text-[10px] font-bold uppercase tracking-wider text-[#58a6ff] mt-0.5">{o.market_title}</div>
        </div>
        <div className={`shrink-0 text-right rounded-lg px-2.5 py-1.5 ${sure ? "bg-[#39FF14]/15" : "bg-white/5"}`}>
          <div className={`text-base font-black font-mono-num ${sure ? "text-[#39FF14]" : "text-zinc-400"}`}
            data-testid={`arb-margin-${o.id}`}>
            {s.margin > 0 ? "+" : ""}{s.margin.toFixed(2)}%
          </div>
          <div className="text-[9px] uppercase tracking-wider text-zinc-500">{sure ? "sure profit" : "short by"}</div>
        </div>
      </header>

      <div className="px-2 pb-1">
        {s.legs.map((l, i) => {
          const url = bookmakerUrl(l.bookmaker);
          return (
            <div key={`${o.id}-${i}`} className="flex items-center gap-2 px-2 py-2 rounded-lg hover:bg-white/[0.03]"
              data-testid={`arb-leg-${o.id}-${i}`}>
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-bold text-white truncate">{l.label}</div>
                <div className="text-[10px] text-zinc-500 truncate">at {l.bookmaker}</div>
              </div>
              <div className="shrink-0 text-right w-12">
                <div className="text-[12px] font-bold font-mono-num text-white">{l.odds.toFixed(2)}</div>
                <div className="text-[9px] uppercase text-zinc-600">odds</div>
              </div>
              <div className="shrink-0 text-right w-20">
                <div className="text-[13px] font-black font-mono-num text-[#FFD60A]" data-testid={`arb-stake-${o.id}-${i}`}>
                  €{l.stake.toFixed(2)}
                </div>
                <div className="text-[9px] uppercase text-zinc-600">stake</div>
              </div>
              {url ? (
                <a href={url} target="_blank" rel="noopener noreferrer" title={`Place it at ${l.bookmaker}`}
                  data-testid={`arb-book-${o.id}-${i}`}
                  className="shrink-0 inline-flex items-center gap-1 rounded-full px-2.5 py-1.5 bg-white/5 text-zinc-200 text-[10px] font-black uppercase tracking-wider hover:bg-[#39FF14] hover:text-black transition">
                  Bet <ExternalLink className="w-3 h-3" />
                </a>
              ) : <span className="w-[62px] shrink-0" />}
            </div>
          );
        })}
      </div>

      <footer className="grid grid-cols-3 gap-2 px-4 py-3 border-t border-white/5 text-center">
        <div>
          <div className="text-[9px] uppercase tracking-wider text-zinc-500">You stake</div>
          <div className="text-sm font-bold font-mono-num text-white">€{bankroll.toFixed(2)}</div>
        </div>
        <div>
          <div className="text-[9px] uppercase tracking-wider text-zinc-500">You get back</div>
          <div className="text-sm font-bold font-mono-num text-white">€{s.payout.toFixed(2)}</div>
        </div>
        <div>
          <div className="text-[9px] uppercase tracking-wider text-zinc-500">Guaranteed</div>
          <div className={`text-sm font-black font-mono-num ${s.profit > 0 ? "text-[#39FF14]" : "text-[#FF3B30]"}`}
            data-testid={`arb-profit-${o.id}`}>
            {s.profit > 0 ? "+" : "−"}€{Math.abs(s.profit).toFixed(2)}
          </div>
        </div>
      </footer>
    </article>
  );
};

// Low risk: the main stake on the likeliest result, a smaller backup on the
// second one sized so that result also pays. Scaled to the user's bankroll.
const CoveredCard = ({ o, bankroll }) => {
  const f = bankroll / o.total_stake;
  return (
    <article className="bg-[#161b22] border border-[#58a6ff]/30 rounded-xl overflow-hidden hover:border-[#58a6ff]/60 transition-colors"
      data-testid={`arb-covered-${o.id}`}>
      <header className="px-4 pt-3.5 pb-3 flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-[10px] uppercase tracking-wider text-zinc-500 truncate">{o.league} · {fmtKo(o.kickoff)}</div>
          <Link to={`/analysis/${o.match_id}`} className="block text-[15px] font-black text-white truncate hover:text-[#39FF14] transition-colors">
            {o.home} <span className="text-zinc-600 font-normal">vs</span> {o.away}
          </Link>
          <div className="text-[10px] font-bold uppercase tracking-wider text-[#58a6ff] mt-0.5">{o.market_title}</div>
        </div>
        <div className="shrink-0 text-right rounded-lg px-2.5 py-1.5 bg-white/5">
          <div className="text-base font-black font-mono-num text-[#FFD60A]" data-testid={`arb-risk-${o.id}`}>{o.risk}%</div>
          <div className="text-[9px] uppercase tracking-wider text-zinc-500">risk</div>
        </div>
      </header>

      <div className="px-2">
        {o.legs.map((l, i) => {
          const url = bookmakerUrl(l.bookmaker);
          return (
            <div key={i} className="flex items-center gap-2 px-2 py-2 rounded-lg hover:bg-white/[0.03]" data-testid={`arb-covered-leg-${o.id}-${i}`}>
              <span className={`shrink-0 text-[9px] font-black uppercase tracking-wider px-1.5 py-0.5 rounded ${
                l.role === "main" ? "bg-[#39FF14]/15 text-[#39FF14]" : "bg-white/10 text-zinc-300"}`}>{l.role}</span>
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-bold text-white truncate">{l.label}</div>
                <div className="text-[10px] text-zinc-500 truncate">at {l.bookmaker} · {l.odds.toFixed(2)}</div>
              </div>
              <div className="shrink-0 text-right w-20">
                <div className="text-[13px] font-black font-mono-num text-[#FFD60A]">€{(l.stake * f).toFixed(2)}</div>
                <div className="text-[9px] uppercase text-zinc-600">stake</div>
              </div>
              {url && (
                <a href={url} target="_blank" rel="noopener noreferrer"
                  className="shrink-0 inline-flex items-center gap-1 rounded-full px-2.5 py-1.5 bg-white/5 text-zinc-200 text-[10px] font-black uppercase tracking-wider hover:bg-[#39FF14] hover:text-black transition">
                  Bet <ExternalLink className="w-3 h-3" />
                </a>
              )}
            </div>
          );
        })}
      </div>

      <div className="px-4 py-3 border-t border-white/5">
        <div className="text-[9px] uppercase tracking-wider text-zinc-500 mb-1.5">What you walk away with</div>
        {o.outcomes.map((x, i) => (
          <div key={i} className="flex items-center gap-2 text-[12px] py-0.5" data-testid={`arb-outcome-${o.id}-${i}`}>
            <span className="text-zinc-400 truncate flex-1">If <span className="text-white font-semibold">{x.label}</span> ({x.probability}%)</span>
            <span className={`font-black font-mono-num shrink-0 ${
              x.profit > 0 ? "text-[#39FF14]" : x.profit < 0 ? "text-[#FF3B30]" : "text-zinc-300"}`}>
              {x.profit > 0 ? "+" : x.profit < 0 ? "−" : ""}€{Math.abs(x.profit * f).toFixed(2)}
            </span>
          </div>
        ))}
      </div>
    </article>
  );
};

const PlanCard = ({ plan, bankroll }) => {
  // In the plan the box is the WHOLE capital, split across the matches.
  const f = bankroll / plan.capital;
  const cap = bankroll;
  return (
    <article className="bg-[#161b22] border border-[#39FF14]/30 rounded-xl overflow-hidden" data-testid="arb-plan">
      <header className="px-4 py-3 border-b border-white/5">
        <h2 className="font-display font-black uppercase tracking-wide text-lg text-white">
          {plan.mode === "medium" ? "Medium risk" : "Low risk"} plan — {plan.bets.length} matches, €{cap.toFixed(2)}
        </h2>
        <p className="text-[11px] text-zinc-400">
          {plan.mode === "medium"
            ? "The split is optimised for the biggest average return: you finish ahead in "
            : "The split is optimised to end in profit as often as possible: you finish ahead in "}
          <span className="text-[#39FF14] font-bold">{plan.profit_chance}%</span> of all result combinations
          {plan.winning_scenarios ? ` (${plan.winning_scenarios} of ${plan.total_scenarios})` : ""}, for an average of{" "}
          <span className="text-[#39FF14] font-bold">{plan.expected_profit > 0 ? "+" : ""}€{(plan.expected_profit * f).toFixed(2)}</span>.
          {plan.mode === "medium"
            ? " Most of the money sits on the likeliest result, so the backup only softens the fall."
            : " Each bet already pays on two of its three results."}
        </p>
      </header>

      <div className="px-2 py-1">
        {plan.bets.map((b) => (
          <div key={b.id} className="px-2 py-2 border-b border-white/5 last:border-0" data-testid={`arb-plan-bet-${b.id}`}>
            <div className="flex items-center gap-2">
              <Link to={`/analysis/${b.match_id}`} className="text-[12px] font-bold text-white truncate flex-1 hover:text-[#39FF14]">
                {b.home} vs {b.away}
              </Link>
              <span className="text-[10px] text-zinc-500 shrink-0">{b.win_chance}% safe</span>
              <span className="text-[12px] font-black font-mono-num text-[#FFD60A]">€{(b.stake * f).toFixed(2)}</span>
              <span className="text-[10px] text-zinc-600 shrink-0 w-9 text-right">{b.share}%</span>
            </div>
            <div className="text-[10px] text-zinc-500 truncate">
              {b.legs.map((l) => `€${(l.stake * f).toFixed(0)} on ${l.label} @ ${l.odds.toFixed(2)} (${l.bookmaker})`).join(" · ")}
            </div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-3 gap-2 px-4 py-3 border-t border-white/5 text-center">
        {[["Best case", plan.best], ["Most likely", plan.likely], ["Worst case", plan.worst]].map(([label, sc]) => (
          <div key={label}>
            <div className="text-[9px] uppercase tracking-wider text-zinc-500">{label}</div>
            <div className={`text-sm font-black font-mono-num ${sc.profit > 0 ? "text-[#39FF14]" : sc.profit < 0 ? "text-[#FF3B30]" : "text-zinc-300"}`}>
              {sc.profit > 0 ? "+" : sc.profit < 0 ? "−" : ""}€{Math.abs(sc.profit * f).toFixed(2)}
            </div>
            <div className="text-[9px] text-zinc-500">{sc.probability}% chance</div>
          </div>
        ))}
      </div>

      <div className="px-4 pb-3">
        <div className="text-[9px] uppercase tracking-wider text-zinc-500 mb-1">Every combination</div>
        {plan.scenarios.map((sc, i) => (
          <div key={i} className="flex items-center gap-2 text-[11px] py-0.5" data-testid={`arb-plan-scenario-${i}`}>
            <span className="text-zinc-400 truncate flex-1">{sc.results.join(" + ")}</span>
            <span className="text-zinc-500 shrink-0 w-12 text-right">{sc.probability}%</span>
            <span className={`font-bold font-mono-num shrink-0 w-20 text-right ${
              sc.profit > 0 ? "text-[#39FF14]" : sc.profit < 0 ? "text-[#FF3B30]" : "text-zinc-300"}`}>
              {sc.profit > 0 ? "+" : sc.profit < 0 ? "−" : ""}€{Math.abs(sc.profit * f).toFixed(2)}
            </span>
          </div>
        ))}
      </div>
    </article>
  );
};

export default function ArbitragePage() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [bankroll, setBankroll] = useState(100);
  const [touched, setTouched] = useState(false);
  const [planMode, setPlanMode] = useState("low");

  useEffect(() => {
    let on = true;
    fetchArbitrage()
      .then((d) => {
        if (!on) return;
        setData(d);
        // Start from the capital the optimiser suggests; the user can change it
        // at any time and everything rescales.
        const first = d?.plans?.low || d?.plans?.medium;
        if (!touched && first?.recommended_capital) setBankroll(first.recommended_capital);
      })
      .catch(() => on && setErr("Could not scan the odds right now — try again in a moment."));
    return () => { on = false; };
  }, []);

  const sure = data?.opportunities || [];
  const near = data?.near_misses || [];
  const covered = data?.covered || [];
  const plans = data?.plans || {};
  const plan = plans[planMode] || plans.low || plans.medium || null;
  const amount = Number(bankroll) > 0 ? Number(bankroll) : 100;

  return (
    <div className="min-h-screen bg-[#0d1117]">
      <Header />
      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <div className="flex items-center gap-2">
          <Scale className="w-7 h-7 text-[#39FF14]" />
          <h1 className="font-display font-black uppercase tracking-tight text-3xl sm:text-4xl text-white">Arbitrage</h1>
        </div>
        <p className="text-zinc-400 mt-1 text-sm max-w-3xl">
          Cover every result across different bookmakers for less than it pays back — for example a double chance at one
          book and the remaining outcome at another. We tell you which bookmakers to use and exactly how much to put on
          each bet, so the profit lands whatever happens.
        </p>

        <div className="flex flex-wrap items-end gap-4 mt-6 mb-6">
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-zinc-400">Your total stake (€)</label>
            <input type="number" min="1" step="10" value={bankroll} onChange={(e) => { setTouched(true); setBankroll(e.target.value); }}
              data-testid="arb-bankroll"
              className="mt-1 w-40 bg-[#161b22] border border-[#30363d] rounded-lg px-3 py-2 text-white font-mono-num focus:outline-none focus:border-[#39FF14]" />
          </div>
          {data && (
            <div className="text-[11px] text-zinc-500 pb-2" data-testid="arb-scanned">
              {data.matches_scanned} matches scanned · {sure.length} surebet{sure.length === 1 ? "" : "s"} found
            </div>
          )}
        </div>

        {err && <div className="text-center py-16 text-zinc-400" data-testid="arb-error">{err}</div>}

        {data?.pro_only && (
          <div className="bg-[#161b22] border border-[#39FF14]/30 rounded-xl p-8 text-center" data-testid="arb-locked">
            <Lock className="w-7 h-7 text-[#39FF14] mx-auto mb-3" />
            <h2 className="font-display font-black uppercase text-xl text-white">Arbitrage is a Pro feature</h2>
            <p className="text-sm text-zinc-400 mt-2 max-w-xl mx-auto">
              Surebets across bookmakers, low-risk main-plus-backup plays with the profit for every possible result, and
              a ready capital plan over several matches — with the exact stake for each bet.
            </p>
            <div className="mt-5"><UpgradeButton /></div>
          </div>
        )}

        {!data && !err && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {[0, 1].map((i) => <div key={i} className="h-64 bg-[#161b22] border border-[#30363d] rounded-xl animate-pulse" />)}
          </div>
        )}

        {sure.length > 0 && (
          <>
            <div className="flex items-center gap-1.5 text-[11px] font-black uppercase tracking-wider text-[#39FF14] mb-2">
              <ShieldCheck className="w-4 h-4" /> Guaranteed profit ({sure.length})
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4" data-testid="arb-grid">
              {sure.map((o) => <Card key={o.id} o={o} bankroll={amount} sure />)}
            </div>
          </>
        )}

        {covered.length > 0 && (
          <>
            <div className="flex items-center gap-1.5 text-[11px] font-black uppercase tracking-wider text-[#58a6ff] mt-8 mb-2">
              <ShieldCheck className="w-4 h-4" /> Low risk — main bet + backup ({covered.length})
            </div>
            <p className="text-[11px] text-zinc-500 mb-3 max-w-3xl">
              The main stake goes on the likeliest result and a smaller backup on the second one, sized so that result
              pays too. Two of the three results make money and you only lose if the least likely one lands — the risk
              is on each card.
            </p>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4" data-testid="arb-covered-grid">
              {covered.slice(0, 8).map((o) => <CoveredCard key={o.id} o={o} bankroll={amount} />)}
            </div>
          </>
        )}

        {plan && (
          <div className="mt-8">
            <div className="flex flex-wrap items-center gap-3 mb-3">
              <div className="flex items-center gap-1.5 text-[11px] font-black uppercase tracking-wider text-[#39FF14]">
                <Scale className="w-4 h-4" /> Capital plan
              </div>
              <div className="flex items-center gap-1 bg-white/5 rounded-full p-1">
                {[["low", "Low risk"], ["medium", "Medium risk"]].map(([k, label]) => (
                  <button key={k} type="button" onClick={() => setPlanMode(k)} disabled={!plans[k]}
                    data-testid={`arb-plan-mode-${k}`}
                    className={`px-3 py-1 rounded-full text-[11px] font-black uppercase tracking-wider transition ${
                      planMode === k ? "bg-[#39FF14] text-black"
                        : plans[k] ? "text-zinc-300 hover:bg-white/10" : "text-zinc-600 cursor-not-allowed"}`}>
                    {label}
                  </button>
                ))}
              </div>
              <span className="text-[11px] text-zinc-500">
                {planMode === "medium"
                  ? "More on the likeliest result: bigger win, it lands less often."
                  : "Every bet pays on two of its three results: smaller win, far more often."}
              </span>
            </div>
            <PlanCard plan={plan} bankroll={amount} />
          </div>
        )}

        {data && !data.pro_only && sure.length === 0 && !err && (
          <div className="bg-[#161b22] border border-[#30363d] rounded-xl p-6 text-center" data-testid="arb-empty">
            <TrendingUp className="w-6 h-6 text-zinc-500 mx-auto mb-2" />
            <h2 className="font-display font-black uppercase text-lg text-white">No surebet right now</h2>
            <p className="text-sm text-zinc-400 mt-1 max-w-xl mx-auto">
              The bookmakers agree too closely at the moment. We re-scan every price we hold; the closest combinations
              are below, so you can see how near the market is.
            </p>
          </div>
        )}

        {near.length > 0 && (
          <>
            <div className="flex items-center gap-1.5 text-[11px] font-black uppercase tracking-wider text-zinc-400 mt-8 mb-2">
              <Info className="w-4 h-4" /> Closest right now — not profitable yet
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4" data-testid="arb-near-grid">
              {near.map((o) => <Card key={o.id} o={o} bankroll={amount} sure={false} />)}
            </div>
          </>
        )}

        {data?.locked && !data.pro_only && (
          <div className="mt-6 flex flex-col items-center gap-2 text-center" data-testid="arb-upgrade">
            <div className="flex items-center gap-1.5 text-zinc-300 text-sm font-semibold">
              <Lock className="w-4 h-4" />
              {data.locked_count > 0 ? `${data.locked_count} more arbitrage opportunities are Pro` : "The full arbitrage board is Pro"}
            </div>
            <UpgradeButton />
          </div>
        )}

        {data && !data.pro_only && (
          <p className="text-[11px] text-zinc-500 mt-8 max-w-3xl">
            Prices come from our latest bookmaker snapshot and can move before you place the bets — always confirm the
            odds at the bookmaker. Stake limits or a changed price can turn a surebet into a normal bet.
          </p>
        )}
      </main>
    </div>
  );
}
