import { apiClient } from "./api";
import { chartStreamBase } from "./chartStreamBase";
import { createChartStreamPool } from "./chartStreamPool";

const chartStreams = createChartStreamPool(chartStreamBase);

// This adapter deliberately exposes only read endpoints. Closing a browser
// stream releases its chart lease on the server, never an execution lease.
export const chartApi = {
  settlementHistory: (symbol, { asOfMs, signal } = {}) => apiClient.get("/settlement/history", {
    params: { symbol, ...(asOfMs != null ? { as_of_ms: asOfMs } : {}) }, signal, timeout: 10000,
  }).then(({ data }) => data),
  calendar: (year, { signal } = {}) => apiClient.get("/calendar/holidays", {
    params: { year }, signal,
  }).then(response => response.data.calendar),
  instruments: (q = "", { signal } = {}) => apiClient.get("/charts/instruments", {
    params: { q, limit: 30 }, signal,
  }).then((response) => response.data),
  history: (instrumentKey, timeframe, { before, limit = 600, signal } = {}) => apiClient.get("/charts/history", {
    params: { instrument_key: instrumentKey, timeframe, limit, ...(before != null ? { before } : {}) }, signal,
  }).then((response) => response.data),
  around: (instrumentKey, timeframe, at, { signal } = {}) => apiClient.get("/charts/history/around", {
    params: { instrument_key: instrumentKey, timeframe, at }, signal,
  }).then((response) => response.data),
  positions: (instrumentKey, { signal } = {}) => apiClient.get("/charts/positions", {
    params: { instrument_key: instrumentKey }, signal, timeout: 15000,
  }).then((response) => response.data),
  stream: (instrumentKey, timeframe) => chartStreams.stream(instrumentKey, timeframe),
};
