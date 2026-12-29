import { finiteValue, priceText, timeText } from "./charts/chartPresentation";
import { tsToIstDate } from "../lib/fmt";

const segments = { NIFTY: "NSE_FO", BANKNIFTY: "NSE_FO", SENSEX: "BSE_FO" };
const sources = { NSE_bhavcopy: "NSE bhavcopy", BSE_bhavcopy: "BSE bhavcopy", upstox_ws_v3: "Upstox V3" };

// Never infer a settlement from local wall time, the option LTP or spot.
// Refuse a cached value if it belongs to another symbol, expiry or clock.
export function settlementFor(row, symbol, expiry, asOf = Date.now(), historicalPoint = false) {
  if (!segments[symbol] || !expiry || row?.symbol !== symbol || row.expiry !== expiry ||
      row.segment !== segments[symbol] || row.status === "not_applicable") return null;
  const valid = Number.isFinite(row.cts_vwap) && row.cts_vwap > 0 &&
    Number.isSafeInteger(row.available_at_ms) && row.available_at_ms > 0 && row.available_at_ms <= asOf &&
    Number.isSafeInteger(row.cutoff_ms) && row.cutoff_ms > 0 && tsToIstDate(row.cutoff_ms) === expiry &&
    (row.status === "indicative" || (row.status === "final" && row.available_at_ms >= row.cutoff_ms));
  // The chain can remain mounted when SSE stops. Expire its indication on
  // the viewer's clock even without a replacement snapshot. History retains
  // old observations at their actual times, never as the current reference.
  if (valid && row.status === "indicative" && !historicalPoint &&
      (asOf - (row.provider_ms ?? row.available_at_ms) > 60000 ||
       (asOf >= row.cutoff_ms && !row.trading_closed))) {
    return { status: "missing", trading_closed: asOf >= row.cutoff_ms, reason: "No fresh CTS VWAP." };
  }
  if (valid) return row;
  return { status: "missing", trading_closed: row.trading_closed, reason: row.status === "missing" ? row.reason : null };
}

export function SettlementQuote({ value }) {
  if (!value) return null;
  const final = value.status === "final";
  const label = final ? "Final settlement" : value.status === "indicative" ? "Indicative" : "Unavailable";
  const details = value.cts_vwap ? `${sources[value.source] || value.source || "Source unavailable"} · Available ${timeText(value.available_at_ms / 1000)} IST`
    : value.reason || "No confirmed reference for this expiry.";
  return <span title={details} className="inline-flex items-baseline flex-wrap gap-x-1 tabular-nums">
    CTS VWAP <strong>{value.cts_vwap ? priceText(value.cts_vwap) : "—"}</strong>
    <span className={final ? "text-info" : "text-warning"}>· {label}</span>
    {value.status === "indicative" && <span>· {timeText(value.available_at_ms / 1000)} IST</span>}
    {value.trading_closed && <span>· Trading closed</span>}
  </span>;
}

export function LegSettlement({ settlement, value }) {
  if (settlement?.status !== "final" || !finiteValue(value) || Number(value) < 0) return null;
  return <span className="block text-[10px] text-info tabular-nums" title="Final cash settlement per option unit">
    Settled ₹{priceText(value)}
  </span>;
}
