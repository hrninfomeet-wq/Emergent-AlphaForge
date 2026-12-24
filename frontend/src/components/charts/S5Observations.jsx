import { useCallback, useEffect, useState } from "react";
import { apiClient } from "../../lib/api";
import { instrumentIdentity } from "../../lib/chartModel";
import { journalDay, journalSymbol, journalTime, validMs } from "../../lib/s5JournalTime";
import { availability, reasonText, s5Arbitration, s5JournalLink, s5Series, thresholdText, validS5Events, validSessionDate, validVenueKey } from "../../lib/s5Observation";
import { priceText, readable } from "./chartPresentation";

const idle = { data: null, error: "", receivedAt: 0, loading: false };

// One in-flight request per identity. A hidden tab resumes on visibility or reconnect.
function useResearchRequest(identity, read, interval, message) {
  const [saved, setSaved] = useState(null);
  useEffect(() => {
    if (!identity) return undefined;
    const controller = new AbortController();
    let timer, busy = false, complete = false, failures = 0;
    setSaved({ identity, ...idle, loading: true });
    const poll = async () => {
      if (controller.signal.aborted || busy || complete || document.hidden) return;
      clearTimeout(timer);
      busy = true;
      try {
        const data = await read(controller.signal);
        if (controller.signal.aborted) return;
        setSaved({ identity, data, error: "", loading: false, receivedAt: Date.now() });
        failures = 0;
        complete = !interval;
      } catch (error) {
        if (controller.signal.aborted) return;
        failures++;
        setSaved(old => ({ ...(old?.identity === identity ? old : idle), identity, loading: false,
          error: error.message === "Analysis identity mismatch" ? error.message : message }));
      } finally {
        busy = false;
        if (!controller.signal.aborted && !complete) {
          const delay = typeof interval === "function" ? interval() : interval;
          timer = setTimeout(poll, failures ? Math.min(30000, 2000 * 2 ** Math.min(failures - 1, 4)) : delay);
        }
      }
    };
    poll();
    document.addEventListener("visibilitychange", poll);
    window.addEventListener("online", poll);
    return () => {
      controller.abort(); clearTimeout(timer);
      document.removeEventListener("visibilitychange", poll);
      window.removeEventListener("online", poll);
    };
  }, [identity, read, interval, message]);
  return identity && saved?.identity === identity ? saved : { ...idle, loading: Boolean(identity) };
}

const positive = value => Number.isFinite(value) && value > 0;
const interval = { "1m": 60000, "5m": 300000 };
const contractFields = ["instrument_key", "expiry", "strike", "option_type"];
const unavailable = "Snapshot unavailable. No observations shown.";

export function s5Subject(selected, expected, timeframe) {
  const actual = instrumentIdentity(selected);
  if (!interval[timeframe] || !actual || actual.kind !== expected?.kind ||
      contractFields.some(field => actual[field] !== expected[field])) return null;
  const option = actual.kind === "option";
  if (option && (!positive(actual.strike) || !["CE", "PE"].includes(actual.option_type))) return null;
  const symbol = journalSymbol(option ? { kind: "index", instrument_key: selected.underlying_key } : actual, timeframe);
  if (option && (!validSessionDate(actual.expiry) || !validVenueKey(symbol, actual.instrument_key))) return null;
  return symbol ? { ...actual, symbol, option, timeframe } : null;
}

// The selected candle is an inclusive historical window. A replay clock is
// already an explicit knowledge cutoff. Neither may fall back to a live read.
export function s5Window(subject, now, replay, historyCandle) {
  if (!subject || !validMs(now) || !["live", "replaying"].includes(replay.mode)) return null;
  let cutoff = now;
  if (replay.mode === "replaying") {
    if (replay.loading || replay.error || !Number.isSafeInteger(replay.cursor) || replay.frame?.cursor !== replay.cursor) return null;
    cutoff = replay.frame?.clock_ms;
    const start = replay.cursor * 1000;
    if (cutoff <= start || cutoff > start + interval[subject.timeframe]) return null;
  } else if (historyCandle) {
    cutoff = historyCandle.time * 1000 + interval[subject.timeframe] - 1;
  }
  if (!validMs(cutoff) || cutoff > now) return null;
  return { symbol: subject.symbol, session: journalDay(cutoff),
    ...(replay.mode === "replaying" || historyCandle ? { as_of_ms: cutoff } : {}) };
}

function matchesOption(event, subject) {
  return event.instrument_key === subject.instrument_key && event.expiry === subject.expiry &&
    event.strike === subject.strike && event.side === subject.option_type;
}

