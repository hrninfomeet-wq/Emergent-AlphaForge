import { journalDay, validMs } from "./s5JournalTime";

// Display only. All thresholds, timestamps and decisions come from the receipt.
const reasons = {
  CONTROLLED_PULLBACK: "The breakout held, price resumed its trend and the option premium confirmed.",
  CONTROLLED_PULLBACK_1M: "The experimental 1m pullback and option premium checks passed.",
  PRICE_CLOSE_FAILED: "The next 1m close no longer met the price condition.",
  EARLY_DATA_GAP: "The next 1m check lacked timely market data.",
  PREMIUM_ABOVE_TRIGGER: "The live option premium reached the trigger. Strategy checks are still pending.",
  STRADDLE_LEAD: "The watched leg moved above its prior VWAP while the other stayed below. The final strike can change.",
  VWAP_RECLAIM: "The premium reclaimed the previous VWAP reference.",
  VWAP_RETEST: "The premium retested the previous VWAP reference and reached the trigger.",
  SPOT_SNAPBACK: "Spot is between the setup level and target, with premium above its prior VWAP.",
  PREMIUM_PIVOT_BREAK: "The option premium broke above its previous pivot.",
  PREMIUM_SURGE: "The option premium reached the surge threshold from its recent low.",
  PREMIUM_LOST_TRIGGER: "The premium fell below the trigger before confirmation.",
  PAIR_CONDITION_LOST: "The companion price no longer meets the setup rules.",
  QUOTE_GAP: "A fresh quote was unavailable to maintain this watch.",
  SETUP_EXPIRED: "The setup window closed without confirmation.",
  REFERENCE_FROZEN: "09:19 reference close recorded",
  CLOSE_AT_OR_ABOVE_150_PERCENT: "Premium closed at or above 1.5× the reference",
  OPENING_GAP_OVER_75_BPS: "Opening gap exceeded 0.75%",
  ENTRY_WINDOW: "Crossed before 09:25 IST",
  OBSERVATION_WINDOW_CLOSED: "Observation window closed at 14:00 IST",
  DISCOVERY_MISSING: "No current expiry chain in the discovery window",
  NO_CURRENT_MASTER: "No eligible expiry in the recorded contract list",
  NOT_DTE0: "Expiry differs from the session date",
  EARLIER_LISTING_PRESENT: "An earlier expiry is listed locally. No rollover",
  NOT_CURRENT_EXPIRY: "The chain and current listed expiry disagree",
  ZERO_VOLUME: "No traded volume in this minute",
  INVALID_OPTION_OHLC: "Invalid option candle prices",
  INVALID_OPTION_VOLUME: "Invalid option volume",
  OHLC_TIMEOUT: "Candle request timed out",
  LATE_OHLC: "Candle arrived after the receipt deadline",
  RATE_LIMITED: "Market data request limit reached",
  MARKET_BUSY: "Market data service busy",
  BUDGET_EXHAUSTED: "No requests left in the capture budget",
  TICK_TAPE_UNPROVEN: "Tick history has not been verified",
  LATE_CAPTURE: "Capture sealed after the receipt deadline",
  SIDE_CONFLICT: "CE and PE conflict. No direction selected.",
  SAME_SIDE_CONFIRMATION: "Strategies agree on direction. Observation only.",
  OBSERVATION_ONLY: "Single direction observed",
  MISSING_TOKEN: "No quote for this contract",
  WRONG_OPTION_MINUTE: "Option bar belongs to another minute",
  AMBIGUOUS_ACTIVE_TOKEN: "Option key maps to more than one active contract",
  CAPTURE_UNAVAILABLE: "No sealed observation batch for this minute",
  SHORTLIST_UNAVAILABLE: "No frozen shortlist for this session",
  INCOMPLETE_OPTION_MINUTE: "Missing one or more option bars",
  SPOT_NOT_AVAILABLE: "No timely completed index bar",
  OPTION_NOT_AVAILABLE: "Option bar missed its receipt deadline",
  MISSED_OPENING: "Observer started after the opening window",
  MISSING_INTERVAL: "Missing minutes. A fresh reset is required",
};

export const reasonText = reason => Object.hasOwn(reasons, reason)
  ? reasons[reason] : String(reason || "View evidence").replace(/_/g, " ");

// Half a paise is possible with the mathematical 1.5× comparison.
export const thresholdText = value => Number.isFinite(value)
  ? value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 3 }) : "—";

