import { apiClient } from "./api";
import { chartAnalysisApi } from "./chartAnalysisApi";
jest.mock("./api", () => ({ apiClient: { post: jest.fn(), get: jest.fn() } }));
test("research API sends only authoritative-context selectors, never candles or execution fields", async () => {
  apiClient.post.mockResolvedValue({ data: { ok: true } }); apiClient.get.mockResolvedValue({ data: { overlays: [] } });
  const controller = new AbortController();
  await chartAnalysisApi.observe("NSE_INDEX|Nifty 50", "1m", { strategyId: "ema", forecast: true, bars: [{ close: 1 }], quantity: 99 }, { signal: controller.signal });
  expect(apiClient.post).toHaveBeenCalledWith("/charts/analysis/observe", { instrument_key: "NSE_INDEX|Nifty 50", timeframe: "1m", strategy_id: "ema", forecast: true }, { signal: controller.signal, timeout: 15000 });
  await chartAnalysisApi.catalog("NSE_INDEX|Nifty 50", "1m", { signal: controller.signal });
  expect(apiClient.get).toHaveBeenCalledWith("/charts/analysis/catalog", { params: { instrument_key: "NSE_INDEX|Nifty 50", timeframe: "1m" }, signal: controller.signal, timeout: 15000 });
});

test("earlier replay pages always have forecasting off", async () => {
  apiClient.post.mockResolvedValue({ data: {} });
  await chartAnalysisApi.observe("BSE_INDEX|SENSEX", "1m", { strategyId: "sensex_vwap_mean_reversion", forecast: true, before: 600 });
  expect(apiClient.post.mock.lastCall[1]).toEqual({ instrument_key: "BSE_INDEX|SENSEX", timeframe: "1m", strategy_id: "sensex_vwap_mean_reversion", forecast: false, before: 600 });
});

test("premium research sends the exact option identity and only adds a clock in replay", async () => {
  const params = { instrument_key: "BSE_FO|12", expiry: "2026-12-10", strike: 85000, option_type: "CE", timeframe: "5m" };
  const { signal } = new AbortController();
  apiClient.get.mockResolvedValue({ data: {} });
  await chartAnalysisApi.premiumSignals({ ...params, quantity: 5, bars: [] }, { signal });
  expect(apiClient.get).toHaveBeenLastCalledWith("/charts/premium-signals", { params, signal, timeout: 15000 });
  await chartAnalysisApi.premiumSignals({ ...params, as_of_ms: 123456 }, { signal });
  expect(apiClient.get.mock.lastCall[1].params).toEqual({ ...params, as_of_ms: 123456 });
  await chartAnalysisApi.premiumSignals({ instrument_key: "NSE_INDEX|Nifty 50", timeframe: "1m", study: "flow" });
  expect(apiClient.get.mock.lastCall[1].params).toEqual({ instrument_key: "NSE_INDEX|Nifty 50", timeframe: "1m", study: "flow" });
});

test("strict flag is sent only for strict flow", async () => {
  apiClient.get.mockResolvedValue({ data: {} });
  const params = { instrument_key: "NSE_INDEX|Nifty 50", timeframe: "1m", study: "flow" };
  await chartAnalysisApi.premiumSignals({ ...params, strict_chop: true });
  expect(apiClient.get.mock.lastCall[1].params).toEqual({ ...params, strict_chop: true });
  await chartAnalysisApi.premiumSignals({ ...params, strict_chop: false });
  expect(apiClient.get.mock.lastCall[1].params).toEqual(params);
  await chartAnalysisApi.premiumSignals({ ...params, study: undefined, strict_chop: true });
  expect(apiClient.get.mock.lastCall[1].params).toEqual({ instrument_key: params.instrument_key, timeframe: "1m" });
});
