import axios from "axios";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
export const API = `${BACKEND_URL}/api`;

export const apiClient = axios.create({
  baseURL: API,
  timeout: 60000,
});

// Heavy SYNCHRONOUS endpoints (backtest run, warehouse sync, data-hygiene scans,
// audits) can run for several minutes on large date ranges. They get a long
// PER-REQUEST timeout so they don't hit the 60s default — while ordinary calls keep
// the short global so a wedged backend still fails fast. Build-time configurable via
// REACT_APP_API_TIMEOUT_LONG (REACT_APP_* is baked at build, so it needs a rebuild;
// it is not a live runtime dial). FUTURE (#3): move /backtest/run to the optimizer's
// fire-and-poll job pattern, which removes this timeout class entirely.
export const LONG_TIMEOUT_MS = parseInt(process.env.REACT_APP_API_TIMEOUT_LONG || "600000", 10);

export const api = {
  optionSignalReplay: (params, signal) => apiClient.get("/charts/option-signals/replay", {
    params, signal, timeout: LONG_TIMEOUT_MS,
  }).then(response => response.data),
  // Health/Summary
  summary: () => apiClient.get("/dashboard/summary").then((r) => r.data),
  // Light reachability probe (a Mongo ping) for the sidebar's API-status dot. A short
  // per-request timeout: a wedged backend must read as "not responding", not hang 60s.
  health: () => apiClient.get("/health", { timeout: 5000 }).then((r) => r.data),
  marketHeader: () => apiClient.get("/market/header").then((r) => r.data),
  // Deterministic market analysis for the live cockpit (read-only, server-cached
  // ~8s): structure/regime, multi-timeframe trend, S/R, and option analytics.
  marketAnalysis: (instrument = "NIFTY") =>
    apiClient.get("/market/analysis", { params: { instrument } }).then((r) => r.data),

  // Strategies
  listStrategies: () => apiClient.get("/strategies").then((r) => r.data),
  getStrategy: (id) => apiClient.get(`/strategies/${id}`).then((r) => r.data),
  retireStrategy: (id) => apiClient.post(`/strategies/${id}/retire`).then((r) => r.data),
  unretireStrategy: (id) => apiClient.post(`/strategies/${id}/un-retire`).then((r) => r.data),
  deleteStrategy: (id, confirm = false) =>
    apiClient.delete(`/strategies/${id}`, { params: confirm ? { confirm: true } : {} }).then((r) => r.data),
  strategyReferences: (id) =>
    apiClient.get(`/strategies/${id}/references`).then((r) => r.data),
  reloadStrategies: () => apiClient.post("/strategies/reload").then((r) => r.data),
  getStrategyCatalog: () => apiClient.get("/strategies/catalog").then((r) => r.data),
  authorCompile: (spec) => apiClient.post("/strategies/author/compile", { spec }).then((r) => r.data),
  authorInstall: (spec, overwrite = false) =>
    apiClient.post("/strategies/author/install", { spec, overwrite }).then((r) => r.data),
  getAuthorProviders: () => apiClient.get("/strategies/author/providers").then((r) => r.data),
  // ruleset + answers carry the prior feasibility verdict and the user's
  // clarifications forward, so running "Check feasibility" measurably improves
  // what "Generate" produces instead of being a dead-end display.
  authorFromSource: (source, provider, ruleset, answers) =>
    apiClient.post("/strategies/author/from-source", { source, provider, ruleset, answers }, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  authorConverse: (source, provider, answers) =>
    apiClient.post("/strategies/author/converse", { source, provider, answers }, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  authorPythonFromSource: (source, provider) =>
    apiClient.post("/strategies/author/python-from-source", { source, provider }, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  validatePython: (code) =>
    apiClient.post("/strategies/author/python/validate", { code }, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  installPython: (code, strategy_id, overwrite = false) =>
    apiClient.post("/strategies/author/python/install", { code, strategy_id, overwrite }).then((r) => r.data),

  // Warehouse
  ingest: (instrument, days = 7) =>
    apiClient.post("/warehouse/ingest", { instrument, days }).then((r) => r.data),
  coverage: () => apiClient.get("/warehouse/coverage").then((r) => r.data),
  warehouseRuns: (limit = 50) =>
    apiClient.get(`/warehouse/runs?limit=${limit}`).then((r) => r.data),
  candles: (instrument, limit = 500) =>
    apiClient.get(`/warehouse/candles/${instrument}?limit=${limit}`).then((r) => r.data),
  warehouseLookup: (instrument, date, time) =>
    apiClient.get("/warehouse/lookup", {
      params: { instrument, date, ...(time ? { time } : {}) },
    }).then((r) => r.data),
  warehouseOhlc: (instrument, params = {}) =>
    apiClient.get(`/warehouse/ohlc/${instrument}`, { params }).then((r) => r.data),
  auditWarehouse: (instrument, startTs, endTs) =>
    apiClient.get(`/warehouse/audit/${instrument}`, {
      params: {
        ...(startTs ? { start_ts: startTs } : {}),
        ...(endTs ? { end_ts: endTs } : {}),
      },
      timeout: LONG_TIMEOUT_MS,
    }).then((r) => r.data),
  volatilityAudit: (payload) =>
    apiClient.post("/volatility/audit", payload, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  clearWarehouseData: (instrument = "ALL") =>
    apiClient.delete(`/warehouse/data/${instrument}?confirm=CLEAR`).then((r) => r.data),
  upstoxStatus: () => apiClient.get("/upstox/status").then((r) => r.data),
  startUpstoxAuth: () => apiClient.get("/upstox/auth/start").then((r) => r.data),
  upstoxAuthStart: () => apiClient.get("/upstox/auth/start").then((r) => r.data),
  getLiveFeedHealth: () => apiClient.get("/live-feed/health").then((r) => r.data),
  restartLiveFeed: async () => {
    // Best-effort manual bring-up: clears the supervisor's manual-stop suppression
    // and starts stream + roller. The supervisor keeps them up thereafter.
    await apiClient.post("/upstox/stream/start", {}).catch(() => {});
    return apiClient.post("/live-candles/start", {}).then((r) => r.data);
  },
  disconnectUpstox: () => apiClient.post("/upstox/disconnect").then((r) => r.data),
  marketQuote: (instrument) =>
    apiClient.get(`/upstox/market-quote/${instrument}`).then((r) => r.data),
  startUpstoxStream: (payload = {}) =>
    apiClient.post("/upstox/stream/start", payload).then((r) => r.data),
  stopUpstoxStream: () =>
    apiClient.post("/upstox/stream/stop").then((r) => r.data),
  upstoxStreamStatus: () =>
    apiClient.get("/upstox/stream/status").then((r) => r.data),
  latestUpstoxTicks: (limit = 50) =>
    apiClient.get(`/upstox/stream/ticks/latest?limit=${limit}`).then((r) => r.data),
  upstoxOptionStreamUniverse: (params = {}) =>
    apiClient.get("/upstox/stream/options/universe", { params }).then((r) => r.data),
  restartUpstoxOptionStream: (payload = {}) =>
    apiClient.post("/upstox/stream/options/restart", payload).then((r) => r.data),
  ingestUpstox: (payload) =>
    apiClient.post("/upstox/warehouse/ingest", payload).then((r) => r.data),
  startUpstoxIngestJob: (payload) =>
    apiClient.post("/upstox/warehouse/ingest/jobs", payload).then((r) => r.data),
  getUpstoxIngestJob: (id) =>
    apiClient.get(`/upstox/warehouse/ingest/jobs/${id}`).then((r) => r.data),
  previewOptionWarehouse: (payload) =>
    apiClient.post("/upstox/options/warehouse/preview", payload).then((r) => r.data),
  fetchOptionWarehouse: (payload) =>
    apiClient.post("/upstox/options/warehouse/fetch", payload).then((r) => r.data),
  startOptionWarehouseFetchJob: (payload) =>
    apiClient.post("/upstox/options/warehouse/fetch/jobs", payload).then((r) => r.data),
  getOptionWarehouseFetchJob: (id) =>
    apiClient.get(`/upstox/options/warehouse/fetch/jobs/${id}`).then((r) => r.data),
  backfillExpiredOptionContracts: (instrument, payload) =>
    apiClient.post(`/upstox/expired-options/contracts/${instrument}/sync`, payload).then((r) => r.data),
  auditOptionData: (instrument, params) =>
    apiClient.get(`/options/audit/${instrument}`, { params }).then((r) => r.data),
  clearOptionData: (instrument = "ALL") =>
    apiClient.delete(`/options/data/${instrument}?confirm=CLEAR`).then((r) => r.data),
  optionCoverage: (underlying) =>
    apiClient.get("/options/coverage", {
      params: underlying ? { underlying } : {},
    }).then((r) => r.data),
  marketHolidays: (year) =>
    apiClient.get("/calendar/holidays", {
      params: year ? { year } : {},
    }).then((r) => r.data),

  // Data Hygiene
  dataHygienePlan: (payload = {}) =>
    apiClient.post("/data-hygiene/plan", payload, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  dataHygieneExecute: (plan, payload = {}) =>
    apiClient.post("/data-hygiene/execute", { plan, ...payload }, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  dataHygieneCatchUp: (payload = {}) =>
    apiClient.post("/data-hygiene/catch-up", payload, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  dataHygieneLatest: () =>
    apiClient.get("/data-hygiene/latest").then((r) => r.data),
  warehouseSync: (payload = {}) =>
    apiClient.post("/warehouse/sync", payload, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  dataHygieneStatus: (planId) =>
    apiClient.get("/data-hygiene/status", {
      params: planId ? { plan_id: planId } : {},
    }).then((r) => r.data),
  autoUpdateStatus: () =>
    apiClient.get("/warehouse/auto-update/status").then((r) => r.data),
  autoUpdateToggle: (enabled) =>
    apiClient.post("/warehouse/auto-update/toggle", { enabled }).then((r) => r.data),
  autoUpdateRunNow: () =>
    apiClient.post("/warehouse/auto-update/run").then((r) => r.data),
  vixCoverage: () =>
    apiClient.get("/warehouse/vix/coverage").then((r) => r.data),
  vixIngest: (payload) =>
    apiClient.post("/warehouse/vix/ingest", payload).then((r) => r.data),

  // Profiles
  listProfiles: () => apiClient.get("/profiles").then((r) => r.data),
  saveProfile: (name, settings) =>
    apiClient.put(`/profiles/${name}`, { name, settings }).then((r) => r.data),

  // Backtest
  runBacktest: (payload) =>
    apiClient.post("/backtest/run", payload, { timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  // Fire-and-forget: returns {run_id, status} instantly; poll getBacktestRun until
  // status is terminal. Avoids holding one long request (no 60s-timeout / dup-run).
  startBacktest: (payload) =>
    apiClient.post("/backtest/start", payload).then((r) => r.data),
  optionPreflight: (payload, ingestMissing = false) =>
    apiClient.post("/backtest/option-preflight", payload, { params: { ingest_missing: ingestMissing }, timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  spotPreflight: (payload, ingestMissing = false) =>
    apiClient.post("/backtest/spot-preflight", payload, { params: { ingest_missing: ingestMissing }, timeout: LONG_TIMEOUT_MS }).then((r) => r.data),
  preflightIngestJob: (runId) =>
    apiClient.get(`/upstox/warehouse/ingest/jobs/${runId}`).then((r) => r.data),
  paperDeploymentStats: (deploymentId) =>
    apiClient.get("/paper/deployment-stats", { params: { deployment_id: deploymentId } }).then((r) => r.data),
  putPaperCaps: (deploymentId, caps) =>
    apiClient.put(`/deployments/${deploymentId}/paper-caps`, caps).then((r) => r.data),
  executionReceipts: (limit = 50, skip = 0) =>
    apiClient.get("/live-broker/execution-receipts", { params: { limit, skip } }).then((r) => r.data),
  liveTradeStats: () =>
    apiClient.get("/live-broker/trade-stats").then((r) => r.data),
  liveTradeHistory: (limit = 100, skip = 0, status = "") =>
    apiClient.get("/live-broker/trade-history", { params: { limit, skip, ...(status ? { status } : {}) } }).then((r) => r.data),
  listBacktestRuns: (limit = 50) =>
    apiClient.get(`/backtest/runs?limit=${limit}`).then((r) => r.data),
  getBacktestRun: (id) =>
    apiClient.get(`/backtest/runs/${id}`).then((r) => r.data),
  deleteBacktestRun: (id) =>
    apiClient.delete(`/backtest/runs/${id}`).then((r) => r.data),

  // Signals ledger + paper trading. (Manual research-signal creation,
  // lifecycle transitions, and the approval flow were retired 2026-06-12.)
  listSignals: (params = {}) =>
    apiClient.get("/signals", { params }).then((r) => r.data),
  listSignalsEnriched: (params = {}) =>
    apiClient.get("/signals/enriched", { params }).then((r) => r.data),
  purgeSignals: (payload) =>
    apiClient.post("/signals/purge", payload).then((r) => r.data),
  listPaperTrades: (params = {}) =>
    apiClient.get("/paper/trades", { params }).then((r) => r.data),
  openPositions: () => apiClient.get("/paper/open-positions").then((r) => r.data),
  purgePaperTrades: (payload) =>
    apiClient.post("/paper/trades/purge", payload).then((r) => r.data),
  markPaperTrade: (id, payload) =>
    apiClient.post(`/paper/trades/${id}/mark`, payload).then((r) => r.data),
  closePaperTrade: (id, payload) =>
    apiClient.post(`/paper/trades/${id}/close`, payload).then((r) => r.data),
  squareOffAll: () =>
    apiClient.post("/paper/square-off").then((r) => r.data),
  paperAnalytics: () => apiClient.get("/paper/analytics").then((r) => r.data),
  paperStrategyStats: () => apiClient.get("/paper/strategy-stats").then((r) => r.data),
  getPaperAccountConfig: () => apiClient.get("/paper/account-config").then((r) => r.data),
  setPaperAccountConfig: (payload) =>
    apiClient.put("/paper/account-config",
      typeof payload === "number" ? { starting_capital: payload } : payload).then((r) => r.data),
  listDeployments: (params = {}) =>
    apiClient.get("/deployments", { params }).then((r) => r.data),
  deploymentsOverview: () =>
    apiClient.get("/deployments/overview").then((r) => r.data),
  createDeployment: (payload) =>
    apiClient.post("/deployments", payload).then((r) => r.data),
  pauseDeployment: (id) =>
    apiClient.post(`/deployments/${id}/pause`).then((r) => r.data),
  resumeDeployment: (id) =>
    apiClient.post(`/deployments/${id}/resume`).then((r) => r.data),
  stopDeployment: (id) =>
    apiClient.post(`/deployments/${id}/stop`).then((r) => r.data),
  stopAllPaperDeployments: () =>
    apiClient.post("/deployments/paper/stop-all").then((r) => r.data),
  stopAllDeployments: () =>
    apiClient.post("/deployments/stop-all").then((r) => r.data),
  repinDeploymentSource: (id) =>
    apiClient.post(`/deployments/${id}/repin-source`).then((r) => r.data),
  archiveDeployment: (id, params = {}) =>
    apiClient.post(`/deployments/${id}/archive`, null, { params }).then((r) => r.data),
  evaluateDeployment: (id) =>
    apiClient.post(`/deployments/${id}/evaluate-on-close`).then((r) => r.data),
  evaluateActiveDeployments: () =>
    apiClient.post("/deployments/evaluate-active").then((r) => r.data),
  listDeploymentSignals: (id, params = {}) =>
    apiClient.get(`/deployments/${id}/signals`, { params }).then((r) => r.data),
  // Read-only session timeline for ONE live deployment (signals, refusals, entries,
  // exits, orders + `gaps` for what is never recorded). `date` = IST YYYY-MM-DD
  // (default today). Fetched on demand only — never polled.
  deploymentTimeline: (id, date) =>
    apiClient.get(`/deployments/${id}/timeline`, { params: date ? { date } : {} }).then((r) => r.data),
  listDeploymentMetrics: (params = {}) =>
    apiClient.get("/deployments/metrics", { params }).then((r) => r.data),
  deploymentMetrics: (id) =>
    apiClient.get(`/deployments/${id}/metrics`).then((r) => r.data),
  deploymentPreflight: (instrument, params = {}) =>
    apiClient.get("/deployments/preflight", { params: { instrument, ...params } }).then((r) => r.data),
  deploymentQuality: (sourceType, sourceId, sourceConfig = {}) =>
    apiClient.get("/deployments/quality", { params: {
      source_type: sourceType,
      source_id: sourceId,
      ...(sourceConfig.source_instrument ? { source_instrument: sourceConfig.source_instrument } : {}),
      ...(sourceConfig.source_timeframe ? { source_timeframe: sourceConfig.source_timeframe } : {}),
      ...(sourceConfig.source_params ? { source_params_json: JSON.stringify(sourceConfig.source_params) } : {}),
    } }).then((r) => r.data),
  deploymentReadiness: (sourceType, sourceId, sourceConfig = {}) =>
    apiClient.get("/deployments/readiness", { params: {
      source_type: sourceType,
      source_id: sourceId,
      ...(sourceConfig.source_instrument ? { source_instrument: sourceConfig.source_instrument } : {}),
      ...(sourceConfig.source_timeframe ? { source_timeframe: sourceConfig.source_timeframe } : {}),
      ...(sourceConfig.source_params ? { source_params_json: JSON.stringify(sourceConfig.source_params) } : {}),
    } }).then((r) => r.data),

  // Optimizer
  startOptimization: (payload) =>
    apiClient.post("/optimize/start", payload).then((r) => r.data),
  startWfo: (payload) =>
    apiClient.post("/optimize/wfo", payload).then((r) => r.data),
  listOptJobs: (limit = 50) =>
    apiClient.get(`/optimize/jobs?limit=${limit}`).then((r) => r.data),
  getOptJob: (id) =>
    apiClient.get(`/optimize/jobs/${id}`).then((r) => r.data),
  deleteOptJob: (id) =>
    apiClient.delete(`/optimize/jobs/${id}`).then((r) => r.data),
  cancelOptJob: (id) =>
    apiClient.post(`/optimize/jobs/${id}/cancel`).then((r) => r.data),
  pauseOptJob: (id) =>
    apiClient.post(`/optimize/jobs/${id}/pause`).then((r) => r.data),
  resumeOptJob: (id) =>
    apiClient.post(`/optimize/jobs/${id}/resume`).then((r) => r.data),
  applyOptAsPreset: (jobId, name) =>
    apiClient.post(`/optimize/apply-as-preset/${jobId}?name=${encodeURIComponent(name)}`).then((r) => r.data),

  // Live broker (Flattrade) — read-only, display only (L0)
  flattradeStatus: () => apiClient.get("/flattrade/status").then((r) => r.data),
  flattradeAuthStart: () => apiClient.get("/flattrade/auth/start").then((r) => r.data),
  disconnectFlattrade: () => apiClient.post("/flattrade/disconnect").then((r) => r.data),
  liveBrokerLimits: () => apiClient.get("/live-broker/limits").then((r) => r.data),
  liveBrokerPositions: () => apiClient.get("/live-broker/positions").then((r) => r.data),
  // Tick-marked position book: broker qty/avg/realized x live Upstox LTP. Same
  // shape as liveBrokerPositions plus lp/urmtom re-marked and mark_source per row.
  // `refresh` forces a broker read (post-square/kill), otherwise it is served from
  // the shared 15s cache and costs no broker call.
  liveBrokerMarks: (refresh = false) =>
    apiClient.get("/live-broker/marks", { params: refresh ? { refresh: true } : {} })
      .then((r) => r.data),
  brokerCallMeter: (reset = false) =>
    apiClient.get("/live-broker/call-meter", { params: reset ? { reset: true } : {} })
      .then((r) => r.data),
  liveBrokerHoldings: () => apiClient.get("/live-broker/holdings").then((r) => r.data),
  liveBrokerOrders: () => apiClient.get("/live-broker/orders").then((r) => r.data),
  liveBrokerReconcile: () => apiClient.get("/live-broker/reconcile").then((r) => r.data),
  getLiveBlotter: (limit = 100) =>
    apiClient.get("/live-broker/blotter", { params: { limit } }).then((r) => r.data),

  // Live broker mode + L3 order management
  getArmState: () => apiClient.get("/live-broker/arm-state").then((r) => r.data),
  getLiveMode: () => apiClient.get("/live-broker/mode").then((r) => r.data),
  setLiveMode: (mode, confirm) =>
    apiClient.put("/live-broker/mode", { mode, confirm }).then((r) => r.data),
  dryRunLiveOrder: (payload) =>
    apiClient.post("/live-broker/order/dry-run", payload).then((r) => r.data),
  placeLiveTestOrder: (payload) =>
    apiClient.post("/live-broker/order/place", payload).then((r) => r.data),
  squareLivePosition: () =>
    apiClient.post("/live-broker/order/square", {}).then((r) => r.data),
  getLiveTestSession: () =>
    apiClient.get("/live-broker/test-session").then((r) => r.data),
  liveKillSwitch: () =>
    apiClient.post("/live-broker/kill-switch").then((r) => r.data),
  getOptionPremium: ({ underlying, strike, expiry_date, side }) =>
    apiClient.post("/live-broker/option-premium", { underlying, strike, expiry_date, side }).then((r) => r.data),
  getAtmSuggest: ({ underlying, side }) =>
    apiClient.get("/live-broker/atm-suggest", { params: { underlying, side } }).then((r) => r.data),

  // Live order page (P1.7) — choke-point preview + approval queue
  getOrderRules: (underlying) =>
    apiClient.get(`/live-broker/order-rules/${underlying}`).then((r) => r.data),
  previewLiveOrder: (payload) =>
    apiClient.post("/live-broker/order/preview", payload).then((r) => r.data),
  createOrderApproval: (payload) =>
    apiClient.post("/live-broker/order/approvals", payload).then((r) => r.data),
  listOrderApprovals: () =>
    apiClient.get("/live-broker/order/approvals").then((r) => r.data),
  approveOrder: (approvalId, token) =>
    apiClient.post(`/live-broker/order/approvals/${approvalId}/approve`, { token }).then((r) => r.data),
  rejectOrder: (approvalId) =>
    apiClient.post(`/live-broker/order/approvals/${approvalId}/reject`, {}).then((r) => r.data),

  // Deploy-to-Live: enable/disable/stop/status per deployment + account safety config.
  // Authorization is simply deployment.mode === "live" — there is no per-session
  // arm ceremony; enabling live mode persists until explicitly disabled.
  getSafetyConfig: () => apiClient.get("/live-broker/safety-config").then((r) => r.data),
  // Clear the broker-stop-loss latch. This is the ONLY way back from a
  // blocked_until_reset halt — the latch never self-clears by design.
  resetSafetyLatch: () =>
    apiClient.post("/live-broker/safety-config/reset-latch").then((r) => r.data),
  // Did overnight-position recovery run for the CURRENT broker token? Until it
  // succeeds, an open live position may not be guarded/OCO-backed.
  getRecoveryStatus: () =>
    apiClient.get("/live-broker/recovery-status").then((r) => r.data),
  // authored->backtested->optimized->preset->paper->live stage state for one strategy.
  getStrategyPipeline: (id) =>
    apiClient.get(`/strategies/${encodeURIComponent(id)}/pipeline`).then((r) => r.data),
  enableDeploymentLive: (id, body) =>
    apiClient.post(`/deployments/${id}/live/enable`, body).then((r) => r.data),
  disableDeploymentLive: (id) =>
    apiClient.post(`/deployments/${id}/live/disable`).then((r) => r.data),
  // REVERSIBLE hold — blocks new real entries but leaves mode="live" and
  // status=ACTIVE intact, so resuming needs no re-consent and the open book keeps
  // its guard/OCO/exit-monitor coverage. NOT the same as pauseDeployment(), which
  // routes through the status path and demotes a live deployment back to paper.
  pauseDeploymentLive: (id) =>
    apiClient.post(`/deployments/${id}/live/pause`).then((r) => r.data),
  resumeDeploymentLive: (id) =>
    apiClient.post(`/deployments/${id}/live/resume`).then((r) => r.data),
  liveStop: (id) =>
    apiClient.post(`/deployments/${id}/live/stop`).then((r) => r.data),
  // TIGHTEN-only live caps (any loosening is a 409 — use Disable → re-Enable).
  liveCaps: (id, body) =>
    apiClient.post(`/deployments/${id}/live/caps`, body).then((r) => r.data),
  // Exit this deployment's positions and STAY live (hold=true also blocks new
  // entries). Never "flattened": the response says what was submitted.
  liveFlatten: (id, body = { hold: true }) =>
    apiClient.post(`/deployments/${id}/live/flatten`, body).then((r) => r.data),
  liveStatus: (id) =>
    apiClient.get(`/deployments/${id}/live/status`).then((r) => r.data),
  // Batched: one request for many deployments → { id: <same per-id payload> }.
  liveStatusBatch: (ids) =>
    apiClient
      .get("/deployments/live/status", { params: { ids: (ids || []).join(",") } })
      .then((r) => r.data),

  // Live order page (Phase 2/3) — overall controls + GTT backstop
  getOverallSettings: (scope = "overall") =>
    apiClient.get("/live-broker/overall-settings", { params: { scope } }).then((r) => r.data),
  putOverallSettings: (scope, config) =>
    apiClient.put("/live-broker/overall-settings", { config }, { params: { scope: scope || "overall" } }).then((r) => r.data),
  listGtt: () =>
    apiClient.get("/live-broker/gtt").then((r) => r.data),
  placeGtt: (payload) =>
    apiClient.post("/live-broker/gtt", payload).then((r) => r.data),
  cancelGtt: (alId, kind = "gtt") =>
    apiClient
      .delete(`/live-broker/gtt/${alId}`, { params: { kind } })
      .then((r) => r.data),
  getGuardStatus: () =>
    apiClient.get("/live-broker/guard-status").then((r) => r.data),
  getLiveGreeks: () =>
    apiClient.get("/live-broker/greeks").then((r) => r.data),
  getPreopenReadiness: () =>
    apiClient.get("/live-broker/preopen-readiness").then((r) => r.data),

  // Presets
  listPresets: () => apiClient.get("/presets").then((r) => r.data),
  savePreset: (name, config) =>
    apiClient.put(`/presets/${name}`, { name, config }).then((r) => r.data),
  renamePreset: (name, newName) =>
    apiClient.post(`/presets/${encodeURIComponent(name)}/rename`, null, { params: { new_name: newName } }).then((r) => r.data),
  deletePreset: (name) =>
    apiClient.delete(`/presets/${name}`).then((r) => r.data),
};