const currentVersion = "s5-current-close-v2";
const legacyVersion = "s5-dte0-close-v1";
const venues = { NIFTY: /^NSE_FO\|[0-9]+$/, SENSEX: /^BSE_FO\|[0-9]+$/ };
const record = value => value != null && typeof value === "object" && !Array.isArray(value);
const text = value => typeof value === "string" && value.trim().length > 0;
const count = value => Number.isSafeInteger(value) && value >= 0;
const positive = value => Number.isFinite(value) && value > 0;
export const validVenueKey = (symbol, key) => Object.hasOwn(venues, symbol) && text(key) && key.length <= 100 && venues[symbol].test(key);
export const validSessionDate = day => typeof day === "string" && /^\d{4}-\d{2}-\d{2}$/.test(day) &&
  Number.isFinite(Date.parse(day)) && new Date(day).toISOString().slice(0, 10) === day;

// Only the server knows the listed front and trading calendar. Check the
// recorded DTE for consistency, never calculate it from a weekday schedule.
export function s5Series(snapshot, symbol, session, cutoff) {
  if (!snapshot || !validMs(cutoff) || snapshot.mode !== "observation" || ![currentVersion, legacyVersion].includes(snapshot.version) ||
      typeof snapshot.enabled !== "boolean" || !Object.hasOwn(venues, symbol) || snapshot.symbol !== symbol ||
      !validSessionDate(session) || snapshot.session !== session || !Array.isArray(snapshot.events)) return null;
  const { expiry, dte, through_ms: through } = snapshot;
  if (through === null ? snapshot.events.length > 0 :
    !validMs(through) || through > cutoff || journalDay(through) !== session) return null;
  if (snapshot.version === legacyVersion) {
    // Original DTE0 journals did not store the front on the envelope.
    if ((expiry != null && expiry !== session) || (dte != null && dte !== 0)) return null;
    return expiry || snapshot.events.some(event => event?.expiry != null)
      ? { expiry: session, dte: 0 } : { expiry: null, dte: null };
  }
  if (expiry === null && dte === null) return snapshot.capture_summary == null ? { expiry, dte } : null;
  const totals = snapshot.capture_summary;
  if (totals != null && (!record(totals) ||
      ![totals.expected, totals.received, totals.slots, totals.complete, totals.size].every(count) ||
      totals.size < 2 || totals.size > 20 || totals.slots < 1 ||
      (totals.post_open != null && totals.post_open !== "pinned") ||
      totals.expected !== totals.size + (totals.slots - 1) * (totals.post_open === "pinned" ? 2 : totals.size) ||
      totals.received > totals.expected || totals.complete > totals.slots)) return null;
  if (!validSessionDate(expiry) || expiry < session || !count(dte) ||
      (expiry === session) !== (dte === 0) || dte > (Date.parse(expiry) - Date.parse(session)) / 86400000) return null;
  return { expiry, dte };
}

const issueMap = value => record(value) && Object.entries(value).every(([key, issue]) => text(key) && text(issue));
function validEvidence(evidence) {
  if (evidence == null) return true;
  if (!record(evidence) || (evidence.opening_id != null && !text(evidence.opening_id)) ||
      (evidence.coverage != null && !record(evidence.coverage))) return false;
  const options = evidence.coverage?.options;
  if (options != null && options !== "UNKNOWN" && (!record(options) || !count(options.expected) ||
      !count(options.valid) || options.valid > options.expected || !issueMap(options.issues))) return false;
  const capture = evidence.capture;
  return capture == null || (record(capture) && [capture.requested, capture.received, capture.failed].every(count) &&
    capture.received + capture.failed === capture.requested && issueMap(capture.issues));
}

// Both S5 versions identify the observation by its scheduled IST minute.
// A delayed skip may land later. The chart always uses the actual decision.
function matchesReceiptClock(event, version, confirmed) {
  const minute = Number(event.id.split(":")[3]);
  if (!count(minute) || minute >= 1440 ||
      event.id !== [version, event.symbol, event.session, minute, event.side ?? "ALL", event.kind].join(":")) return false;
  const start = Date.parse(event.session + "T00:00:00+05:30") + minute * 60000;
  if (event.decision_ms < start || (confirmed && event.decision_ms >= start + 60000)) return false;
  if (event.bar_ms != null && event.bar_ms !== start - 60000) return false;
  const { spot, option, capture } = event.evidence || {};
  if ([spot?.ts, option?.ts].some(time => time != null && time !== event.bar_ms)) return false;
  return [spot?.available_ms, option?.received_ms, capture?.sealed_ms].every(time =>
    time == null || (validMs(time) && time <= event.decision_ms));
}

