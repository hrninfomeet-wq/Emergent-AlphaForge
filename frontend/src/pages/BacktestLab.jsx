import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { fmtInt, fmtNum, fmtPct, fmtPnL, colorPnL, tsToDateTime, tsToIstDate } from "@/lib/fmt";
import { exportBacktestConfig, exportBacktestResult, exportTradesCsv } from "@/lib/exports";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Slider } from "@/components/ui/slider";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Skeleton } from "@/components/ui/skeleton";
import { MetricCard } from "@/components/MetricCard";
import { RegimeBadge } from "@/components/RegimeBadge";
import { SignificanceBadge } from "@/components/SignificanceBadge";
import { PerformanceOverview } from "@/components/backtest/PerformanceOverview";
import { BacktestChart } from "@/components/backtest/BacktestChart";
import { TrustScorecard } from "@/components/TrustScorecard";
import { useMaximize, MaximizeButton } from "@/components/MaximizeButton";
import { useInteractiveColumns } from "@/components/common/useInteractiveColumns";
import { ResetLayoutButton } from "@/components/common/ResetLayoutButton";
import { buildPerformanceSeries, displayTrades, isPremiumNative, joinOptionLegs, resultKpis } from "@/lib/backtestMetrics";
import { NumberSliderInput } from "@/components/NumberSliderInput";
import BacktestRunJournal from "@/components/BacktestRunJournal";
import ResearchComparison from "@/components/backtest/ResearchComparison";
import OptionSignalReplay from "@/components/backtest/OptionSignalReplay";
import { Play, Save, Filter, ChevronDown, ChevronRight, ChevronsUpDown, ArrowUp, ArrowDown, Download, FileJson, FileText, FolderOpen, ShieldCheck, Loader2, AlertTriangle, HelpCircle, Rocket } from "lucide-react";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { dateToMs, msToDate } from "@/lib/time";

const INSTRUMENTS = ["NIFTY", "BANKNIFTY", "SENSEX"];
const OPTION_MONEYNESS = ["atm", "otm1", "otm2", "otm3", "itm1", "itm2"];
const DTE_VALUES = [0, 1, 2, 3, 4, 5, 6];

// Canonical (sorted-key) JSON of a pretrade-filters object, for matching a saved
// run's stored filters back to a named profile so loading a run restores the
// profile that produced it (the run stores resolved filters, not the profile name).
const canonFilters = (o) => JSON.stringify(Object.fromEntries(Object.entries(o || {}).sort()));

// Auto run-name = descriptive (strategy · instrument) + a timestamp, so a forgotten
// default never collides and runs are identifiable in the journal / Load-past-run list.
const runNameStamp = () => {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};
const autoRunName = (cfg) => `${cfg.strategy_id} · ${cfg.instrument} · ${runNameStamp()}`;

// DTE filter is a multi-select array of ints (empty = all). Older runs stored
// a single token ("dte2", "2") or null/"all" — normalize every shape here so
// cloning an old run still works.
const parseDteFilter = (value) => {
  if (value == null || value === "all") return [];
  const toInt = (v) => {
    const s = String(v).trim().toLowerCase().replace(/^dte/, "");
    const n = parseInt(s, 10);
    return Number.isFinite(n) && n >= 0 ? n : null;
  };
  const arr = Array.isArray(value) ? value : [value];
  return [...new Set(arr.map(toInt).filter((n) => n !== null))].sort((a, b) => a - b);
};

// Split a loaded run/preset's stored params into the indicator-period catalog
// keys (ema_fast, rsi_length, ...) vs everything else, so a preset produced by
// "optimize indicator periods" restores those overrides into the dedicated
// indicatorParams state instead of leaking into per-strategy config.params.
// A key only counts as an indicator-period override if the target strategy's
// OWN schema doesn't also declare it — mirrors the backend's precedence rule
// (optimizer._build_param_space: "strategy already exposes it — respect its
// bounds"), so a strategy that happens to define e.g. its own rsi_length keeps
// it as a normal strategy param instead of being misfiled here.
const splitIndicatorParams = (params, catalog, schema) => {
  const cat = catalog || {};
  const schemaKeys = schema ? new Set(Object.keys(schema)) : null;
  const indicator = {};
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (schemaKeys && schemaKeys.has(k)) continue;
      if (Object.prototype.hasOwnProperty.call(cat, k)) indicator[k] = v;
    }
  }
  return indicator;
};

// Persist the last viewed run id so the results survive tab navigation /
// unmount. We store only the id (not the heavy result payload) and re-hydrate
// from the backtest_runs API on mount.
const LAST_RUN_KEY = "alphaforge.backtest.lastRunId";

