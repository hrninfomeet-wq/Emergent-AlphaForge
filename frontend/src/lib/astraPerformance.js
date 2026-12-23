// Derived from one replay prefix. Never combine strict, live or broker records.
import { STRATEGIES, count, onDay, text } from "./astraReplay";
import { validSessionDate, validVenueKey } from "./s5Observation";
import { journalTime } from "./s5JournalTime";

const identity = ["strategy", "symbol", "side", "instrument_key", "contract_key", "strike", "expiry", "dte"];
const trades = new Set(["fill", "unfilled", "partial", "exit"]);
const inScope = (result, row) => row?.decision_ms <= result.through_ms && onDay(row.decision_ms, result.session);

function validSignal(s, day) {
  return text(s.id) && s.signal_id === s.id && STRATEGIES.includes(s.strategy) &&
    ["CE", "PE"].includes(s.side) && Number.isFinite(s.strike) && s.strike > 0 &&
    validVenueKey(s.symbol, s.instrument_key) && s.contract_key === s.instrument_key + "|" + s.expiry &&
    validSessionDate(s.expiry) && s.expiry >= day &&
    (s.dte == null || (count(s.dte) && (s.dte === 0) === (s.expiry === day) &&
      s.dte <= (Date.parse(s.expiry) - Date.parse(day)) / 86400000));
}

// Both timeline and performance consume the same immutable identity and clock.
// Preserve inconsistencies explicitly. Never guess a missing exit from the next trade.
function ledger(result) {
  const groups = new Map(), seen = new Map(), orphanIds = new Set();
  const active = new Map(); // Portfolio permits one pending or filled leg per symbol.
  let orphans = 0, rejected = 0, gaps = 0;
  for (const row of result.receipts) {
    if (!inScope(result, row)) continue;
    if (row.kind === "rejected") rejected++;
    if (row.kind === "status" && row.reason === "FEED_GAP") {
      gaps++;
      const affected = active.get(row.symbol);
      if (affected) affected.feedGap = true;
    }
    const signal = row.kind === "signal";
    const key = signal ? row.id : row.signal_id;
    if (!signal && !key && !trades.has(row.kind)) continue;
    if (signal && !groups.has(key)) {
      groups.set(key, { signal: row, rows: [], invalid: orphanIds.has(key) || !validSignal(row, result.session) });
    }
    const group = groups.get(key);
    if (!group) {
      orphans++;
      orphanIds.add(key);
      continue;
    }
    if (!text(row.id) || seen.has(row.id)) {
      if (seen.has(row.id)) seen.get(row.id).invalid = true;
      group.invalid = true;
      continue;
    }
    seen.set(row.id, group);
    if (identity.some(field => row[field] !== group.signal[field]) ||
        group.rows.at(-1)?.decision_ms > row.decision_ms) {
      group.invalid = true;
      continue;
    }
    group.rows.push(row);
    if (signal) active.set(row.symbol, group);
    if (["exit", "unfilled"].includes(row.kind) && active.get(row.symbol) === group) active.delete(row.symbol);
  }
  return { groups: [...groups.values()], orphans, rejected, gaps };
}

export function groupLifecycles(result) {
  return ledger(result).groups;
}

function paise(value) {
  if (!Number.isFinite(value)) return null;
  const n = Math.round(value * 100);
  return Number.isSafeInteger(n) && Math.abs(value * 100 - n) < 1e-5 ? n : null;
}

export function replayOutcome({ signal, rows, invalid, feedGap }) {
  const base = { signal, gap: !!feedGap || rows.some(r => r.reason === "FEED_GAP" || r.reason === "FEED_GAP_PENDING") };
  const bad = { ...base, state: "inconsistent" };
  if (invalid) return bad;
  const sales = [];
  let fill, end, remaining, gross = 0, fees = 0;
  for (const r of rows) {
    if (!trades.has(r.kind)) continue;
    if (end) return bad;
    if (r.kind === "unfilled") {
      if (fill) return bad;
      end = r;
      continue;
    }
    const price = paise(r.premium);
    if (!(price > 0) || !count(r.qty) || !r.qty ||
        (r.quote_ms != null && (!count(r.quote_ms) || r.quote_ms <= signal.decision_ms || r.quote_ms > r.decision_ms)) ||
        (r.received_ms != null && (!count(r.received_ms) || r.received_ms < r.quote_ms || r.received_ms > r.decision_ms))) return bad;
    if (r.kind === "fill") {
      if (fill || r.qty !== signal.qty || r.decision_ms <= signal.decision_ms) return bad;
      fill = r;
      remaining = r.qty;
      continue;
    }
    const gain = paise(r.gross), cost = paise(r.charges), net = paise(r.net);
    if (!fill || r.decision_ms <= fill.decision_ms || r.qty > remaining ||
        gain == null || cost == null || cost < 0 || net == null || net !== gain - cost ||
        (price - paise(fill.premium)) * r.qty !== gain) return bad;
    remaining -= r.qty;
    if ((r.kind === "exit") !== (remaining === 0) ||
        (r.remaining_qty != null && r.remaining_qty !== remaining)) return bad;
    gross += gain;
    fees += cost;
    sales.push({ at: r.decision_ms, net });
    if (!remaining) end = r;
  }
  if (!fill) return { ...base, state: end ? "unfilled" : "pending" };
  const net = gross - fees;
  if (!end) return { ...base, state: "open", net, partials: sales.length };
  const risk = paise(signal.risk);
  return {
    ...base, state: "closed", gross, fees, net, sales, at: end.decision_ms,
    netR: risk > 0 ? net / risk : null,
    returnPct: 100 * net / (paise(fill.premium) * fill.qty),
    mfe: Number.isFinite(end.mfe) && end.mfe >= 0 ? end.mfe : null,
    mae: Number.isFinite(end.mae) && end.mae <= 0 ? end.mae : null,
    heldMs: end.decision_ms - fill.decision_ms,
  };
}

