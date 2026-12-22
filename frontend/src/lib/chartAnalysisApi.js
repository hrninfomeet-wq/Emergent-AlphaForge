import { apiClient } from "./api";
export const chartAnalysisApi = {
  premiumHistory: ({ instrument_key, expiry, strike, option_type, day, source, strict_chop }, { signal } = {}) =>
    apiClient.get("/charts/premium-history", { params: { instrument_key,
      ...(expiry ? {expiry, strike, option_type} : {}), ...(day ? {day} : {}),
      ...(source ? {source} : {}), ...(strict_chop ? {strict_chop: true} : {}) }, signal, timeout: 20000 })
      .then(({ data }) => data),
  premiumSignals: ({ instrument_key, expiry, strike, option_type, timeframe, as_of_ms, study, strict_chop }, { signal } = {}) => apiClient.get("/charts/premium-signals", {
    params: { instrument_key, ...(expiry == null ? {} : { expiry, strike, option_type }), timeframe, ...(study ? { study } : {}), ...(study === "flow" && strict_chop === true ? { strict_chop: true } : {}), ...(as_of_ms == null ? {} : { as_of_ms }) },
    signal, timeout: 15000,
  }).then(({ data }) => data),
  catalog: (instrumentKey, timeframe, { signal } = {}) => apiClient.get("/charts/analysis/catalog", { params: { instrument_key: instrumentKey, timeframe }, signal, timeout: 15000 }).then(({ data }) => data),
  observe: (instrumentKey, timeframe, { strategyIds, strategyId = null, forecast = false, before } = {}, { signal } = {}) => apiClient.post("/charts/analysis/observe", { instrument_key: instrumentKey, timeframe, ...(strategyIds ? { strategy_ids: strategyIds } : { strategy_id: strategyId }), forecast: before == null && forecast, ...(before == null ? {} : { before }) }, { signal, timeout: 15000 }).then(({ data }) => data),
  replay: (instrumentKey, timeframe, { cursor, end, strategyIds, forecast }, { signal } = {}) =>
    apiClient.post("/charts/analysis/replay", { instrument_key: instrumentKey, timeframe, cursor, end, strategy_ids: strategyIds, forecast },
      { signal, timeout: 15000 }).then(({ data }) => data),
  results: (instrumentKey, ids, { signal, before } = {}) => apiClient.get("/charts/analysis/results", { params: {
    instrument_key: instrumentKey, strategy_ids: ids.join(","), limit: 50, ...(before ? { before } : {}),
  }, signal, timeout: 15000 }).then(({ data }) => data),
};
