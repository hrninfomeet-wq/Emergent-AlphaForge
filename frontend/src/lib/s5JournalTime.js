export function journalSymbol(instrument, timeframe) {
  if (!["1m", "5m"].includes(timeframe) || instrument?.kind !== "index") return null;
  return { "NSE_INDEX|Nifty 50": "NIFTY", "BSE_INDEX|SENSEX": "SENSEX" }[instrument.instrument_key] || null;
}

export function journalDay(stamp) {
  return validMs(stamp) ? new Date(stamp + 330 * 60000).toISOString().slice(0, 10) : null;
}

export const validMs = value => Number.isSafeInteger(value) && value > 0 && value < 8640000000000000;
const fullTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
const compactTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit",
  minute: "2-digit", second: "2-digit", hourCycle: "h23" });
export const journalTime = (ms, compact = false) => validMs(ms) ? (compact ? compactTime : fullTime).format(ms) +
  (ms % 1000 ? `.${String(ms % 1000).padStart(3, "0")}` : "") : "—";
