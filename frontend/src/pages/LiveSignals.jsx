import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Activity, Archive, ChevronLeft, ChevronRight, Layers, Pause, Pin, Play, Plus,
  RefreshCw, Rocket, ShieldAlert, X, Zap,
} from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { LegSettlement, settlementFor, SettlementQuote } from "@/components/ExpirySettlement";
import { fmtNum } from "@/lib/fmt";
import { formatLastEvaluated } from "@/lib/lastEvaluated";
import { pauseReasonView } from "@/lib/deploymentState";
import { headerOtherBookNote, openNotes } from "@/lib/overviewOpenView";
import { getApiErrorMessage, getDeploymentErrorMessage } from "@/lib/apiError";
import {
  buildRiskPayload,
  deployAcknowledgements,
  deployBlockers,
  validateRiskFields,
} from "@/lib/deployPayload";
import {
  areStrategyParamsValid,
  isNullableStrategyParam,
  strategyParamInputValue,
} from "@/lib/strategyParams";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  executionFormPatch, executionFrictionPayload, executionLevelsPayload,
  executionSizingSummary, executionWindowPayload, loadBacktestSource,
} from "@/lib/backtestDeploySource";

/**
 * Deployments command center (route /live, rebuilt 2026-06-12).
 *
 * One card per deployed strategy: what is deployed, what it did today, and
 * lifetime paper results — with pause / resume / undeploy controls. New
 * deployments are created through a 3-step wizard (library/preset → execution → risk).
 * The old Pending Approval panel and manual research-signal console were
 * retired: deployments journal and auto-trade their own signals.
 */

const MONEYNESS = ["atm", "otm1", "itm1"];
const DTE_VALUES = [0, 1, 2, 3, 4, 5, 6];

const inr = (v) =>
  v == null ? "—" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

const toneClass = (v) =>
  Number(v || 0) > 0 ? "text-emerald-400" : Number(v || 0) < 0 ? "text-red-400" : "text-dim";

// IST clock helpers (display only; the authoritative market_status comes from
// the backend, which is holiday-aware). en-GB gives 24h HH:MM:SS.
const istNowClock = () =>
  new Date().toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour12: false });

// Map the backend market_status phase to a label + chip classes.
const MARKET_PHASE = {
  open: { label: "Market open", cls: "border-emerald-500/40 text-emerald-300" },
  pre_open: { label: "Pre-open", cls: "border-amber-500/40 text-warning" },
  cas: { label: "Cash closing auction", cls: "border-amber-500/40 text-warning" },
  derivatives_only: { label: "F&O only", cls: "border-amber-500/40 text-warning" },
  closed: { label: "Market closed", cls: "border-line text-dimmer" },
  weekend: { label: "Weekend — closed", cls: "border-line text-dimmer" },
  holiday: { label: "Holiday — closed", cls: "border-line text-dimmer" },
};