export function replayOutcomes(result) {
  const { groups, ...counts } = ledger(result);
  return { ...counts, attempts: groups.map(replayOutcome) };
}

export const dimensions = {
  strategy: "Strategy", symbol: "Index", side: "Direction", dte: "DTE", time: "Signal hour (IST)",
  regime: "Regime", vix: "India VIX", overlap: "Confirmation", gap: "Feed continuity",
};

export function groupLabel({ signal: s, gap }, key) {
  switch (key) {
    case "dte": return count(s.dte) ? String(s.dte) + " DTE" : "Unknown";
    case "time": return journalTime(s.decision_ms, true).slice(0, 2) + ":00";
    case "regime": return Array.isArray(s.flags) && s.flags.every(text)
      ? [...new Set(s.flags)].sort().join(" + ").replace(/_/g, " ") || "No flags" : "Unknown";
    case "vix": return !Number.isInteger(s.vix_bps) || s.vix_bps <= 0 ? "Unknown"
      : s.vix_bps <= 1500 ? "≤ 15" : s.vix_bps <= 2000 ? "> 15 to 20" : "> 20";
    case "overlap": {
      if (!Array.isArray(s.confirmations) || !s.confirmations.every(v => STRATEGIES.includes(v))) return "Unknown";
      const ids = [...new Set([s.strategy, ...s.confirmations])].sort();
      return ids.length > 1 ? ids.join(" + ") : "Single strategy";
    }
    case "gap": return gap ? "Gap recorded" : "No linked gap";
    default: return text(s[key]) ? s[key] : "Unknown";
  }
}

const sum = (rows, key) => rows.reduce((n, r) => n + r[key], 0);
const mean = (rows, key) => rows.length && rows.every(r => Number.isFinite(r[key])) ? sum(rows, key) / rows.length : null;

export function scoreOutcomes(attempts) {
  const select = state => attempts.filter(r => r.state === state);
  const closed = select("closed").sort((a, b) => a.at - b.at);
  const wins = closed.filter(r => r.net > 0), losses = closed.filter(r => r.net < 0);
  const open = select("open");
  // Count each disposal once. Net simultaneous settlements before updating the peak.
  const cash = new Map();
  let w = 0, l = 0, best = 0, worst = 0;
  for (const trade of closed) {
    for (const { at, net } of trade.sales) cash.set(at, (cash.get(at) || 0) + net);
    w = trade.net > 0 ? w + 1 : 0;
    l = trade.net < 0 ? l + 1 : 0;
    best = Math.max(best, w);
    worst = Math.max(worst, l);
  }
  let realized = 0, peak = 0, drawdown = 0;
  for (const [, delta] of [...cash].sort(([a], [b]) => a - b)) {
    realized += delta;
    peak = Math.max(peak, realized);
    drawdown = Math.max(drawdown, peak - realized);
  }
  const n = closed.length;
  return {
    signals: attempts.length, closed: n, pending: select("pending").length, unfilled: select("unfilled").length,
    open: open.length, inconsistent: select("inconsistent").length, gaps: attempts.filter(r => r.gap).length,
    openPartialNet: sum(open, "net") / 100, openPartials: sum(open, "partials"),
    net: n ? realized / 100 : null, drawdown: n ? drawdown / 100 : null,
    gross: n ? sum(closed, "gross") / 100 : null, fees: n ? sum(closed, "fees") / 100 : null,
    wins: wins.length, losses: losses.length, flat: n - wins.length - losses.length,
    winRate: n ? 100 * wins.length / n : null, profitFactor: losses.length ? sum(wins, "net") / -sum(losses, "net") : null,
    avgWin: mean(wins, "returnPct"), avgLoss: mean(losses, "returnPct"), expectancy: mean(closed, "netR"),
    mfe: mean(closed, "mfe"), mae: mean(closed, "mae"), heldMs: mean(closed, "heldMs"), best, worst,
  };
}
