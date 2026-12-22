import { useCallback } from "react";
import { chartAnalysisApi } from "../../lib/chartAnalysisApi";
import { instrumentIdentity } from "../../lib/chartModel";
import { useResearchRequest } from "./useChartAnalysis";

const positive = value => Number.isFinite(value) && value > 0;
const timestamp = value => Number.isSafeInteger(value) && value > 0;
const allowedIndices = ["NSE_INDEX|Nifty 50", "BSE_INDEX|SENSEX"];
// Read shortly after each minute boundary, then retry delayed provider closes.
const nextRead = () => Math.min(10000, 61000 - Date.now() % 60000);

// Older saved layouts may lack underlying metadata. The server resolves the
// full contract against its catalogue and determines strategy eligibility.
export function premiumContract(instrument, timeframe) {
  const contract = instrumentIdentity(instrument);
  if (["1m", "5m"].includes(timeframe) && contract?.kind === "index" && allowedIndices.includes(contract.instrument_key))
    return { instrument_key: contract.instrument_key, timeframe };
  if (!["1m", "5m"].includes(timeframe) || contract?.kind !== "option" ||
      !positive(contract.strike) || !["CE", "PE"].includes(contract.option_type)) return null;
  if (instrument.underlying_key ? !allowedIndices.includes(instrument.underlying_key)
    : instrument.underlying && !["NIFTY", "NIFTY 50", "SENSEX"].includes(String(instrument.underlying).toUpperCase())) return null;
  const { instrument_key, expiry, strike, option_type } = contract;
  return { instrument_key, expiry, strike, option_type, timeframe };
}

function validSignal(row, clock) {
  if (!row || typeof row.id !== "string" || !row.id ||
      !timestamp(row.decision_ms) || !timestamp(row.entry_ms) ||
      row.decision_ms > clock || row.entry_ms > clock ||
      ![row.stop, row.entry, row.target1, row.target2].every(positive) ||
      !(row.stop < row.entry && row.entry < row.target1 && row.target1 < row.target2) ||
      typeof row.target1_hit !== "boolean") return false;
  // The limit is anchored to the just-closed decision candle until the
  // simulated entry resolves. It does not represent a fill on that candle.
  if (["pending", "missed"].includes(row.status)) return row.entry_ms === row.decision_ms - 60000 &&
    !row.target1_hit && row.exit == null && row.exit_ms == null;
  if (row.decision_ms > row.entry_ms) return false;
  if (row.status === "closed") return timestamp(row.exit_ms) && row.exit_ms >= row.entry_ms &&
    row.exit_ms <= clock && positive(row.exit) && typeof row.exit_reason === "string" && !!row.exit_reason;
  return ["open", "unresolved"].includes(row.status) && row.exit == null && row.exit_ms == null;
}

export function validPremiumFrame(data, params) {
  const actual = instrumentIdentity(data?.instrument);
  const index = !params.expiry;
  const flow = params.study === "flow";
  const contractValid = row => {
    const c = row.contract;
    return c?.kind === "option" && typeof c.instrument_key === "string" && !!c.instrument_key &&
      typeof c.expiry === "string" && /^\d{4}-\d{2}-\d{2}$/.test(c.expiry) && positive(c.strike) &&
      ["CE", "PE"].includes(c.option_type) && Number.isSafeInteger(c.lot_size) && c.lot_size > 0 &&
      (index ? c.underlying_key === params.instrument_key :
        ["instrument_key", "expiry", "strike", "option_type"].every(field => c[field] === params[field]));
  };
  return actual?.kind === (index ? "index" : "option") && data.timeframe === params.timeframe &&
    (index ? actual.instrument_key === params.instrument_key && flow :
      ["instrument_key", "expiry", "strike", "option_type"].every(field => params[field] === actual[field])) &&
    (!flow || data.version === "af-flow-1") &&
    (params.strict_chop === true ? data.strict_chop === true : data.strict_chop == null || data.strict_chop === false) &&
    timestamp(data.as_of_ms) && (params.as_of_ms == null ? data.as_of_ms <= Date.now() + 5000 : data.as_of_ms === params.as_of_ms) &&
    ["waiting", "unavailable", "ready"].includes(data.status) &&
    (data.reason == null || typeof data.reason === "string") &&
    Array.isArray(data.signals) && data.signals.every(row => validSignal(row, data.as_of_ms) &&
      (!flow || (contractValid(row) && typeof row.reason === "string" && !!row.reason))) &&
    new Set(data.signals.map(row => row.id)).size === data.signals.length;
}

export default function usePremiumSignals(contract, enabled, replaying, clock) {
  // A pending replay must never fall through to a live request. Rewind changes
  // the identity synchronously, even before its previous request can abort.
  const identity = enabled && contract && (!replaying || timestamp(clock)) &&
    JSON.stringify({ ...contract, ...(replaying ? { as_of_ms: clock } : {}) });
  const read = useCallback(async signal => {
    const params = JSON.parse(identity);
    const data = await chartAnalysisApi.premiumSignals(params, { signal });
    if (!validPremiumFrame(data, params)) throw Error("Invalid premium signal frame");
    return data;
  }, [identity]);
  const request = useResearchRequest(identity, read, replaying ? 0 : nextRead, "Premium signals unavailable. Retrying…");
  const stale = !replaying && request.data && clock - request.data.as_of_ms >= 25000;
  if (request.error || stale) return { message: request.error || "Premium signals stale. Waiting for a refresh." };
  const data = request.data;
  if (!data) return { message: "Checking closed candles…" };
  const summary = data.status === "unavailable" ? "Unavailable" :
    data.signals.some(row => row.status === "pending") ? "Limit pending" :
    data.signals.some(row => row.status === "missed") ? "Limit expired" :
    data.signals.some(row => row.status === "open") ? "Trade open" :
    data.status === "waiting" ? "Waiting" :
    data.signals.length ? `${data.signals.length} signal${data.signals.length === 1 ? "" : "s"}` : "Waiting";
  return { message: [summary, data.reason].filter(Boolean).join(" · "),
    replaySeries: replaying && !contract.expiry ? data.replay_series : null,
    signals: data.status === "unavailable" ? null : data.signals };
}
