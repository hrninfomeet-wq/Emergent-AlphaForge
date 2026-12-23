import { tsToIstDate } from "./fmt";
import { validMs } from "./s5JournalTime";

export const KEY = "astra:replay:v1";
export const MAX_BYTES = 2 * 1024 * 1024;
export const STRATEGIES = ["S1", "S2", "S3", "S4", "S5", "S6"];
// Keep priority absent from legacy settings. The replay policy uses this order when omitted.
export const DEFAULT_PRIORITY = ["S3", "S2", "S6", "S1", "S5", "S4"];
const KINDS = ["signal", "rejected", "fill", "partial", "exit", "unfilled", "status"];
export const DEFAULTS = {
  enabled: ["S5"], capital: 500000, risk_pct: 1, daily_loss_pct: 3, max_positions: 2,
  cooldown_min: 15, slippage_ticks: 1, delay_ms: 250, brokerage: 20, max_spread_pct: 3,
  dead_zone: true, no_entry: [["09:15", "09:25"], ["15:00", "15:30"]],
};
// Match the numeric controls to option_engine/policy.py. The replay service
// validates the request again and owns the admission rules.
export const INPUTS = [
  ["capital", "Capital (₹)", 1, 1e9], ["risk_pct", "Risk per position (%)", 0.01, 100],
  ["daily_loss_pct", "Daily loss limit (%)", 0.01, 100], ["max_positions", "Max positions", 1, 2, 1],
  ["cooldown_min", "Cooldown (min)", 0, 375, 1], ["slippage_ticks", "Slippage (ticks)", 0, 100, 1],
  ["delay_ms", "Delay (ms)", 1, 3000, 1], ["brokerage", "Brokerage (₹)", 0, 5000],
  ["max_spread_pct", "Max spread (%)", 0.01, 10],
];
const object = v => v !== null && typeof v === "object" && !Array.isArray(v);
export const text = v => typeof v === "string" && !!v.trim();
export const count = v => Number.isSafeInteger(v) && v >= 0;
const clock = v => typeof v === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(v);
export const onDay = (ms, day) => validMs(ms) && tsToIstDate(ms) === day;
export const fits = str => str.length <= MAX_BYTES && new Blob([str]).size <= MAX_BYTES;
const validOrder = order => Array.isArray(order) && order.length === STRATEGIES.length &&
  STRATEGIES.every(key => order.includes(key));

export function validSettings(settings) {
  return object(settings) && Object.keys(settings).every(key => key === "priority" || Object.hasOwn(DEFAULTS, key)) &&
    (!Object.hasOwn(settings, "priority") || validOrder(settings.priority)) &&
    Array.isArray(settings.enabled) && settings.enabled.length > 0 &&
    settings.enabled.every(key => STRATEGIES.includes(key)) && new Set(settings.enabled).size === settings.enabled.length &&
    INPUTS.every(([key, , min, max, step]) => Number.isFinite(settings[key]) &&
      settings[key] >= min && settings[key] <= max && (!step || count(settings[key]))) &&
    typeof settings.dead_zone === "boolean" && Array.isArray(settings.no_entry) && settings.no_entry.length <= 12 &&
    settings.no_entry.every(pair => Array.isArray(pair) &&
      pair.length === 2 && pair.every(clock) && pair[0] < pair[1]);
}

export function validTape(tape) {
  return tape?.schema === "astra-tape-v1" && text(tape.session) &&
    /^\d{4}-\d{2}-\d{2}$/.test(tape.session) && tsToIstDate(Date.parse(tape.session)) === tape.session &&
    (tape.synthetic === undefined || typeof tape.synthetic === "boolean") &&
    Array.isArray(tape.events) && tape.events.length > 0 && tape.events.every(row => onDay(row?.decision_ms, tape.session));
}

export const clocks = tape => [...new Set(tape.events.map(row => row.decision_ms))].sort((a, b) => a - b);

// A stored result is untrusted input too. Match the tape and the selected prefix
// before showing any totals, receipt or chart link.
export function validResult(result, tape, until) {
  if (result?.version !== "astra-replay-v1" || result.verified !== true || result.session !== tape.session ||
      result.synthetic !== Boolean(tape.synthetic) || result.through_ms !== until ||
      !Array.isArray(result.receipts) || !Array.isArray(result.health)) return false;
  const stamps = new Set(tape.events.map(row => row.decision_ms).filter(ms => ms <= until));
  if (!stamps.has(until)) return false;
  if (Object.hasOwn(result, "routing") && (!Array.isArray(result.routing) || !result.routing.every(cut =>
    ["NIFTY", "SENSEX"].includes(cut?.symbol) && stamps.has(cut.decision_ms) &&
    text(cut.expiry) && cut.expiry >= tape.session && validOrder(cut.priority) &&
    Array.isArray(cut.flags) && cut.flags.every(text) && Array.isArray(cut.decisions) &&
    cut.decisions.every(item => STRATEGIES.includes(item?.strategy) &&
      ["CE", "PE"].includes(item.side) && text(item.reason) && text(item.contract_key) &&
      item.contract_key.startsWith(cut.symbol === "SENSEX" ? "BSE_FO|" : "NSE_FO|") &&
      item.contract_key.endsWith("|" + cut.expiry))))) return false;
  const summary = result.summary;
  if (!object(summary) || ![summary.signals, summary.rejected, summary.filled, summary.closed, summary.open].every(count) ||
      ![summary.gross, summary.charges, summary.net].every(Number.isFinite) || typeof summary.halted !== "boolean") return false;
  if (!result.health.every(row => text(row?.symbol) && (row.expiry == null || text(row.expiry)) &&
      [row.expected, row.valid, row.gaps, row.stale].every(count) && row.valid <= row.expected &&
      (row.last_ms == null || (onDay(row.last_ms, tape.session) && row.last_ms <= until)))) return false;
  const ids = new Set();
  for (const row of result.receipts) {
    if (!text(row?.id) || ids.has(row.id) || !text(row.symbol) || !stamps.has(row.decision_ms) ||
        !KINDS.includes(row.kind) || ![row.strategy, row.expiry, row.contract_key, row.instrument_key, row.reason, row.signal_id]
          .every(v => v == null || text(v)) || ![row.premium, row.spot, row.stop, row.strike].every(v => v == null || Number.isFinite(v)) ||
        (row.side != null && !["CE", "PE"].includes(row.side))) return false;
    if (row.kind === "signal" && (row.id !== [result.version, row.symbol, tape.session, row.decision_ms, row.strategy, row.side, "signal"].join(":") ||
        !STRATEGIES.includes(row.strategy) || !row.side || !row.contract_key || !row.instrument_key ||
        !row.expiry || !(row.strike > 0))) return false;
    ids.add(row.id);
  }
  return true;
}

export function restore() {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (raw === null) return {};
    if (fits(raw)) {
      const saved = JSON.parse(raw);
      if (validTape(saved?.tape) && validSettings(saved.settings) &&
          validResult(saved.result, saved.tape, saved.result?.through_ms)) return { saved };
    }
  } catch { /* Storage can be blocked, over quota or malformed. */ }
  return { warning: "Saved replay unavailable. Load a tape or clear this browser’s copy." };
}