function validS5Event(event, snapshot, series) {
  if (!event || !text(event.id) || !text(event.reason) || event.strategy !== "S5" ||
      event.session !== snapshot.session || event.symbol !== snapshot.symbol ||
      !["signal", "opening", "skip", "status"].includes(event.kind) ||
      !validMs(event.decision_ms) || event.decision_ms > snapshot.through_ms ||
      journalDay(event.decision_ms) !== snapshot.session || !validEvidence(event.evidence)) return false;
  const confirmed = event.kind === "signal" || event.kind === "opening";
  if (!matchesReceiptClock(event, snapshot.version, confirmed)) return false;
  if (confirmed && (!positive(event.premium) || !positive(event.spot) ||
      !validMs(event.bar_ms) || event.bar_ms >= event.decision_ms || journalDay(event.bar_ms) !== snapshot.session)) return false;
  if (event.expiry != null && event.expiry !== series.expiry) return false;
  if (event.dte != null && event.dte !== series.dte) return false;
  if (event.evidence) {
    const key = event.instrument_key && event.instrument_key + "|" + event.expiry;
    const evidence = event.evidence;
    if ((evidence?.contract_key != null && evidence.contract_key !== key) ||
        (evidence?.option?.contract_key != null && evidence.option.contract_key !== key)) return false;
    if (evidence?.opening_id) {
      const opening = snapshot.events.find(row => row?.id === evidence.opening_id);
      if (opening?.kind !== "opening" || opening.decision_ms >= event.decision_ms ||
          ["instrument_key", "expiry", "dte", "strike", "side"].some(field => opening[field] !== event[field])) return false;
    }
  }
  const contract = confirmed || event.instrument_key != null || event.side != null || event.strike != null;
  if (!contract) return true;
  return series.expiry != null && event.expiry === series.expiry &&
    (event.dte === series.dte || (!confirmed && snapshot.version !== currentVersion && event.dte == null)) &&
    ["CE", "PE"].includes(event.side) && positive(event.strike) && validVenueKey(event.symbol, event.instrument_key);
}

export function validS5Events(snapshot, series) {
  return snapshot.events.every(event => validS5Event(event, snapshot, series)) &&
    new Set(snapshot.events.map(event => event.id)).size === snapshot.events.length;
}

// Never attribute an arbitration to a different scheduled minute or option.
export function s5Arbitration(audit, event) {
  if (!Array.isArray(audit) || event?.kind !== "signal") return null;
  const version = "astra-observation-v1";
  const id = version + ":" + event.id.split(":").slice(0, 4).join(":") + ":arbitration";
  const matches = audit.filter(row => row?.id === id);
  const row = matches[0];
  if (matches.length !== 1 || row.kind !== "arbitration" || row.version !== version ||
      row.decision_ms !== event.decision_ms || row.symbol !== event.symbol ||
      row.session !== event.session || row.expiry !== event.expiry || !text(row.reason) ||
      !Array.isArray(row.candidates) || !row.candidates.some(c => c?.id === event.id &&
        c.strategy === "S5" && c.side === event.side && c.contract_key === event.instrument_key + "|" + event.expiry)) return null;
  return row;
}

// A minute ID alone does not encode the dated contract or receipt clock.
// Keep the original event ID intact and verify that the journal resolves the
// same leg. The extra scope stays local to the journal, outside the API.
export const s5ReceiptScope = event => [event.instrument_key, event.expiry, event.strike,
  event.side, event.dte, event.decision_ms].join("|");

export function s5JournalLink(event, cursor) {
  const query = new URLSearchParams({ lane: "engine", symbol: event.symbol, session: event.session,
    event: event.id, as_of_ms: String(cursor ?? event.decision_ms), receipt: s5ReceiptScope(event) });
  return "/journal?" + query;
}

export function availability(event) {
  const options = event?.evidence?.coverage?.options;
  const capture = event?.evidence?.capture;
  const groups = [];
  if (record(options)) groups.push({ label: `${options.valid} of ${options.expected} option bars usable`, issues: options.issues });
  if (capture) groups.push({ label: `${capture.received} of ${capture.requested} received · ${capture.failed} failed`, issues: capture.issues });
  return groups;
}