export default function BacktestLab() {
  const navigate = useNavigate();
  const [strategies, setStrategies] = useState([]);
  // Global indicator-period catalog (ema_fast, rsi_length, ...), sourced from
  // GET /strategies (single source of truth — backend/app/optimizer.py
  // INDICATOR_PARAM_CATALOG). Strategy-agnostic, so kept separate from
  // config.params (see indicatorParams below).
  const [indicatorCatalog, setIndicatorCatalog] = useState({});
  // Indicator-period overrides the user has touched (or that were carried by a
  // loaded preset/past run). Only holds keys that differ from — or are being
  // edited toward differing from — the catalog default; NOT reset when the
  // strategy changes (unlike config.params), since these params are
  // strategy-agnostic (shared across all strategies via merged_params()).
  const [indicatorParams, setIndicatorParams] = useState({});
  const [profiles, setProfiles] = useState([]);
  const [pastRuns, setPastRuns] = useState([]);
  const [presets, setPresets] = useState([]);
  const [config, setConfig] = useState({
    instrument: "NIFTY",
    mode: "SCALP",
    strategy_id: "confluence_scalper",
    timeframe: "1m",
    params: {},
    costs_enabled: true,
    walkforward: true,
    train_pct: 0.6,
    n_folds: 3,
    pretrade_profile: "Balanced",
    name: "Untitled Run",
    start_date: "",  // YYYY-MM-DD (IST)
    end_date: "",
    trade_window_start: "09:25",
    trade_window_end: "14:50",
    // ON by default: rupee-honest paired-option results are the primary
    // workflow; flip off for spot-only research.
    option_backtest_enabled: true,
    option_expiry_mode: "auto",
    option_expiry_date: "",
    // ATM default: matches the warehouse's auto-maintained scope (Data Hygiene
    // keeps ATM CE/PE current) and the deployment default.
    option_moneyness: "atm",
    option_lots: 1,
    option_auto_fetch: true,
    option_exit_mode: "spot_exit",
    option_target_pts: "",
    option_stop_pts: "",
    option_target_pct: "",
    option_stop_pct: "",
    option_sl_tp_unit: "pts",
    // Multi-select DTE: array of ints (0..6). Empty = all weekly-expiry sessions.
    option_dte_filter: [],
    // Rupee cost model (opt-in). Flattrade brokerage = 0 by default.
    option_costs_enabled: false,
    option_brokerage_per_order: 0,
    option_spread_pct: 1.0,
    option_spread_min_pts: 0,
    // Position sizing + capital (opt-in). Lot size always from contract.
    option_sizing_enabled: false,
    option_sizing_mode: "premium_at_risk",
    option_capital: 200000,
    option_risk_per_trade_pct: 1.0,
    option_fixed_lots: 1,
    option_max_lots: 10,
    option_assumed_stop_pct: 50,
    // Exit / risk overlay (Piece 2 on the Backtest page). Off by default =>
    // buildPayload/buildExecution* emit no new keys => byte-identical. Fractions
    // for pct (0.25 = 25%), matching the deploy wizard + optimizer overlay panels.
    exit_controls_enabled: false,
    exit_controls_unit: "pct",
    breakeven_trigger: "",
    breakeven_lock: "",
    trailing_activation: "",
    trailing_distance: "",
    daily_cap_loss: "",
    daily_cap_target: "",
    daily_cap_max_trades: "",
  });
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState(null);
  const [progress, setProgress] = useState(0);
  const [paramsOpen, setParamsOpen] = useState(true);
  const [showFiltersOpen, setShowFiltersOpen] = useState(false);

  // When a preset or past run is loaded it sets BOTH the strategy and its
  // params. But changing the strategy triggers the "reset params to defaults"
  // effect below, which would clobber those loaded params. We stash the
  // intended params here keyed by strategy id; the reset effect consumes them
  // instead of applying defaults for that one transition.
  const pendingParamsRef = useRef(null);
  // True once the user types their own run name (or a preset/past-run load set one),
  // so the auto-name regenerator leaves it alone. Reset after each completed run.
  const nameTouchedRef = useRef(false);

  const refreshRuns = () => api.listBacktestRuns(50).then((d) => setPastRuns(d.items || []));
  const refreshPresets = () => api.listPresets().then((d) => setPresets(d.items || []));

  const [searchParams, setSearchParams] = useSearchParams();

  useEffect(() => {
    api.listStrategies().then((d) => {
      setStrategies(d.items || []);
      setIndicatorCatalog(d.indicator_param_catalog || {});
    });
    api.listProfiles().then((d) => setProfiles(d.items || []));
    refreshRuns();
    refreshPresets();
    // Re-hydrate the last viewed result so switching tabs and returning does
    // not blank the results panel. Deep-link (?run=) takes precedence and is
    // handled in the effect below, so skip rehydration when one is present.
    const sp = new URLSearchParams(window.location.search);
    if (!sp.get("run") && !sp.get("preset")) {
      const lastId = (() => { try { return localStorage.getItem(LAST_RUN_KEY); } catch { return null; } })();
      if (lastId) {
        api.getBacktestRun(lastId)
          .then((r) => setResult(r))
          .catch(() => { try { localStorage.removeItem(LAST_RUN_KEY); } catch { /* ignore */ } });
      }
    }
  }, []);

  // Persist the id of whatever result is currently shown so it can be restored
  // on remount. Storing only the id keeps localStorage small.
  useEffect(() => {
    try {
      if (result?.id) localStorage.setItem(LAST_RUN_KEY, result.id);
    } catch { /* ignore quota / privacy-mode errors */ }
  }, [result?.id]);

  // Deep-link: ?run=<id> auto-loads that run, ?preset=<name> applies preset,
  // ?strategy=<id> just selects the strategy (the authoring wizard's "Backtest now").
  useEffect(() => {
    const runId = searchParams.get("run");
    const presetName = searchParams.get("preset");
    const strategyId = searchParams.get("strategy");
    if (runId) {
      loadPastRun(runId);
      setSearchParams({}, { replace: true });
    } else if (presetName) {
      applyPreset(presetName);
      setSearchParams({}, { replace: true });
    } else if (strategyId) {
      setConfig((c) => ({ ...c, strategy_id: strategyId }));
      setSearchParams({}, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams.get("run"), searchParams.get("preset"), searchParams.get("strategy")]);

  // Auto-fill the Run name with a fresh descriptive+timestamp default whenever the
  // strategy / instrument changes (and on mount) — unless the user typed their own
  // or a preset/past-run load set one. Stops a forgotten default from saving many
  // runs to the journal under one name.
  useEffect(() => {
    if (nameTouchedRef.current) return;
    setConfig((c) => ({ ...c, name: autoRunName(c) }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.strategy_id, config.instrument]);

  const applyPreset = async (name) => {
    try {
      const list = presets.length ? presets : (await api.listPresets()).items;
      const p = list.find((x) => x.name === name);
      if (!p) { toast.error(`Preset "${name}" not found`); return; }
      const cfg = p.config || {};
      const targetStrategy = cfg.strategy_id || config.strategy_id;
      if (cfg.params) {
        pendingParamsRef.current = { strategy_id: targetStrategy, params: { ...cfg.params } };
        const targetSchema = strategies.find((s) => s.id === targetStrategy)?.parameter_schema;
        const carriedIndicator = splitIndicatorParams(cfg.params, indicatorCatalog, targetSchema);
        if (Object.keys(carriedIndicator).length > 0) {
          setIndicatorParams((p) => ({ ...p, ...carriedIndicator }));
        }
      }
      // Execution policy travels with the preset: re-apply the option context
      // the result was validated under (moneyness, DTE, exit mode, levels,
      // costs) so a re-test runs under the same terms it was optimized under.
      nameTouchedRef.current = true; // applying a named preset sets an explicit name
      const ex = cfg.execution || null;
      const exFields = ex ? {
        option_backtest_enabled: true,
        option_moneyness: ex.moneyness || "atm",
        option_dte_filter: parseDteFilter(ex.dte_filter),
        option_lots: ex.lots || 1,
        option_exit_mode: ex.exit_mode || "spot_exit",
        option_sl_tp_unit: (ex.option_target_pts != null || ex.option_stop_pts != null) ? "pts" : "pct",
        option_target_pts: ex.option_target_pts ?? "",
        option_stop_pts: ex.option_stop_pts ?? "",
        option_target_pct: ex.option_target_pct ?? "",
        option_stop_pct: ex.option_stop_pct ?? "",
        option_costs_enabled: Boolean(ex.cost_config?.enabled),
        ...(ex.cost_config?.enabled ? {
          option_brokerage_per_order: ex.cost_config.brokerage_per_order ?? 0,
          option_spread_pct: ex.cost_config.spread_pct_of_premium ?? 1.0,
        } : {}),
        // Restore the ENTRY WINDOW the preset was validated under. This page now
        // defaults to the same live-effective 09:25-14:50 the optimizer scores
        // (backend app/entry_window.py), but a preset may have been validated
        // under a DIFFERENT explicit window, so it still has to travel with it —
        // replaying a preset under a wider window than it was scored on was
        // measured at a 5.4% net difference on one winner.
        ...(ex.trade_window_start ? { trade_window_start: ex.trade_window_start } : {}),
        ...(ex.trade_window_end ? { trade_window_end: ex.trade_window_end } : {}),
        // Exit/risk overlay travels with the preset -> prefill the panel (fractions,
        // no conversion). Same null-tolerant shape the deploy wizard reads.
        exit_controls_enabled: Boolean(ex.exit_controls?.enabled),
        exit_controls_unit: ex.exit_controls?.unit || "pct",
        breakeven_trigger: ex.exit_controls?.breakeven?.trigger ?? "",
        breakeven_lock: ex.exit_controls?.breakeven?.lock ?? "",
        trailing_activation: ex.exit_controls?.trailing?.activation ?? "",
        trailing_distance: ex.exit_controls?.trailing?.distance ?? "",
        daily_cap_loss: ex.daily_caps?.loss ?? "",
        daily_cap_target: ex.daily_caps?.target ?? "",
        daily_cap_max_trades: ex.daily_caps?.max_trades ?? "",
      } : {};
      setConfig((c) => ({
        ...c,
        instrument: cfg.instrument || c.instrument,
        mode: cfg.mode || c.mode,
        strategy_id: cfg.strategy_id || c.strategy_id,
        params: cfg.params ? { ...cfg.params } : c.params,
        name: name,
        ...exFields,
      }));
      toast.success(ex
        ? `Preset "${name}" applied with its execution policy (option pairing on). Click Run Backtest.`
        : `Preset "${name}" applied. Click Run Backtest to test it.`);
    } catch (e) {
      toast.error("Failed to apply preset");
    }
  };

  // Derive the preset `execution` block from the current Option Execution form,
  // matching execution_from_option_config on the backend so the saved preset
  // re-applies in the Lab and prefills the deploy wizard identically.
  const buildExecutionFromConfig = () => {
    if (!config.option_backtest_enabled) return null;
    const ex = {
      moneyness: config.option_moneyness || "atm",
      dte_filter: parseDteFilter(config.option_dte_filter),
      exit_mode: config.option_exit_mode || "spot_exit",
      lots: Math.max(1, Number(config.option_lots || 1)),
    };
    if (config.option_exit_mode === "option_levels") {
      if (config.option_sl_tp_unit === "pts") {
        if (config.option_target_pts !== "") ex.option_target_pts = Number(config.option_target_pts);
        if (config.option_stop_pts !== "") ex.option_stop_pts = Number(config.option_stop_pts);
      } else {
        if (config.option_target_pct !== "") ex.option_target_pct = Number(config.option_target_pct);
        if (config.option_stop_pct !== "") ex.option_stop_pct = Number(config.option_stop_pct);
      }
    }
    if (config.option_costs_enabled) {
      ex.cost_config = {
        enabled: true,
        brokerage_per_order: Number(config.option_brokerage_per_order || 0),
        spread_pct_of_premium: Number(config.option_spread_pct || 0),
      };
    }
    // Exit/risk overlay -> execution (same nested shape the deploy wizard reads).
    // exit_controls only under option_levels (premium trailing); daily_caps whenever
    // a cap is set, regardless of exit_mode (governor-vs-trail split).
    if (config.exit_controls_enabled && config.option_exit_mode === "option_levels") {
      ex.exit_controls = {
        enabled: true,
        unit: config.exit_controls_unit,
        breakeven: (config.breakeven_trigger !== "" || config.breakeven_lock !== "")
          ? {
              trigger: config.breakeven_trigger !== "" ? Number(config.breakeven_trigger) : null,
              lock: config.breakeven_lock !== "" ? Number(config.breakeven_lock) : null,
            }
          : null,
        trailing: (config.trailing_activation !== "" || config.trailing_distance !== "")
          ? {
              activation: config.trailing_activation !== "" ? Number(config.trailing_activation) : null,
              distance: config.trailing_distance !== "" ? Number(config.trailing_distance) : null,
            }
          : null,
      };
    }
    if (config.daily_cap_loss !== "" || config.daily_cap_target !== "" || config.daily_cap_max_trades !== "") {
      ex.daily_caps = {
        loss: config.daily_cap_loss !== "" ? Number(config.daily_cap_loss) : null,
        target: config.daily_cap_target !== "" ? Number(config.daily_cap_target) : null,
        max_trades: config.daily_cap_max_trades !== "" ? Math.max(0, parseInt(config.daily_cap_max_trades, 10) || 0) : null,
      };
    }
    return ex;
  };

  // Save the current Backtest Lab setup (params + option execution/exit policy)
  // as a named preset so it can be re-tested and deployed as-is.
  // Only send indicator-period keys that differ from the catalog default, so a
  // run with untouched indicator periods produces byte-identical params to
  // before this feature existed (nothing extra gets sent when nothing changed).
  const nonDefaultIndicatorParams = () => {
    const out = {};
    for (const [k, v] of Object.entries(indicatorParams)) {
      const def = indicatorCatalog[k]?.default;
      if (v !== undefined && v !== def) out[k] = v;
    }
    return out;
  };

  const saveAsPreset = async () => {
    const suggested = config.name && config.name !== "Untitled Run"
      ? config.name
      : `${config.strategy_id} ${new Date().toISOString().slice(0, 10)}`;
    const raw = window.prompt("Save current setup as a preset (name):", suggested);
    if (raw == null) return;
    const name = raw.trim();
    if (!name) { toast.error("Preset name cannot be empty."); return; }
    if (presets.some((p) => p.name === name) && !window.confirm(`Preset "${name}" already exists. Overwrite it?`)) return;
    const cfg = {
      strategy_id: config.strategy_id,
      instrument: config.instrument,
      mode: config.mode,
      params: { ...config.params, ...nonDefaultIndicatorParams() },
      source: "backtest",  // origin tag for the Saved Presets page grouping
    };
    const ex = buildExecutionFromConfig();
    if (ex) cfg.execution = ex;
    try {
      await api.savePreset(name, cfg);
      await refreshPresets();
      toast.success(`Saved preset "${name}"${ex ? " with execution policy" : ""}. Deploy it from Live Signals.`);
    } catch (e) {
      toast.error(`Save failed: ${e.response?.data?.detail || e.message}`);
    }
  };

  // Build the preset `execution` block from a LOADED RUN DOC (not the editable
  // form), so "Save as preset" on a result always reflects what produced the
  // displayed result. Same shape as buildExecutionFromConfig / the backend's
  // execution_from_option_config, so it re-applies in the Lab and prefills the
  // deploy wizard identically.
  const buildExecutionFromRun = (run) => {
    const ob = run?.config?.option_backtest;
    if (!ob?.enabled) return null;
    const ex = {
      moneyness: ob.moneyness || "atm",
      dte_filter: parseDteFilter(ob.dte_filter),
      exit_mode: ob.exit_mode || "spot_exit",
      lots: Math.max(1, Number(ob.lots || 1)),
    };
    // Parity with the backend's execution_from_option_config, which this block
    // claims to match. These three were silently dropped, so a preset saved from
    // a displayed run deployed at a DIFFERENT size and entry window than the run
    // that justified it. Omitted when absent, so "unset" stays distinguishable.
    if (run?.config?.trade_window_start) ex.trade_window_start = run.config.trade_window_start;
    if (run?.config?.trade_window_end) ex.trade_window_end = run.config.trade_window_end;
    // Sizing comes from the RESOLVED option envelope (`run.option_backtest`),
    // not from the request echo in `run.config.option_backtest`. The request
    // holds what was asked for; the resolved block holds what the sim actually
    // executed, and the optimizer rewrites it. Reading the request saved presets
    // that never matched the run they were saved from: an optimizer-sized run
    // that traded 100 lots produced a 5-lot preset, and one that traded 2 lots
    // produced a 5-lot preset. Deploy-from-run already reads the resolved block
    // (deployment_sizing_from_source), so this also makes the two buttons agree.
    const resolvedSizing = run?.option_backtest?.sizing_config ?? ob.sizing_config;
    if (resolvedSizing) ex.sizing_config = resolvedSizing;
    // Effective lots when the resolved sizing pins a fixed size — otherwise the
    // preset's `lots` scalar would still advertise the requested count.
    if (resolvedSizing?.enabled && resolvedSizing?.mode === "fixed_lots"
        && Number(resolvedSizing.fixed_lots) > 0) {
      ex.lots = Math.max(1, Number(resolvedSizing.fixed_lots));
    }
    if ((ob.exit_mode || "spot_exit") === "option_levels") {
      if (ob.option_target_pts != null) ex.option_target_pts = Number(ob.option_target_pts);
      if (ob.option_stop_pts != null) ex.option_stop_pts = Number(ob.option_stop_pts);
      if (ob.option_target_pct != null) ex.option_target_pct = Number(ob.option_target_pct);
      if (ob.option_stop_pct != null) ex.option_stop_pct = Number(ob.option_stop_pct);
    }
    if (ob.cost_config?.enabled) {
      ex.cost_config = {
        enabled: true,
        brokerage_per_order: Number(ob.cost_config.brokerage_per_order || 0),
        spread_pct_of_premium: Number(ob.cost_config.spread_pct_of_premium || 0),
        // was dropped, silently losing a configured minimum-spread floor
        ...(ob.cost_config.spread_min_pts != null
          ? { spread_min_pts: Number(ob.cost_config.spread_min_pts) } : {}),
      };
    }
    // Exit/risk overlay from the RUN DOC -> execution (same shape the deploy wizard
    // reads). exit_controls only under option_levels; daily_caps regardless. Sourced
    // from ob.exit_controls/ob.daily_caps (round-tripped via OptionBacktestReq).
    const rec = ob.exit_controls;
    if (rec?.enabled && (ob.exit_mode || "spot_exit") === "option_levels") {
      ex.exit_controls = {
        enabled: true,
        unit: rec.unit || "pct",
        breakeven: rec.breakeven
          ? { trigger: rec.breakeven.trigger ?? null, lock: rec.breakeven.lock ?? null }
          : null,
        trailing: rec.trailing
          ? { activation: rec.trailing.activation ?? null, distance: rec.trailing.distance ?? null }
          : null,
      };
    }
    const rdc = ob.daily_caps;
    if (rdc && (rdc.loss != null || rdc.target != null || rdc.max_trades != null)) {
      ex.daily_caps = {
        loss: rdc.loss ?? null,
        target: rdc.target ?? null,
        max_trades: rdc.max_trades ?? null,
      };
    }
    return ex;
  };

  // Save THIS loaded result's exact strategy params + option execution as a
  // named preset, read from the run doc so it matches the displayed result even
  // if the setup form was edited afterwards. The preset deploys as-is; to replicate
  // the BACKTEST, re-run the loaded run as-is — the ?run= load restores params +
  // date window + option execution + the matching pretrade profile. The preset
  // itself carries no dates (presets are for live deployment, which has no window).
  const savePresetFromResult = async (run) => {
    if (!run) return;
    const strategy_id = run.strategy_id || run.config?.strategy_id;
    const params = run.params_applied || run.config?.params;
    if (!strategy_id || !params) { toast.error("This result has no saved params to preset."); return; }
    const suggested = run.name && run.name !== "Untitled Run"
      ? run.name
      : `${strategy_id} ${new Date().toISOString().slice(0, 10)}`;
    const raw = window.prompt("Save THIS result's strategy params + option execution as a preset (name):", suggested);
    if (raw == null) return;
    const name = raw.trim();
    if (!name) { toast.error("Preset name cannot be empty."); return; }
    if (presets.some((p) => p.name === name) && !window.confirm(`Preset "${name}" already exists. Overwrite it?`)) return;
    const cfg = {
      strategy_id,
      instrument: run.instrument || run.config?.instrument,
      mode: run.config?.mode || config.mode,
      params: { ...params },
      source: "backtest",  // origin tag for the Saved Presets page grouping
    };
    const ex = buildExecutionFromRun(run);
    if (ex) cfg.execution = ex;
    try {
      await api.savePreset(name, cfg);
      await refreshPresets();
      toast.success(`Saved preset "${name}"${ex ? " with this run's option execution" : " (spot params only — option execution was off)"}. Deploy it from Live Signals.`);
    } catch (e) {
      toast.error(`Save failed: ${e.response?.data?.detail || e.message}`);
    }
  };

  const selectedStrategy = useMemo(
    () => strategies.find((s) => s.id === config.strategy_id),
    [strategies, config.strategy_id]
  );
  const selectedProfile = profiles.find((p) => p.name === config.pretrade_profile);

  // Reset params when strategy changes — unless a preset/past-run load stashed
  // the params it wants for this strategy (then apply those instead of defaults).
  useEffect(() => {
    if (!selectedStrategy) return;
    const pending = pendingParamsRef.current;
    pendingParamsRef.current = null; // consume on every strategy transition
    if (pending && pending.strategy_id === selectedStrategy.id && pending.params) {
      setConfig((c) => ({ ...c, params: { ...pending.params } }));
      return;
    }
    const defaults = {};
    for (const [k, def] of Object.entries(selectedStrategy.parameter_schema || {})) {
      defaults[k] = def.default;
    }
    setConfig((c) => ({ ...c, params: defaults }));
    // Intentionally keyed only on the strategy id: reset params once per strategy
    // transition, not on every `strategies` refresh (which re-creates the memoized
    // selectedStrategy object and would wipe edited params).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedStrategy?.id]);

  const setParam = (k, v) => setConfig((c) => ({ ...c, params: { ...c.params, [k]: v } }));
  const setIndicatorParam = (k, v) => setIndicatorParams((p) => ({ ...p, [k]: v }));

  const buildPayload = () => ({
    instrument: config.instrument,
    mode: config.mode,
    strategy_id: config.strategy_id,
    timeframe: config.timeframe,
    params: { ...config.params, ...nonDefaultIndicatorParams() },
    costs_enabled: config.costs_enabled,
    walkforward: config.walkforward,
    train_pct: config.train_pct,
    n_folds: config.n_folds,
    pretrade_filters: selectedProfile?.settings || {},
    name: config.name,
    start_ts: dateToMs(config.start_date, false),
    end_ts: dateToMs(config.end_date, true),
    trade_window_start: config.trade_window_start || "09:25",
    trade_window_end: config.trade_window_end || "14:50",
    option_backtest: {
      enabled: !!config.option_backtest_enabled,
      expiry_date: config.option_expiry_mode === "fixed" ? (config.option_expiry_date || null) : null,
      moneyness: config.option_moneyness,
      lots: Math.max(1, Number(config.option_lots || 1)),
      entry_max_age_sec: 120,
      exit_max_age_sec: 180,
      auto_fetch: !!config.option_auto_fetch,
      max_auto_fetch_contracts: 60,
      exit_mode: config.option_exit_mode,
      option_target_pts: config.option_exit_mode === "option_levels" && config.option_sl_tp_unit === "pts" && config.option_target_pts !== "" ? Number(config.option_target_pts) : null,
      option_stop_pts: config.option_exit_mode === "option_levels" && config.option_sl_tp_unit === "pts" && config.option_stop_pts !== "" ? Number(config.option_stop_pts) : null,
      option_target_pct: config.option_exit_mode === "option_levels" && config.option_sl_tp_unit === "pct" && config.option_target_pct !== "" ? Number(config.option_target_pct) : null,
      option_stop_pct: config.option_exit_mode === "option_levels" && config.option_sl_tp_unit === "pct" && config.option_stop_pct !== "" ? Number(config.option_stop_pct) : null,
      dte_filter: Array.isArray(config.option_dte_filter)
        && config.option_dte_filter.length > 0
        && config.option_dte_filter.length < DTE_VALUES.length
        ? config.option_dte_filter
        : null,
      cost_config: config.option_costs_enabled ? {
        enabled: true,
        brokerage_per_order: Number(config.option_brokerage_per_order || 0),
        spread_pct_of_premium: Number(config.option_spread_pct || 0),
        spread_min_pts: Number(config.option_spread_min_pts || 0),
      } : null,
      sizing_config: config.option_sizing_enabled ? {
        enabled: true,
        mode: config.option_sizing_mode,
        capital: Number(config.option_capital || 200000),
        risk_per_trade_pct: Number(config.option_risk_per_trade_pct || 1),
        fixed_lots: Math.max(1, Number(config.option_fixed_lots || 1)),
        max_lots: Math.max(1, Number(config.option_max_lots || 10)),
        assumed_stop_pct_of_premium: Number(config.option_assumed_stop_pct || 50),
      } : null,
      // Exit/risk overlay — gated emission (off => key absent, never {}). exit_controls
      // only under option_levels (premium trailing is impossible spot-only); daily_caps
      // whenever a cap is set (the governor runs regardless of exit_mode). Breakeven/
      // trailing emitted as numeric-only dicts (ExitControlsReq sub-models reject null).
      ...(config.exit_controls_enabled && config.option_exit_mode === "option_levels"
        ? {
            exit_controls: (() => {
              const ec = { enabled: true, unit: config.exit_controls_unit };
              const be = {};
              if (config.breakeven_trigger !== "") be.trigger = Number(config.breakeven_trigger);
              if (config.breakeven_lock !== "") be.lock = Number(config.breakeven_lock);
              if (Object.keys(be).length) ec.breakeven = be;
              const tr = {};
              if (config.trailing_activation !== "") tr.activation = Number(config.trailing_activation);
              if (config.trailing_distance !== "") tr.distance = Number(config.trailing_distance);
              if (Object.keys(tr).length) ec.trailing = tr;
              return ec;
            })(),
          }
        : {}),
      ...((config.daily_cap_loss !== "" || config.daily_cap_target !== "" || config.daily_cap_max_trades !== "")
        ? {
            daily_caps: {
              loss: config.daily_cap_loss !== "" ? Number(config.daily_cap_loss) : null,
              target: config.daily_cap_target !== "" ? Number(config.daily_cap_target) : null,
              max_trades: config.daily_cap_max_trades !== "" ? Math.max(0, parseInt(config.daily_cap_max_trades, 10) || 0) : null,
            },
          }
        : {}),
    },
  });

  const [preflight, setPreflight] = useState(null);
  const [preflighting, setPreflighting] = useState(false);
  const [spotPreflight, setSpotPreflight] = useState(null);
  const [spotPreflighting, setSpotPreflighting] = useState(false);

  // A coverage result describes exactly one instrument/window.  Never leave a
  // prior green result visible after the operator changes those inputs.
  useEffect(() => {
    setSpotPreflight(null);
  }, [config.instrument, config.start_date, config.end_date]);

  const checkSpotData = async (ingest = false) => {
    if (!config.start_date || !config.end_date) {
      toast.error("Choose both backtest dates before checking spot data.");
      return;
    }
    setSpotPreflighting(true);
    try {
      const res = await api.spotPreflight(buildPayload(), ingest);
      setSpotPreflight(res);
      const after = res.after || {};
      const fill = res.fill || {};
      if (ingest && fill.attempted) {
        const verb = after.complete ? "complete" : "still needs review";
        toast.success(`Spot ingest ${fill.status || "finished"} — auto-recheck ${verb} (${after.complete_days || 0}/${after.expected_days || 0} sessions).`);
      } else if (ingest && !fill.attempted) {
        toast.info(`Spot ingest not started: ${fill.reason || "no fill required"}.`);
      } else {
        toast.success(`Spot data: ${after.complete_days || 0}/${after.expected_days || 0} complete sessions.`);
      }
    } catch (e) {
      toast.error(`Spot preflight failed: ${e.response?.data?.detail || e.message}`);
    } finally {
      setSpotPreflighting(false);
    }
  };

  const checkOptionData = async (ingest = false) => {
    if (!config.option_backtest_enabled) {
      toast.info("Enable Option Execution first to check option data.");
      return;
    }
    setPreflighting(true);
    try {
      const res = await api.optionPreflight(buildPayload(), ingest);
      setPreflight(res);
      if (res.enabled === false) {
        toast.info("Option execution is off.");
      } else if (res.ingest?.status === "started") {
        toast.success(`Coverage ${res.coverage_pct}% · ingesting missing option data (run ${res.ingest.run_id.slice(0, 8)})`);
      } else if (res.dispatch === "premium_trigger_config") {
        // Premium-native strategy: coverage is per-SESSION (one strike-lock
        // decision per session), not per-spot-signal.
        toast.success(`Option data coverage: ${res.would_pair}/${res.total_spot_trades} sessions (${res.coverage_pct}%)`);
      } else {
        toast.success(`Option data coverage: ${res.would_pair}/${res.total_spot_trades} signals (${res.coverage_pct}%)`);
      }
    } catch (e) {
      toast.error(`Preflight failed: ${e.response?.data?.detail || e.message}`);
    } finally {
      setPreflighting(false);
    }
  };

  // While a preflight ingest run is active, poll it; when it lands, re-check
  // coverage automatically (closes the old "re-check in a minute" manual loop).
  const ingestRunId = preflight?.ingest?.status === "started" ? preflight.ingest.run_id : null;
  useEffect(() => {
    if (!ingestRunId) return undefined;
    let stopped = false;
    const timer = setInterval(async () => {
      try {
        const job = await api.preflightIngestJob(ingestRunId);
        if (stopped) return;
        setPreflight((p) =>
          p?.ingest?.run_id === ingestRunId
            ? { ...p, ingest: { ...p.ingest, progress_pct: job.progress_pct, stage: job.stage, job_status: job.status, error: job.error } }
            : p
        );
        if (["ok", "partial", "failed", "empty"].includes(String(job.status))) {
          clearInterval(timer);
          stopped = true;
          if (job.status === "ok" || job.status === "partial") {
            toast.success("Option ingest finished — re-checking coverage…");
            checkOptionData(false);
          } else {
            toast.error(`Option ingest ${job.status}${job.error ? `: ${job.error}` : ""}`);
            setPreflight((p) =>
              p?.ingest?.run_id === ingestRunId
                ? { ...p, ingest: { ...p.ingest, status: "failed", error: job.error } }
                : p
            );
          }
        }
      } catch {
        /* transient poll errors: keep polling */
      }
    }, 5000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ingestRunId]);

  const runBacktest = async () => {
    // Finalize the run name: keep an explicitly-set name (warn on dup), else a fresh
    // descriptive+timestamp name so a forgotten default never collides in the journal.
    const auto = !nameTouchedRef.current;
    const finalName = auto ? autoRunName(config) : (config.name?.trim() || autoRunName(config));
    if (!auto) {
      const dup = (pastRuns || []).some((r) => (r.name || "") === finalName);
      if (dup && !window.confirm(`A saved run is already named "${finalName}".\nRun and save another with the same name?`)) return;
    }
    setRunning(true);
    setResult(null);
    setProgress(0);
    // The backtest now runs as a BACKGROUND JOB (POST /backtest/start → poll
    // GET /backtest/runs/{id}); the heavy compute runs off the event loop on the
    // backend, so a long run no longer holds one request open (no 60s timeout /
    // duplicate-on-retry). The eased bar is a "working" indicator until real
    // per-step progress lands (Phase 2); on completion it snaps to 100%.
    const startedAt = Date.now();
    const timer = setInterval(() => {
      const elapsed = Date.now() - startedAt;
      // Ease-out curve: fast at first, asymptotic toward ~90%.
      const pct = Math.min(90, 90 * (1 - Math.exp(-elapsed / 4000)));
      setProgress((cur) => Math.max(cur, pct));
    }, 200);
    try {
      const payload = { ...buildPayload(), name: finalName };
      const { run_id } = await api.startBacktest(payload);
      // Poll until the job reaches a terminal state.
      let doc = null;
      const MAX_POLLS = 600; // ~20 min at 2s; the job keeps running past this
      for (let i = 0; i < MAX_POLLS; i += 1) {
        await new Promise((r) => setTimeout(r, 2000));
        doc = await api.getBacktestRun(run_id).catch(() => null);
        const st = doc?.status;
        if (st === "done" || st === "failed") break;
        if (doc && typeof doc.progress === "number" && doc.progress > 0) {
          setProgress((cur) => Math.max(cur, Math.min(95, doc.progress)));
        }
      }
      if (!doc || doc.status === "running") {
        toast.info("Backtest still running — it'll appear in “Load past run” when done.");
        return;
      }
      if (doc.status === "failed") throw new Error(doc.error || "Backtest failed");
      setProgress(100);
      setResult(doc);
      await refreshRuns();
      // Reset to auto-naming so the next run gets a fresh, unique default name.
      nameTouchedRef.current = false;
      setConfig((c) => ({ ...c, name: autoRunName(c) }));
      toast.success(`Backtest complete: ${doc.metrics.trade_count} trades`);
    } catch (e) {
      const msg = e.response?.data?.detail || e.message;
      toast.error(`Backtest failed: ${msg}`);
    } finally {
      clearInterval(timer);
      setRunning(false);
    }
  };

  const loadPastRun = async (runId) => {
    if (!runId) return;
    try {
      const r = await api.getBacktestRun(runId);
      setResult(r);
      nameTouchedRef.current = true; // a loaded run carries its own name (re-run warns on dup)
      // Stash the run's params so the strategy-change effect doesn't reset them.
      const runStrategy = r.strategy_id || r.config?.strategy_id || config.strategy_id;
      const runParams = r.params_applied || r.config?.params;
      if (runParams) {
        pendingParamsRef.current = { strategy_id: runStrategy, params: { ...runParams } };
        const runSchema = strategies.find((s) => s.id === runStrategy)?.parameter_schema;
        const carriedIndicator = splitIndicatorParams(runParams, indicatorCatalog, runSchema);
        if (Object.keys(carriedIndicator).length > 0) {
          setIndicatorParams((p) => ({ ...p, ...carriedIndicator }));
        }
      }
      // Restore the pretrade PROFILE too: the run stores resolved filters, not the
      // profile name, so match those filters back to a known profile. Without this,
      // re-running a loaded run used the form's current profile and the numbers
      // wouldn't replicate. Falls back to the current profile if none matches
      // (a genuinely custom filter set) or if profiles haven't loaded yet.
      const runFilters = r.config?.pretrade_filters;
      const matchedProfile = runFilters
        ? profiles.find((p) => canonFilters(p.settings) === canonFilters(runFilters))?.name
        : null;
      // Restore configuration from the saved run
      setConfig((c) => ({
        ...c,
        instrument: r.instrument || c.instrument,
        mode: r.config?.mode || c.mode,
        strategy_id: r.strategy_id || r.config?.strategy_id || c.strategy_id,
        timeframe: r.config?.timeframe || c.timeframe,
        params: r.params_applied || r.config?.params || c.params,
        pretrade_profile: matchedProfile || c.pretrade_profile,
        costs_enabled: r.config?.costs_enabled ?? c.costs_enabled,
        walkforward: r.config?.walkforward ?? c.walkforward,
        train_pct: r.config?.train_pct ?? c.train_pct,
        n_folds: r.config?.n_folds ?? c.n_folds,
        name: r.name || c.name,
        start_date: msToDate(r.config?.start_ts),
        end_date: msToDate(r.config?.end_ts),
        trade_window_start: r.config?.trade_window_start || "09:25",
        trade_window_end: r.config?.trade_window_end || "14:50",
        option_backtest_enabled: !!r.config?.option_backtest?.enabled,
        option_expiry_mode: r.config?.option_backtest?.expiry_date ? "fixed" : "auto",
        option_expiry_date: r.config?.option_backtest?.expiry_date || "",
        option_moneyness: r.config?.option_backtest?.moneyness || c.option_moneyness,
        option_lots: r.config?.option_backtest?.lots || c.option_lots,
        option_auto_fetch: r.config?.option_backtest?.auto_fetch ?? c.option_auto_fetch,
        option_exit_mode: r.config?.option_backtest?.exit_mode || c.option_exit_mode,
        option_target_pts: r.config?.option_backtest?.option_target_pts ?? "",
        option_stop_pts: r.config?.option_backtest?.option_stop_pts ?? "",
        option_target_pct: r.config?.option_backtest?.option_target_pct ?? "",
        option_stop_pct: r.config?.option_backtest?.option_stop_pct ?? "",
        option_sl_tp_unit: (r.config?.option_backtest?.option_target_pct != null || r.config?.option_backtest?.option_stop_pct != null) ? "pct" : "pts",
        option_dte_filter: parseDteFilter(r.config?.option_backtest?.dte_filter),
        option_costs_enabled: !!r.config?.option_backtest?.cost_config?.enabled,
        option_brokerage_per_order: r.config?.option_backtest?.cost_config?.brokerage_per_order ?? 0,
        option_spread_pct: r.config?.option_backtest?.cost_config?.spread_pct_of_premium ?? 1.0,
        option_spread_min_pts: r.config?.option_backtest?.cost_config?.spread_min_pts ?? 0,
        option_sizing_enabled: !!r.config?.option_backtest?.sizing_config?.enabled,
        option_sizing_mode: r.config?.option_backtest?.sizing_config?.mode || "premium_at_risk",
        option_capital: r.config?.option_backtest?.sizing_config?.capital ?? 200000,
        option_risk_per_trade_pct: r.config?.option_backtest?.sizing_config?.risk_per_trade_pct ?? 1.0,
        option_fixed_lots: r.config?.option_backtest?.sizing_config?.fixed_lots ?? 1,
        option_max_lots: r.config?.option_backtest?.sizing_config?.max_lots ?? 10,
        option_assumed_stop_pct: r.config?.option_backtest?.sizing_config?.assumed_stop_pct_of_premium ?? 50,
        // Exit/risk overlay from the loaded run -> prefill the panel (fractions).
        exit_controls_enabled: Boolean(r.config?.option_backtest?.exit_controls?.enabled),
        exit_controls_unit: r.config?.option_backtest?.exit_controls?.unit || "pct",
        breakeven_trigger: r.config?.option_backtest?.exit_controls?.breakeven?.trigger ?? "",
        breakeven_lock: r.config?.option_backtest?.exit_controls?.breakeven?.lock ?? "",
        trailing_activation: r.config?.option_backtest?.exit_controls?.trailing?.activation ?? "",
        trailing_distance: r.config?.option_backtest?.exit_controls?.trailing?.distance ?? "",
        daily_cap_loss: r.config?.option_backtest?.daily_caps?.loss ?? "",
        daily_cap_target: r.config?.option_backtest?.daily_caps?.target ?? "",
        daily_cap_max_trades: r.config?.option_backtest?.daily_caps?.max_trades ?? "",
      }));
      toast.success(`Loaded: ${r.name}`);
    } catch (e) {
      toast.error("Failed to load run");
    }
  };

  return (
    <div className="space-y-3" data-testid="backtest-lab-page">
    <OptionSignalReplay key={searchParams.toString()} expanded={searchParams.get("tab") === "option-signals"}
      symbol={searchParams.get("symbol")} date={searchParams.get("date")} />
    <div className="grid grid-cols-1 lg:grid-cols-[320px_minmax(0,1fr)] gap-3">
      {/* LEFT: Setup Panel */}
      <aside className="space-y-3">
        <Panel title="Setup" testid="backtest-setup-panel">
          <div className="space-y-3">
            {pastRuns.length > 0 && (
              <div>
                <Label className="text-xs text-dim">Load past run</Label>
                <Select value="" onValueChange={loadPastRun}>
                  <SelectTrigger className="bg-bg-2 border-line h-8 mt-1" data-testid="backtest-load-run-select">
                    <SelectValue placeholder="Pick a saved run to restore config…" />
                  </SelectTrigger>
                  <SelectContent>
                    {pastRuns.slice(0, 30).map((r) => (
                      <SelectItem key={r.id} value={r.id}>
                        {r.name} · {r.instrument} · {r.strategy_id?.slice(0, 16)} · WR {fmtPct(resultKpis(r).winRate)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            {presets.length > 0 && (
              <div>
                <Label className="text-xs text-dim">Load preset (optimized params)</Label>
                <Select value="" onValueChange={applyPreset}>
                  <SelectTrigger className="bg-bg-2 border-line h-8 mt-1" data-testid="backtest-load-preset-select">
                    <SelectValue placeholder="Pick a saved preset…" />
                  </SelectTrigger>
                  <SelectContent>
                    {presets.map((p) => (
                      <SelectItem key={p.name} value={p.name}>
                        {p.name}
                        {p.config?.source_optimization_job ? " · from optimizer" : ""}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <div>
              <Label className="text-xs text-dim">Run name (saved to journal)</Label>
              <Input
                value={config.name}
                onChange={(e) => { nameTouchedRef.current = true; setConfig({ ...config, name: e.target.value }); }}
                className="bg-bg-2 border-line h-8 mt-1"
                data-testid="backtest-name-input"
                placeholder="e.g. NIFTY scalp v2"
              />
            </div>
            <Row label="Instrument" hint="Which index to backtest. NIFTY is the most liquid (tightest option spreads); BANKNIFTY/SENSEX move more but have wider spreads — keep realistic costs on for them.">
              <Select value={config.instrument} onValueChange={(v) => setConfig({ ...config, instrument: v })}>
                <SelectTrigger className="bg-bg-2 border-line h-8" data-testid="backtest-instrument-select">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {INSTRUMENTS.map((i) => <SelectItem key={i} value={i}>{i}</SelectItem>)}
                </SelectContent>
              </Select>
            </Row>
            <Row label="Strategy" hint="The signal logic (its description shows below). Its tunable parameters appear in the Strategy Parameters card lower down.">
              <Select value={config.strategy_id} onValueChange={(v) => setConfig({ ...config, strategy_id: v })}>
                <SelectTrigger className="bg-bg-2 border-line h-8" data-testid="backtest-strategy-select">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {strategies.filter((s) => s.is_loaded !== false && !s.is_retired).map((s) => <SelectItem key={s.id} value={s.id}>{s.name}</SelectItem>)}
                </SelectContent>
              </Select>
            </Row>
            {selectedStrategy && (
              <div className="text-[11px] text-dim leading-snug px-1">{selectedStrategy.description}</div>
            )}
            <Row label="Pre-trade profile" hint="A bundle of signal-quality gates (regime, VIX, time-of-day) applied BEFORE the strategy fires. 'Balanced' is a good default; stricter profiles trade less but cleaner; a permissive/off profile trades the most — use it to see raw signal quality.">
              <Select value={config.pretrade_profile} onValueChange={(v) => setConfig({ ...config, pretrade_profile: v })}>
                <SelectTrigger className="bg-bg-2 border-line h-8" data-testid="backtest-profile-select">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {profiles.map((p) => <SelectItem key={p.name} value={p.name}>{p.name}</SelectItem>)}
                </SelectContent>
              </Select>
            </Row>
            <div className="flex items-center gap-2 pt-1">
              <Switch
                checked={config.costs_enabled}
                onCheckedChange={(v) => setConfig({ ...config, costs_enabled: v })}
                data-testid="backtest-costs-switch"
              />
              <span className="text-xs text-dim">Apply realistic costs (slippage + brokerage)</span>
              <Hint label="Apply realistic costs">Adds index-side slippage. Keep ON — an edge that only survives with costs OFF is not credible evidence, though the executable strategy remains promotable with a warning. For the option ₹ P&L, also enable 'Apply rupee costs' in Option Execution.</Hint>
            </div>
            <div className="flex items-center gap-2">
              <Switch
                checked={config.walkforward}
                onCheckedChange={(v) => setConfig({ ...config, walkforward: v })}
                data-testid="backtest-walkforward-switch"
              />
              <span
                className="text-xs text-dim"
                title="Splits this run's window into folds and replays the SAME parameter set in-sample vs out-of-sample (a stability check). It does NOT re-optimize parameters — for the honest re-optimizing version use the Optimizer's Run type 'Walk-forward (honest OOS)'."
              >
                Walk-forward split check (same params, IS vs OOS)
              </span>
              <Hint label="Walk-forward split check">Replays the SAME parameters in-sample vs out-of-sample as a stability check — it does NOT re-optimize. A large IS-vs-OOS gap means the result is overfit/fragile. For honest re-optimization use the Optimizer's walk-forward run instead.</Hint>
            </div>
            <div className="pt-2 border-t border-line">
              <Label className="text-xs text-dim">Date window (IST, optional)<Hint label="Date window">Leave blank to use all warehouse data. A range tests a specific period. Aim for ≥ ~6 months for a meaningful sample; under ~1 month is anecdote, not evidence.</Hint></Label>
              <div className="grid grid-cols-2 gap-2 mt-1">
                <Input
                  type="date"
                  value={config.start_date}
                  onChange={(e) => setConfig({ ...config, start_date: e.target.value })}
                  className="bg-bg-2 border-line h-8 text-xs"
                  data-testid="backtest-start-date"
                />
                <Input
                  type="date"
                  value={config.end_date}
                  onChange={(e) => setConfig({ ...config, end_date: e.target.value })}
                  className="bg-bg-2 border-line h-8 text-xs"
                  data-testid="backtest-end-date"
                />
              </div>
              <div className="text-[10px] text-dimmer mt-1">
                Leave empty to use all available candles. Phase 4 (Upstox) will support years of history.
              </div>
            </div>
            <div className="pt-2 border-t border-line">
              <Label className="text-xs text-dim">Trade window (IST entries)<Hint label="Trade window">Intraday entry window (IST). Default 09:25–14:50 is the LIVE-EFFECTIVE window every deployment enforces, so a backtest cannot score entries live would refuse. Open to 09:15 only if the strategy is built for the open; nothing may be set past the 15:00 square-off.</Hint></Label>
              <div className="grid grid-cols-2 gap-2 mt-1">
                <Input
                  type="time"
                  value={config.trade_window_start}
                  onChange={(e) => setConfig({ ...config, trade_window_start: e.target.value })}
                  className="bg-bg-2 border-line h-8 text-xs"
                  data-testid="backtest-window-start"
                />
                <Input
                  type="time"
                  value={config.trade_window_end}
                  onChange={(e) => setConfig({ ...config, trade_window_end: e.target.value })}
                  className="bg-bg-2 border-line h-8 text-xs"
                  data-testid="backtest-window-end"
                />
              </div>
              <div className="text-[10px] text-dimmer mt-1">
                No entries outside this window. Default 09:25–14:50 matches live exactly.
              </div>
            </div>
          </div>
        </Panel>

        <Panel title="Option Execution" testid="option-backtest-panel">
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <Switch
                checked={config.option_backtest_enabled}
                onCheckedChange={(v) => setConfig({ ...config, option_backtest_enabled: v })}
                data-testid="option-backtest-switch"
              />
              <span className="text-xs text-dim">Pair signals with option candles</span>
              <Hint label="Pair signals with option candles">Re-prices each spot signal as a REAL ATM-band option trade (actual CE/PE premium candles) instead of index points. Turn ON for more realistic ₹ evidence and to reveal the Exit/risk controls below; it is not a prerequisite for user-authorized promotion.</Hint>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <Row label="Expiry" hint="Which expiry to trade. 'Nearest weekly (auto)' is the realistic default (most liquid, highest theta). 'Fixed' pins one expiry — research only.">
                <Select
                  value={config.option_expiry_mode}
                  onValueChange={(v) => setConfig({ ...config, option_expiry_mode: v })}
                >
                  <SelectTrigger className="bg-bg-2 border-line h-8" data-testid="option-expiry-mode-select">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="auto">Nearest weekly (auto, per trade)</SelectItem>
                    <SelectItem value="fixed">Fixed expiry date</SelectItem>
                  </SelectContent>
                </Select>
              </Row>
              <Row label="Moneyness" hint="Strike vs spot. ATM = best liquidity + balanced delta/theta (default). OTM = cheaper, higher gamma, faster decay (needs a quick move). ITM = pricier, more delta, less theta. For intraday momentum, ATM or OTM1.">
                <Select
                  value={config.option_moneyness}
                  onValueChange={(v) => setConfig({ ...config, option_moneyness: v })}
                >
                  <SelectTrigger className="bg-bg-2 border-line h-8" data-testid="option-moneyness-select">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {OPTION_MONEYNESS.map((m) => <SelectItem key={m} value={m}>{m.toUpperCase()}</SelectItem>)}
                  </SelectContent>
                </Select>
              </Row>
            </div>
            {config.option_expiry_mode === "fixed" && (
              <Row label="Fixed expiry date">
                <Input
                  type="date"
                  value={config.option_expiry_date}
                  onChange={(e) => setConfig({ ...config, option_expiry_date: e.target.value })}
                  className="bg-bg-2 border-line h-8 text-xs"
                  data-testid="option-expiry-input"
                />
                <div className="text-[10px] text-warning mt-1">
                  Pins ALL trades to this one expiry. Only use for single-expiry-day studies — for multi-day
                  backtests keep "Nearest weekly (auto)".
                </div>
              </Row>
            )}
            <div className="grid grid-cols-2 gap-2">
              <Row label="Lots" hint="Lots per trade (contract lot size is automatic). Ignored when Capital & position sizing is ON — the sizing panel sets the lots then.">
                <Input
                  type="number"
                  min="1"
                  step="1"
                  value={config.option_lots}
                  onChange={(e) => setConfig({ ...config, option_lots: e.target.value })}
                  className="bg-bg-2 border-line h-8 text-xs disabled:opacity-50"
                  disabled={config.option_sizing_enabled}
                  title={config.option_sizing_enabled
                    ? "Ignored while Capital & position sizing is on — the sizing panel below controls the lot count."
                    : "Lots per trade (lot size always comes from the contract)."}
                  data-testid="option-lots-input"
                />
                {config.option_sizing_enabled && (
                  <div className="text-[10px] text-warning mt-1">
                    Controlled by the sizing panel below while sizing is on.
                  </div>
                )}
              </Row>
              <div className="flex items-end gap-2 pb-1">
                <Switch
                  checked={config.option_auto_fetch}
                  onCheckedChange={(v) => setConfig({ ...config, option_auto_fetch: v })}
                  data-testid="option-auto-fetch-switch"
                />
                <span className="text-xs text-dim">Auto-fetch</span>
                <Hint label="Auto-fetch">If option candles for a needed strike-day aren't in the warehouse, fetch them on the fly. Keep ON unless you've pre-filled the warehouse.</Hint>
              </div>
            </div>

            {/* DTE filter — multi-select: restrict the backtest to sessions a
                chosen number of trading days before the weekly expiry (e.g. tick
                DTE0+DTE1+DTE2 for the 0-2 DTE buying window). None ticked = all. */}
            <Row label="DTE filter (days to expiry)" hint="Only take trades when days-to-expiry is in the selected set. 0 = expiry day (max theta + gamma, whippy). Leave ALL unless isolating a DTE regime.">
              <div className="flex flex-wrap items-center gap-1" data-testid="option-dte-multiselect">
                <button
                  type="button"
                  onClick={() => setConfig({ ...config, option_dte_filter: [] })}
                  className={`px-2 py-1 rounded text-[11px] font-mono border ${(config.option_dte_filter || []).length === 0 ? "bg-info text-bg-0 border-info" : "bg-bg-2 text-dim border-line hover:text-foreground"}`}
                  title="Every weekly-expiry session (no DTE restriction)"
                  data-testid="option-dte-all"
                >
                  ALL
                </button>
                {DTE_VALUES.map((d) => {
                  const selected = (config.option_dte_filter || []).includes(d);
                  return (
                    <button
                      key={d}
                      type="button"
                      onClick={() => {
                        const cur = new Set(config.option_dte_filter || []);
                        if (cur.has(d)) cur.delete(d); else cur.add(d);
                        setConfig({ ...config, option_dte_filter: [...cur].sort((a, b) => a - b) });
                      }}
                      className={`px-2 py-1 rounded text-[11px] font-mono border ${selected ? "bg-info text-bg-0 border-info" : "bg-bg-2 text-dim border-line hover:text-foreground"}`}
                      title={d === 0 ? "Expiry day (0DTE)" : `${d} trading day${d > 1 ? "s" : ""} before expiry`}
                      data-testid={`option-dte-${d}`}
                    >
                      {d}
                    </button>
                  );
                })}
              </div>
              <div className="text-[10px] text-dimmer mt-1">
                {(config.option_dte_filter || []).length === 0
                  ? "All sessions (every weekly expiry)."
                  : `Only sessions ${config.option_dte_filter.map((d) => `DTE${d}`).join(", ")} before the nearest expiry.`}
              </div>
            </Row>

            {/* Rupee cost model — brokerage + statutory charges + % bid-ask spread.
                Flattrade = ₹0 brokerage; statutory charges always apply when on. */}
            <div className="pt-2 border-t border-line space-y-2">
              <div className="flex items-center gap-2">
                <Switch
                  checked={config.option_costs_enabled}
                  onCheckedChange={(v) => setConfig({ ...config, option_costs_enabled: v })}
                  data-testid="option-costs-switch"
                />
                <span className="text-xs text-dim">Apply rupee costs (brokerage + STT + charges + spread)</span>
                <Hint label="Apply rupee costs">Adds brokerage + bid-ask spread to the OPTION P&L (net ₹). Turn ON for realism — the daily ₹ caps below also require this.</Hint>
              </div>
              {config.option_costs_enabled && (
                <>
                  <div className="grid grid-cols-2 gap-2">
                    <Row label="Brokerage / order (₹)" hint="Flat ₹ per order; entry and exit each count. ~₹20–40/order is typical for a discount broker. 0 = ignore.">
                      <Input
                        type="number" min="0" step="1"
                        value={config.option_brokerage_per_order}
                        onChange={(e) => setConfig({ ...config, option_brokerage_per_order: e.target.value })}
                        className="bg-bg-2 border-line h-8 text-xs"
                        data-testid="option-brokerage-input"
                      />
                    </Row>
                    <Row label="Bid-ask spread (% of premium)" hint="Half-spread paid on BOTH entry and exit, as % of premium. ATM NIFTY ≈ 0.5–1%; wider for BANKNIFTY/SENSEX/OTM. 1% is a safe default — too low gives optimistic fills.">
                      <Input
                        type="number" min="0" step="0.25"
                        value={config.option_spread_pct}
                        onChange={(e) => setConfig({ ...config, option_spread_pct: e.target.value })}
                        className="bg-bg-2 border-line h-8 text-xs"
                        data-testid="option-spread-pct-input"
                      />
                    </Row>
                  </div>
                  <div className="text-[10px] text-dimmer leading-snug">
                    STT, exchange, SEBI, GST and stamp are applied automatically. Set brokerage to 0 for Flattrade,
                    ₹20 for Upstox/Zerodha. Spread is modeled as a % of premium (half crossed each side) — this is the
                    silent killer on cheap OTM / 0DTE options.
                  </div>
                </>
              )}
            </div>

            {/* Position sizing + capital. Lot SIZE always from contract; here the
                user picks fixed lots or premium-at-risk sizing of the lot COUNT. */}
            <div className="pt-2 border-t border-line space-y-2">
              <div className="flex items-center gap-2">
                <Switch
                  checked={config.option_sizing_enabled}
                  onCheckedChange={(v) => setConfig({ ...config, option_sizing_enabled: v })}
                  data-testid="option-sizing-switch"
                />
                <span className="text-xs text-dim">Capital & position sizing (rupee equity curve)</span>
                <Hint label="Capital & position sizing">Size each trade from an account balance instead of fixed lots — gives a real ₹ equity curve, return %, and drawdown. Turn ON to see deployable economics.</Hint>
              </div>
              {config.option_sizing_enabled && (
                <>
                  <div className="grid grid-cols-2 gap-2">
                    <Row label="Capital (₹)" hint="Starting account ₹. Use a realistic amount you'd actually deploy (e.g. ₹2–5L). Drives return % and the Account value chart.">
                      <Input
                        type="number" min="0" step="10000"
                        value={config.option_capital}
                        onChange={(e) => setConfig({ ...config, option_capital: e.target.value })}
                        className="bg-bg-2 border-line h-8 text-xs"
                        data-testid="option-capital-input"
                      />
                    </Row>
                    <Row label="Sizing mode" hint="'Premium at risk' sizes by how much you'd lose if stopped (recommended — risk-based). 'Fixed lots' always trades the same lots.">
                      <Select
                        value={config.option_sizing_mode}
                        onValueChange={(v) => setConfig({ ...config, option_sizing_mode: v })}
                      >
                        <SelectTrigger className="bg-bg-2 border-line h-8" data-testid="option-sizing-mode-select">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="premium_at_risk">Premium-at-risk (% of capital)</SelectItem>
                          <SelectItem value="fixed_lots">Fixed lots</SelectItem>
                        </SelectContent>
                      </Select>
                    </Row>
                  </div>
                  {config.option_sizing_mode === "premium_at_risk" ? (
                    <div className="grid grid-cols-3 gap-2">
                      <Row label="Risk/trade (%)" hint="Max % of capital risked per trade (premium × assumed stop). 0.5–2% is sane; above 2% risks ruin on a losing streak. With a 50% assumed stop, 1% risk ≈ 2% of capital deployed in premium.">
                        <Input
                          type="number" min="0.1" step="0.1"
                          value={config.option_risk_per_trade_pct}
                          onChange={(e) => setConfig({ ...config, option_risk_per_trade_pct: e.target.value })}
                          className="bg-bg-2 border-line h-8 text-xs"
                          data-testid="option-risk-pct-input"
                        />
                      </Row>
                      <Row label="Max lots" hint="Hard cap on lots per trade regardless of the risk calc — stops one signal taking an oversized position when premiums are tiny.">
                        <Input
                          type="number" min="1" step="1"
                          value={config.option_max_lots}
                          onChange={(e) => setConfig({ ...config, option_max_lots: e.target.value })}
                          className="bg-bg-2 border-line h-8 text-xs"
                          data-testid="option-max-lots-input"
                        />
                      </Row>
                      <Row label="Assumed stop (%)" hint="The % premium drop assumed FOR SIZING (not the real exit). 50% is typical. A tighter assumed stop → bigger position for the same risk %. Keep it close to your actual stop.">
                        <Input
                          type="number" min="1" step="5"
                          value={config.option_assumed_stop_pct}
                          onChange={(e) => setConfig({ ...config, option_assumed_stop_pct: e.target.value })}
                          className="bg-bg-2 border-line h-8 text-xs"
                          data-testid="option-assumed-stop-input"
                        />
                      </Row>
                    </div>
                  ) : (
                    <div className="grid grid-cols-2 gap-2">
                      <Row label="Fixed lots" hint="Lots per trade in fixed-lots mode.">
                        <Input
                          type="number" min="1" step="1"
                          value={config.option_fixed_lots}
                          onChange={(e) => setConfig({ ...config, option_fixed_lots: e.target.value })}
                          className="bg-bg-2 border-line h-8 text-xs"
                          data-testid="option-fixed-lots-input"
                        />
                      </Row>
                      <Row label="Max lots" hint="Hard cap on lots per trade regardless of the risk calc — stops one signal taking an oversized position when premiums are tiny.">
                        <Input
                          type="number" min="1" step="1"
                          value={config.option_max_lots}
                          onChange={(e) => setConfig({ ...config, option_max_lots: e.target.value })}
                          className="bg-bg-2 border-line h-8 text-xs"
                          data-testid="option-max-lots-input-2"
                        />
                      </Row>
                    </div>
                  )}
                  <div className="text-[10px] text-dimmer leading-snug">
                    Lot size is taken from the option contract automatically. Premium-at-risk sizes the lot count so
                    each trade risks ≤ your % of capital (using the option stop, or the assumed-stop % when no option
                    stop is set). A trade that can't fit even one lot in budget still takes one lot, tagged as risk-exceeded.
                  </div>
                  {config.option_sizing_mode === "premium_at_risk"
                    && !(config.option_exit_mode === "option_levels"
                      && (config.option_sl_tp_unit === "pts" ? config.option_stop_pts !== "" : config.option_stop_pct !== "")) && (
                    <div className="text-[10px] text-warning leading-snug" data-testid="option-sizing-estimate-note">
                      No premium stop is set (exit mode is "{config.option_exit_mode === "spot_exit" ? "Mirror spot exit" : "Option premium SL/target"}{config.option_exit_mode === "option_levels" ? " without a stop" : ""}"),
                      so the per-trade rupee risk uses the Assumed stop % — an estimate, not an exact bound.
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Option exit mode — item 9. spot_exit mirrors the index trade;
                option_levels exits on the option's own premium target/stop. */}
            <div className="pt-2 border-t border-line space-y-2">
              <Row label="Option exit mode" hint="How the option exits. 'Mirror spot exit' closes the option when the spot signal exits (simple). 'Option premium SL/target' exits on the OPTION's own price (levels below) — REQUIRED for trailing/breakeven to work.">
                <Select
                  value={config.option_exit_mode}
                  onValueChange={(v) => setConfig({ ...config, option_exit_mode: v })}
                >
                  <SelectTrigger className="bg-bg-2 border-line h-8" data-testid="option-exit-mode-select">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="spot_exit">Mirror spot exit (index SL/target)</SelectItem>
                    <SelectItem value="option_levels">Option premium SL/target</SelectItem>
                  </SelectContent>
                </Select>
              </Row>
              {config.option_exit_mode === "option_levels" && (
                <>
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-dim">Level unit</span>
                    <Hint label="Level unit">Target/Stop as premium Points or Percent of entry premium. % is more robust across strikes/days; pts is absolute.</Hint>
                    <div className="flex rounded-md border border-line overflow-hidden">
                      {["pts", "pct"].map((u) => (
                        <button
                          key={u}
                          type="button"
                          onClick={() => setConfig({ ...config, option_sl_tp_unit: u })}
                          className={`px-2 py-1 text-[11px] font-mono ${config.option_sl_tp_unit === u ? "bg-info text-bg-0" : "bg-bg-2 text-dim hover:text-foreground"}`}
                          data-testid={`option-unit-${u}`}
                        >
                          {u === "pts" ? "Points" : "Percent"}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <Row label={`Target (${config.option_sl_tp_unit === "pts" ? "pts" : "%"})`} hint="Profit target on the option premium (e.g. 30%). Keep it realistic for the expected move; too greedy and few trades hit it.">
                      <Input
                        type="number"
                        min="0"
                        step="0.5"
                        placeholder="e.g. 40"
                        value={config.option_sl_tp_unit === "pts" ? config.option_target_pts : config.option_target_pct}
                        onChange={(e) => setConfig({
                          ...config,
                          [config.option_sl_tp_unit === "pts" ? "option_target_pts" : "option_target_pct"]: e.target.value,
                        })}
                        className="bg-bg-2 border-line h-8 text-xs"
                        data-testid="option-target-input"
                      />
                    </Row>
                    <Row label={`Stop (${config.option_sl_tp_unit === "pts" ? "pts" : "%"})`} hint="Stop on the option premium (e.g. 50%). Wider than the typical adverse wiggle or you'll be stopped on noise; too wide and losers hurt.">
                      <Input
                        type="number"
                        min="0"
                        step="0.5"
                        placeholder="e.g. 30"
                        value={config.option_sl_tp_unit === "pts" ? config.option_stop_pts : config.option_stop_pct}
                        onChange={(e) => setConfig({
                          ...config,
                          [config.option_sl_tp_unit === "pts" ? "option_stop_pts" : "option_stop_pct"]: e.target.value,
                        })}
                        className="bg-bg-2 border-line h-8 text-xs"
                        data-testid="option-stop-input"
                      />
                    </Row>
                  </div>
                  <div className="text-[10px] text-dimmer leading-snug">
                    Exits the option when its premium hits your target/stop, independent of the index.
                    If neither is hit, the spot signal's exit closes the trade. Stop is assumed to fill
                    first if a single 1-min bar spans both levels.
                  </div>
                  <div className="text-[10px] text-warning leading-snug">
                    Live parity: these values do not travel with presets into deployments. To replicate premium
                    exits in live auto-paper trading, set the deployment's auto-paper fallback target/stop
                    (points or %) in the Live Signals form — strategy-defined exits still take priority there.
                  </div>
                </>
              )}
            </div>

            {/* Exit / risk overlay (optional). Premium trailing-stop + breakeven +
                per-day caps — the SAME engine the optimizer searches and the deploy
                wizard enforces. Off by default => byte-identical payload. */}
            {config.option_backtest_enabled && (
              <div className="pt-2 border-t border-line space-y-2" data-testid="exit-controls-panel">
                <div className="flex items-center gap-2">
                  <Switch
                    checked={config.exit_controls_enabled}
                    onCheckedChange={(v) => setConfig({ ...config, exit_controls_enabled: v })}
                    data-testid="exit-controls-switch"
                  />
                  <span className="text-xs text-dim">Exit / risk controls (trailing · breakeven · daily caps)</span>
                  <Hint label="Exit / risk controls">Adds a premium TRAILING stop, a BREAKEVEN lock, and daily ₹/trade caps on top of the option exit. Trailing & breakeven need exit mode = 'Option premium SL/target' (they trail the option's own premium); daily caps always apply.</Hint>
                </div>
                {config.exit_controls_enabled && (
                  <>
                    {config.option_exit_mode !== "option_levels" && (
                      <div className="text-[10px] text-warning leading-snug" data-testid="exit-controls-mode-note">
                        Trailing &amp; breakeven need exit mode “Option premium SL/target” (they trail the option’s
                        own premium). They’re skipped under “Mirror spot exit”. Daily caps still apply.
                      </div>
                    )}
                    <div className="flex items-center gap-2">
                      <span className="text-xs text-dim">Unit</span>
                      <Hint label="Exit controls unit">Read the four fields below as a Fraction of entry premium (0.30 = 30%) or absolute Points. Fraction is recommended — it scales across strikes and days.</Hint>
                      <div className="flex rounded-md border border-line overflow-hidden">
                        {["pct", "pts"].map((u) => (
                          <button
                            key={u}
                            type="button"
                            onClick={() => setConfig({ ...config, exit_controls_unit: u })}
                            className={`px-2 py-1 text-[11px] font-mono ${config.exit_controls_unit === u ? "bg-info text-bg-0" : "bg-bg-2 text-dim hover:text-foreground"}`}
                            data-testid={`exit-controls-unit-${u}`}
                          >
                            {u === "pct" ? "Fraction" : "Points"}
                          </button>
                        ))}
                      </div>
                      <span className="text-[10px] text-dimmer">
                        {config.exit_controls_unit === "pct" ? "0.25 = 25% of entry premium" : "absolute premium points"}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <Row label={`Breakeven trigger ${config.exit_controls_unit === "pts" ? "(pts profit)" : "(fraction)"}`} hint="Once the option is up by this much, the stop jumps to the Breakeven lock level so you stop risking your own capital. e.g. 0.30 = at +30%, arm breakeven. Set it ABOVE your typical noise (too low = armed on a wiggle, then stopped flat). Must be GREATER than Breakeven lock.">
                        <Input
                          type="number" min="0" step={config.exit_controls_unit === "pts" ? "0.5" : "0.05"}
                          value={config.breakeven_trigger}
                          onChange={(e) => setConfig({ ...config, breakeven_trigger: e.target.value })}
                          placeholder={config.exit_controls_unit === "pts" ? "off" : "0.30 = +30% arms BE"}
                          className="bg-bg-2 border-line h-8 text-xs" data-testid="exit-be-trigger"
                          disabled={config.option_exit_mode !== "option_levels"}
                        />
                      </Row>
                      <Row label={`Breakeven lock ${config.exit_controls_unit === "pts" ? "(pts above entry)" : "(fraction)"}`} hint="Where the stop sits after the trigger fires. 0 = lock at exact entry (can't lose on the trade). 0.05 = lock +5% (bank a small gain). Must be LESS than Breakeven trigger. A higher lock is safer but stops out sooner.">
                        <Input
                          type="number" min="0" step={config.exit_controls_unit === "pts" ? "0.5" : "0.05"}
                          value={config.breakeven_lock}
                          onChange={(e) => setConfig({ ...config, breakeven_lock: e.target.value })}
                          placeholder={config.exit_controls_unit === "pts" ? "0 = exact entry" : "0.0 = lock at entry"}
                          className="bg-bg-2 border-line h-8 text-xs" data-testid="exit-be-lock"
                          disabled={config.option_exit_mode !== "option_levels"}
                        />
                      </Row>
                      <Row label={`Trail activate ${config.exit_controls_unit === "pts" ? "(pts profit)" : "(fraction)"}`} hint="Premium gain at which the TRAILING stop switches on. e.g. 0.40 = start trailing at +40%. Set it ≥ Breakeven trigger so breakeven engages first and trailing then takes over for the big moves. Too low = trails on noise.">
                        <Input
                          type="number" min="0" step={config.exit_controls_unit === "pts" ? "0.5" : "0.05"}
                          value={config.trailing_activation}
                          onChange={(e) => setConfig({ ...config, trailing_activation: e.target.value })}
                          placeholder={config.exit_controls_unit === "pts" ? "off" : "0.40 = +40%"}
                          className="bg-bg-2 border-line h-8 text-xs" data-testid="exit-trail-activation"
                          disabled={config.option_exit_mode !== "option_levels"}
                        />
                      </Row>
                      <Row label={`Trail distance ${config.exit_controls_unit === "pts" ? "(pts from peak)" : "(fraction)"}`} hint="How far the trailing stop sits below the running peak. e.g. 0.25 = give back 25% from the peak. Tighter (0.15) locks more but exits on small pullbacks; looser (0.35) rides trends but gives back more. Match it to the instrument's intraday swings.">
                        <Input
                          type="number" min="0" step={config.exit_controls_unit === "pts" ? "0.5" : "0.05"}
                          value={config.trailing_distance}
                          onChange={(e) => setConfig({ ...config, trailing_distance: e.target.value })}
                          placeholder={config.exit_controls_unit === "pts" ? "—" : "0.25 = give back 25%"}
                          className="bg-bg-2 border-line h-8 text-xs" data-testid="exit-trail-distance"
                          disabled={config.option_exit_mode !== "option_levels"}
                        />
                      </Row>
                    </div>
                    <div className="pt-1 grid grid-cols-3 gap-2">
                      <Row label="Daily loss ₹" hint="Stop taking NEW trades once the session's realized loss reaches this (soft halt; auto-resets next session). Needs rupee costs on. Set to a loss you can stomach — e.g. 2–3× your average per-trade risk.">
                        <Input
                          type="number" min="0" step="500"
                          value={config.daily_cap_loss}
                          onChange={(e) => setConfig({ ...config, daily_cap_loss: e.target.value })}
                          placeholder={config.option_costs_enabled ? "e.g. 5000" : "needs costs"}
                          className="bg-bg-2 border-line h-8 text-xs" data-testid="exit-cap-loss"
                          disabled={!config.option_costs_enabled}
                        />
                      </Row>
                      <Row label="Daily target ₹" hint="Stop taking NEW trades once the session is up this much (lock in a good day). Needs rupee costs on.">
                        <Input
                          type="number" min="0" step="500"
                          value={config.daily_cap_target}
                          onChange={(e) => setConfig({ ...config, daily_cap_target: e.target.value })}
                          placeholder={config.option_costs_enabled ? "e.g. 8000" : "needs costs"}
                          className="bg-bg-2 border-line h-8 text-xs" data-testid="exit-cap-target"
                          disabled={!config.option_costs_enabled}
                        />
                      </Row>
                      <Row label="Max trades / day" hint="Cap entries per session — curbs overtrading in choppy regimes. e.g. 3–5 for a scalper. Doesn't need costs on.">
                        <Input
                          type="number" min="0" step="1"
                          value={config.daily_cap_max_trades}
                          onChange={(e) => setConfig({ ...config, daily_cap_max_trades: e.target.value })}
                          placeholder="e.g. 5"
                          className="bg-bg-2 border-line h-8 text-xs" data-testid="exit-cap-max-trades"
                        />
                      </Row>
                    </div>
                    <div className="text-[10px] text-dimmer leading-snug">
                      Daily ₹ caps are soft per-session governors (auto-resume next session). Loss/target need
                      costs on (they act on net ₹); max-trades doesn’t. Walk-forward toggle runs the spot WF only —
                      the overlay shows in the full-window option result, not the IS/OOS WF panel.
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        </Panel>

        <Panel
          title={<span>Strategy Parameters<Hint label="Strategy Parameters">Strategy-specific knobs. Each comes from the strategy's own schema — hover the strategy description above for what the strategy does. Start from the defaults; change one at a time and re-run, and prefer values the Optimizer found robust (stable in-sample vs out-of-sample) over a single lucky peak.</Hint></span>}
          right={<button onClick={() => setParamsOpen(!paramsOpen)} className="text-dim hover:text-foreground" data-testid="backtest-params-toggle">{paramsOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}</button>}
          testid="backtest-params-panel"
        >
          {paramsOpen && selectedStrategy && (
            <div className="space-y-3">
              {Object.entries(selectedStrategy.parameter_schema || {}).map(([key, def]) => (
                <ParamRow key={key} name={key} def={def} value={config.params[key]} onChange={(v) => setParam(key, v)} />
              ))}
              {(!selectedStrategy.parameter_schema || Object.keys(selectedStrategy.parameter_schema).length === 0) && (
                <div className="text-xs text-dimmer">No tunable parameters.</div>
              )}
              {(() => {
                // Params carried invisibly from an optimizer preset (e.g. tuned
                // indicator periods) — show them so the run is reproducible on sight.
                const schemaKeys = new Set(Object.keys(selectedStrategy.parameter_schema || {}));
                const carried = Object.entries(config.params || {}).filter(([k]) => !schemaKeys.has(k));
                if (carried.length === 0) return null;
                return (
                  <div className="rounded border border-line bg-bg-0 px-2 py-1.5 text-[11px] text-dimmer" data-testid="carried-preset-params">
                    <span className="text-dim">Carried from preset:</span>{" "}
                    <span className="font-mono">{carried.map(([k, v]) => `${k}=${v}`).join(" · ")}</span>
                  </div>
                );
              })()}
              {Object.keys(indicatorCatalog).length > 0 && (
                <IndicatorPeriodsGroup
                  catalog={indicatorCatalog}
                  values={indicatorParams}
                  onChange={setIndicatorParam}
                />
              )}
            </div>
          )}
        </Panel>

        <SpotPreflightPanel
          report={spotPreflight}
          checking={spotPreflighting}
          hasWindow={Boolean(config.start_date && config.end_date)}
          onCheck={() => checkSpotData(false)}
          onIngest={() => checkSpotData(true)}
        />

        {config.option_backtest_enabled && (
          <PreflightPanel
            preflight={preflight}
            preflighting={preflighting}
            onCheck={() => checkOptionData(false)}
            onIngest={() => checkOptionData(true)}
          />
        )}

        <Button
          onClick={runBacktest}
          disabled={running}
          className="w-full bg-info text-bg-0 hover:bg-info/90 font-semibold"
          data-testid="backtest-run-button"
        >
          {running ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Play className="w-4 h-4 mr-2" />}
          {running ? "Running…" : "Run Backtest"}
        </Button>

        <div>
          <Button
            variant="outline"
            size="sm"
            onClick={saveAsPreset}
            className="w-full h-8 text-xs border-line"
            data-testid="backtest-save-preset"
          >
            <Save className="w-3.5 h-3.5 mr-1.5" /> Save setup as preset
          </Button>
          <div className="text-[10px] text-dimmer mt-1">
            Captures the strategy params + option execution / exit policy. Deployable as-is from Live Signals.
          </div>
        </div>
      </aside>

      {/* RIGHT: Results */}
      <section className="min-w-0 space-y-3">
        {running ? (
          <RunningResults progress={progress} config={config} />
        ) : !result ? (
          <EmptyResults />
        ) : (
          <ResultsView
            result={result}
            onSaveAsPreset={() => savePresetFromResult(result)}
            onDeploy={() => navigate(`/live?backtest=${encodeURIComponent(result.id)}`)}
          />
        )}
      </section>
    </div>

      <ResearchComparison pastRuns={pastRuns} presets={presets} />
      <BacktestRunJournal onLoadRun={loadPastRun} refreshKey={pastRuns.length} />
    </div>
  );
}

function PreflightPanel({ preflight, preflighting, onCheck, onIngest }) {
  const pct = preflight?.coverage_pct;
  const covColor = pct == null ? "text-dim" : pct >= 90 ? "text-positive" : pct >= 60 ? "text-warning" : "text-negative";
  return (
    <div className="rounded-lg border border-line bg-bg-1" data-testid="option-preflight-panel">
      <div className="px-3 py-2 border-b border-line flex items-center gap-2">
        <ShieldCheck className="w-3.5 h-3.5 text-info" />
        <div className="text-[11px] font-semibold uppercase tracking-wider text-dim">Option Data Preflight</div>
      </div>
      <div className="p-3 space-y-3">
        <p className="text-[11px] text-dimmer leading-relaxed">
          Verify that option candles exist for every spot signal before running. Missing data can be ingested from your broker.
        </p>
        <div className="flex flex-wrap gap-2">
          <Button
            onClick={onCheck}
            disabled={preflighting}
            variant="outline"
            className="flex-1 min-w-[8.5rem] text-xs h-8"
            data-testid="option-preflight-check"
          >
            {preflighting ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : <ShieldCheck className="w-3.5 h-3.5 mr-1.5" />}
            Check option data
          </Button>
          <Button
            onClick={onIngest}
            disabled={preflighting || !preflight || (preflight.missing_contract === 0 && preflight.missing_candle === 0)}
            variant="outline"
            className="flex-1 min-w-[8.5rem] text-xs h-8"
            data-testid="option-preflight-ingest"
          >
            Ingest missing & recheck
          </Button>
        </div>

        {preflight && preflight.enabled !== false && (
          <div className="rounded-md border border-line bg-bg-0 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] text-dim">Coverage</span>
              <span className={`text-sm font-semibold ${covColor}`}>{pct}%</span>
            </div>
            <div className="h-1.5 rounded-full bg-bg-2 overflow-hidden">
              <div
                className={`h-full ${pct >= 90 ? "bg-positive" : pct >= 60 ? "bg-warning" : "bg-negative"}`}
                style={{ width: `${Math.min(100, Math.max(0, pct || 0))}%` }}
              />
            </div>
            <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px] pt-1">
              <div className="flex justify-between"><span className="text-dimmer">Spot signals</span><span className="text-dim font-mono">{preflight.total_spot_trades}</span></div>
              <div className="flex justify-between"><span className="text-dimmer">Would pair</span><span className="text-positive font-mono">{preflight.would_pair}</span></div>
              <div className="flex justify-between"><span className="text-dimmer">Missing contract</span><span className={`font-mono ${preflight.missing_contract ? "text-negative" : "text-dim"}`}>{preflight.missing_contract}</span></div>
              <div className="flex justify-between"><span className="text-dimmer">Missing candles</span><span className={`font-mono ${preflight.missing_candle ? "text-warning" : "text-dim"}`}>{preflight.missing_candle}</span></div>
            </div>

            {preflight.ingest?.status === "started" && (
              <div className="rounded border border-info/40 bg-info/10 px-2 py-1.5 text-[11px] text-info">
                Ingesting missing option data…
                {preflight.ingest.stage === "contracts"
                  ? " syncing contracts"
                  : ` ${Math.round(preflight.ingest.progress_pct || 0)}%`}
                {" "}· run {String(preflight.ingest.run_id).slice(0, 8)} · auto re-check when done
              </div>
            )}
            {preflight.ingest?.status && preflight.ingest.status !== "started" && (
              <div className="rounded border border-warning/40 bg-warning/10 px-2 py-1.5 text-[11px] text-warning">
                {preflight.ingest.status === "failed" ? "Ingest failed" : "Ingest not started"}:{" "}
                {preflight.ingest.reason || preflight.ingest.error || preflight.ingest.status}
              </div>
            )}

            {Array.isArray(preflight.missing_contract_keys) && preflight.missing_contract_keys.length > 0 && (
              <details className="text-[11px]">
                <summary className="cursor-pointer text-dimmer hover:text-dim">
                  {preflight.missing_contract_keys.length} unresolved contract{preflight.missing_contract_keys.length > 1 ? "s" : ""}
                </summary>
                <div className="mt-1.5 max-h-28 overflow-auto font-mono text-dimmer space-y-0.5">
                  {preflight.missing_contract_keys.slice(0, 40).map((k, i) => (
                    <div key={i}>{k}</div>
                  ))}
                </div>
              </details>
            )}
          </div>
        )}

        {preflight && preflight.enabled === false && (
          <div className="rounded border border-line bg-bg-0 px-2 py-1.5 text-[11px] text-dimmer">
            Option execution is disabled — nothing to check.
          </div>
        )}
      </div>
    </div>
  );
}

function SpotPreflightPanel({ report, checking, hasWindow, onCheck, onIngest }) {
  const after = report?.after || {};
  const complete = Boolean(after.complete);
  const expected = Number(after.expected_days || 0);
  const fill = report?.fill || {};
  const problemDays = (report?.days || []).filter((day) => day.status !== "ok");
  const statusClass = complete ? "text-positive" : report ? "text-warning" : "text-dim";

  return (
    <div className="rounded-lg border border-line bg-bg-1" data-testid="spot-preflight-panel">
      <div className="px-3 py-2 border-b border-line flex items-center gap-2">
        <ShieldCheck className="w-3.5 h-3.5 text-info" />
        <div className="text-[11px] font-semibold uppercase tracking-wider text-dim">Spot Data Preflight</div>
      </div>
      <div className="p-3 space-y-3">
        <p className="text-[11px] text-dimmer leading-relaxed">
          Check the selected index and date window. If sessions are missing, ingest them through the same Upstox gap-fill used by the backtest; the result is rechecked automatically. This check is advisory and does not block a deterministic run.
        </p>
        {!hasWindow && (
          <div className="text-[11px] text-warning">Choose both backtest dates to check this window.</div>
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            onClick={onCheck}
            disabled={checking || !hasWindow}
            variant="outline"
            className="flex-1 min-w-[8.5rem] text-xs h-8"
            data-testid="spot-preflight-check"
          >
            {checking ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : <ShieldCheck className="w-3.5 h-3.5 mr-1.5" />}
            Check spot data
          </Button>
          <Button
            onClick={onIngest}
            disabled={checking || !hasWindow || !report || complete || expected === 0}
            variant="outline"
            className="flex-1 min-w-[8.5rem] text-xs h-8"
            data-testid="spot-preflight-ingest"
          >
            Ingest missing &amp; recheck
          </Button>
        </div>

        {report && (
          <div className="rounded-md border border-line bg-bg-0 p-3 space-y-2">
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-dim">Selected-window status</span>
              <span className={`font-semibold ${statusClass}`}>{complete ? "complete" : "needs review"}</span>
            </div>
            <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
              <div className="flex justify-between"><span className="text-dimmer">Complete sessions</span><span className="font-mono">{after.complete_days || 0}/{expected}</span></div>
              <div className="flex justify-between"><span className="text-dimmer">Missing</span><span className="font-mono">{after.missing_days || 0}</span></div>
              <div className="flex justify-between"><span className="text-dimmer">Incomplete</span><span className="font-mono">{after.incomplete_days || 0}</span></div>
              <div className="flex justify-between"><span className="text-dimmer">Hash/unverified</span><span className="font-mono">{Number(after.hash_mismatch_days || 0) + Number(after.unverified_days || 0)}</span></div>
            </div>
            {fill.attempted && (
              <div className={`rounded border px-2 py-1.5 text-[11px] ${fill.status === "failed" ? "border-warning/40 bg-warning/10 text-warning" : "border-line text-dim"}`}>
                Fill {fill.status || "unknown"} · {fmtInt(fill.fetched || 0)} fetched{fill.error ? ` · ${fill.error}` : ""} · automatic recheck shown above
              </div>
            )}
            {!fill.attempted && fill.reason && fill.reason !== "check_only" && fill.reason !== "coverage_complete" && (
              <div className="rounded border border-warning/40 bg-warning/10 px-2 py-1.5 text-[11px] text-warning">
                Ingest not started: {fill.reason}{fill.error ? ` · ${fill.error}` : ""}
              </div>
            )}
            {problemDays.length > 0 && (
              <details className="text-[11px]">
                <summary className="cursor-pointer text-dimmer hover:text-dim">{problemDays.length} session{problemDays.length > 1 ? "s" : ""} need review</summary>
                <div className="mt-1.5 max-h-28 overflow-auto font-mono text-dimmer space-y-0.5">
                  {problemDays.slice(0, 40).map((day) => <div key={day.date}>{day.date} · {day.status} · {day.stored_candles || 0}/{day.expected_candles || 0}</div>)}
                </div>
              </details>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function Panel({ title, children, right, testid, rootRef, className = "", bodyClassName = "p-3", bodyStyle }) {
  return (
    <div ref={rootRef} className={`rounded-lg border border-line bg-bg-1 ${className}`} data-testid={testid}>
      <div className="px-3 py-2 border-b border-line flex items-center shrink-0">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-dim">{title}</div>
        {right && <div className="ml-auto">{right}</div>}
      </div>
      <div className={bodyClassName} style={bodyStyle}>{children}</div>
    </div>
  );
}

// Inline "?" help affordance: focusable icon revealing a styled tooltip on
// hover/focus. Self-contained provider so it works wherever it's dropped.
const Hint = ({ children, label = "help" }) => (
  <TooltipProvider delayDuration={150}>
    <Tooltip>
      <TooltipTrigger asChild>
        <button type="button" aria-label={label}
          className="ml-1 inline-flex align-middle text-dimmer hover:text-dim focus:outline-none focus-visible:text-dim">
          <HelpCircle className="h-3 w-3" />
        </button>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs text-[11px] leading-snug">{children}</TooltipContent>
    </Tooltip>
  </TooltipProvider>
);

function Row({ label, hint, children }) {
  return (
    <div>
      <Label className="text-xs text-dim">{label}{hint && <Hint label={label}>{hint}</Hint>}</Label>
      <div className="mt-1">{children}</div>
    </div>
  );
}

// Strategy-agnostic indicator-period overrides (ema_fast, rsi_length, ...),
// sourced from the optimizer's INDICATOR_PARAM_CATALOG (single source of
// truth — see backend/app/optimizer.py). Collapsed by default since these are
// advanced/optional: most runs should use the strategy's own defaults.
function IndicatorPeriodsGroup({ catalog, values, onChange }) {
  const [open, setOpen] = useState(false);
  const entries = Object.entries(catalog);
  return (
    <div className="rounded border border-line bg-bg-0" data-testid="indicator-periods-group">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full px-2 py-1.5 flex items-center gap-1.5 text-left"
        data-testid="indicator-periods-toggle"
      >
        {open ? <ChevronDown className="w-3.5 h-3.5 text-dim" /> : <ChevronRight className="w-3.5 h-3.5 text-dim" />}
        <span className="text-[11px] font-semibold uppercase tracking-wider text-dim">Indicator periods (advanced)</span>
        <Hint label="Indicator periods (advanced)">
          Shared indicator-period knobs (EMA/RSI/MACD/ATR/ADX/CHOP/swing) used across strategies. Leave alone unless
          you know what you're changing — the optimizer already searches these when "optimize indicator periods" is
          enabled. Only values you change from the default are sent with the run.
        </Hint>
      </button>
      {open && (
        <div className="px-2 pb-2 space-y-3">
          {entries.map(([key, def]) => (
            <ParamRow
              key={key}
              name={key}
              def={def}
              value={values[key] ?? def.default}
              onChange={(v) => onChange(key, v)}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function ParamRow({ name, def, value, onChange }) {
  const t = def.type;
  if (t === "bool") {
    return (
      <div className="flex items-center gap-2">
        <Switch checked={!!value} onCheckedChange={onChange} data-testid={`param-${name}-switch`} />
        <span className="text-xs text-dim">{name}</span>
      </div>
    );
  }
  if (t === "int" || t === "float") {
    const min = def.min ?? 0;
    const max = def.max ?? 100;
    const decimals = t === "int" ? 0 : 2;
    const step = t === "int" ? 1 : (max - min) / 200;
    return (
      <NumberSliderInput
        label={name}
        value={Number(value ?? def.default)}
        min={min}
        max={max}
        step={step}
        decimals={decimals}
        onChange={onChange}
        testid={`param-${name}`}
      />
    );
  }
  return (
    <Row label={name}>
      <Input
        value={value ?? def.default}
        onChange={(e) => onChange(e.target.value)}
        className="bg-bg-2 border-line h-8"
        data-testid={`param-${name}-input`}
      />
    </Row>
  );
}

function EmptyResults() {
  return (
    <div
      className="rounded-lg border border-dashed border-line-strong bg-bg-1 p-8 text-center"
      data-testid="backtest-empty-state"
    >
      <div className="text-sm font-semibold mb-1">No backtest run yet</div>
      <div className="text-xs text-dim">Configure your setup on the left and click <b>Run Backtest</b>. Make sure the data warehouse has candles for the selected instrument first (Data Warehouse → Ingest).</div>
    </div>
  );
}

function RunningResults({ progress, config }) {
  const pct = Math.max(0, Math.min(100, Number(progress || 0)));
  // Rough phase label derived from estimated progress so the user sees the
  // pipeline moving even though it's a single backend request.
  const phase = pct < 25
    ? "Loading candles + indicators…"
    : pct < 55
      ? "Running strategy + simulating trades…"
      : pct < 85
        ? (config?.walkforward ? "Walk-forward folds (IS vs OOS)…" : "Computing metrics…")
        : config?.option_backtest_enabled
          ? "Pairing option candles…"
          : "Finalizing results…";
  return (
    <div
      className="rounded-lg border border-line bg-bg-1 p-6"
      data-testid="backtest-running-state"
      role="status"
      aria-live="polite"
      aria-busy="true"
    >
      <div className="flex items-center gap-3">
        <Loader2 className="w-5 h-5 text-info animate-spin shrink-0" />
        <div className="min-w-0">
          <div className="text-sm font-semibold">Backtest running, please wait…</div>
          <div className="text-xs text-dim truncate">
            <span className="font-mono">{config?.instrument}</span> · <span className="font-mono">{config?.strategy_id}</span> · {phase}
          </div>
        </div>
        <div className="ml-auto text-lg font-mono font-semibold text-info tabular-nums" data-testid="backtest-progress-pct">
          {Math.round(pct)}%
        </div>
      </div>
      <div className="mt-4 h-2 rounded bg-bg-3 overflow-hidden">
        <div
          className="h-full bg-info transition-all duration-200"
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className="mt-4 space-y-3">
        <Skeleton className="h-20 bg-bg-2" />
        <Skeleton className="h-[320px] bg-bg-2" />
      </div>
    </div>
  );
}

function ResultsView({ result, onSaveAsPreset, onDeploy }) {
  const m = result.metrics || {};
  // What the Trades pane is currently showing (rows + active filters). The CSV
  // export reads this so the download matches the screen; null until the table
  // mounts, at which point export falls back to the full run.
  const [tradesView, setTradesView] = useState(null);
  const kpi = useMemo(() => resultKpis(result), [result]);
  const premiumNative = isPremiumNative(result);
  const tradeRows = useMemo(() => displayTrades(result), [result]);
  const regimeDist = result.regime_distribution || {};
  const totalRegime = Object.values(regimeDist).reduce((s, v) => s + v, 0);
  const funnel = result.signal_funnel || {};

  // Lowest / highest the account (capital growth) ever reached — shown in the
  // KPI grid alongside Trades / Win Rate.
  const acctRange = useMemo(() => {
    const s = buildPerformanceSeries(result);
    const vals = s.accountValue.map((p) => p.value).filter((v) => Number.isFinite(v));
    return {
      currency: s.currency,
      capital: s.capital,
      min: vals.length ? Math.min(...vals) : null,
      max: vals.length ? Math.max(...vals) : null,
    };
  }, [result]);

  return (
    <div className="space-y-3" data-testid="backtest-results">
      {/* Header with badges + export */}
      <div className="flex items-center gap-2 flex-wrap">
        <SignificanceBadge significance={result.significance} />
        <div className="text-xs text-dim">
          <span className="font-mono">{result.instrument}</span> · <span className="font-mono">{result.strategy_id}</span> · {fmtInt(result.candle_count)} candles
          {result.name && <span className="ml-2 text-foreground font-medium">· {result.name}</span>}
        </div>
        {result.walkforward?.is_vs_oos?.divergence_warning && (
          <span className="text-xs px-2 py-1 rounded bg-amber-950 text-warning border border-amber-900" data-testid="divergence-warning">
            ⚠ IS vs OOS divergence &gt;15%
          </span>
        )}
        <div className="ml-auto flex items-center gap-1">
          <Button
            size="sm"
            variant="secondary"
            className="h-7 text-xs"
            onClick={() => exportBacktestConfig(result)}
            data-testid="export-config-button"
            title="Export strategy + params + filters as JSON (for re-import or sharing)"
          >
            <FileJson className="w-3 h-3 mr-1" /> Config
          </Button>
          <Button
            size="sm"
            variant="secondary"
            className="h-7 text-xs"
            onClick={() => exportBacktestResult(result)}
            data-testid="export-result-button"
            title="Export full backtest result (metrics + trades + equity + walk-forward) as JSON"
          >
            <Download className="w-3 h-3 mr-1" /> Result
          </Button>
          <Button
            size="sm"
            variant="secondary"
            className="h-7 text-xs"
            onClick={() => exportTradesCsv(result, tradesView?.runId === result.id ? tradesView : null)}
            data-testid="export-trades-csv-button"
            title="Export the trades table as CSV (Excel-friendly) — exports exactly the rows currently shown, including any direction / exit / outcome / date-range filter"
          >
            <FileText className="w-3 h-3 mr-1" /> Trades.csv
          </Button>
          {onSaveAsPreset && (
            <Button
              size="sm"
              variant="secondary"
              className="h-7 text-xs"
              onClick={onSaveAsPreset}
              data-testid="result-save-preset"
              title="Save THIS result's exact strategy params + option execution as a preset — for reuse elsewhere. Not required in order to deploy."
            >
              <Save className="w-3 h-3 mr-1" /> Save as preset
            </Button>
          )}
          {/* Deploy straight from the run. The backend has always accepted
              source_type="backtest_run" (with the same validation parity as a
              preset); the wizard simply never offered it, so every deployment
              was forced through a save-a-preset detour first. */}
          {onDeploy && result?.id && (
            <Button
              size="sm"
              className="h-7 text-xs bg-info text-bg-0 hover:bg-info/90 font-semibold"
              onClick={onDeploy}
              data-testid="result-deploy"
              title="Deploy THIS run's exact config to paper or live — no preset needed"
            >
              <Rocket className="w-3 h-3 mr-1" /> Deploy
            </Button>
          )}
        </div>
      </div>

      {/* KPI grid. Reads whichever envelope actually describes the run: a
          premium-native strategy's evaluate() is an inert stub, so result.metrics
          is a zero-filled stub and every card here rendered blank while the
          account-value card (which already went through the option portfolio)
          showed a large number. Units follow the family — a premium run is
          rupee-native, so the labels switch too rather than reporting rupees
          under a "(pts)" heading. */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="Trades" value={fmtInt(kpi.tradeCount)} testid="result-trades" />
        <MetricCard label="Win Rate" value={fmtPct(kpi.winRate)} testid="result-winrate" />
        <MetricCard label="Profit Factor" value={fmtNum(kpi.profitFactor, 2)} testid="result-pf" />
        <MetricCard
          label={kpi.currency ? "Net P&L (₹)" : "Net P&L (pts)"}
          value={kpi.currency ? `₹${fmtInt(kpi.netPnl)}` : fmtPnL(kpi.netPnl)}
          accent={colorPnL(kpi.netPnl)}
          testid="result-pnl"
        />
        <MetricCard
          label={kpi.currency ? "Max DD (₹)" : "Max DD (pts)"}
          value={kpi.currency ? `₹${fmtInt(Math.abs(kpi.maxDd ?? 0))}` : fmtPnL(kpi.maxDd)}
          accent="text-danger"
          testid="result-dd"
        />
        <MetricCard label="Sharpe" value={fmtNum(kpi.sharpe, 2)} testid="result-sharpe" />
        <MetricCard
          label={acctRange.currency ? "Lowest Acct Value" : "Lowest Equity"}
          value={acctRange.min == null ? "—" : (acctRange.currency ? `₹${fmtInt(acctRange.min)}` : fmtNum(acctRange.min, 0))}
          sub={acctRange.currency && acctRange.capital != null ? `from ₹${fmtInt(acctRange.capital)}` : undefined}
          accent={acctRange.currency && acctRange.min != null && acctRange.capital != null && acctRange.min < acctRange.capital ? "text-danger" : undefined}
          testid="result-acct-low"
        />
        <MetricCard
          label={acctRange.currency ? "Highest Acct Value" : "Highest Equity"}
          value={acctRange.max == null ? "—" : (acctRange.currency ? `₹${fmtInt(acctRange.max)}` : fmtNum(acctRange.max, 0))}
          accent="text-success"
          testid="result-acct-high"
        />
      </div>

      {/* Trust verdict (Piece 3): advisory option-₹ fragility / ruin / coverage
          flags. Never blocks; absent for spot-only / clean runs. */}
      <TrustScorecard quality={result?.quality} />

      {/* Performance: rupee-first hero + account/underlying chart + drawdown +
          high-value trade-quality metrics. The decision view, kept scannable. */}
      <PerformanceOverview result={result} />

      {/* Premium-native runs (premium_momentum): the spot panes above are
          empty BY DESIGN — this strategy's entries/exits are evaluated on
          option premium, never on spot signals, so the real result is the
          Option Execution card. Without this hoist it only lived inside the
          collapsed Advanced-analytics section and runs looked dead. */}
      {result.option_backtest?.dispatch === "premium_trigger_config" && (
        <>
          <div
            className="rounded-md border border-sky-900 bg-sky-950 text-sky-200 p-2.5 text-[11px] leading-relaxed"
            data-testid="premium-native-banner"
          >
            <span className="font-semibold">Premium-native strategy.</span> Entries and exits are
            evaluated on <span className="font-semibold">option premium</span>, not spot, so there is
            no index-price leg — the Trades table below lists the actual option trades, and its
            prices are premium. The spot equity curve and chart markers stay empty by design.
            Strike selection follows the <span className="font-mono">moneyness</span>/
            <span className="font-mono">reference_time</span> strategy params; the option-pairing
            form's moneyness is not used.{" "}
            <span className="font-semibold">Sizing:</span> the strategy's own{" "}
            <span className="font-mono">lots</span> param wins whenever it declares one — the option
            form's Lots applies only if it does not. Check the params panel, not the form, to see the
            size that actually ran.
          </div>
          {/* Configured capabilities this backtest did NOT simulate. The
              deployment path DOES honour these, so staying silent would let a
              user judge a two-leg strategy by single-leg numbers. */}
          {(result.option_backtest.dropped_params || []).length > 0 && (
            <div
              className="rounded-md border border-amber-900 bg-amber-950 text-amber-200 p-2.5 text-[11px] leading-relaxed"
              data-testid="premium-dropped-params-warning"
            >
              <span className="font-semibold">
                <AlertTriangle className="w-3 h-3 inline mr-1 -mt-0.5" />
                These configured settings were NOT simulated:
              </span>{" "}
              <span className="font-mono">
                {(result.option_backtest.dropped_params || []).join(", ")}
              </span>
              . The Backtest Lab's premium engine runs the single-leg
              momentum/stop/target/trail config only. Live and paper deployments
              DO apply them — so these results describe a different strategy from
              the one you would deploy. Treat them as a lower bound on behaviour,
              not a validation of the full configuration.
            </div>
          )}
          <OptionBacktestCard optionBacktest={result.option_backtest} />
        </>
      )}

      {/* Price chart with the strategy's trades drawn on it — moved out of
          Advanced analytics to sit directly below the performance/trade-quality
          view. Timeframe switch, entry/exit markers, focused-trade SL/target
          lines, and a date/time go-to. */}
      <BacktestChart result={result} />

      {/* Deep research analytics — collapsed by default so the decision view
          above stays uncluttered; expand for data-trust, option pairing,
          context breakdown, excursions, robustness and the signal funnel. */}
      <AdvancedAnalytics>
        <DataAuditCard audit={result.data_audit} />
        <OptionBacktestCard optionBacktest={result.option_backtest} />
        <ContextBreakdownCard optionBacktest={result.option_backtest} />
        <MaeMfeCard trades={result.trades} optionBacktest={result.option_backtest} />
        <MonteCarloCard trades={result.trades} optionBacktest={result.option_backtest} />
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <WalkForwardCard wf={result.walkforward} />
          <SignalFunnelCard funnel={funnel} regimeDist={regimeDist} totalRegime={totalRegime} />
        </div>
      </AdvancedAnalytics>

      {/* Trades table. `tradeRows` is the spot list for an ordinary run and the
          executed OPTION trades for a premium-native one — otherwise the pane
          iterated an empty spot list and told the user "No trades were taken"
          while option_backtest.trades held every fill. */}
      {/* Keyed by run id so loading a different run starts the table fresh.
          Filters are component state: without this, a date range set on one run
          stayed applied to the next one loaded, and a run from another period
          rendered "Trades (0 of N)" — an empty table that reads as "this run
          took no trades" rather than "your filter excludes everything". */}
      <TradesTable
        key={result.id}
        runId={result.id}
        trades={tradeRows}
        onViewChange={setTradesView}
        optionBacktest={result.option_backtest}
        premiumNative={premiumNative}
      />
    </div>
  );
}

function AdvancedAnalytics({ children }) {
  const [open, setOpen] = useState(true);
  return (
    <div className="rounded-lg border border-line bg-bg-1" data-testid="backtest-advanced-analytics">
      <button
        onClick={() => setOpen((v) => !v)}
        className="w-full px-3 py-2 flex items-center gap-2 text-left"
        data-testid="backtest-advanced-toggle"
      >
        {open ? <ChevronDown className="w-4 h-4 text-dim" /> : <ChevronRight className="w-4 h-4 text-dim" />}
        <span className="text-[11px] font-semibold uppercase tracking-wider text-dim">Advanced analytics</span>
        <span className="text-[11px] text-dimmer">data trust · option pairing · context · excursions · robustness · funnel</span>
      </button>
      {open && <div className="px-3 pb-3 space-y-3">{children}</div>}
    </div>
  );
}

function DataAuditCard({ audit }) {
  if (!audit) return null;
  const before = audit.before || {};
  const after = audit.after || {};
  const fill = audit.fill || {};
  const complete = after.complete;
  const badgeClass = complete
    ? "bg-emerald-950 text-emerald-200 border-emerald-900"
    : "bg-amber-950 text-warning border-amber-900";
  const fillText = fill.attempted
    ? `${fill.status || "unknown"} · ${fmtInt(fill.fetched || 0)} fetched`
    : `${fill.status || "skipped"} · ${fill.reason || "coverage_complete"}`;

  return (
    <Panel
      title="Data Audit"
      testid="data-audit-card"
      right={<ShieldCheck className={`w-4 h-4 ${complete ? "text-success" : "text-warning"}`} />}
    >
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-2">
        <div className="rounded-md border border-line bg-bg-2 p-2">
          <div className="text-[10px] uppercase tracking-wider text-dimmer">Status</div>
          <div className={`mt-1 inline-flex text-[10px] px-1.5 py-0.5 rounded border font-mono ${badgeClass}`}>
            {complete ? "trusted" : "needs review"}
          </div>
        </div>
        <AuditMetric label="Before" value={`${before.complete_days || 0}/${before.expected_days || 0}`} />
        <AuditMetric label="After" value={`${after.complete_days || 0}/${after.expected_days || 0}`} />
        <AuditMetric label="Missing" value={fmtInt(after.missing_days || 0)} />
        <AuditMetric label="Fill" value={fillText} />
      </div>
    </Panel>
  );
}

function AuditMetric({ label, value }) {
  return (
    <div className="rounded-md border border-line bg-bg-2 p-2 min-w-0">
      <div className="text-[10px] uppercase tracking-wider text-dimmer">{label}</div>
      <div className="text-xs font-mono mt-0.5 truncate" title={String(value)}>{value}</div>
    </div>
  );
}

function OptionBacktestCard({ optionBacktest }) {
  if (!optionBacktest?.enabled) return null;
  const metrics = optionBacktest.metrics || {};
  const coverage = optionBacktest.coverage || {};
  const data = optionBacktest.data || {};
  const autoFetch = data.auto_fetch || {};
  const trades = optionBacktest.trades || [];
  const paired = Number(metrics.paired_trade_count || 0);
  const totalSpot = Number(coverage.spot_trade_count || 0);
  const trusted = totalSpot > 0 && paired === totalSpot && !coverage.missing_contract && !coverage.missing_entry_candle && !coverage.missing_exit_candle;
  const badgeClass = trusted
    ? "bg-emerald-950 text-emerald-200 border-emerald-900"
    : "bg-amber-950 text-warning border-amber-900";

  return (
    <Panel
      title="Option Execution"
      testid="option-backtest-card"
      right={<ShieldCheck className={`w-4 h-4 ${trusted ? "text-success" : "text-warning"}`} />}
    >
      {data.candles_capped && (
        <div
          className="mb-3 rounded-md border border-amber-900 bg-amber-950 text-warning p-2 flex items-start gap-2 text-[11px]"
          role="alert"
          data-testid="option-candles-capped-warning"
        >
          <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0 text-warning" />
          <span>
            Option-candle load hit its row cap. Candles load oldest-first, so the{" "}
            <span className="font-semibold">newest</span> candles were dropped — trades in the most
            recent period may be unpaired and this result is incomplete. Narrow the date range and
            re-run to confirm pairing.
          </span>
        </div>
      )}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-2 mb-3">
        <AuditMetric label="Option P&L" value={fmtPnL(metrics.total_option_pnl_value)} />
        <AuditMetric label="Paired" value={`${fmtInt(paired)}/${fmtInt(totalSpot)}`} />
        <AuditMetric label="Win Rate" value={fmtPct(metrics.win_rate)} />
        <AuditMetric label="Candles" value={fmtInt(data.candles_loaded || 0)} />
        <div className="rounded-md border border-line bg-bg-2 p-2">
          <div className="text-[10px] uppercase tracking-wider text-dimmer">Trust</div>
          <div className={`mt-1 inline-flex text-[10px] px-1.5 py-0.5 rounded border font-mono ${badgeClass}`}>
            {trusted ? "paired" : "review"}
          </div>
        </div>
      </div>

      {/* Rupee account view: capital, ending equity, return, drawdown, Sharpe. */}
      {optionBacktest.portfolio && optionBacktest.sizing_config?.enabled && (
        <div className="mb-3" data-testid="option-portfolio-summary">
          <div className="text-[10px] uppercase tracking-wider text-dimmer mb-1">Account (rupee) — {optionBacktest.sizing_config.mode === "premium_at_risk" ? `${optionBacktest.sizing_config.risk_per_trade_pct}% risk/trade` : "fixed lots"}</div>
          <div className="grid grid-cols-2 lg:grid-cols-6 gap-2">
            <AuditMetric label="Capital" value={`₹${fmtInt(optionBacktest.portfolio.starting_capital)}`} />
            <AuditMetric label="Ending Equity" value={`₹${fmtInt(optionBacktest.portfolio.ending_equity)}`} />
            <div className="rounded-md border border-line bg-bg-2 p-2 min-w-0">
              <div className="text-[10px] uppercase tracking-wider text-dimmer">Return</div>
              <div className={`text-xs font-mono mt-0.5 ${colorPnL(optionBacktest.portfolio.total_return_pct)}`}>{fmtPct(optionBacktest.portfolio.total_return_pct, 2)}</div>
            </div>
            <div className="rounded-md border border-line bg-bg-2 p-2 min-w-0">
              <div className="text-[10px] uppercase tracking-wider text-dimmer">Max DD</div>
              <div className="text-xs font-mono mt-0.5 text-danger">{fmtPct(optionBacktest.portfolio.max_drawdown_pct, 2)}</div>
            </div>
            <AuditMetric label="Sharpe (daily)" value={optionBacktest.portfolio.sharpe_daily ?? "—"} />
            <AuditMetric label="Sortino" value={optionBacktest.portfolio.sortino_daily ?? "—"} />
          </div>
        </div>
      )}

      {/* Cost summary. The SPREAD is applied to the fills, so it is already
          absorbed by "gross" — showing only charges understated the true cost of
          the model 3.7x on the audited run. Both lines plus a combined total. */}
      {optionBacktest.cost_config?.enabled && (
        <div className="mb-3 rounded-md border border-line bg-bg-2 p-2 flex flex-wrap items-center gap-3 text-[11px]" data-testid="option-cost-summary">
          <span className="text-dim">Costs: <span className="font-mono text-foreground">on</span></span>
          <span
            className="font-mono text-dimmer"
            title="P&L at the SPREAD-ADJUSTED fills, before statutory charges — the spread is already deducted here, which is why it is listed separately below."
          >
            gross {fmtPnL(metrics.total_gross_option_pnl_value)}
          </span>
          <span className="font-mono text-rose-300" title="Bid-ask spread paid on entry + exit, already inside 'gross'">
            spread -{fmtNum(metrics.total_spread_cost_value, 2)}
          </span>
          <span className="font-mono text-rose-300">charges -{fmtNum(metrics.total_charges, 2)}</span>
          <span className="font-mono text-rose-200 font-semibold" title="Spread + charges — everything the cost model took">
            total cost -{fmtNum(metrics.total_cost_value, 2)}
          </span>
          <span className={`font-mono ${colorPnL(metrics.total_option_pnl_value)}`}>net {fmtPnL(metrics.total_option_pnl_value)}</span>
          <span className="text-dimmer font-mono ml-auto">
            brokerage ₹{optionBacktest.cost_config.brokerage_per_order}/order · spread {optionBacktest.cost_config.spread_pct_of_premium}%
          </span>
        </div>
      )}

      {/* No option cost model => the headline is 100% GROSS. This block used to
          render nothing at all, so a fully-gross result looked identical to a
          costed one. The run-level "Apply realistic costs" toggle does NOT cover
          this: it applies index-side slippage, which a premium-native strategy
          has none of, so it can be ON while option costs are entirely absent. */}
      {!optionBacktest.cost_config?.enabled && (
        <div className="mb-3 rounded-md border border-amber-900 bg-amber-950 text-amber-200 p-2.5 text-[11px] leading-relaxed" data-testid="option-costs-off-warning">
          <AlertTriangle className="w-3 h-3 inline mr-1 -mt-0.5" />
          <span className="font-semibold">No option cost model — these figures are GROSS.</span>{" "}
          No brokerage, no STT, no bid-ask spread. Turn on{" "}
          <span className="font-mono">Apply rupee costs</span> in the Option
          Execution panel to see tradeable numbers. The run-level{" "}
          <span className="font-mono">Apply realistic costs</span> switch does not
          cover this — it adds index-side slippage only, and a premium-native
          strategy has no index leg, so it can be ON while option costs are zero.
        </div>
      )}

      {/* Exit-mode summary: when premium SL/target is on, show the exit breakdown. */}
      {optionBacktest.exit_mode === "option_levels" && (
        <div className="mb-3 rounded-md border border-line bg-bg-2 p-2 flex flex-wrap items-center gap-3 text-[11px]" data-testid="option-exit-mode-summary">
          <span className="text-dim">Exit mode: <span className="font-mono text-foreground">option premium SL/target</span></span>
          <span className="text-emerald-300 font-mono">target {fmtInt(metrics.option_target_exits || 0)}</span>
          <span className="text-rose-300 font-mono">stop {fmtInt(metrics.option_stop_exits || 0)}</span>
          <span className="text-dimmer font-mono">signal/EOD {fmtInt(metrics.option_signal_exits || 0)}</span>
          {optionBacktest.option_exit_config && (
            <span className="text-dimmer font-mono ml-auto">
              {optionBacktest.option_exit_config.target_pts != null
                ? `T ${optionBacktest.option_exit_config.target_pts}pt / S ${optionBacktest.option_exit_config.stop_pts ?? "—"}pt`
                : `T ${optionBacktest.option_exit_config.target_pct ?? "—"}% / S ${optionBacktest.option_exit_config.stop_pct ?? "—"}%`}
            </span>
          )}
        </div>
      )}

      {/* DTE filter summary: how many sessions matched the selected DTE. */}
      {data.dte_filter?.filter != null && data.dte_filter.filter !== "all" && (
        <div className="mb-3 rounded-md border border-line bg-bg-2 p-2 flex flex-wrap items-center gap-3 text-[11px]" data-testid="option-dte-summary">
          <span className="text-dim">DTE <span className="font-mono text-foreground uppercase">{[].concat(data.dte_filter.filter).join(", ")}</span></span>
          <span className="text-dimmer font-mono">
            {data.dte_filter.input_sessions != null
              ? `${fmtInt(data.dte_filter.matched_sessions)} of ${fmtInt(data.dte_filter.input_sessions)} sessions matched · ${fmtInt(data.dte_filter.unknown_sessions)} unknown`
              : `${fmtInt(data.dte_filter.matched_trades || 0)} of ${fmtInt(data.dte_filter.input_trades || 0)} spot signals matched`}
          </span>
          {(data.dte_filter.matched_sessions ?? data.dte_filter.matched_trades) === 0 && (
            <span className="text-warning">No signals fell on this DTE in the window — widen the date range or pick another DTE.</span>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-2">
        <div className="rounded-md border border-line bg-bg-2 p-2" data-testid="option-pairing-coverage">
          <div className="text-[10px] uppercase tracking-wider text-dimmer mb-1">Pairing Coverage</div>
          <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
            <PairMetric label="Missing contract" value={coverage.missing_contract || 0} />
            <PairMetric label="Missing entry" value={coverage.missing_entry_candle || 0} />
            <PairMetric label="Missing exit" value={coverage.missing_exit_candle || 0} />
            <PairMetric label="Keys needed" value={data.instrument_keys_needed || 0} />
          </div>
        </div>
        <div className="rounded-md border border-line bg-bg-2 p-2" data-testid="option-auto-fetch-status">
          <div className="text-[10px] uppercase tracking-wider text-dimmer mb-1">Auto-Fetch</div>
          <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
            <PairMetric label="Status" value={autoFetch.status || "skipped"} />
            <PairMetric label="Keys" value={autoFetch.keys_fetched || 0} />
            <PairMetric label="Added" value={autoFetch.candles_added || 0} />
            <PairMetric label="Failed" value={(autoFetch.failed || []).length} />
          </div>
        </div>
      </div>

      {trades.length > 0 && (
        <div className="overflow-x-auto mt-3 max-h-[260px]">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-bg-2 z-10">
              <tr className="text-dim">
                <th className="text-left p-2">#</th>
                <th className="text-left p-2">Option</th>
                <th className="text-left p-2">Dir</th>
                <th className="text-right p-2">Entry</th>
                <th className="text-right p-2">Exit</th>
                <th className="text-right p-2">Target</th>
                <th className="text-right p-2">Stop</th>
                <th className="text-right p-2">Lots</th>
                <th className="text-left p-2">Exit Reason</th>
                <th className="text-right p-2">P&L</th>
                <th className="text-left p-2">Status</th>
              </tr>
            </thead>
            <tbody>
              {trades.slice(0, 50).map((t, idx) => (
                <tr key={`${t.index_trade_id}-${idx}`} className="border-b border-line">
                  <td className="p-2 font-mono">{idx + 1}</td>
                  <td className="p-2 font-mono">{t.trading_symbol || t.instrument_key || "-"}</td>
                  <td className={`p-2 font-mono font-medium ${t.direction === "CE" ? "text-emerald-300" : "text-rose-300"}`}>{t.direction}</td>
                  <td className="p-2 text-right font-mono">{fmtNum(t.entry_option_price)}</td>
                  <td className="p-2 text-right font-mono">{fmtNum(t.exit_option_price)}</td>
                  <td className="p-2 text-right font-mono text-dimmer">{t.option_target_level != null ? fmtNum(t.option_target_level) : "—"}</td>
                  <td className="p-2 text-right font-mono text-dimmer">{t.option_stop_level != null ? fmtNum(t.option_stop_level) : "—"}</td>
                  <td className="p-2 text-right font-mono" title={t.risk_amount != null ? `risk ₹${fmtNum(t.risk_amount, 0)}${t.risk_exceeded ? " (exceeded budget)" : ""}` : ""}>
                    {t.lots != null ? t.lots : "—"}{t.risk_exceeded ? <span className="text-warning"> ⚠</span> : ""}
                  </td>
                  <td className="p-2 text-[10px]">
                    <ExitReasonBadge reason={t.option_exit_reason} />
                  </td>
                  <td className={`p-2 text-right font-mono ${colorPnL(t.option_pnl_value)}`}>{fmtPnL(t.option_pnl_value)}</td>
                  <td className="p-2 text-[10px] text-dim" title={t.miss_reason || ""}>{t.status}{t.miss_reason ? " ⓘ" : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function ExitReasonBadge({ reason }) {
  if (!reason) return <span className="text-dimmer">—</span>;
  const map = {
    OPTION_TARGET: "bg-emerald-950 text-emerald-200 border-emerald-900",
    OPTION_STOP: "bg-rose-950 text-rose-200 border-rose-900",
    OPTION_SIGNAL_EXIT: "bg-slate-800 text-slate-200 border-slate-700",
    SPOT_EXIT: "bg-slate-800 text-slate-200 border-slate-700",
  };
  const label = {
    OPTION_TARGET: "target",
    OPTION_STOP: "stop",
    OPTION_SIGNAL_EXIT: "signal exit",
    SPOT_EXIT: "spot exit",
  }[reason] || reason.toLowerCase();
  return (
    <span className={`px-1.5 py-0.5 rounded border font-mono ${map[reason] || "bg-bg-3 text-dim border-line"}`}>
      {label}
    </span>
  );
}

function PairMetric({ label, value }) {
  return (
    <>
      <span className="text-dim truncate">{label}</span>
      <span className="text-right font-mono truncate" title={String(value)}>{typeof value === "number" ? fmtInt(value) : value}</span>
    </>
  );
}

// Context edge table — where the strategy actually makes/loses money, by
// regime / time-of-day / DTE / VIX bucket. This is the regime-routing insight.
const CONTEXT_DIMS = [
  { key: "regime", label: "Regime" },
  { key: "time_of_day", label: "Time of Day" },
  { key: "dte", label: "DTE" },
  { key: "vix_bucket", label: "VIX Regime" },
];

function ContextBreakdownCard({ optionBacktest }) {
  if (!optionBacktest?.enabled) return null;
  const cb = optionBacktest.context_breakdown;
  if (!cb) return null;
  const hasAny = CONTEXT_DIMS.some((d) => cb[d.key] && Object.keys(cb[d.key]).length > 0);
  if (!hasAny) return null;

  return (
    <Panel title="Context Edge — where this strategy works" testid="context-breakdown-card">
      <div className="text-[11px] text-dimmer mb-2">
        Net option P&L grouped by market context. Use this to find the regimes/sessions/DTEs where the strategy
        has real edge — and where to switch it off. (VIX shows once India VIX is ingested.)
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        {CONTEXT_DIMS.map((dim) => {
          const buckets = cb[dim.key] || {};
          const rows = Object.entries(buckets).sort((a, b) => (b[1].total_pnl_value || 0) - (a[1].total_pnl_value || 0));
          if (rows.length === 0) return null;
          return (
            <div key={dim.key} className="rounded-md border border-line bg-bg-2 p-2" data-testid={`context-dim-${dim.key}`}>
              <div className="text-[10px] uppercase tracking-wider text-dimmer mb-1">{dim.label}</div>
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-dim">
                    <th className="text-left p-1">Bucket</th>
                    <th className="text-right p-1">Trades</th>
                    <th className="text-right p-1">Win%</th>
                    <th className="text-right p-1">Net P&L</th>
                    <th className="text-right p-1">Avg</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(([bucket, s]) => (
                    <tr key={bucket} className="border-t border-line">
                      <td className="p-1 font-mono">{dim.key === "dte" && bucket !== "UNKNOWN" ? `DTE${bucket}` : bucket}</td>
                      <td className="p-1 text-right font-mono text-dim">{fmtInt(s.trade_count)}</td>
                      <td className="p-1 text-right font-mono">{fmtPct(s.win_rate, 1)}</td>
                      <td className={`p-1 text-right font-mono ${colorPnL(s.total_pnl_value)}`}>{fmtPnL(s.total_pnl_value)}</td>
                      <td className={`p-1 text-right font-mono ${colorPnL(s.avg_pnl_value)}`}>{fmtPnL(s.avg_pnl_value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        })}
      </div>
    </Panel>
  );
}

// ---- Client-side research analytics (no backend math) ----
// MAE = Maximum Adverse Excursion: how far a trade ran AGAINST you before it
// closed. MFE = Maximum Favorable Excursion: how far it ran in your favor.
// When option execution ran we use the option-leg excursions (premium points —
// what a real stop/target acts on); otherwise the spot-leg ones.
function median(arr) {
  if (!arr.length) return null;
  const s = [...arr].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}

function buildHistogram(values, bins = 12) {
  if (!values.length) return [];
  const max = Math.max(...values, 0);
  if (max <= 0) return [{ lo: 0, hi: 0, count: values.length }];
  const width = max / bins;
  const out = Array.from({ length: bins }, (_, i) => ({ lo: i * width, hi: (i + 1) * width, count: 0 }));
  for (const v of values) {
    const idx = Math.min(bins - 1, Math.max(0, Math.floor(v / width)));
    out[idx].count += 1;
  }
  return out;
}

function MiniHistogram({ data, color, testid }) {
  const maxCount = Math.max(...data.map((d) => d.count), 1);
  return (
    <div className="flex items-end gap-0.5 h-20 border-b border-line" data-testid={testid}>
      {data.map((d, i) => (
        <div
          key={i}
          className="flex-1 flex items-end h-full"
          title={`${fmtNum(d.lo, 1)}–${fmtNum(d.hi, 1)} pts · ${fmtInt(d.count)} trades`}
        >
          <div className={`w-full rounded-t-sm ${color}`} style={{ height: `${(d.count / maxCount) * 100}%` }} />
        </div>
      ))}
    </div>
  );
}

function MaeMfeCard({ trades, optionBacktest }) {
  const optionEnabled = !!optionBacktest?.enabled;
  const source = optionEnabled ? (optionBacktest.trades || []) : (trades || []);
  const mfeKey = optionEnabled ? "option_mfe_pts" : "mfe_pts";
  const maeKey = optionEnabled ? "option_mae_pts" : "mae_pts";
  const mfe = source.map((t) => Number(t[mfeKey])).filter((v) => Number.isFinite(v));
  const mae = source.map((t) => Number(t[maeKey])).filter((v) => Number.isFinite(v));
  if (mfe.length === 0 && mae.length === 0) return null;

  const medMfe = median(mfe);
  const medMae = median(mae);
  const maxMfe = mfe.length ? Math.max(...mfe) : 0;
  const maxMae = mae.length ? Math.max(...mae) : 0;
  const mfeHist = buildHistogram(mfe);
  const maeHist = buildHistogram(mae);
  const unit = optionEnabled ? "premium pts" : "spot pts";

  return (
    <Panel title="MAE / MFE Distribution" testid="mae-mfe-card">
      <div className="text-[11px] text-dimmer mb-3">
        Excursion of each trade in {unit}, from the {optionEnabled ? "paired option leg" : "spot leg"}. MFE = best
        unrealized move in your favor; MAE = worst move against you before exit.
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div data-testid="mfe-histogram-block">
          <div className="flex items-baseline justify-between mb-1">
            <span className="text-[10px] uppercase tracking-wider text-dimmer">MFE (favorable)</span>
            <span className="text-xs font-mono text-emerald-300">median {fmtNum(medMfe)} · max {fmtNum(maxMfe)}</span>
          </div>
          <MiniHistogram data={mfeHist} color="bg-emerald-700" testid="mfe-histogram" />
          <div className="flex justify-between text-[10px] text-dimmer font-mono mt-0.5">
            <span>0</span><span>{fmtNum(maxMfe, 1)}</span>
          </div>
        </div>
        <div data-testid="mae-histogram-block">
          <div className="flex items-baseline justify-between mb-1">
            <span className="text-[10px] uppercase tracking-wider text-dimmer">MAE (adverse)</span>
            <span className="text-xs font-mono text-rose-300">median {fmtNum(medMae)} · max {fmtNum(maxMae)}</span>
          </div>
          <MiniHistogram data={maeHist} color="bg-rose-700" testid="mae-histogram" />
          <div className="flex justify-between text-[10px] text-dimmer font-mono mt-0.5">
            <span>0</span><span>{fmtNum(maxMae, 1)}</span>
          </div>
        </div>
      </div>
      {medMae != null && (
        <div className="mt-3 text-[11px] text-dim" data-testid="mae-mfe-hint">
          Median MAE is <span className="font-mono text-foreground">{fmtNum(medMae)} {unit}</span> — a stop tighter than
          that would have closed half your trades early, including winners that later recovered.
        </div>
      )}
    </Panel>
  );
}

// ---- Monte Carlo: bootstrap-resample the per-trade P&L sequence ----
// We draw N trades WITH REPLACEMENT from the run's realized per-trade P&L,
// 1,000 times, rebuilding the equity path each time. This yields a distribution
// of both max drawdown and ending P&L (a plain order-shuffle would leave ending
// P&L constant). Shows P5/P50/P95 drawdown, ending-P&L percentiles, and the
// probability the strategy ends underwater P(net<0). All client-side.
function quantileAsc(sortedAsc, q) {
  if (!sortedAsc.length) return null;
  const pos = (sortedAsc.length - 1) * q;
  const base = Math.floor(pos);
  const rest = pos - base;
  const next = sortedAsc[base + 1];
  return next !== undefined ? sortedAsc[base] + rest * (next - sortedAsc[base]) : sortedAsc[base];
}

function MonteCarloCard({ trades, optionBacktest }) {
  const optionEnabled = !!optionBacktest?.enabled;
  const isMoney = optionEnabled;
  const sims = useMemo(() => {
    const source = optionEnabled ? (optionBacktest?.trades || []) : (trades || []);
    const pnlKey = optionEnabled ? "option_pnl_value" : "pnl_pts";
    // Filter to PAIRED explicitly rather than relying on Number.isFinite to drop
    // the MISSING_* rows — that worked by accident and would silently include any
    // unpaired row that happened to carry a numeric field.
    const usable = (optionEnabled ? source.filter((t) => t.status === "PAIRED") : source)
      .map((t) => Number(t[pnlKey]))
      .filter((v) => Number.isFinite(v));
    // The old bound took the FIRST 1000 trades and then reported that count as
    // the sample size, so a 3000-trade run was resampled from its first third and
    // presented as if it covered everything. Keep a bound (the inner loop is
    // RUNS x N) but sample UNIFORMLY AT RANDOM and disclose it.
    const MC_MAX = 2000;
    const total = usable.length;
    let pnl = usable;
    if (total > MC_MAX) {
      pnl = usable.slice();
      for (let i = pnl.length - 1; i > 0; i--) {
        const j = (Math.random() * (i + 1)) | 0;
        const t = pnl[i]; pnl[i] = pnl[j]; pnl[j] = t;
      }
      pnl = pnl.slice(0, MC_MAX);
    }
    const N = pnl.length;
    if (N < 5) return { N, total };
    const RUNS = 1000;
    const dd = new Array(RUNS);
    const end = new Array(RUNS);
    let negCount = 0;
    for (let r = 0; r < RUNS; r++) {
      let cum = 0, peak = 0, maxDD = 0;
      for (let i = 0; i < N; i++) {
        cum += pnl[(Math.random() * N) | 0];
        if (cum > peak) peak = cum;
        const d = peak - cum;
        if (d > maxDD) maxDD = d;
      }
      dd[r] = maxDD;
      end[r] = cum;
      if (cum < 0) negCount += 1;
    }
    dd.sort((a, b) => a - b);
    end.sort((a, b) => a - b);
    return {
      N, total, runs: RUNS,
      ddP5: quantileAsc(dd, 0.05), ddP50: quantileAsc(dd, 0.5), ddP95: quantileAsc(dd, 0.95),
      endP5: quantileAsc(end, 0.05), endP50: quantileAsc(end, 0.5), endP95: quantileAsc(end, 0.95),
      pNeg: negCount / RUNS,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trades, optionBacktest, optionEnabled]);

  const fmtV = (v) => (v == null ? "–" : isMoney ? `₹${fmtInt(v)}` : fmtNum(v));
  const unit = isMoney ? "net ₹" : "spot pts";

  if (!sims || sims.N < 5) {
    return (
      <Panel title="Monte Carlo (trade resampling)" testid="monte-carlo-card">
        <div className="text-xs text-dimmer">Need at least 5 trades to resample. This run has {fmtInt(sims?.N || 0)}.</div>
      </Panel>
    );
  }

  const pNegPct = sims.pNeg * 100;
  return (
    <Panel title="Monte Carlo (trade resampling)" testid="monte-carlo-card">
      <div className="text-[11px] text-dimmer mb-3" data-testid="mc-sample-note">
        {fmtInt(sims.runs)} bootstrap runs over {fmtInt(sims.N)}{sims.total > sims.N ? ` of ${fmtInt(sims.total)}` : ""} trades (drawn with replacement, {unit}). Shows how
        path-luck could reshape drawdown and the final result given this strategy's per-trade P&L.
        {sims.total > sims.N && (
          <span className="text-warning">
            {" "}Sampled uniformly at random from all {fmtInt(sims.total)} trades — not the first {fmtInt(sims.N)}.
          </span>
        )}
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
        <div className="rounded-md border border-line bg-bg-2 p-2" data-testid="mc-drawdown-block">
          <div className="text-[10px] uppercase tracking-wider text-dimmer">Max DD P5 / P50 / P95</div>
          <div className="text-xs font-mono mt-0.5 text-danger">
            {fmtV(sims.ddP5)} <span className="text-dimmer">/</span> {fmtV(sims.ddP50)} <span className="text-dimmer">/</span> {fmtV(sims.ddP95)}
          </div>
        </div>
        <div className="rounded-md border border-line bg-bg-2 p-2" data-testid="mc-ending-block">
          <div className="text-[10px] uppercase tracking-wider text-dimmer">Ending P&L P5 / P50 / P95</div>
          <div className="text-xs font-mono mt-0.5">
            <span className={colorPnL(sims.endP5)}>{fmtV(sims.endP5)}</span> <span className="text-dimmer">/</span>{" "}
            <span className={colorPnL(sims.endP50)}>{fmtV(sims.endP50)}</span> <span className="text-dimmer">/</span>{" "}
            <span className={colorPnL(sims.endP95)}>{fmtV(sims.endP95)}</span>
          </div>
        </div>
        <div className="rounded-md border border-line bg-bg-2 p-2" data-testid="mc-pneg-block">
          <div className="text-[10px] uppercase tracking-wider text-dimmer">P(net &lt; 0)</div>
          <div className={`text-base font-mono mt-0.5 ${pNegPct >= 25 ? "text-danger" : pNegPct >= 10 ? "text-warning" : "text-success"}`}>
            {fmtPct(pNegPct, 1)}
          </div>
        </div>
        <div className="rounded-md border border-line bg-bg-2 p-2">
          <div className="text-[10px] uppercase tracking-wider text-dimmer">Median Ending</div>
          <div className={`text-base font-mono mt-0.5 ${colorPnL(sims.endP50)}`}>{fmtV(sims.endP50)}</div>
        </div>
      </div>
      <div className="mt-2 text-[11px] text-dim" data-testid="monte-carlo-hint">
        {pNegPct >= 25
          ? `In ${fmtPct(pNegPct, 0)} of resampled paths this strategy ends underwater — the edge is fragile to trade order/luck.`
          : `Only ${fmtPct(pNegPct, 0)} of resampled paths end underwater, and the P5 drawdown is ${fmtV(sims.ddP5)} — size for the P95 drawdown of ${fmtV(sims.ddP95)}.`}
      </div>
    </Panel>
  );
}

function WalkForwardCard({ wf }) {
  // `measured: false` means no fold could be evaluated. That is NOT the same as
  // "in-sample and out-of-sample agree" — the old code reached the render path
  // with zero trades in every fold and displayed divergence_warning=false, i.e.
  // a green light computed from nothing, beside a large headline return.
  if (wf && wf.measured === false) {
    return (
      <Panel title="Walk-Forward Split Check (same params, IS vs OOS)" testid="walkforward-panel">
        <div className="rounded-md border border-amber-900 bg-amber-950 text-amber-200 p-2.5 text-[11px] leading-relaxed" data-testid="walkforward-unmeasured">
          <AlertTriangle className="w-3 h-3 inline mr-1 -mt-0.5" />
          <span className="font-semibold">Not validated out of sample.</span>{" "}
          {wf.note || "No folds could be measured."} This is an absence of
          evidence, not a pass — treat the headline numbers as in-sample only.
        </div>
      </Panel>
    );
  }
  if (!wf || !wf.folds || wf.folds.length === 0) {
    return (
      <Panel title="Walk-Forward Split Check (same params, IS vs OOS)" testid="walkforward-panel">
        <div className="text-xs text-dimmer">Walk-forward split check disabled or insufficient candles (≥200 needed).</div>
      </Panel>
    );
  }
  const iv = wf.is_vs_oos;
  const diverging = iv.divergence_warning;
  return (
    <Panel title="Walk-Forward Split Check (same params, IS vs OOS)" testid="walkforward-panel">
      <div className="grid grid-cols-2 gap-3 mb-3">
        <div className="rounded-md border border-line bg-bg-2 p-2">
          <div className="text-[10px] uppercase tracking-wider text-dimmer">Avg IS Win Rate</div>
          <div className="text-base font-mono mt-0.5">{fmtPct(iv.avg_is_win_rate)}</div>
        </div>
        <div className={`rounded-md border bg-bg-2 p-2 ${diverging ? "border-amber-900" : "border-line"}`}>
          <div className="text-[10px] uppercase tracking-wider text-dimmer">Avg OOS Win Rate</div>
          <div className="text-base font-mono mt-0.5">{fmtPct(iv.avg_oos_win_rate)}</div>
        </div>
      </div>
      <div className="text-xs space-y-1">
        <div className="flex justify-between"><span className="text-dim">Folds</span><span className="font-mono">{iv.fold_count}</span></div>
        <div className="flex justify-between"><span className="text-dim">Avg IS PF</span><span className="font-mono">{fmtNum(iv.avg_is_profit_factor)}</span></div>
        <div className="flex justify-between"><span className="text-dim">Avg OOS PF</span><span className="font-mono">{fmtNum(iv.avg_oos_profit_factor)}</span></div>
        <div className="flex justify-between"><span className="text-dim">OOS Trades</span><span className="font-mono">{fmtInt(wf.stitched_oos_trade_count)}</span></div>
        {/* The DECAY itself. A boolean at 10 points hid 9.44- and 9.65-point
            decays on two strategies that then failed out of sample, each
            rendering as a clean pass. */}
        <div className="flex justify-between">
          <span className="text-dim">Win-rate decay (IS→OOS)</span>
          <span
            className={`font-mono ${iv.avg_win_rate_delta == null ? "text-dimmer"
              : iv.divergence_warning ? "text-danger"
              : iv.divergence_soft ? "text-warning" : "text-success"}`}
            title="Average in-sample win rate minus average out-of-sample win rate, in percentage points. Positive = the strategy did WORSE out of sample, which is the overfitting direction."
          >
            {iv.avg_win_rate_delta == null ? "—" : `${iv.avg_win_rate_delta > 0 ? "+" : ""}${fmtNum(iv.avg_win_rate_delta, 2)} pts`}
          </span>
        </div>
      </div>
      {iv.divergence_soft && !iv.divergence_warning && (
        <div className="mt-2 rounded-md border border-amber-900 bg-amber-950 text-amber-200 p-2 text-[11px] leading-relaxed" data-testid="walkforward-soft-caution">
          <AlertTriangle className="w-3 h-3 inline mr-1 -mt-0.5" />
          Out-of-sample win rate is <span className="font-mono">{fmtNum(iv.avg_win_rate_delta, 2)}</span> points
          below in-sample. That is below the hard warning threshold but it is the
          overfitting direction — two strategies with a ~9.5-point decay passed
          this panel and then failed a real holdout. Treat as unproven.
        </div>
      )}
    </Panel>
  );
}

function SignalFunnelCard({ funnel, regimeDist, totalRegime }) {
  const stages = [
    { label: "Bars evaluated", value: funnel.evaluated, color: "bg-info" },
    { label: "Out of window", value: funnel.out_of_window, color: "bg-slate-600" },
    { label: "Score below threshold", value: funnel.score_below_threshold, color: "bg-slate-500" },
    { label: "Blocked by strategy", value: funnel.blocked_by_strategy, color: "bg-amber-700" },
    { label: "Blocked by pretrade", value: funnel.blocked_by_pretrade, color: "bg-amber-600" },
    { label: "In cooldown", value: funnel.in_cooldown, color: "bg-slate-700" },
    { label: "Signals FIRED", value: funnel.signals_fired, color: "bg-emerald-600" },
  ];
  const max = Math.max(...stages.map((s) => s.value || 0), 1);
  return (
    <Panel title="Signal Funnel + Regimes" testid="signal-funnel-panel">
      <div className="space-y-1.5 mb-3">
        {stages.map((s) => (
          <div key={s.label} className="flex items-center gap-2 text-xs">
            <div className="w-32 text-dim shrink-0">{s.label}</div>
            <div className="flex-1 h-3 bg-bg-2 rounded-sm overflow-hidden border border-line">
              <div className={`h-full ${s.color}`} style={{ width: `${((s.value || 0) / max) * 100}%` }}></div>
            </div>
            <div className="w-12 text-right font-mono">{fmtInt(s.value || 0)}</div>
          </div>
        ))}
      </div>
      <div className="border-t border-line pt-2">
        <div className="text-[10px] uppercase tracking-wider text-dimmer mb-1">Regime Distribution</div>
        <div className="flex flex-wrap gap-1">
          {Object.entries(regimeDist).sort((a, b) => b[1] - a[1]).map(([r, c]) => (
            <RegimeBadge key={r} regime={r} count={c} total={totalRegime} />
          ))}
        </div>
      </div>
    </Panel>
  );
}

const TRADE_COLUMNS = [
  { key: "idx", label: "#", align: "left", sortable: true, defaultWidth: 50 },
  { key: "direction", label: "Dir", align: "left", sortable: true, defaultWidth: 60 },
  { key: "entry_ts", label: "Entry", align: "left", sortable: true, defaultWidth: 90 },
  { key: "entry_price", label: "Entry Px", align: "right", sortable: true, defaultWidth: 90 },
  { key: "exit_ts", label: "Exit", align: "left", sortable: true, defaultWidth: 90 },
  { key: "exit_price", label: "Exit Px", align: "right", sortable: true, defaultWidth: 90 },
  { key: "exit_reason", label: "Reason", align: "left", sortable: true, defaultWidth: 100 },
  { key: "score", label: "Score", align: "right", sortable: true, defaultWidth: 70 },
  { key: "pnl_pts", label: "P&L (pts)", align: "right", sortable: true, defaultWidth: 90 },
  { key: "pnl_pct", label: "P&L %", align: "right", sortable: true, defaultWidth: 80 },
];

function SortHeader({ col, sort, onSort, headerProps, resizeHandleProps, width }) {
  const active = sort.key === col.key;
  const Icon = !active ? ChevronsUpDown : sort.dir === "asc" ? ArrowUp : ArrowDown;
  const alignCls = col.align === "right" ? "text-right" : "text-left";
  const style = width != null ? { width: `${width}px` } : undefined;
  const dragCls = headerProps?.["data-drag-over"] ? "bg-bg-3" : "";
  const resizeHandle = resizeHandleProps ? (
    <span
      {...resizeHandleProps}
      className="absolute top-0 right-0 h-full w-1.5 cursor-col-resize hover:bg-info/40"
      onClick={(e) => e.stopPropagation()}
    />
  ) : null;
  if (!col.sortable) {
    return (
      <th {...headerProps} className={`relative ${alignCls} p-2 ${dragCls}`} style={style}>
        {col.label}
        {resizeHandle}
      </th>
    );
  }
  return (
    <th {...headerProps} className={`relative ${alignCls} p-2 ${dragCls}`} style={style}>
      <button
        type="button"
        onClick={() => onSort(col.key)}
        className={`inline-flex items-center gap-1 hover:text-foreground transition-colors ${active ? "text-foreground" : ""} ${col.align === "right" ? "flex-row-reverse" : ""}`}
        data-testid={`trades-sort-${col.key}`}
        title={`Sort by ${col.label}`}
      >
        <span>{col.label}</span>
        <Icon className={`w-3 h-3 ${active ? "text-info" : "text-dimmer"}`} />
      </button>
      {resizeHandle}
    </th>
  );
}

function TradesTable({ trades, optionBacktest, premiumNative = false, onViewChange, runId = null }) {
  const { panelRef, maximized, toggleMaximize } = useMaximize();
  const [sort, setSort] = useState({ key: "idx", dir: "asc" });
  const [dirFilter, setDirFilter] = useState("ALL");
  const [reasonFilter, setReasonFilter] = useState("ALL");
  const [resultFilter, setResultFilter] = useState("ALL"); // ALL | win | loss
  // Date range (IST calendar dates, "YYYY-MM-DD"). Empty = unbounded.
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const onSort = (key) => {
    setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }));
  };

  // When option backtest ran, each row carries its matched option leg so the
  // table can show the correlated option detail.
  const optionEnabled = !!optionBacktest?.enabled;

  // Stamp original index so "#" remains stable regardless of sort/filter, and
  // flatten the matched option leg fields onto each row for sorting/rendering.
  // The join itself lives in backtestMetrics so the CSV export renders the same
  // contract — it used to be inlined here and the download read the raw spot
  // list, which is how every option column went missing from Trades.csv.
  const indexed = useMemo(
    () => joinOptionLegs(trades, optionBacktest),
    [trades, optionBacktest]
  );

  // Bound the date pickers to the run's own span so a user cannot select a
  // window the run never covered and read the empty result as "no trades".
  const runDateBounds = useMemo(() => {
    const ds = indexed.map((t) => tsToIstDate(t.entry_ts)).filter(Boolean).sort();
    return { min: ds[0] || "", max: ds[ds.length - 1] || "" };
  }, [indexed]);

  const exitReasons = useMemo(() => {
    const set = new Set();
    for (const t of indexed) if (t.exit_reason) set.add(t.exit_reason);
    return Array.from(set).sort();
  }, [indexed]);

  const filtered = useMemo(() => {
    let rows = indexed;
    if (dirFilter !== "ALL") rows = rows.filter((t) => t.direction === dirFilter);
    if (reasonFilter !== "ALL") rows = rows.filter((t) => t.exit_reason === reasonFilter);
    // Win/Loss follows the leg that actually carries the money. On an option run
    // the spot leg is only a signal: measured across the stored corpus the two
    // disagree on 6-7% of trades, so filtering by `pnl_pts` showed 405 "wins" on
    // a run where just 344 trades made money. A leg that never paired has no
    // rupee outcome, so it is neither a win nor a loss and drops out of both.
    if (resultFilter !== "ALL") {
      const win = resultFilter === "win";
      rows = rows.filter((t) => {
        if (optionEnabled) {
          if (t.opt_pnl_value == null) return false;
          return win ? Number(t.opt_pnl_value) > 0 : Number(t.opt_pnl_value) <= 0;
        }
        if (t.pnl_pts == null) return false;  // same Number(null)===0 trap
        return win ? Number(t.pnl_pts) > 0 : Number(t.pnl_pts) <= 0;
      });
    }
    // Date range on the ENTRY stamp: a trade belongs to the session it was
    // opened in. Filtering on exit instead would move a trade held over a
    // boundary into a window it was never entered in.
    if (dateFrom) rows = rows.filter((t) => tsToIstDate(t.entry_ts) >= dateFrom);
    if (dateTo) rows = rows.filter((t) => tsToIstDate(t.entry_ts) <= dateTo);
    return rows;
  }, [indexed, dirFilter, reasonFilter, resultFilter, optionEnabled, dateFrom, dateTo]);

  const sorted = useMemo(() => {
    const rows = [...filtered];
    const { key, dir } = sort;
    const mul = dir === "asc" ? 1 : -1;
    rows.sort((a, b) => {
      const av = a[key];
      const bv = b[key];
      // Numeric vs string comparison.
      const an = typeof av === "number" ? av : Number(av);
      const bn = typeof bv === "number" ? bv : Number(bv);
      if (Number.isFinite(an) && Number.isFinite(bn)) return (an - bn) * mul;
      return String(av ?? "").localeCompare(String(bv ?? "")) * mul;
    });
    return rows;
  }, [filtered, sort]);

  // Publish the current view so the header's Trades.csv button exports exactly
  // what is on screen. The button lives in ResultsView, the filters live here;
  // without this the download silently ignored every filter the user had set.
  const viewFilters = useMemo(() => ({
    direction: dirFilter === "ALL" ? null : dirFilter,
    exit_reason: reasonFilter === "ALL" ? null : reasonFilter,
    outcome: resultFilter === "ALL" ? null : resultFilter,
    date_from: dateFrom || null,
    date_to: dateTo || null,
  }), [dirFilter, reasonFilter, resultFilter, dateFrom, dateTo]);

  useEffect(() => {
    if (!onViewChange) return;
    onViewChange({ rows: sorted, filters: viewFilters, total: indexed.length, runId });
  }, [onViewChange, sorted, viewFilters, indexed.length, runId]);

  // Build column set: base spot columns, plus option columns when paired. This
  // is recomputed fresh every render (option legs vary run-to-run), which is
  // exactly the shape useInteractiveColumns is designed to merge a persisted
  // width/order layout onto — by key, dropping stale keys, appending new ones.
  // Computed (and the hook below called) unconditionally, before the "no
  // trades" early return, to satisfy the Rules of Hooks.
  // "Lots" and "Qty" are SPLIT deliberately. One column labelled "Lots (Qty)"
  // rendered `quantity` (lots x lot size), so a 2-lot NIFTY trade displayed 130
  // under a heading containing the word "Lots" — which is how a user reading the
  // Option Execution pane came away believing their lot count was wrong.
  const optionColumns = [
    { key: "opt_symbol", label: "Opt Leg", align: "left", sortable: true, defaultWidth: 110 },
    { key: "opt_strike", label: "Strike", align: "right", sortable: true, defaultWidth: 80 },
    { key: "opt_lots", label: "Lots", align: "right", sortable: true, defaultWidth: 60 },
    { key: "opt_qty", label: "Qty", align: "right", sortable: true, defaultWidth: 70 },
    // For a premium-native run the base columns ALREADY carry the option premium
    // (there is no spot leg), so repeating entry/exit/P&L% here would show the
    // same number twice under two different headings.
    ...(premiumNative ? [] : [
      { key: "opt_entry", label: "Opt Entry", align: "right", sortable: true, defaultWidth: 90 },
      { key: "opt_exit", label: "Opt Exit", align: "right", sortable: true, defaultWidth: 90 },
      { key: "opt_pnl_pts", label: "Opt P&L pts", align: "right", sortable: true, defaultWidth: 95 },
      { key: "opt_pnl_pct", label: "Opt P&L%", align: "right", sortable: true, defaultWidth: 90 },
      // Was also labelled "Opt Exit" — two different columns (the premium fill
      // and the reason it exited) rendered under one identical heading.
      { key: "opt_exit_reason", label: "Opt Exit Reason", align: "left", sortable: true, defaultWidth: 110 },
    ]),
    { key: "opt_buy_value", label: "Buy ₹", align: "right", sortable: true, defaultWidth: 90 },
    { key: "opt_sell_value", label: "Sell ₹", align: "right", sortable: true, defaultWidth: 90 },
    { key: "opt_charges", label: "Charges ₹", align: "right", sortable: true, defaultWidth: 90 },
    { key: "opt_pnl_value", label: "Opt P&L (₹)", align: "right", sortable: true, defaultWidth: 100 },
  ];
  // A premium-native run has no spot leg at all: its "prices" ARE option premium,
  // so the base columns are relabelled rather than left implying an index level.
  const baseColumns = premiumNative
    ? TRADE_COLUMNS.map((c) => (
        c.key === "entry_price" ? { ...c, label: "Entry Prem" }
        : c.key === "exit_price" ? { ...c, label: "Exit Prem" }
        : c.key === "pnl_pts" ? { ...c, label: "P&L (prem pts)" }
        : c.key === "score" ? null  // also hidden globally via HIDDEN_COLUMN_KEYS
        : c))
      .filter(Boolean)
    : TRADE_COLUMNS;
  // Columns HIDDEN from the table — the fields stay on every row and in the CSV
  // export, they are just not rendered. `Opt Leg` already prints "25700 CE", so
  // Dir and Strike repeat it; when option execution is OFF there is no Opt Leg,
  // and Dir is then the only direction indicator, so it must come back.
  const HIDDEN_COLUMN_KEYS = new Set([
    "score",
    ...(optionEnabled ? ["direction", "opt_strike"] : []),
  ]);
  const columns = (optionEnabled ? [...baseColumns, ...optionColumns] : baseColumns)
    .filter((c) => !HIDDEN_COLUMN_KEYS.has(c.key));

  const { orderedColumns, getHeaderProps, getResizeHandleProps, resetLayout, isCustomized } = useInteractiveColumns({
    tableId: "backtest-trades",
    columns,
    defaultWidth: 90,
  });

  if (!trades.length) {
    return (
      <Panel title="Trades" testid="trades-panel">
        <div className="text-xs text-dimmer">No trades were taken in this run.</div>
      </Panel>
    );
  }

  const FilterSelect = ({ value, onChange, children, testid, title }) => (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="h-7 rounded-md border border-line bg-bg-2 px-2 text-[11px] text-foreground outline-none focus:ring-1 focus:ring-ring"
      data-testid={testid}
      title={title}
    >
      {children}
    </select>
  );

  return (
    <Panel
      rootRef={panelRef}
      className={maximized ? "flex flex-col overflow-hidden" : "overflow-auto"}
      bodyClassName={maximized ? "p-3 flex flex-col flex-1" : "p-3"}
      bodyStyle={maximized ? { minHeight: 0 } : undefined}
      title={`Trades (${sorted.length}${sorted.length !== indexed.length ? ` of ${indexed.length}` : ""})`}
      testid="trades-panel"
      right={
        <div className="flex items-center gap-1.5">
          <Filter className="w-3.5 h-3.5 text-dimmer" />
          <FilterSelect value={dirFilter} onChange={setDirFilter} testid="trades-filter-dir" title="Filter by direction">
            <option value="ALL">All dirs</option>
            <option value="CE">CE</option>
            <option value="PE">PE</option>
          </FilterSelect>
          <FilterSelect value={reasonFilter} onChange={setReasonFilter} testid="trades-filter-reason" title="Filter by exit reason">
            <option value="ALL">All exits</option>
            {exitReasons.map((r) => <option key={r} value={r}>{r}</option>)}
          </FilterSelect>
          <FilterSelect value={resultFilter} onChange={setResultFilter} testid="trades-filter-result" title={optionEnabled ? "Filter by outcome — decided by the option leg's rupee P&L, which is the money the run actually made" : "Filter by outcome"}>
            <option value="ALL">Win+Loss</option>
            <option value="win">Wins</option>
            <option value="loss">Losses</option>
          </FilterSelect>
          {/* Date range. Filters rows by ENTRY date and, because Trades.csv
              exports the view, scopes the export to a sub-period as well. */}
          <input
            type="date"
            value={dateFrom}
            min={runDateBounds.min || undefined}
            max={runDateBounds.max || undefined}
            onChange={(e) => setDateFrom(e.target.value)}
            className="h-7 rounded-md border border-line bg-bg-2 px-1.5 text-[11px] text-foreground outline-none focus:ring-1 focus:ring-ring"
            data-testid="trades-filter-date-from"
            title="From date (entry, IST) — also scopes the Trades.csv export"
          />
          <span className="text-[11px] text-dimmer">-</span>
          <input
            type="date"
            value={dateTo}
            min={runDateBounds.min || undefined}
            max={runDateBounds.max || undefined}
            onChange={(e) => setDateTo(e.target.value)}
            className="h-7 rounded-md border border-line bg-bg-2 px-1.5 text-[11px] text-foreground outline-none focus:ring-1 focus:ring-ring"
            data-testid="trades-filter-date-to"
            title="To date (entry, IST) — also scopes the Trades.csv export"
          />
          {(dateFrom || dateTo) && (
            <button
              type="button"
              onClick={() => { setDateFrom(""); setDateTo(""); }}
              className="h-7 px-1.5 text-[11px] text-dim hover:text-foreground"
              data-testid="trades-filter-date-clear"
              title="Clear date range"
            >
              clear
            </button>
          )}
          <ResetLayoutButton onReset={resetLayout} isCustomized={isCustomized} label="trades table" testid="trades-reset-layout" />
          <MaximizeButton maximized={maximized} onToggle={toggleMaximize} label="trades" testid="trades-maximize" />
        </div>
      }
    >
      {optionEnabled && (
        <div className="mb-2 text-[10px] text-dimmer">
          Spot signal paired with the option leg. "Opt Leg" is the contract chosen for the signal; Opt Entry/Exit are premium fills (after slippage).
        </div>
      )}
      <div
        className={maximized ? "overflow-auto flex-1" : "overflow-x-auto max-h-[400px]"}
        style={maximized ? { minHeight: 0 } : undefined}
      >
        <table className="w-full text-xs" data-testid="trades-table">
          <colgroup>
            {orderedColumns.map((col) => <col key={col.key} style={{ width: `${col.width}px` }} />)}
          </colgroup>
          <thead className="sticky top-0 bg-bg-2 z-10">
            <tr className="text-dim">
              {orderedColumns.map((col) => (
                <SortHeader
                  key={col.key}
                  col={col}
                  sort={sort}
                  onSort={onSort}
                  width={col.width}
                  headerProps={getHeaderProps(col.key)}
                  resizeHandleProps={getResizeHandleProps(col.key)}
                />
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.map((t) => {
              // Cell content keyed identically to TRADE_COLUMNS / the option
              // column keys above — same markup as the original fixed-order
              // JSX, just looked up per column so drag-reorder can rearrange
              // both header and body cells together.
              const cellRenderers = {
                idx: <td className="p-2 font-mono">{t.idx}</td>,
                direction: <td className={`p-2 font-mono font-medium ${t.direction === "CE" ? "text-emerald-300" : "text-rose-300"}`}>{t.direction}</td>,
                entry_ts: <td className="p-2 text-dim whitespace-nowrap">{tsToDateTime(t.entry_ts)}</td>,
                entry_price: <td className="p-2 text-right font-mono">{fmtNum(t.entry_price)}</td>,
                exit_ts: <td className="p-2 text-dim whitespace-nowrap">{tsToDateTime(t.exit_ts)}</td>,
                exit_price: <td className="p-2 text-right font-mono">{fmtNum(t.exit_price)}</td>,
                exit_reason: <td className="p-2 text-[10px] text-dim">{t.exit_reason}</td>,
                score: <td className="p-2 text-right font-mono text-dim">{t.score}</td>,
                pnl_pts: <td className={`p-2 text-right font-mono ${colorPnL(t.pnl_pts)}`}>{fmtPnL(t.pnl_pts)}</td>,
                pnl_pct: <td className={`p-2 text-right font-mono ${colorPnL(t.pnl_pts)}`}>{fmtPct(t.pnl_pct, 2)}</td>,
                opt_symbol: (
                  <td className="p-2 font-mono text-[10px]" title={t.opt_symbol || ""}>
                    {t.opt_symbol
                      ? <span>{t.opt_side ? <span className={t.opt_side === "CE" ? "text-emerald-300" : "text-rose-300"}>{t.opt_strike} {t.opt_side}</span> : t.opt_symbol}</span>
                      : <span className="text-dimmer">{t.opt_status ? t.opt_status.replace(/_/g, " ").toLowerCase() : "—"}</span>}
                  </td>
                ),
                opt_strike: <td className="p-2 text-right font-mono text-[10px]">{t.opt_strike != null ? fmtInt(t.opt_strike) : "—"}</td>,
                // Lots and Qty are separate cells: one column showing `quantity`
                // under a heading containing "Lots" is what made a 2-lot trade
                // read as though the lot count were the contract quantity.
                opt_lots: (
                  <td className="p-2 text-right font-mono text-[10px]" title="Lots traded (contracts = lots x lot size)">
                    {t.opt_lots != null ? fmtInt(t.opt_lots) : "—"}
                  </td>
                ),
                opt_qty: (
                  <td className="p-2 text-right font-mono text-[10px]" title="Contract quantity = lots x lot size">
                    {t.opt_qty != null ? fmtInt(t.opt_qty) : "—"}
                  </td>
                ),
                opt_entry: <td className="p-2 text-right font-mono">{t.opt_entry != null ? fmtNum(t.opt_entry) : "—"}</td>,
                opt_exit: <td className="p-2 text-right font-mono">{t.opt_exit != null ? fmtNum(t.opt_exit) : "—"}</td>,
                opt_pnl_pts: (
                  <td className={`p-2 text-right font-mono ${colorPnL(t.opt_pnl_pts)}`}
                      title="Gross premium move in points (Opt Exit - Opt Entry), before charges. The rupee column is NET of charges, so pts x Qty will not equal it.">
                    {t.opt_pnl_pts != null ? fmtPnL(t.opt_pnl_pts) : "—"}
                  </td>
                ),
                opt_pnl_pct: <td className={`p-2 text-right font-mono ${colorPnL(t.opt_pnl_pct)}`}>{t.opt_pnl_pct != null ? fmtPct(t.opt_pnl_pct, 1) : "—"}</td>,
                opt_buy_value: <td className="p-2 text-right font-mono text-dim">{t.opt_buy_value != null ? `₹${fmtInt(t.opt_buy_value)}` : "—"}</td>,
                opt_sell_value: <td className="p-2 text-right font-mono text-dim">{t.opt_sell_value != null ? `₹${fmtInt(t.opt_sell_value)}` : "—"}</td>,
                opt_charges: <td className="p-2 text-right font-mono text-dimmer" title="Round-trip statutory charges (brokerage/STT/exchange/GST/SEBI/stamp; 0 when 'Apply realistic costs' is off)">{t.opt_charges != null ? `₹${fmtNum(t.opt_charges, 0)}` : "—"}</td>,
                opt_exit_reason: <td className="p-2 text-[10px]"><ExitReasonBadge reason={t.opt_exit_reason} /></td>,
                opt_pnl_value: <td className={`p-2 text-right font-mono ${colorPnL(t.opt_pnl_value)}`}>{t.opt_pnl_value != null ? fmtPnL(t.opt_pnl_value) : "—"}</td>,
              };
              return (
                <tr key={t.idx} className="border-b border-line hover:bg-bg-2" data-testid="trade-row">
                  {orderedColumns.map((col) => (
                    <Fragment key={col.key}>{cellRenderers[col.key]}</Fragment>
                  ))}
                </tr>
              );
            })}
            {sorted.length === 0 && (
              <tr data-testid="trades-empty-filtered">
                <td colSpan={orderedColumns.length} className="p-4 text-center text-dimmer">No trades match the current filters.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
