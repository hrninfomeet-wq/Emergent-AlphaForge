import { Link, NavLink, useLocation } from "react-router-dom";
import { useEffect, useRef, useState } from "react";
import {
  Home, LineChart, Database, ListChecks, BookOpen,
  Briefcase, Gauge, Activity, FlaskConical, Library,
  Zap, Monitor, Moon, Sun, Loader2, Bookmark, ScanLine,
} from "lucide-react";
import { useTheme } from "@/lib/theme";
import { useJobs } from "@/lib/jobs";
import { api } from "@/lib/api";
import { apiDotClass, describeApiHealth, initialApiHealth, nextApiHealth } from "@/lib/apiHealth";
import MarketHeader from "@/components/MarketHeader";
import TokenCountdown from "@/components/TokenCountdown";
import ScrollToTopButton from "@/components/common/ScrollToTopButton";
import BuildIdentity from "@/components/BuildIdentity";

const NAV_GROUPS = [
  {
    label: "Overview",
    items: [
      { to: "/", label: "Dashboard", icon: Home, testid: "nav-dashboard" },
      { to: "/charts", label: "Charts", icon: LineChart, testid: "nav-charts" },
    ],
  },
  {
    label: "Research",
    items: [
      { to: "/backtest", label: "Backtest Lab", icon: FlaskConical, testid: "nav-backtest" },
      { to: "/signal-lab", label: "Signal Lab", icon: ScanLine, testid: "nav-signal-lab" },
      { to: "/strategies", label: "Strategy Library", icon: Library, testid: "nav-strategies" },
      { to: "/warehouse", label: "Data Warehouse", icon: Database, testid: "nav-warehouse" },
      { to: "/optimizer", label: "Optimizer", icon: Gauge, testid: "nav-optimizer" },
      { to: "/premium-momentum", label: "Premium Momentum", icon: LineChart, testid: "nav-premium-momentum" },
      { to: "/presets", label: "Saved Presets", icon: Bookmark, testid: "nav-presets" },
    ],
  },
  {
    label: "Execution",
    items: [
      { to: "/checklist", label: "Pre-Trade Checklist", icon: ListChecks, testid: "nav-checklist" },
      { to: "/live", label: "Deploy Strategies", icon: Activity, testid: "nav-live" },
      { to: "/journal", label: "Signal Journal", icon: BookOpen, testid: "nav-journal" },
      { to: "/paper", label: "Paper Trading", icon: Briefcase, testid: "nav-paper" },
      { to: "/live-trading", label: "Live Broker", icon: Zap, testid: "nav-live-trading" },
    ],
  },
];