export default function LiveSignals() {
  const navigate = useNavigate();
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [presets, setPresets] = useState([]);
  const [strategies, setStrategies] = useState([]);
  const [backtestRuns, setBacktestRuns] = useState([]);

  const refresh = useCallback(async () => {
    try {
      const [ov, presetList, strategyList, runList] = await Promise.all([
        api.deploymentsOverview(),
        api.listPresets().catch(() => ({ items: [] })),
        api.listStrategies().catch(() => ({ items: [] })),
        // Deploying straight from a run is supported server-side; listing the
        // runs is what makes it reachable without a preset detour.
        api.listBacktestRuns(200).catch(() => ({ items: [] })),
      ]);
      setOverview(ov);
      setPresets(presetList.items || []);
      setBacktestRuns(runList.items || []);
      setStrategies((strategyList.items || []).filter(
        (s) => !s.is_retired && s.is_loaded !== false && (s.supported_timeframes || []).includes("1m"),
      ));
    } catch (e) {
      toast.error(`Load failed: ${getApiErrorMessage(e, "Load failed")}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);
  // Live cadence: the evaluator fires each minute during market hours.
  useEffect(() => {
    const id = window.setInterval(refresh, 30000);
    return () => window.clearInterval(id);
  }, [refresh]);
  // Ticking IST clock so the cockpit always shows the current time (the page
  // refreshes overview every 30s; the clock ticks every second for liveness).
  const [nowIst, setNowIst] = useState(istNowClock);
  useEffect(() => {
    const id = window.setInterval(() => setNowIst(istNowClock()), 1000);
    return () => window.clearInterval(id);
  }, []);

  // Deep-link /live?preset=NAME (Optimizer's Deploy rocket): open the wizard
  // with that preset preselected. Applied once per page load.
  const [searchParams] = useSearchParams();
  const deepLinkRef = useRef(false);
  const [wizardPreset, setWizardPreset] = useState("");
  const [wizardBacktestRun, setWizardBacktestRun] = useState("");
  useEffect(() => {
    const name = searchParams.get("preset");
    if (!name || deepLinkRef.current || presets.length === 0) return;
    if (!presets.some((p) => p.name === name)) return;
    deepLinkRef.current = true;
    setWizardPreset(name);
    setWizardOpen(true);
  }, [searchParams, presets]);

  // Open immediately for any saved ID, including one outside the bounded list.
  // The wizard owns the cancellable detail read; fetching here as well races
  // the list refresh and can cancel the only request after setting this latch.
  useEffect(() => {
    const runId = searchParams.get("backtest");
    if (!runId || deepLinkRef.current) return;
    deepLinkRef.current = true;
    setWizardBacktestRun(runId);
    setWizardOpen(true);
  }, [searchParams]);

  const act = async (fn, okMsg) => {
    setBusy(true);
    try {
      await fn();
      if (okMsg) toast.success(okMsg);
      await refresh();
    } catch (e) {
      toast.error(getApiErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const undeploy = (item) => {
    const name = item.deployment.name;
    if (!window.confirm(`Undeploy "${name}"?\n\nThis stops signal generation and paper trading for this strategy. Its journaled signals and trades are kept.`)) return;
    const purge = item.lifetime.closed_trades > 0 || item.today.clean_signals + item.today.blocked_signals > 0
      ? window.confirm("Also DELETE its journaled signals and CLOSED trades?\n\nOK = delete journals too (open trades are kept until the marker/square-off closes them)\nCancel = keep all journals for analysis")
      : false;
    act(() => api.archiveDeployment(item.deployment.id, purge ? { purge: 1 } : {}),
      purge ? `Undeployed "${name}" and purged its journals` : `Undeployed "${name}"`);
  };

  const items = overview?.items || [];
  const totals = overview?.totals || {};
  const todayMtm = totals.open_unrealized == null && totals.open_trades ? null
    : Number(totals.realized_today || 0) + Number(totals.open_unrealized || 0);

  if (loading) {
    return <div className="h-96 rounded-lg border border-line bg-bg-1 animate-pulse" data-testid="deployments-page" />;
  }

  return (
    <div className="space-y-3" data-testid="deployments-page">
      {/* Header: combined live picture across all deployed strategies */}
      <div className="rounded-lg border border-line bg-bg-1 px-3 py-2 flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-info" />
          <div className="text-xs font-semibold uppercase tracking-wider text-dim">Deployed Strategies</div>
          <span className="text-[11px] text-dimmer">{items.length} deployed</span>
        </div>
        {(() => {
          const session = overview?.market_status;
          const phase = session?.phase;
          const revised = session?.now_ist?.slice(0, 10) >= "2026-12-07";
          const m = MARKET_PHASE[phase] || { label: "—", cls: "border-line text-dimmer" };
          return (
            <div className="flex items-center gap-2" data-testid="market-status">
              <span
                className={`text-[10px] px-1.5 py-0.5 rounded border font-mono ${m.cls}`}
                title={session?.derivatives_close_ist
                  ? `Equity derivatives close at ${session.derivatives_close_ist} IST.${revised ? " Expiring index contracts close at 15:30 IST." : ""}`
                  : "Waiting for the exchange session calendar"}
              >
                {m.label}{revised && ["cas", "derivatives_only"].includes(phase) && " · Expiring index closed"}
              </span>
              <span className="text-[11px] font-mono text-dim tabular-nums" title="Current IST time">{nowIst} IST</span>
            </div>
          );
        })()}
        <HeaderStat label="Today MTM" value={inr(todayMtm)} tone={todayMtm} />
        <HeaderStat label="Realized today" value={inr(totals.realized_today)} tone={totals.realized_today} />
        <HeaderStat
          label="Open trades"
          value={totals.open_unverified
            ? `${totals.open_trades ?? 0} (${totals.open_unverified} unverified)`
            : (totals.open_trades ?? 0)}
        />
        <HeaderStat label="Signals today" value={totals.signals_today ?? 0} />
        {(() => {
          const note = headerOtherBookNote(totals);
          return note ? (
            <span className="text-[11px] font-mono text-danger" title={note.title}
                  data-testid="header-other-book-note">
              {note.text}
            </span>
          ) : null;
        })()}
        <div className="ml-auto flex items-center gap-1.5">
          <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy}
            onClick={() => act(() => api.evaluateActiveDeployments(), "Evaluation triggered")}
            title="Run the 1m-close evaluator once for every ACTIVE deployment"
            data-testid="evaluate-all-button">
            <Zap className="w-3 h-3 mr-1" /> Evaluate now
          </Button>
          <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={refresh} data-testid="deployments-refresh">
            <RefreshCw className="w-3 h-3 mr-1" /> Refresh
          </Button>
          <Button size="sm" className="h-7 text-xs bg-info text-bg-0 hover:bg-info/90 font-semibold"
            onClick={() => { setWizardPreset(""); setWizardOpen(true); }}
            data-testid="open-deploy-wizard">
            <Plus className="w-3 h-3 mr-1" /> Deploy strategy
          </Button>
        </div>
      </div>

      {/* Deployment cards */}
      {items.length === 0 ? (
        <div className="rounded-lg border border-line bg-bg-1 p-8 text-center text-dimmer text-sm">
          Nothing deployed. Click <b>Deploy strategy</b> to run a saved preset live —
          signal generation and (in paper mode) automatic paper trading start with the next market minute.
        </div>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
          {items.map((item) => (
            <DeploymentCard key={item.deployment.id} item={item} busy={busy}
              onPause={() => act(() => api.pauseDeployment(item.deployment.id), "Paused")}
              onResume={() => act(() => api.resumeDeployment(item.deployment.id), "Resumed")}
              onRepin={() => act(() => api.repinDeploymentSource(item.deployment.id), "Re-pinned strategy source")}
              onEvaluate={() => act(() => api.evaluateDeployment(item.deployment.id), "Evaluated")}
              onUndeploy={() => undeploy(item)}
              onSignals={() => navigate(`/journal?deployment=${encodeURIComponent(item.deployment.id)}`)}
              onTrades={() => navigate(`/paper?deployment=${encodeURIComponent(item.deployment.id)}`)}
            />
          ))}
        </div>
      )}

      {/* ATM±3 option-chain snapshot (live LTPs from the read-only WS stream) */}
      <OptionChainSnapshot
        underlyings={[...new Set(items.map((i) => i.deployment.instrument).filter(Boolean))]}
      />

      {wizardOpen && (
        <DeployWizard
          presets={presets}
          strategies={strategies}
          backtestRuns={backtestRuns}
          initialPreset={wizardPreset}
          initialBacktestRun={wizardBacktestRun}
          onClose={() => setWizardOpen(false)}
          onCreated={() => { setWizardOpen(false); refresh(); }}
        />
      )}
    </div>
  );
}

function HeaderStat({ label, value, tone }) {
  return (
    <div className="flex items-baseline gap-1.5">
      <span className="text-[10px] uppercase tracking-wider text-dimmer">{label}</span>
      <span className={`text-sm font-mono ${tone !== undefined ? toneClass(tone) : "text-foreground"}`}>{value}</span>
    </div>
  );
}

function DeploymentCard({ item, busy, onPause, onResume, onRepin, onEvaluate, onUndeploy, onSignals, onTrades }) {
  const d = item.deployment;
  const t = item.today;
  const lt = item.lifetime;
  const paused = d.status === "PAUSED";
  const isPaper = d.mode === "paper";
  const isLive = d.mode === "live";
  const sourceLabel = d.source_type === "preset"
    ? `from preset "${d.source_id}"`
    : d.source_type === "strategy" ? "from Strategy Library" : "from backtest run";
  const pausedReason = d.kill_switch_reason || d.drift_reason;
  // The reason persists across sessions (a manual pause / resume does not clear it):
  // show WHEN it was recorded so an old one cannot read as the current cause.
  const pauseView = pauseReasonView(d);
  const notes = openNotes(t, d.mode);
  const isDriftPaused = paused && d.drift_reason === "strategy_source_drift";
  const mtm = t.open_unrealized == null && t.open_trades ? null
    : Number(t.realized_pnl || 0) + Number(t.open_unrealized || 0);
  const lastEval = formatLastEvaluated(item.last_evaluated_ts);
  return (
    <div className="rounded-lg border border-line bg-bg-1 p-3 space-y-2" data-testid="deployment-card">
      <div className="flex items-start gap-2">
        <div className="min-w-0">
          <div className="text-sm font-semibold truncate" title={d.name}>{d.name}</div>
          <div className="text-[11px] font-mono text-dimmer truncate">
            {d.strategy_id} · {d.instrument} · {(d.option_policy?.moneyness || []).join("/").toUpperCase() || "ATM"}
            {" · DTE "}{(d.option_policy?.dte_filter || []).join(",") || "all"}
            {" · "}{sourceLabel}
          </div>
          {/* The date appears whenever the last evaluation was not TODAY (IST): a
              bare "15:29" made a deployment idle for days read as current. Amber
              then, since the ACTIVE chip beside it would otherwise say all is well. */}
          <div className={`text-[10px] ${lastEval && !lastEval.today ? "text-warning" : "text-dimmer"}`}
               data-testid="deployment-last-evaluated">
            {lastEval ? lastEval.label : "Not yet evaluated this deployment"}
          </div>
        </div>
        <div className="ml-auto flex items-center gap-1.5 shrink-0">
          <span className={`text-[10px] px-1.5 py-0.5 rounded border font-mono ${isLive ? "border-rose-500/50 text-rose-300" : isPaper ? "border-emerald-500/40 text-emerald-300" : "border-info/40 text-info"}`}>
            {isLive ? "LIVE REAL-MONEY" : isPaper ? "PAPER AUTO-TRADE" : "SIGNAL ONLY"}
          </span>
          <span className={`text-[10px] px-1.5 py-0.5 rounded border font-mono ${paused ? "border-amber-500/40 text-warning" : "border-emerald-500/40 text-emerald-300"}`}>
            {d.status}
          </span>
        </div>
      </div>

      {paused && pausedReason && (
        <div className="flex items-center gap-1.5 text-[11px] text-warning" data-testid="deployment-pause-reason">
          <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate" title={pauseView ? pauseView.title : pausedReason}>
            {pauseView ? pauseView.text.replace(/^auto-paused/, "Auto-paused") : `Auto-paused: ${pausedReason}`}
          </span>
          {isDriftPaused && (
            <Button size="sm" variant="ghost"
              className="ml-auto h-6 text-[11px] text-info hover:text-info shrink-0"
              disabled={busy} onClick={onRepin} data-testid="repin-source-button"
              title={`Strategy source changed (pinned ${d.drift_pinned_sha || "?"} → current ${d.drift_current_sha || "?"}). Re-pin to the current code and resume.`}>
              <Pin className="w-3 h-3 mr-1" /> Re-pin &amp; resume
            </Button>
          )}
        </div>
      )}

      <div className="grid grid-cols-3 lg:grid-cols-6 gap-2 text-xs">
        <CardStat label="Signals today" value={`${t.clean_signals}${t.blocked_signals ? ` (+${t.blocked_signals} blocked)` : ""}`} />
        {/* "unverified" = an OPEN live row with no fresh guard mark: its frozen P&L
            is NOT in Open MTM (a stale mark read as live was the old lie). */}
        <CardStat
          label="Open trades"
          value={t.open_unverified ? `${t.open_trades} (${t.open_unverified} unverified)` : t.open_trades}
        />
        <CardStat label="Open MTM" value={inr(t.open_unrealized)} tone={t.open_unrealized} />
        <CardStat label="Today ₹" value={inr(mtm)} tone={mtm} />
        <CardStat label="Lifetime ₹" value={inr(lt.realized_pnl)} tone={lt.realized_pnl} />
        <CardStat label="Win rate" value={lt.win_rate != null ? `${lt.win_rate}% (${lt.closed_trades})` : `— (${lt.closed_trades})`} />
      </div>

      {/* Open positions beyond the bare count: rows CARRIED from an earlier day, and
          rows in the OTHER book (a demoted deployment's real-money live trades) —
          separate lines, never folded into the figures above. */}
      {notes.map((n) => (
        <div key={n.id}
             className={`flex items-center gap-1.5 text-[11px] ${n.tone === "danger" ? "text-danger" : "text-warning"}`}
             title={n.title} data-testid={`deployment-open-note-${n.id}`}>
          <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
          <span>{n.text}</span>
        </div>
      ))}

      <div className="flex items-center gap-1.5 pt-1 border-t border-line flex-wrap">
        {paused ? (
          <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy} onClick={onResume} data-testid="resume-deployment">
            <Play className="w-3 h-3 mr-1" /> Resume
          </Button>
        ) : (
          <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy} onClick={onPause} data-testid="pause-deployment">
            <Pause className="w-3 h-3 mr-1" /> Pause
          </Button>
        )}
        <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy || paused} onClick={onEvaluate} title="Evaluate the latest closed 1m bar now">
          <Zap className="w-3 h-3 mr-1" /> Evaluate
        </Button>
        <Button size="sm" variant="ghost" className="h-7 text-xs text-dim" onClick={onSignals}>Signals →</Button>
        <Button size="sm" variant="ghost" className="h-7 text-xs text-dim" onClick={onTrades}>Trades →</Button>
        <Button size="sm" variant="ghost" className="h-7 text-xs ml-auto text-rose-300 hover:text-rose-200" disabled={busy}
          onClick={onUndeploy} title="Stop signal generation and paper trading for this strategy" data-testid="undeploy-button">
          <Archive className="w-3 h-3 mr-1" /> Undeploy
        </Button>
      </div>
    </div>
  );
}

function CardStat({ label, value, tone }) {
  return (
    <div className="rounded-md border border-line bg-bg-2 p-1.5">
      <div className="text-[9px] uppercase tracking-wider text-dimmer">{label}</div>
      <div className={`font-mono mt-0.5 ${tone !== undefined ? toneClass(tone) : ""}`}>{value}</div>
    </div>
  );
}

/* ------------------------------------------------------------------------ */
/* Deploy wizard: library/preset → execution → risk & go                    */
/* ------------------------------------------------------------------------ */

const WIZARD_DEFAULTS = {
  name: "",
  source_type: "preset",
  source_id: "",
  source_instrument: "",
  source_timeframe: "1m",
  source_params: {},
  mode: "paper",
  option_moneyness: "atm",
  dte_filter: [],
  default_lots: 1,
  pretrade_profile: "Balanced",
  auto_paper: true,
  auto_paper_unit: "pct",
  auto_paper_target_pts: "",
  auto_paper_stop_pts: "",
  auto_paper_target_pct: "",
  auto_paper_stop_pct: "",
  allow_overnight: false,
  max_consecutive_losses: "",
  daily_loss_cutoff_pct: "",
  max_open_paper_trades: "",
  // Paper account realism: optional lots override (replaces the preset's
  // sizing replay, live-parity) + capital constraint. Empty = current behavior.
  lots_override: "",
  capital_amount: "",
  capital_basis: "fixed",
  // Live execution realism (friction): price paper fills like the backtest so
  // forward P&L mirrors it instead of overstating gross. ON by default; the
  // costs sub-toggle + rates prefill from the preset's backtest policy.
  friction_enabled: true,
  friction_slip_atm: 0.5,
  friction_slip_otm1: 1.0,
  friction_slip_otm2: 2.0,
  friction_costs_enabled: false,
  friction_brokerage: 0,
  friction_spread_pct: 0,
  acknowledged_warnings: false,
  // Exit / risk controls (Piece 2). Off by default so existing deployments
  // are byte-identical — nothing is posted unless the user enables the panel.
  exit_controls_enabled: false,
  // Sub-selection: enabling the panel no longer dumps every field on screen.
  // Each control reveals only its own inputs.
  risk_use_breakeven: false,
  risk_use_trailing: false,
  risk_use_daily_caps: false,
  exit_controls_unit: "pct",
  breakeven_trigger: "",
  breakeven_lock: "",
  trailing_activation: "",
  trailing_distance: "",
  daily_cap_loss: "",
  daily_cap_target: "",
  daily_cap_max_trades: "",
};

function DeployWizard({ presets, strategies, backtestRuns = [], initialPreset, initialBacktestRun, onClose, onCreated }) {
  const [step, setStep] = useState(1);
  const [form, setForm] = useState({
    ...WIZARD_DEFAULTS,
    source_type: initialBacktestRun ? "backtest_run" : "preset",
    source_id: initialBacktestRun || initialPreset || "",
  });
  const [busy, setBusy] = useState(false);
  const [readiness, setReadiness] = useState(null);
  const [readinessBusy, setReadinessBusy] = useState(false);
  const [quality, setQuality] = useState(null);
  const [preflight, setPreflight] = useState(null);
  const [preflightBusy, setPreflightBusy] = useState(false);
  const [runSource, setRunSource] = useState(null);
  const [sourceReload, setSourceReload] = useState(0);
  const set = (k, v) => setForm((prev) => ({ ...prev, [k]: v,
    ...(k === "auto_paper_unit" ? { auto_paper_target_unit: v, auto_paper_stop_unit: v } : {}),
  }));

  // The journal list deliberately omits execution. Always fetch the selected
  // run, including when its summary is already in the picker. Cleanup prevents
  // a slow response (or failure) for the previous choice from replacing it.
  useEffect(() => {
    if (form.source_type !== "backtest_run" || !form.source_id) {
      setRunSource(null);
      return undefined;
    }
    return loadBacktestSource(form.source_id, api.getBacktestRun, setRunSource);
  }, [form.source_type, form.source_id, sourceReload]);

  const preset = form.source_type === "preset"
    ? presets.find((p) => p.name === form.source_id)
    : null;
  const backtestRun = form.source_type === "backtest_run"
    ? backtestRuns.find((r) => r.id === form.source_id)
    : null;
  const sourceKey = `${form.source_type}:${form.source_id}`;
  const runSourceReady = runSource?.id === form.source_id && runSource?.status === "ready";
  const selectedSourceConfig = preset?.config
    || (form.source_type === "backtest_run" && runSourceReady ? runSource.config : null);
  const libraryStrategy = form.source_type === "strategy"
    ? strategies.find((s) => s.id === form.source_id)
    : null;
  const instrument = (form.source_type === "strategy"
    ? form.source_instrument
    : selectedSourceConfig?.instrument || backtestRun?.instrument || "").toUpperCase();
  const execSizing = selectedSourceConfig?.execution?.sizing_config;
  const sizingSummary = executionSizingSummary(selectedSourceConfig?.execution, form.default_lots);
  const targetUnit = form.auto_paper_target_unit || form.auto_paper_unit;
  const stopUnit = form.auto_paper_stop_unit || form.auto_paper_unit;

  // Data-realism preflight for the chosen preset's instrument (informational,
  // never blocks). Re-runs when the instrument changes.
  useEffect(() => {
    let cancelled = false;
    if (!instrument) { setPreflight(null); return () => {}; }
    setPreflightBusy(true);
    api.deploymentPreflight(instrument)
      .then((r) => { if (!cancelled) setPreflight(r); })
      .catch(() => { if (!cancelled) setPreflight(null); })
      .finally(() => { if (!cancelled) setPreflightBusy(false); });
    return () => { cancelled = true; };
  }, [instrument]);

  // Evidence + quality for the exact selected source snapshot. Direct library
  // parameters are included so the acknowledgment preview cannot accidentally
  // describe defaults while creation evaluates a different custom config.
  useEffect(() => {
    let cancelled = false;
    if (!form.source_id) { setReadiness(null); setQuality(null); return () => {}; }
    setReadinessBusy(true);
    setForm((prev) => ({ ...prev, acknowledged_warnings: false }));
    const sourceConfig = form.source_type === "strategy" ? {
      source_instrument: form.source_instrument,
      source_timeframe: form.source_timeframe,
      source_params: form.source_params,
    } : {};
    Promise.all([
      api.deploymentReadiness(form.source_type, form.source_id, sourceConfig).catch(() => null),
      api.deploymentQuality(form.source_type, form.source_id, sourceConfig).catch(() => null),
    ]).then(([r, q]) => {
      if (cancelled) return;
      setReadiness(r);
      setQuality(q);
    }).finally(() => { if (!cancelled) setReadinessBusy(false); });
    return () => { cancelled = true; };
  }, [form.source_id, form.source_type, form.source_instrument,
    form.source_timeframe, form.source_params]);

  // Turn a registered Strategy Library entry into an editable immutable
  // snapshot.  This gives direct-deploy freedom without making later changes to
  // class defaults silently mutate an existing deployment.
  const libraryPrefillRef = useRef(null);
  useEffect(() => {
    if (form.source_type !== "strategy" || !libraryStrategy) return;
    if (libraryPrefillRef.current === libraryStrategy.id) return;
    libraryPrefillRef.current = libraryStrategy.id;
    const defaults = Object.fromEntries(
      Object.entries(libraryStrategy.parameter_schema || {}).map(([name, spec]) => [name, spec?.default]),
    );
    const supportedInstruments = libraryStrategy.supported_instruments || [];
    // The current deployment evaluator consumes closed 1m candles directly.
    // Only expose the execution-compatible timeframe instead of implying that
    // a selected 3m/5m strategy will be resampled live.
    const supportedTimeframes = (libraryStrategy.supported_timeframes || []).filter((v) => v === "1m");
    setForm((prev) => ({
      ...prev,
      name: `${libraryStrategy.name || libraryStrategy.id} deployment`,
      source_instrument: supportedInstruments.includes("NIFTY") ? "NIFTY" : (supportedInstruments[0] || ""),
      source_timeframe: supportedTimeframes.includes("1m") ? "1m" : (supportedTimeframes[0] || ""),
      source_params: defaults,
      acknowledged_warnings: false,
    }));
  }, [form.source_type, libraryStrategy]);

  // Execution policy travels with either stored source: prefill once per choice.
  const prefillRef = useRef(null);
  useEffect(() => {
    if (form.source_type === "strategy" || !form.source_id
        || !selectedSourceConfig
        || (prefillRef.current?.key === sourceKey && (form.source_type !== "backtest_run"
          || prefillRef.current?.config === selectedSourceConfig))) return;
    const ex = selectedSourceConfig?.execution;
    prefillRef.current = { key: sourceKey, config: selectedSourceConfig };
    setForm((prev) => `${prev.source_type}:${prev.source_id}` !== sourceKey ? prev : ({
      ...prev,
      ...executionFormPatch(ex),
      execution_source_key: sourceKey,
      name: prev.name || `${form.source_id} deployment`,
    }));
  }, [form.source_id, form.source_type, sourceKey, selectedSourceConfig]);

  const create = async () => {
    if (!canNext1) return;
    setBusy(true);
    try {
      const payload = {
        name: form.name || `${form.source_id} deployment`,
        source_type: form.source_type,
        source_id: form.source_id,
        source_instrument: form.source_type === "strategy" ? form.source_instrument : null,
        source_timeframe: form.source_type === "strategy" ? form.source_timeframe : null,
        source_params: form.source_type === "strategy" ? form.source_params : {},
        mode: form.mode,
        confirmation_mode: "1m_close",
        option_moneyness: [form.option_moneyness],
        pretrade_profile: form.pretrade_profile,
        // Empty is genuinely unbounded in the evaluator. Replacing it with
        // 0..6 changes a source that includes longer-dated contracts.
        dte_filter: form.source_type === "backtest_run" ? form.dte_filter
          : (form.dte_filter.length ? form.dte_filter : DTE_VALUES),
        default_lots: Math.max(1, parseInt(form.default_lots, 10) || 1),
        auto_paper: form.mode === "paper" ? Boolean(form.auto_paper) : false,
        ...executionLevelsPayload(form),
        allow_overnight: Boolean(form.allow_overnight),
        max_consecutive_losses: form.max_consecutive_losses === "" ? null : Math.max(0, parseInt(form.max_consecutive_losses, 10) || 0),
        daily_loss_cutoff_pct: form.daily_loss_cutoff_pct === "" ? null : Number(form.daily_loss_cutoff_pct),
        max_open_paper_trades: form.max_open_paper_trades === "" ? null : Math.max(0, parseInt(form.max_open_paper_trades, 10) || 0),
        // Paper account realism: only sent when configured (null = legacy).
        lots_override: form.mode === "paper" && form.lots_override !== "" ? Math.max(1, parseInt(form.lots_override, 10) || 1) : null,
        capital_amount: form.mode === "paper" && form.capital_amount !== "" ? Number(form.capital_amount) : null,
        capital_basis: form.mode === "paper" && form.capital_amount !== "" ? form.capital_basis : null,
        // Paper fill policy retains the resolved rates, five slippage buckets
        // and expiry-tail settings. Backend normalizes it to FrictionConfig.
        friction: form.mode === "paper" ? executionFrictionPayload(form) : null,
        // Exit / risk controls. ALWAYS an object: `{}` is the explicit
        // "nothing configured" the schema expects. This previously sent `null`,
        // which Pydantic rejected with "risk: Input should be a valid
        // dictionary" — making the OPTIONAL panel effectively mandatory.
        risk: { ...buildRiskPayload(form), ...executionWindowPayload(form) },
        acknowledged_warnings: Boolean(form.acknowledged_warnings),
      };
      const res = await api.createDeployment(payload);
      const stream = res.option_stream || {};
      toast.success(stream.updated || stream.restarted
        ? `Deployed. Option stream realigned (radius ${stream.radius}).`
        : "Deployed. Signals start with the next market minute.");
      onCreated();
    } catch (e) {
      const detail = e?.response?.data?.detail;
      if (detail?.code === "acknowledgment_required") {
        setQuality(detail.quality || null);
        setForm((prev) => ({ ...prev, acknowledged_warnings: false }));
        setStep(3);
        toast.warning(detail.message || "Review and acknowledge the source warnings to deploy.");
        return;
      }
      toast.error(getDeploymentErrorMessage(e, "Deployment failed"));
    } finally {
      setBusy(false);
    }
  };

  const acknowledgements = deployAcknowledgements(form, quality);
  const riskFieldErrors = validateRiskFields(form);
  const libraryParamsValid = form.source_type !== "strategy" || !libraryStrategy
    ? true
    : areStrategyParamsValid(
        libraryStrategy.parameter_schema,
        form.source_params,
      );
  const canNext1 = Boolean(form.source_id)
    && (form.source_type !== "strategy" || Boolean(form.source_instrument && form.source_timeframe))
    && (form.source_type !== "backtest_run" || runSourceReady)
    && (form.source_type === "strategy" || form.execution_source_key === sourceKey)
    && libraryParamsValid;
  const deployBlocked = deployBlockers(form, quality, { sourceReady: canNext1 });
  const canCreate = deployBlocked.length === 0;

  return (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-start justify-center p-4 overflow-y-auto" data-testid="deploy-wizard">
      <div className="w-full max-w-2xl rounded-lg border border-line bg-bg-1 mt-8">
        <div className="px-4 py-3 border-b border-line flex items-center gap-2">
          <Rocket className="w-4 h-4 text-info" />
          <div className="text-sm font-semibold">Deploy strategy</div>
          <div className="ml-3 flex items-center gap-1 text-[10px] font-mono text-dimmer">
            {[1, 2, 3].map((n) => (
                <span key={n} className={`px-1.5 py-0.5 rounded ${step === n ? "bg-info text-bg-0" : "bg-bg-2"}`}>
                  {n}. {n === 1 ? "Source" : n === 2 ? "Execution" : "Risk & go"}
              </span>
            ))}
          </div>
          <button onClick={onClose} className="ml-auto text-dimmer hover:text-foreground" data-testid="wizard-close">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-4 space-y-3 text-xs">
          {step === 1 && (
            <>
              <div className="flex rounded-md border border-line overflow-hidden w-fit" data-testid="wizard-source-type">
                {[{ key: "preset", label: "Saved preset" },
                  { key: "backtest_run", label: "Backtest run" },
                  { key: "strategy", label: "Strategy Library" }].map((choice) => (
                  <button
                    key={choice.key}
                    type="button"
                    onClick={() => {
                      prefillRef.current = null;
                      libraryPrefillRef.current = null;
                      setForm({ ...WIZARD_DEFAULTS, source_type: choice.key });
                      setReadiness(null);
                      setQuality(null);
                    }}
                    className={`px-3 py-1.5 text-[11px] ${form.source_type === choice.key ? "bg-info text-bg-0" : "bg-bg-2 text-dim hover:text-foreground"}`}
                  >
                    {choice.label}
                  </button>
                ))}
              </div>

              {form.source_type === "backtest_run" ? (
                <label className="block text-[11px] text-dim">
                  Backtest run
                  <select
                    value={form.source_id}
                    onChange={(e) => set("source_id", e.target.value)}
                    className="mt-1 h-8 w-full rounded-md border border-input bg-bg-2 px-2 text-xs"
                    data-testid="wizard-backtest-select"
                  >
                    <option value="">— choose a backtest run —</option>
                    {form.source_id && !backtestRun && (
                      <option value={form.source_id}>{runSourceReady ? runSource.config.name || form.source_id : form.source_id}</option>
                    )}
                    {backtestRuns.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name || r.id?.slice(0, 8)} ({r.strategy_id} · {r.instrument})
                      </option>
                    ))}
                  </select>
                  <span className="block mt-1 text-[10.5px] text-dimmer">
                    Deploys the run&apos;s exact saved config. Saving a preset first is optional —
                    it is only needed if you want to reuse the config elsewhere.
                  </span>
                </label>
              ) : form.source_type === "preset" ? (
                <label className="block text-[11px] text-dim">
                  Saved strategy preset
                  <select
                    value={form.source_id}
                    onChange={(e) => set("source_id", e.target.value)}
                    className="mt-1 h-8 w-full rounded-md border border-input bg-bg-2 px-2 text-xs"
                    data-testid="wizard-preset-select"
                  >
                    <option value="">— choose a preset —</option>
                    {presets.map((p) => (
                      <option key={p.name} value={p.name}>
                        {p.name} ({p.config?.strategy_id} · {p.config?.instrument}{p.config?.execution ? " · exec policy" : ""})
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                <>
                  <label className="block text-[11px] text-dim">
                    Compatible Strategy Library entry
                    <select
                      value={form.source_id}
                      onChange={(e) => set("source_id", e.target.value)}
                      className="mt-1 h-8 w-full rounded-md border border-input bg-bg-2 px-2 text-xs"
                      data-testid="wizard-strategy-select"
                    >
                      <option value="">— choose a strategy —</option>
                      {strategies.map((s) => (
                        <option key={s.id} value={s.id}>{s.name} ({s.id})</option>
                      ))}
                    </select>
                  </label>
                  {libraryStrategy && (
                    <div className="rounded-md border border-line bg-bg-2/40 p-3 space-y-3" data-testid="wizard-strategy-config">
                      <div className="grid grid-cols-2 gap-2">
                        <label className="text-[11px] text-dim">
                          Instrument
                          <select value={form.source_instrument} onChange={(e) => set("source_instrument", e.target.value)}
                            className="mt-1 h-8 w-full rounded-md border border-input bg-bg-2 px-2 text-xs">
                            {(libraryStrategy.supported_instruments || []).map((v) => <option key={v} value={v}>{v}</option>)}
                          </select>
                        </label>
                        <label className="text-[11px] text-dim">
                          Timeframe
                          <select value={form.source_timeframe} onChange={(e) => set("source_timeframe", e.target.value)}
                            className="mt-1 h-8 w-full rounded-md border border-input bg-bg-2 px-2 text-xs">
                            {(libraryStrategy.supported_timeframes || []).filter((v) => v === "1m").map((v) => <option key={v} value={v}>{v}</option>)}
                          </select>
                        </label>
                      </div>
                      <div>
                        <div className="text-[10px] uppercase tracking-wider text-dimmer mb-1">Frozen strategy parameters</div>
                        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 max-h-52 overflow-y-auto pr-1">
                          {Object.entries(libraryStrategy.parameter_schema || {}).map(([name, spec]) => (
                            spec?.type === "bool" ? (
                              <label key={name} className="flex items-center gap-2 text-[10px] text-dim border border-line rounded px-2 h-8">
                                <input type="checkbox" checked={Boolean(form.source_params?.[name])}
                                  onChange={(e) => set("source_params", { ...form.source_params, [name]: e.target.checked })} />
                                <span className="truncate" title={name}>{name}</span>
                              </label>
                            ) : spec?.type === "str" ? (
                              <label key={name} className="text-[10px] text-dim">
                                <span className="block truncate" title={name}>{name}</span>
                                <Input type="text" required={!isNullableStrategyParam(spec)}
                                  value={form.source_params?.[name] ?? spec?.default ?? ""}
                                  onChange={(e) => set("source_params", {
                                    ...form.source_params,
                                    [name]: strategyParamInputValue(e.target.value, spec),
                                  })}
                                  className="mt-1 bg-bg-2 border-line h-8 text-[10px]" />
                              </label>
                            ) : (
                              <label key={name} className="text-[10px] text-dim">
                                <span className="block truncate" title={name}>{name}</span>
                                <Input type="number" min={spec?.min} max={spec?.max}
                                  required={!isNullableStrategyParam(spec)}
                                  step={spec?.type === "int" ? 1 : "any"}
                                  value={form.source_params?.[name] ?? spec?.default ?? ""}
                                  onChange={(e) => set("source_params", {
                                    ...form.source_params,
                                    [name]: strategyParamInputValue(e.target.value, spec),
                                  })}
                                  className="mt-1 bg-bg-2 border-line h-8 text-[10px]" />
                              </label>
                            )
                          ))}
                        </div>
                      </div>
                    </div>
                  )}
                </>
              )}
              <label className="block text-[11px] text-dim">
                Deployment name
                <Input value={form.name} onChange={(e) => set("name", e.target.value)}
                  placeholder={form.source_id ? `${form.source_id} deployment` : "name shown on the card"}
                  className="mt-1 bg-bg-2 border-line h-8" />
              </label>
              {form.source_type === "backtest_run" && form.source_id && !runSourceReady && (
                <div className="text-[11px] text-warning" data-testid="wizard-source-detail-status">
                  {runSource?.id === form.source_id && runSource?.status === "error" ? (
                    <>
                      Could not load this run's execution policy: {runSource.error}
                      <button type="button" className="ml-2 underline" onClick={() => setSourceReload(n => n + 1)}>Retry</button>
                    </>
                  ) : "Loading this run's complete execution policy…"}
                </div>
              )}
              {readinessBusy && <div className="text-dimmer text-[11px]">Checking validation evidence…</div>}
              {readiness && <ReadinessSummary readiness={readiness} />}
              {preflightBusy && <div className="text-dimmer text-[11px]">Checking data realism…</div>}
              {preflight && <PreflightSummary preflight={preflight} />}
              {form.source_type !== "strategy" && selectedSourceConfig && selectedSourceConfig.execution == null && (
                <div className="text-[10px] text-dimmer">
                  This preset carries no execution policy (older preset or spot-only run) — review step 2 manually.
                </div>
              )}
              {form.source_type === "strategy" && libraryStrategy && (
                <div className="text-[10px] text-warning">
                  A direct library deployment has no backtest execution policy. Review every option, exit, cost and risk setting in the next steps; your selections are frozen into the deployment snapshot.
                </div>
              )}
            </>
          )}

          {step === 2 && (
            <>
              <div className="grid grid-cols-3 gap-2">
                <label className="block text-[11px] text-dim">
                  Mode
                  <select value={form.mode} onChange={(e) => set("mode", e.target.value)}
                    className="mt-1 h-8 w-full rounded-md border border-input bg-bg-2 px-2 text-xs" data-testid="wizard-mode-select">
                    <option value="paper">Paper — auto-trade every clean signal</option>
                    <option value="signal_only">Signal only — journal, no trades</option>
                  </select>
                </label>
                <label className="block text-[11px] text-dim">
                  Moneyness
                  <select value={form.option_moneyness} onChange={(e) => set("option_moneyness", e.target.value)}
                    className="mt-1 h-8 w-full rounded-md border border-input bg-bg-2 px-2 text-xs">
                    {MONEYNESS.map((m) => <option key={m} value={m}>{m.toUpperCase()}</option>)}
                  </select>
                </label>
                <label className="block text-[11px] text-dim">
                  Sizing
                  <div className="mt-1 h-8 flex items-center overflow-hidden text-ellipsis whitespace-nowrap rounded-md border border-line bg-bg-2 px-2 text-[11px] text-dim"
                    title="Lots replay the source run's sizing policy; the capital shown is the backtest notional used for comparability. To make lots explicit or cap real exposure, use the Paper account panel below. Lot size comes from the option contract.">
                    {sizingSummary}
                  </div>
                </label>
              </div>
              {form.source_type !== "strategy" && form.source_id && !execSizing && (
                <div className="mt-1 text-[10px] leading-snug text-dimmer">
                  Fixed {form.default_lots} lot(s) — this source predates sizing-policy capture; re-save the preset
                  (or deploy from the backtest run) to inherit premium-at-risk sizing.
                </div>
              )}
              {(form.trade_window_start || form.trade_window_end) && (
                <div className="text-[11px] text-dim" data-testid="wizard-source-entry-window">
                  Saved entry window: {form.trade_window_start || "09:25"}–{form.trade_window_end || "14:50"} IST.
                </div>
              )}

              <div>
                <div className="text-[11px] text-dim mb-1">DTE filter (days to expiry — none selected = all)</div>
                <div className="flex flex-wrap items-center gap-1">
                  <button type="button" onClick={() => set("dte_filter", [])}
                    className={`px-2 py-1 rounded text-[11px] font-mono border ${form.dte_filter.length === 0 ? "bg-info text-bg-0 border-info" : "bg-bg-2 text-dim border-line hover:text-foreground"}`}>
                    ALL
                  </button>
                  {[...new Set([...DTE_VALUES, ...form.dte_filter])].sort((a, b) => a - b).map((d) => {
                    const sel = form.dte_filter.includes(d);
                    return (
                      <button key={d} type="button"
                        onClick={() => {
                          const cur = new Set(form.dte_filter);
                          if (cur.has(d)) cur.delete(d); else cur.add(d);
                          set("dte_filter", [...cur].sort((a, b) => a - b));
                        }}
                        className={`px-2 py-1 rounded text-[11px] font-mono border ${sel ? "bg-info text-bg-0 border-info" : "bg-bg-2 text-dim border-line hover:text-foreground"}`}>
                        {d}
                      </button>
                    );
                  })}
                </div>
              </div>

              {form.mode === "paper" && (
                <div className="rounded-md border border-emerald-500/30 bg-emerald-500/5 p-2 space-y-2">
                  <label className="text-[11px] text-dim flex items-center gap-2">
                    <input type="checkbox" checked={Boolean(form.auto_paper)}
                      onChange={(e) => set("auto_paper", e.target.checked)} className="h-4 w-4 rounded border-line" />
                    <span><b>Auto paper trade on every clean signal</b> — entry at live option premium</span>
                  </label>
                  {form.auto_paper && (
                    <>
                      <div className="flex items-center gap-2">
                        <span className="text-[11px] text-dim">Fallback exit unit</span>
                        <div className="flex rounded-md border border-line overflow-hidden">
                          {["pts", "pct"].map((u) => (
                            <button key={u} type="button" onClick={() => set("auto_paper_unit", u)}
                              className={`px-2 py-1 text-[11px] font-mono ${form.auto_paper_unit === u ? "bg-info text-bg-0" : "bg-bg-2 text-dim hover:text-foreground"}`}>
                              {u === "pts" ? "₹ points" : "Percent"}
                            </button>
                          ))}
                        </div>
                        <span className="text-[10px] text-dimmer">used only when the strategy gives no exit hints</span>
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <label className="text-[11px] text-dim">
                          Target {targetUnit === "pts" ? "(pts of premium)" : "(% of premium)"}
                          <Input type="number" min="0" step={targetUnit === "pts" ? "0.5" : "5"}
                            value={targetUnit === "pts" ? form.auto_paper_target_pts : form.auto_paper_target_pct}
                            onChange={(e) => set(targetUnit === "pts" ? "auto_paper_target_pts" : "auto_paper_target_pct", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8" placeholder="strategy hint" />
                        </label>
                        <label className="text-[11px] text-dim">
                          Stop {stopUnit === "pts" ? "(pts of premium)" : "(% of premium)"}
                          <Input type="number" min="0" step={stopUnit === "pts" ? "0.5" : "5"}
                            value={stopUnit === "pts" ? form.auto_paper_stop_pts : form.auto_paper_stop_pct}
                            onChange={(e) => set(stopUnit === "pts" ? "auto_paper_stop_pts" : "auto_paper_stop_pct", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8" placeholder="strategy hint" />
                        </label>
                      </div>
                    </>
                  )}
                  <div className="text-[10px] text-dimmer leading-snug">
                    The strategy's own exits always win: spot-point levels are mirrored automatically (option closes
                    when the index hits the level), premium-% hints apply directly. No live premium → no trade, reason journaled.
                  </div>
                </div>
              )}

              {form.mode === "paper" && (
                <div className="rounded-md border border-violet-500/30 bg-violet-500/5 p-2 space-y-2" data-testid="wizard-capital">
                  <div className="text-[11px] text-dim">
                    <b>Paper account</b> — size like a real demat account (both optional)
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <label className="text-[11px] text-dim">
                      Lots / signal (override)
                      <Input type="number" min="1" max="100" step="1" value={form.lots_override}
                        onChange={(e) => set("lots_override", e.target.value)}
                        className="mt-1 bg-bg-2 border-line h-8" placeholder="preset sizing"
                        data-testid="wizard-lots-override" />
                    </label>
                    <label className="text-[11px] text-dim">
                      Capital (₹)
                      <Input type="number" min="0" step="10000" value={form.capital_amount}
                        onChange={(e) => set("capital_amount", e.target.value)}
                        className="mt-1 bg-bg-2 border-line h-8" placeholder="unconstrained"
                        data-testid="wizard-capital-amount" />
                    </label>
                    <label className="text-[11px] text-dim">
                      Capital basis
                      <select value={form.capital_basis} onChange={(e) => set("capital_basis", e.target.value)}
                        disabled={form.capital_amount === ""}
                        className="mt-1 h-8 w-full rounded-md border border-input bg-bg-2 px-2 text-xs disabled:opacity-50"
                        data-testid="wizard-capital-basis">
                        <option value="fixed">Fixed — never compounds; losses debit</option>
                        <option value="cumulative">Cumulative — capital + realized P&amp;L</option>
                      </select>
                    </label>
                  </div>
                  <div className="text-[10px] text-dimmer leading-snug">
                    With capital set, a signal whose premium outlay doesn't fit the remaining capital is <b>skipped and
                    journaled</b> (reason in the Signals Ledger), so required capital can never exceed the account.
                    Lots override replaces the preset's sizing replay (same as the Paper page caps editor). Empty = unchanged behavior.
                  </div>
                </div>
              )}

              {form.mode === "paper" && (
                <div className="rounded-md border border-sky-500/30 bg-sky-500/5 p-2 space-y-2" data-testid="wizard-friction">
                  <label className="text-[11px] text-dim flex items-center gap-2">
                    <input type="checkbox" checked={Boolean(form.friction_enabled)}
                      onChange={(e) => set("friction_enabled", e.target.checked)} className="h-4 w-4 rounded border-line"
                      data-testid="wizard-friction-toggle" />
                    <span><b>Price paper fills like the backtest</b> — slippage{form.friction_costs_enabled ? " + charges/spread" : ""} so forward P&amp;L isn't overstated</span>
                  </label>
                  {form.friction_enabled ? (
                    <>
                      <div className="grid grid-cols-3 gap-2">
                        <label className="text-[11px] text-dim">Slippage ATM (pts)
                          <Input type="number" min="0" step="0.5" value={form.friction_slip_atm}
                            onChange={(e) => set("friction_slip_atm", e.target.value)} className="mt-1 bg-bg-2 border-line h-8" />
                        </label>
                        <label className="text-[11px] text-dim">OTM1 (pts)
                          <Input type="number" min="0" step="0.5" value={form.friction_slip_otm1}
                            onChange={(e) => set("friction_slip_otm1", e.target.value)} className="mt-1 bg-bg-2 border-line h-8" />
                        </label>
                        <label className="text-[11px] text-dim">OTM2+ (pts)
                          <Input type="number" min="0" step="0.5" value={form.friction_slip_otm2}
                            onChange={(e) => set("friction_slip_otm2", e.target.value)} className="mt-1 bg-bg-2 border-line h-8" />
                        </label>
                        <label className="text-[11px] text-dim">ITM1 (pts)
                          <Input type="number" min="0" step="0.5" value={form.friction_slip_itm1 ?? form.friction_slip_otm1}
                            onChange={(e) => set("friction_slip_itm1", e.target.value)} className="mt-1 bg-bg-2 border-line h-8" />
                        </label>
                        <label className="text-[11px] text-dim">ITM2+ (pts)
                          <Input type="number" min="0" step="0.5" value={form.friction_slip_itm2 ?? form.friction_slip_otm2}
                            onChange={(e) => set("friction_slip_itm2", e.target.value)} className="mt-1 bg-bg-2 border-line h-8" />
                        </label>
                      </div>
                      <label className="text-[11px] text-dim flex items-center gap-2">
                        <input type="checkbox" checked={Boolean(form.friction_costs_enabled)}
                          onChange={(e) => set("friction_costs_enabled", e.target.checked)} className="h-4 w-4 rounded border-line" />
                        <span>Include statutory charges + bid-ask spread (STT/GST/stamp + % spread)</span>
                      </label>
                      {form.friction_costs_enabled && (
                        <div className="grid grid-cols-2 gap-2">
                          <label className="text-[11px] text-dim">Brokerage per order (₹)
                            <Input type="number" min="0" step="1" value={form.friction_brokerage}
                              onChange={(e) => set("friction_brokerage", e.target.value)} className="mt-1 bg-bg-2 border-line h-8"
                              title="₹0 for Flattrade; ~20 for Zerodha/Upstox-style" />
                          </label>
                          <label className="text-[11px] text-dim">Bid-ask spread (% of premium, per side)
                            <Input type="number" min="0" step="0.5" value={form.friction_spread_pct}
                              onChange={(e) => set("friction_spread_pct", e.target.value)} className="mt-1 bg-bg-2 border-line h-8" />
                          </label>
                          <label className="text-[11px] text-dim">Minimum spread (premium pts)
                            <Input type="number" min="0" step="0.05" value={form.friction_spread_min_pts ?? 0}
                              onChange={(e) => set("friction_spread_min_pts", e.target.value)} className="mt-1 bg-bg-2 border-line h-8" />
                          </label>
                        </div>
                      )}
                      <div className="text-[10px] text-dimmer leading-snug">
                        Prefilled from the saved source's execution policy. Stored statutory rates and expiry-tail settings are retained.
                        The paper journal records gross and net results so you can see the drag.
                      </div>
                    </>
                  ) : (
                    <div className="text-[10px] text-warning leading-snug">
                      Fills booked gross (no slippage/charges) — forward P&amp;L will look better than your backtest. Recommended ON.
                    </div>
                  )}
                </div>
              )}
            </>
          )}

          {step === 3 && (
            <>
              <div className="grid grid-cols-3 gap-2">
                <label className="text-[11px] text-dim">
                  Max consecutive losses
                  <Input type="number" min="0" value={form.max_consecutive_losses}
                    onChange={(e) => set("max_consecutive_losses", e.target.value)}
                    className="mt-1 bg-bg-2 border-line h-8" placeholder="off"
                    title="Auto-PAUSE the deployment after this many losing paper trades in a row" />
                </label>
                <label className="text-[11px] text-dim">
                  Daily loss cutoff (%)
                  <Input type="number" value={form.daily_loss_cutoff_pct}
                    onChange={(e) => set("daily_loss_cutoff_pct", e.target.value)}
                    className="mt-1 bg-bg-2 border-line h-8" placeholder="off"
                    title="Auto-PAUSE when today's realized paper P&L falls to/below this negative % of capital deployed today" />
                </label>
                <label className="text-[11px] text-dim">
                  Max open trades
                  <Input type="number" min="0" value={form.max_open_paper_trades}
                    onChange={(e) => set("max_open_paper_trades", e.target.value)}
                    className="mt-1 bg-bg-2 border-line h-8" placeholder="off"
                    title="Soft-block new signals while this many paper trades are open (self-clears)" />
                </label>
              </div>
              <label className="text-[11px] text-dim flex items-center gap-2">
                <input type="checkbox" checked={Boolean(form.allow_overnight)}
                  onChange={(e) => set("allow_overnight", e.target.checked)} className="h-4 w-4 rounded border-line" />
                <span>Allow overnight (skip the 15:00 IST auto-square-off for this deployment)</span>
              </label>

              {/* Exit / Risk Controls panel (Piece 2) */}
              <div className="rounded-md border border-violet-500/30 bg-violet-500/5 p-2 space-y-2" data-testid="wizard-exit-controls">
                <label className="text-[11px] text-dim flex items-center gap-2">
                  <input type="checkbox" checked={Boolean(form.exit_controls_enabled)}
                    onChange={(e) => set("exit_controls_enabled", e.target.checked)}
                    className="h-4 w-4 rounded border-line" data-testid="exit-controls-enabled" />
                  <span><b>Exit / Risk controls</b> — breakeven lock, trailing stop, and daily caps</span>
                </label>
                {form.exit_controls_enabled && (
                  <>
                    {(form.risk_use_breakeven || form.risk_use_trailing) && (
                    <div className="flex items-center gap-2">
                      <span className="text-[11px] text-dim">Exit unit</span>
                      <div className="flex rounded-md border border-line overflow-hidden">
                        {["pct", "pts"].map((u) => (
                          <button key={u} type="button" onClick={() => set("exit_controls_unit", u)}
                            className={`px-2 py-1 text-[11px] font-mono ${form.exit_controls_unit === u ? "bg-info text-bg-0" : "bg-bg-2 text-dim hover:text-foreground"}`}
                            data-testid="exit-controls-unit">
                            {u === "pts" ? "₹ points" : "fraction"}
                          </button>
                        ))}
                      </div>
                      <span className="text-[10px] text-dimmer">
                        {form.exit_controls_unit === "pct"
                          ? "pct = fraction of premium (0.25 = 25%); enter decimals e.g. 0.25, 0.40"
                          : "pts = absolute premium points (e.g. 10 pts); enter whole or half points"}
                      </span>
                    </div>
                    )}

                    <div className="space-y-1">
                      <label className="text-[10px] uppercase tracking-wider text-dimmer flex items-center gap-2">
                        <input type="checkbox" checked={Boolean(form.risk_use_breakeven)}
                          onChange={(e) => set("risk_use_breakeven", e.target.checked)}
                          className="h-3 w-3 rounded border-line" data-testid="risk-use-breakeven" />
                        Breakeven lock
                      </label>
                      {form.risk_use_breakeven && (
                      <div className="grid grid-cols-2 gap-2">
                        <label className="text-[11px] text-dim">
                          Breakeven trigger {form.exit_controls_unit === "pts" ? "(pts profit)" : "(fraction)"}
                          <Input type="number" min="0" step={form.exit_controls_unit === "pts" ? "0.5" : "0.05"}
                            value={form.breakeven_trigger}
                            onChange={(e) => set("breakeven_trigger", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8"
                            placeholder={form.exit_controls_unit === "pts" ? "off" : "0.30 = +30% arms breakeven"}
                            data-testid="breakeven-trigger"
                            title={form.exit_controls_unit === "pts" ? "Move stop to breakeven once trade profits by this many premium points" : "Move stop to breakeven once trade profits by this fraction (0.30 = +30%)"} />
                          {riskFieldErrors.breakeven_trigger && (
                            <div className="text-[10px] text-danger mt-0.5">{riskFieldErrors.breakeven_trigger}</div>
                          )}
                        </label>
                        <label className="text-[11px] text-dim">
                          Breakeven lock {form.exit_controls_unit === "pts" ? "(pts above entry)" : "(fraction)"}
                          <Input type="number" min="0" step={form.exit_controls_unit === "pts" ? "0.5" : "0.05"}
                            value={form.breakeven_lock}
                            onChange={(e) => set("breakeven_lock", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8"
                            placeholder={form.exit_controls_unit === "pts" ? "0 = exact entry" : "0.0 = lock at entry"}
                            data-testid="breakeven-lock"
                            title={form.exit_controls_unit === "pts" ? "Lock stop this many pts above entry (0 = exact breakeven)" : "Lock stop at this fraction above entry (0.0 = exact breakeven)"} />
                          {riskFieldErrors.breakeven_lock && (
                            <div className="text-[10px] text-danger mt-0.5">{riskFieldErrors.breakeven_lock}</div>
                          )}
                        </label>
                      </div>
                      )}
                    </div>

                    <div className="space-y-1">
                      <label className="text-[10px] uppercase tracking-wider text-dimmer flex items-center gap-2">
                        <input type="checkbox" checked={Boolean(form.risk_use_trailing)}
                          onChange={(e) => set("risk_use_trailing", e.target.checked)}
                          className="h-3 w-3 rounded border-line" data-testid="risk-use-trailing" />
                        Trailing stop
                      </label>
                      {form.risk_use_trailing && (
                      <div className="grid grid-cols-2 gap-2">
                        <label className="text-[11px] text-dim">
                          Activate at {form.exit_controls_unit === "pts" ? "(pts profit)" : "(fraction)"}
                          <Input type="number" min="0" step={form.exit_controls_unit === "pts" ? "0.5" : "0.05"}
                            value={form.trailing_activation}
                            onChange={(e) => set("trailing_activation", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8"
                            placeholder={form.exit_controls_unit === "pts" ? "off" : "0.40 = +40%"}
                            data-testid="trailing-activation"
                            title={form.exit_controls_unit === "pts" ? "Trailing stop kicks in once trade profits by this many premium points" : "Trailing stop kicks in once trade profits by this fraction (0.40 = +40%)"} />
                          {riskFieldErrors.trailing_activation && (
                            <div className="text-[10px] text-danger mt-0.5">{riskFieldErrors.trailing_activation}</div>
                          )}
                        </label>
                        <label className="text-[11px] text-dim">
                          Trail distance {form.exit_controls_unit === "pts" ? "(pts from peak)" : "(fraction)"}
                          <Input type="number" min="0" step={form.exit_controls_unit === "pts" ? "0.5" : "0.05"}
                            value={form.trailing_distance}
                            onChange={(e) => set("trailing_distance", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8"
                            placeholder={form.exit_controls_unit === "pts" ? "—" : "0.25 = give back 25% of peak"}
                            data-testid="trailing-distance"
                            title={form.exit_controls_unit === "pts" ? "Trail the peak profit by this many pts; exit when it retraces this far" : "Give back at most this fraction of peak profit before exiting (0.25 = 25%)"} />
                          {riskFieldErrors.trailing_distance && (
                            <div className="text-[10px] text-danger mt-0.5">{riskFieldErrors.trailing_distance}</div>
                          )}
                        </label>
                      </div>
                      )}
                    </div>

                    <div className="space-y-1">
                      <label className="text-[10px] uppercase tracking-wider text-dimmer flex items-center gap-2">
                        <input type="checkbox" checked={Boolean(form.risk_use_daily_caps)}
                          onChange={(e) => set("risk_use_daily_caps", e.target.checked)}
                          className="h-3 w-3 rounded border-line" data-testid="risk-use-daily-caps" />
                        Daily caps
                      </label>
                      {form.risk_use_daily_caps && (
                      <div className="grid grid-cols-3 gap-2">
                        <label className="text-[11px] text-dim">
                          Daily loss cap (₹)
                          <Input type="number" min="0" step="100"
                            value={form.daily_cap_loss}
                            onChange={(e) => set("daily_cap_loss", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8"
                            placeholder="off"
                            data-testid="daily-cap-loss"
                            title={!form.friction_costs_enabled ? "Requires costs enabled (step 2)" : "Block new signals once today's realized loss exceeds this ₹ amount"} />
                          {riskFieldErrors.daily_cap_loss && (
                            <div className="text-[10px] text-danger mt-0.5">{riskFieldErrors.daily_cap_loss}</div>
                          )}
                        </label>
                        <label className="text-[11px] text-dim">
                          Daily target (₹)
                          <Input type="number" min="0" step="100"
                            value={form.daily_cap_target}
                            onChange={(e) => set("daily_cap_target", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8"
                            placeholder="off"
                            data-testid="daily-cap-target"
                            title={!form.friction_costs_enabled ? "Requires costs enabled (step 2)" : "Block new signals once today's realized profit exceeds this ₹ amount"} />
                          {riskFieldErrors.daily_cap_target && (
                            <div className="text-[10px] text-danger mt-0.5">{riskFieldErrors.daily_cap_target}</div>
                          )}
                        </label>
                        <label className="text-[11px] text-dim">
                          Max trades / day
                          <Input type="number" min="0" step="1"
                            value={form.daily_cap_max_trades}
                            onChange={(e) => set("daily_cap_max_trades", e.target.value)}
                            className="mt-1 bg-bg-2 border-line h-8" placeholder="off"
                            data-testid="daily-cap-max-trades"
                            title="Block new signals once this many trades are taken today" />
                          {riskFieldErrors.daily_cap_max_trades && (
                            <div className="text-[10px] text-danger mt-0.5">{riskFieldErrors.daily_cap_max_trades}</div>
                          )}
                        </label>
                      </div>
                      )}
                    </div>

                    <div className="text-[10px] text-dimmer leading-snug">
                      Exit controls apply per option trade. <b>pct mode: enter fractions</b> (0.25 = 25% of premium;
                      the backend reads pct values as fractions, matching the Optimizer). pts mode: enter absolute
                      premium points. Daily ₹ caps require costs enabled in step 2 (the backend needs net P&L to
                      compare against ₹ thresholds). Disable this entire panel to deploy without exit controls.
                    </div>
                  </>
                )}
              </div>

              {/* ONE consolidated acknowledgement. The wizard previously showed a
                  quality-warning tick, and "no exit controls configured" is a
                  second thing worth an explicit nod — but two checkboxes for one
                  decision trains people to click both without reading. A single
                  list that CHANGES with the situation is harder to skim past. */}
              {acknowledgements.length > 0 && (
                <div className="rounded-md border border-amber-500/40 bg-amber-500/5 p-2 space-y-1"
                     data-testid="wizard-acknowledgements">
                  <div className="text-[11px] text-warning font-semibold">
                    Before you deploy — acknowledge {acknowledgements.length === 1 ? "this" : "these"}:
                  </div>
                  <ul className="text-[11px] text-warning list-disc pl-4">
                    {acknowledgements.map((a) => (
                      <li key={a.id} data-testid={`ack-item-${a.kind}`}>
                        <b>{a.title}</b>{a.detail ? ` — ${a.detail}` : ""}
                      </li>
                    ))}
                  </ul>
                  <label className="text-[11px] text-dim flex items-center gap-2 pt-1">
                    <input type="checkbox" checked={Boolean(form.acknowledged_warnings)}
                      onChange={(e) => set("acknowledged_warnings", e.target.checked)}
                      className="h-4 w-4 rounded border-line" data-testid="wizard-ack-checkbox" />
                    <span>I understand and want to deploy anyway</span>
                  </label>
                </div>
              )}

              {deployBlocked.length > 0 && (
                <div className="text-[11px] text-danger" data-testid="wizard-deploy-blockers">
                  {deployBlocked.join(" ")}
                </div>
              )}

              <div className="text-[10px] text-dimmer leading-snug">
                Summary: <b className="text-dim">{form.source_id || "?"}</b> on <b className="text-dim">{instrument || "?"}</b> ·
                {form.mode === "paper" ? " paper auto-trade" : " signal only"} · {String(form.option_moneyness).toUpperCase()} ·
                DTE {form.dte_filter.length ? form.dte_filter.join(",") : "all"} · {form.mode === "paper" && form.lots_override !== "" ? `${form.lots_override} lot(s) override` : sizingSummary}
                {form.mode === "paper" && form.capital_amount !== "" ? ` · capital ₹${fmtNum(Number(form.capital_amount), 0)} (${form.capital_basis})` : ""}.
                Evaluation runs every market minute (09:15–15:30 IST, signal window {form.trade_window_start || "09:25"}–{form.trade_window_end || "14:50"}); square-off 15:00 IST.
                Expiring index contracts stop trading at 15:30 IST on regular sessions.
              </div>
            </>
          )}
        </div>

        <div className="px-4 py-3 border-t border-line flex items-center gap-2">
          {step > 1 && (
            <Button size="sm" variant="ghost" className="h-8 text-xs" onClick={() => setStep(step - 1)}>
              <ChevronLeft className="w-3 h-3 mr-1" /> Back
            </Button>
          )}
          <div className="ml-auto flex items-center gap-2">
            <Button size="sm" variant="ghost" className="h-8 text-xs" onClick={onClose}>Cancel</Button>
            {step < 3 ? (
              <Button size="sm" className="h-8 text-xs bg-info text-bg-0 hover:bg-info/90" disabled={!canNext1}
                onClick={() => setStep(step + 1)} data-testid="wizard-next">
                Next <ChevronRight className="w-3 h-3 ml-1" />
              </Button>
            ) : (
              <Button size="sm" className="h-8 text-xs bg-emerald-500 text-bg-0 hover:bg-emerald-400 font-semibold"
                disabled={busy || !canCreate} onClick={create} data-testid="wizard-create">
                <Rocket className="w-3 h-3 mr-1" /> Deploy
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// Compact validation-evidence rows (honest-WFO + option-rupee) for step 1.
function ReadinessSummary({ readiness }) {
  const wfo = readiness.wfo;
  const oe = readiness.option_evidence;
  const wfoOk = wfo && wfo.efficiency != null && wfo.efficiency >= 0.7 && (wfo.consistency_pct ?? 0) >= 50;
  const oeOk = oe && oe.params_match && Number(oe.net_pnl_value || 0) > 0;
  const row = (ok, present, okText, weakText, missText) => (
    <div className={`flex items-start gap-2 text-[11px] ${!present ? "text-dimmer" : ok ? "text-emerald-400" : "text-warning"}`}>
      <span className={`mt-1.5 inline-block w-1.5 h-1.5 rounded-full shrink-0 ${!present ? "bg-zinc-600" : ok ? "bg-emerald-400" : "bg-amber-400"}`} />
      <span>{!present ? missText : ok ? okText : weakText}</span>
    </div>
  );
  return (
    <div className="rounded-md border border-line bg-bg-2 p-2 space-y-1" data-testid="readiness-badge">
      <div className="text-[10px] uppercase tracking-wider text-dimmer">Validation evidence (informational)</div>
      {row(wfoOk, Boolean(wfo),
        `Walk-forward: efficiency ${wfo?.efficiency}, ${wfo?.positive_windows}/${wfo?.windows} windows OOS-positive${wfo?.option_oos_net != null ? `, option OOS ${inr(wfo.option_oos_net)}` : ""}${wfo?.params_match ? "" : " (params differ)"}`,
        `Walk-forward found but weak: efficiency ${wfo?.efficiency}, ${wfo?.positive_windows}/${wfo?.windows} OOS-positive${wfo?.params_match ? "" : " (params differ)"}`,
        "No completed honest walk-forward for this strategy — run one in the Optimizer first.")}
      {row(oeOk, Boolean(oe),
        `Option rupee (${oe?.kind === "rerank" ? "re-rank" : "backtest"}): net ${inr(oe?.net_pnl_value)}, ${oe?.paired_trade_count} paired`,
        `Option rupee evidence ${oe?.params_match ? `is negative (${inr(oe?.net_pnl_value)})` : "exists but for different params"}`,
        "No option-rupee validation — run an Option re-rank or option backtest first.")}
      {readiness.n_trials ? (
        <div className="flex items-start gap-2 text-[11px] text-dimmer" data-testid="readiness-selection-bias">
          <span className="mt-1.5 inline-block w-1.5 h-1.5 rounded-full shrink-0 bg-zinc-600" />
          <span>Best of {readiness.n_trials} optimizer trials — the deploy gate computes a selection-bias-adjusted Sharpe (step 3 flags it if within luck).</span>
        </div>
      ) : null}
    </div>
  );
}

// Compact data-realism preflight for step 1 (GET /api/deployments/preflight):
// per-instrument warehouse coverage, upcoming option contracts, token state and
// known structural breaks. Informational only — never blocks deployment.
function PreflightSummary({ preflight }) {
  const checks = preflight.checks || [];
  const breaks = preflight.structural_breaks || [];
  const dot = (status) =>
    status === "verified" ? "bg-emerald-400"
      : status === "warning" ? "bg-amber-400"
      : status === "degraded" ? "bg-rose-400"
      : "bg-zinc-600";
  const text = (status) =>
    status === "verified" ? "text-emerald-400"
      : status === "warning" ? "text-warning"
      : status === "degraded" ? "text-rose-400"
      : "text-dimmer";
  return (
    <div className="rounded-md border border-line bg-bg-2 p-2 space-y-1" data-testid="preflight-summary">
      <div className="flex items-center gap-2">
        <span className={`inline-block w-1.5 h-1.5 rounded-full ${dot(preflight.status)}`} />
        <div className="text-[10px] uppercase tracking-wider text-dimmer">
          Data realism · {preflight.instrument} (informational)
        </div>
      </div>
      {checks.map((c) => (
        <div key={c.id} className={`flex items-start gap-2 text-[11px] ${text(c.status)}`} title={c.detail}>
          <span className={`mt-1.5 inline-block w-1.5 h-1.5 rounded-full shrink-0 ${dot(c.status)}`} />
          <span><span className="text-dim">{c.label}:</span> {c.detail}</span>
        </div>
      ))}
      {breaks.map((b) => (
        <div key={b.id} className={`flex items-start gap-2 text-[11px] ${text(b.status)}`} title={b.detail}>
          <span className={`mt-1.5 inline-block w-1.5 h-1.5 rounded-full shrink-0 ${dot(b.status)}`} />
          <span><span className="text-dim">{b.label}:</span> {b.detail}</span>
        </div>
      ))}
    </div>
  );
}

// ATM±3 live option-chain snapshot for the Deployments page. Scaffolds strikes
// from the existing option-universe route (nearest expiry, ATM-centered band)
// and fills CE/PE LTPs from the read-only WS stream (/upstox/stream/ticks/latest).
// Informational; auto-refreshes ≤30s. No new backend route.
function OptionChainSnapshot({ underlyings }) {
  const list = underlyings && underlyings.length ? underlyings : ["NIFTY", "BANKNIFTY", "SENSEX"];
  const [universe, setUniverse] = useState(null);
  const [priceMap, setPriceMap] = useState({});
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(true);

  const csv = list.join(",");
  const load = useCallback(async () => {
    try {
      const [u, t] = await Promise.all([
        api.upstoxOptionStreamUniverse({ underlyings: csv, radius: 3 }).catch(() => null),
        api.latestUpstoxTicks(500).catch(() => null),
      ]);
      setUniverse(u);
      const pm = {};
      for (const tick of (t?.items || [])) {
        if (tick.instrument_key != null) pm[tick.instrument_key] = tick.last_price;
      }
      setPriceMap(pm);
    } finally {
      setLoading(false);
    }
  }, [csv]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const id = window.setInterval(load, 30000);
    return () => window.clearInterval(id);
  }, [load]);

  const details = (universe?.underlyings || []).filter((d) => (d.contracts || []).length > 0);

  return (
    <div className="rounded-lg border border-line bg-bg-1" data-testid="option-chain-panel">
      <div className="px-3 py-2 border-b border-line flex items-center gap-2">
        <Layers className="w-4 h-4 text-info" />
        <div className="text-xs font-semibold uppercase tracking-wider text-dim">Option Chain · ATM±3</div>
        <span className="text-[11px] text-dimmer">Last trades from the read-only stream</span>
        <div className="ml-auto flex items-center gap-1.5">
          <Button variant="ghost" size="sm" onClick={load} className="h-6 text-[11px]" data-testid="option-chain-refresh">
            <RefreshCw className="w-3 h-3 mr-1" /> Refresh
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setOpen((v) => !v)} className="h-6 text-[11px]" data-testid="option-chain-toggle">
            {open ? "Hide" : "Show"}
          </Button>
        </div>
      </div>
      {open && (
        <div className="p-3">
          {loading ? (
            <div className="text-[11px] text-dimmer">Loading chain…</div>
          ) : details.length === 0 ? (
            <div className="text-[11px] text-dimmer">
              No live option chain available. Needs current option_contracts for the nearest expiry and a connected Upstox stream — start the option stream on the Data Warehouse, or check preflight.
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-3">
              {details.map((d) => <ChainTable key={d.underlying} detail={d} priceMap={priceMap} />)}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ChainTable({ detail, priceMap }) {
  // Group the ATM band by strike → { ce, pe } contracts.
  const byStrike = new Map();
  for (const c of (detail.contracts || [])) {
    const k = c.strike;
    if (!byStrike.has(k)) byStrike.set(k, {});
    byStrike.get(k)[String(c.side || "").toUpperCase() === "PE" ? "pe" : "ce"] = c;
  }
  const strikes = [...byStrike.keys()].sort((a, b) => a - b);
  const atm = detail.atm;
  const settlement = settlementFor(detail.settlement, detail.underlying, detail.expiry_date);
  const px = (c) => (c && priceMap[c.instrument_key] != null ? fmtNum(priceMap[c.instrument_key]) : "—");
  return (
    <div className="rounded-md border border-line bg-bg-2 overflow-hidden" data-testid="option-chain-table">
      <div className="px-2 py-1.5 border-b border-line flex flex-wrap items-baseline gap-2 text-[11px]">
        <span className="text-xs font-semibold">{detail.underlying}</span>
        <span className="text-[11px] font-mono text-dimmer">spot {detail.spot_price != null ? fmtNum(detail.spot_price) : "—"}</span>
        <span className="text-[10px] text-dimmer ml-auto">exp {detail.expiry_date || "—"}</span>
        <SettlementQuote value={settlement} />
      </div>
      <table className="w-full text-[11px]">
        <thead className="text-dimmer">
          <tr>
            <th className="p-1 text-right font-medium">CE LTP</th>
            <th className="p-1 text-center font-medium">Strike</th>
            <th className="p-1 text-left font-medium">PE LTP</th>
          </tr>
        </thead>
        <tbody>
          {strikes.map((k) => {
            const row = byStrike.get(k);
            const isAtm = atm != null && Number(k) === Number(atm);
            return (
              <tr key={k} className={`border-t border-line ${isAtm ? "bg-info/10" : ""}`} data-testid="option-chain-row">
                <td className="p-1 text-right font-mono text-emerald-300">{px(row.ce)}
                  <LegSettlement settlement={settlement} value={row.ce?.settlement_value} /></td>
                <td className={`p-1 text-center font-mono ${isAtm ? "text-info font-semibold" : "text-dim"}`}>{fmtNum(k, 0)}{isAtm ? " ·ATM" : ""}</td>
                <td className="p-1 text-left font-mono text-rose-300">{px(row.pe)}
                  <LegSettlement settlement={settlement} value={row.pe?.settlement_value} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