export function s5View(snapshot, subject, params, bars, now) {
  const series = s5Series(snapshot, params.symbol, params.session, Math.min(params.as_of_ms ?? now, now));
  if (!series || subject?.symbol !== params.symbol) return { message: unavailable };
  const through = snapshot.through_ms;
  if (!validS5Events(snapshot, series)) {
    return { signals: [], message: "Receipt does not match the recorded S5 session, expiry or evidence." };
  }
  const events = snapshot.events.filter(event => !subject.option || !event.instrument_key || matchesOption(event, subject))
    .sort((a, b) => a.decision_ms - b.decision_ms);
  const notice = events.filter(event => ["skip", "status", "opening"].includes(event.kind)).at(-1);
  if (snapshot.enabled !== true) {
    return { message: "Engine disabled." + (notice?.reason ? " " + reasonText(notice.reason) : "") };
  }
  if (subject.option && series.expiry && series.expiry !== subject.expiry) {
    return { ...series, signals: [], receipts: snapshot.events, message: "This option is outside the recorded current expiry." };
  }
  const signals = [];
  let missing = false;
  const step = interval[subject.timeframe];
  const times = new Set(bars.map(bar => bar.time));
  for (const event of events) {
    if (event.kind !== "signal") continue;
    // A receipt at a candle boundary belongs to the new candle, even in replay.
    // Missing candles stay missing. Never use bar_ms or the preceding bar.
    const time = Math.floor(event.decision_ms / step) * step / 1000;
    if (!times.has(time)) {
      missing = true;
      continue;
    }
    signals.push({ event, time, price: subject.option ? event.premium : event.spot });
  }
  const latest = signals.at(-1)?.event;
  const message = notice && (!latest || notice.decision_ms >= latest.decision_ms)
    ? `${notice.kind === "skip" ? "Skipped" : readable(notice.kind)} · ${reasonText(notice.reason)}`
    : latest ? `${signals.length} observed` : subject.option ? "No observations for this contract." : "No S5 receipts yet.";
  return { ...series, signals, through, receipts: snapshot.events, audit: snapshot.audit, latest: events.at(-1),
    message: missing ? "Missing decision candle. Only loaded observations are shown." : message };
}

export function useS5Observations(subject, bars, now, replay, historyCandle) {
  const [enabled, setEnabled] = useState(false);
  const [selected, setSelected] = useState(null);
  const params = enabled && s5Window(subject, now, replay, historyCandle);
  // Any future listed expiry could be current. Only the receipt identifies it.
  const expired = params && subject.option && subject.expiry < params.session;
  const query = params && !expired && JSON.stringify(params);
  // Reuse the workspace clock. One read per completed minute, no tick requests,
  // background timers, or automatic retries on historical and disabled views.
  // The observer seals receipts ten seconds after the minute and then persists them.
  const minute = params?.as_of_ms ? 0 : Math.floor((now - 18000) / 60000);
  const read = useCallback(async signal => {
    try {
      const response = await apiClient.get("/option-engine/snapshot", {
        params: JSON.parse(query), signal, timeout: 8000,
      });
      return response.data;
    } catch {
      return null;
    }
  }, [query]);
  const request = useResearchRequest(query && query + "|" + minute, read, 0, unavailable);
  // Keep confirmed markers mounted during a routine refresh only for this exact scope.
  // Never reuse live receipts for a rewind, another session or a different cursor.
  const [last, setLast] = useState(null);
  const saved = request.loading && query && query === last?.query ? last.data : null;
  const view = !params ? { message: "Waiting for a confirmed chart time." }
    : expired ? { message: "This option expired before the selected session." }
    : request.loading && !saved ? { message: "Checking S5 receipts…" }
    : s5View(saved || request.data, subject, params, bars, now);
  // A failed refresh may remove snapshot details, but cannot resolve an
  // existing disagreement. Only carry the veto evidence within this cursor.
  const evidence = view.receipts;
  useEffect(() => {
    if (!query) setLast(null);
    else if (!request.loading) setLast(previous => ({ query, data: request.data,
      evidence: evidence ?? (previous?.query === query ? previous.evidence : undefined) }));
  }, [query, request.data, request.loading, evidence]);
  const receipts = evidence ?? (query && query === last?.query ? last.evidence : undefined);
  const toggle = value => { setSelected(null); setEnabled(value); };
  const detail = view.signals?.find(row => row.event.id === selected)?.event;
  const choices = Array.isArray(selected) && view.signals?.filter(row => selected.includes(row.event.id));
  return { ...view, receipts, enabled, toggle, detail, choices, select: setSelected, session: params?.session, cursor: params?.as_of_ms };
}

export function S5Status({ layer }) {
  const { detail, signals, through, message, session } = layer;
  const decision = s5Arbitration(layer.audit, detail || layer.latest);
  return <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-y border-slate-500/30 px-3 py-2 text-xs">
    <strong>S5 current expiry · Observation only</strong>
    {decision?.reason === "SIDE_CONFLICT" && <strong>{reasonText(decision.reason)}</strong>}
    {layer.expiry && <span>Expiry {layer.expiry} · DTE {layer.dte}</span>}
    <span role="status">{session} {through && `· ${journalTime(through, true)} IST`} · {message}</span>
    {availability(detail || layer.latest).map(group => <span key={group.label}>{group.label}</span>)}
    {layer.choices?.length > 1 && <span>Shared marker · Choose a leg
      {layer.choices.map(({ event }) => <button type="button" key={event.id} className="rounded border px-2 py-1 text-xs"
        onClick={() => layer.select(event.id)}>{event.strike} {event.side}</button>)}
    </span>}
    {!!signals?.length && <select className="rounded border px-2 py-1 text-xs" aria-label="Inspect S5 observation"
      value={detail?.id || ""} onChange={event => layer.select(event.target.value)}>
      <option value="">Inspect observation</option>
      {signals.map(({event}) => <option key={event.id} value={event.id}>
        {journalTime(event.decision_ms, true)} · {event.strike} {event.side}
      </option>)}
    </select>}
    {detail && <>
      <span>{detail.symbol} · {detail.expiry} · {detail.strike} {detail.side} · {journalTime(detail.decision_ms, true)} IST</span>
      <span>Spot {priceText(detail.spot)} pts · Premium ₹{priceText(detail.premium)}</span>
      {positive(detail.base) && <span>Base ₹{priceText(detail.base)}</span>}
      {positive(detail.trigger) && <span>Threshold ₹{thresholdText(detail.trigger)}</span>}
      <span>{reasonText(detail.reason)}</span>
      <a className="rounded border px-2 py-1 text-xs" href={s5JournalLink(detail, layer.cursor)}>Open journal</a>
    </>}
  </div>;
}