export default function Layout({ children }) {
  const scrollRef = useRef(null);
  const loc = useLocation();
  return (
    <div className="min-h-screen flex bg-bg-0">
      <aside
        data-testid="app-sidebar"
        className="w-[260px] shrink-0 border-r border-line bg-bg-1 flex flex-col"
      >
        <Link to="/" className="px-4 h-14 flex items-center gap-2 border-b border-line" aria-label="AlphaForge home" data-testid="app-logo">
          <div className="w-7 h-7 rounded-md bg-bg-3 border border-line-strong flex items-center justify-center">
            <Zap className="w-4 h-4 text-info" />
          </div>
          <div className="font-semibold tracking-tight">AlphaForge</div>
        </Link>
        <nav className="flex-1 overflow-y-auto py-3 px-2 space-y-5">
          {NAV_GROUPS.map((group) => (
            <div key={group.label}>
              <div className="px-2 mb-1 text-[10px] font-semibold uppercase tracking-wider text-dimmer">
                {group.label}
              </div>
              <div className="space-y-0.5">
                {group.items.map((it) => (
                  <NavLink
                    key={it.to}
                    to={it.to}
                    data-testid={it.testid}
                    title={it.label}
                    aria-label={it.label}
                    end={it.to === "/"}
                    className={({ isActive }) =>
                      [
                        "flex items-center gap-2 px-2 py-2 rounded-md text-sm transition-colors duration-150",
                        isActive
                          ? "bg-bg-3 text-foreground border border-line"
                          : "text-dim hover:text-foreground hover:bg-bg-2 border border-transparent",
                      ].join(" ")
                    }
                  >
                    <it.icon className="w-4 h-4 shrink-0" />
                    <span className="truncate">{it.label}</span>
                    {it.badge && (
                      <span className="ml-auto text-[9px] px-1.5 py-0.5 rounded bg-bg-2 border border-line text-dimmer font-mono">
                        {it.badge}
                      </span>
                    )}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <div className="px-3 py-3 border-t border-line text-[11px] text-dimmer">
          <ApiStatus />
          <BuildIdentity />
          <div className="mt-1 font-mono">local Docker workspace</div>
        </div>
      </aside>

      <main className="flex-1 min-w-0 flex flex-col">
        <TopBar location={loc} />
        <MarketHeader />
        <div ref={scrollRef} className="flex-1 min-w-0 overflow-y-auto p-4" data-testid="page-content">
          {children}
        </div>
        {/* Every research page lives in the scroller above, so one button here
            serves all of them. */}
        <ScrollToTopButton scrollRef={scrollRef} />
      </main>
    </div>
  );
}

const API_HEALTH_POLL_MS = 15000;

/**
 * The sidebar footer's backend-reachability dot. It was a hard-coded green "local API
 * live" — still green while the backend container was down. Now fed by a light
 * periodic GET /api/health; the verdict (checking / up / amber / red, with the time of
 * the last success) is decided by lib/apiHealth.js.
 */
function ApiStatus() {
  const [state, setState] = useState(initialApiHealth);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    let cancelled = false;
    async function check() {
      let result;
      try {
        await api.health();
        result = { ok: true };
      } catch (err) {
        result = {
          ok: false,
          httpStatus: err?.response?.status ?? null,
          detail: err?.response?.data?.detail || err?.message || "",
        };
      }
      if (cancelled) return;
      const at = Date.now();
      setNow(at);
      setState((prev) => nextApiHealth(prev, result, at));
    }
    check();
    const timer = window.setInterval(check, API_HEALTH_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  const view = describeApiHealth(state, now);
  return (
    <div className="flex items-center gap-1.5" data-testid="api-status" data-api-state={state.status} title={view.title}>
      <span className={`w-2 h-2 rounded-full ${apiDotClass(view.tone)}`}></span>
      <span>{view.label}</span>
    </div>
  );
}

function TopBar({ location }) {
  const title = pageTitle(location.pathname);
  const { theme, setTheme } = useTheme();
  const themeIcon = theme === "white" ? Sun : theme === "black" ? Moon : Monitor;
  const ThemeIcon = themeIcon;

  return (
    <header className="h-14 border-b border-line bg-bg-1 flex items-center px-4 gap-3" data-testid="app-topbar">
      <h1 className="text-base font-semibold" data-testid="page-title">{title}</h1>
      <ActiveJobsIndicator />
      <TokenCountdown variant="button" />
      <div className="ml-auto flex items-center gap-3 text-[11px] font-mono text-dimmer">
        <label className="flex items-center gap-1.5">
          <ThemeIcon className="w-3.5 h-3.5 text-info" />
          <span className="sr-only">Theme</span>
          <select
            value={theme}
            onChange={(e) => setTheme(e.target.value)}
            className="h-8 rounded-md border border-line bg-bg-2 px-2 text-xs text-foreground outline-none focus:ring-1 focus:ring-ring"
            data-testid="theme-select"
            aria-label="Theme"
          >
            <option value="system">System</option>
            <option value="black">Black</option>
            <option value="white">White</option>
          </select>
        </label>
        <span data-testid="market-status-label">NSE · NIFTY 50 / BANKNIFTY / SENSEX</span>
      </div>
    </header>
  );
}

function ActiveJobsIndicator() {
  const { jobs, isJobActive } = useJobs();
  const active = [];
  if (isJobActive("upstox_ingest")) {
    active.push({ label: "Index ingest", pct: jobs.upstox_ingest?.progress_pct });
  }
  if (isJobActive("option_fetch")) {
    active.push({ label: "Option fetch", pct: jobs.option_fetch?.progress_pct });
  }
  if (active.length === 0) return null;

  return (
    <div
      className="flex items-center gap-2 px-2 py-1 rounded-md border border-line bg-bg-2 text-[11px] font-mono text-dim"
      data-testid="active-jobs-indicator"
      title="Background warehouse jobs are running"
    >
      <Loader2 className="w-3.5 h-3.5 text-info animate-spin" />
      {active.map((j, i) => (
        <span key={j.label}>
          {i > 0 && <span className="text-dimmer mr-2">·</span>}
          {j.label}
          {Number.isFinite(j.pct) ? ` ${Math.round(j.pct)}%` : ""}
        </span>
      ))}
    </div>
  );
}

function pageTitle(path) {
  switch (path) {
    case "/": return "Dashboard";
    case "/backtest": return "Backtest Lab";
    case "/signal-lab": return "Signal Lab";
    case "/strategies": return "Strategy Library";
    case "/warehouse": return "Data Warehouse";
    case "/checklist": return "Pre-Trade Checklist";
    case "/journal": return "Signal Journal";
    case "/paper": return "Paper Trading";
    case "/optimizer": return "Auto Optimizer";
    case "/premium-momentum": return "Premium Momentum";
    case "/presets": return "Saved Presets";
    case "/live": return "Deploy Strategies";
    case "/live-trading": return "Live Broker";
    default: return "AlphaForge";
  }
}
