import React, { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Flame, BarChart3, Search, Tag, User, LineChart, Wallet, Target, Scale, Dribbble, Ticket, Menu, X, Newspaper, GitCompare } from "lucide-react";
import LiveStatusPill from "./LiveStatusPill";
import SearchPalette from "./SearchPalette";
import UserMenu from "./UserMenu";
import TrialBanner from "./TrialBanner";
import LiveTicker from "./LiveTicker";
import { useChart } from "../contexts/ChartContext";
import { usePortfolio } from "../contexts/PortfolioContext";
import { navLabel } from "../lib/i18n";
import { useLang } from "../contexts/LanguageContext";
import { useAuth } from "../contexts/AuthContext";
import LangToggle from "./LangToggle";

const NavLink = ({ to, label, icon: Icon, active, testId, badge }) => (
  <Link
    to={to}
    data-testid={testId}
    className={`relative flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-sm font-semibold whitespace-nowrap transition-colors duration-200 ${
      active
        ? "text-[#39FF14] bg-[#39FF14]/10"
        : "text-zinc-400 hover:text-white hover:bg-white/5"
    }`}
  >
    <Icon className="w-4 h-4" />
    <span className="hidden sm:inline">{label}</span>
    {badge > 0 && (
      <span data-testid="charts-nav-badge" className="ml-0.5 min-w-[16px] h-4 px-1 rounded-full bg-[#39FF14] text-black text-[10px] font-black flex items-center justify-center">
        {badge}
      </span>
    )}
  </Link>
);

const NAV_ITEMS = [
  { to: "/matches", label: "Matches", icon: Flame, testId: "nav-matches", isActive: (p) => p.startsWith("/matches") || p.startsWith("/analysis") || p.startsWith("/value") },
  { to: "/lion-tickets", label: "LION Tickets", icon: Ticket, testId: "nav-lion-tickets", isActive: (p) => p.startsWith("/lion-tickets") },
  { to: "/sports", label: "Sports", icon: Dribbble, testId: "nav-sports", isActive: (p) => p.startsWith("/sports") },
  { to: "/specific-bets", label: "Specific Bets", icon: Target, testId: "nav-specific-bets", isActive: (p) => p === "/specific-bets" },
  { to: "/arbitrage", label: "Arbitrage", icon: Scale, testId: "nav-arbitrage", isActive: (p) => p.startsWith("/arbitrage") },
  { to: "/portfolio", label: "Portfolio", icon: Wallet, testId: "nav-portfolio", isActive: (p) => p.startsWith("/portfolio"), badge: "pending" },
  { to: "/news", label: "News", icon: Newspaper, testId: "nav-news", isActive: (p) => p.startsWith("/news") },
  { to: "/pricing", label: "Pricing", icon: Tag, testId: "nav-pricing", isActive: (p) => p.startsWith("/pricing") },
  { to: "/compare", label: "Compare", icon: GitCompare, testId: "nav-compare", isActive: (p) => p.startsWith("/compare") },
];

export const Header = () => {
  const loc = useLocation();
  const [searchOpen, setSearchOpen] = useState(false);
  const { count: chartCount } = useChart();
  const { pendingCount, newlySettled, slipCount } = usePortfolio();
  const { lang } = useLang();
  const [menuOpen, setMenuOpen] = useState(false);
  const { user } = useAuth();
  // Signed-out visitors only get Pricing — the rest of the app is gated.
  const navItems = user ? NAV_ITEMS : NAV_ITEMS.filter((it) => it.to === "/pricing");
  useEffect(() => { setMenuOpen(false); }, [loc.pathname]);
  const badgeFor = (b) => (b === "chart" ? chartCount : b === "pending" ? (slipCount || newlySettled || pendingCount) : 0);

  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((v) => !v);
      } else if (e.key === "/" && document.activeElement?.tagName !== "INPUT") {
        e.preventDefault();
        setSearchOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <header
      data-testid="app-header"
      data-lang={lang}
      className="sticky top-0 z-50 backdrop-blur-xl bg-[#0A0A0A]/75 border-b border-white/10"
    >
      <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
        <Link to="/" data-testid="logo-link" data-no-translate className="flex items-center group shrink-0">
          <img src="/lion-logo.png" alt="LION.STATS" className="h-10 w-auto sm:hidden object-contain" />
          <img src="/lion-logo-full.png" alt="LION.STATS" className="hidden sm:block h-11 lg:h-12 w-auto object-contain group-hover:scale-[1.03] transition-transform" />
        </Link>

        <nav className="hidden lg:flex items-center justify-center gap-0.5 flex-1 min-w-0">
          {navItems.map((it) => (
            <NavLink key={it.to} to={it.to} label={navLabel(it.label)} icon={it.icon} testId={it.testId}
              active={it.isActive(loc.pathname)} badge={badgeFor(it.badge)} />
          ))}
          <button
            data-testid="search-button"
            onClick={() => setSearchOpen(true)}
            title="Search"
            aria-label="Search"
            className="ml-1 flex items-center justify-center w-9 h-9 rounded-md text-zinc-400 hover:text-white hover:bg-white/5 transition-colors"
          >
            <Search className="w-4 h-4" />
          </button>
        </nav>

        <div className="flex items-center gap-2 shrink-0">
          <button
            data-testid="mobile-menu-toggle"
            onClick={() => setMenuOpen((v) => !v)}
            className="lg:hidden flex items-center justify-center w-9 h-9 rounded-md text-zinc-300 hover:text-white hover:bg-white/5 transition-colors"
            aria-label="Menu"
          >
            {menuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </button>
          <button
            data-testid="search-button-mobile"
            onClick={() => setSearchOpen(true)}
            aria-label="Search"
            className="lg:hidden flex items-center justify-center w-9 h-9 rounded-md text-zinc-400 hover:text-white hover:bg-white/5 transition-colors"
          >
            <Search className="w-4 h-4" />
          </button>
          <LiveStatusPill />
          <LangToggle />
          <UserMenu />
        </div>
      </div>

      {menuOpen && (
        <nav data-testid="mobile-nav" className="lg:hidden border-t border-white/10 bg-[#0A0A0A]/95 backdrop-blur-xl px-4 py-2 flex flex-col gap-0.5">
          {navItems.map((it) => {
            const Icon = it.icon;
            const active = it.isActive(loc.pathname);
            const badge = badgeFor(it.badge);
            return (
              <Link
                key={it.to}
                to={it.to}
                data-testid={`m-${it.testId}`}
                className={`flex items-center gap-3 px-3 py-2.5 rounded-md text-sm font-semibold transition-colors ${
                  active ? "text-[#39FF14] bg-[#39FF14]/10" : "text-zinc-300 hover:bg-white/5"
                }`}
              >
                <Icon className="w-4 h-4" /> {navLabel(it.label)}
                {badge > 0 && (
                  <span className="ml-auto min-w-[16px] h-4 px-1 rounded-full bg-[#39FF14] text-black text-[10px] font-black flex items-center justify-center">{badge}</span>
                )}
              </Link>
            );
          })}
        </nav>
      )}
      <SearchPalette open={searchOpen} onOpenChange={setSearchOpen} />
      <TrialBanner />
      {user && <LiveTicker />}
    </header>
  );
};

export default Header;
