import { useEffect, useMemo, useRef, useState } from "react";
import { apiClient } from "../../lib/api";
import { preferences, useAstraLive } from "../../lib/astraLive";
import { normalizeBars } from "../../lib/chartModel";
import { journalDay, journalTime } from "../../lib/s5JournalTime";
import { chartAnnotations } from "./astraAnnotations";
import { liveView } from "./AstraLiveOverlay";
import ChartCanvas from "./ChartCanvas";
import { INDEX_SHORTCUTS } from "./chartPresentation";
import "./chartTerminal.css";

// Independent of the user's workspace, preferences and pinned options. Never
// mount ChartTile, which would acquire a chart lease and refresh positions.
const defaults = preferences();
const empty = [];
const indices = INDEX_SHORTCUTS.filter(i => ["NIFTY", "SENSEX"].includes(i.symbol));
const ranks = { signal: 5, early: 4, shadow: 3, watch: 2, armed: 1, setup: 1 };

// Prewarm from an existing setup even when the index bar has not reached
// this monitor. Only liveView can decide whether there is a marker to draw.
function choose(previous, feed, now) {
  const { data, tickFrame, tickDelayed } = feed;
  if (data?.status !== "ENABLED" || feed.error) return previous;
  const through = Math.min(now, data.as_of_ms);
  const frame = tickFrame?.symbol === data.symbol && tickFrame.session === data.session &&
    tickFrame.as_of_ms > data.as_of_ms && tickFrame.as_of_ms <= now ? tickFrame : null;
  const candidates = [...data.events, ...chartAnnotations(data, through, frame, now, defaults, tickDelayed, false)];
  let best = previous?.event;
  for (const e of candidates) {
    if (!ranks[e.kind] || e.decision_ms > now) continue;
    if (!best || e.decision_ms > best.decision_ms ||
        (e.decision_ms === best.decision_ms && ranks[e.kind] > ranks[best.kind])) best = e;
  }
  if (!best || best.id === previous?.event.id) return previous;
  const same = best.contract_key === previous?.event.contract_key;
  // Do not churn the pane between simultaneous legs. A new confirmation can
  // always preempt a lower-priority observation during its first few seconds.
  if (previous && !same && now - previous.selected < 5000 && ranks[best.kind] <= ranks[previous.event.kind])
    return previous;
  return { event: best, selected: same ? previous.selected : now };
}

function useMonitorBars(symbol, session, instrument) {
  const [snapshot, setSnapshot] = useState({ bars: empty });
  const { instrument_key, expiry, option_type, strike } = instrument;
  useEffect(() => {
    const controller = new AbortController();
    let busy = false;
    const poll = async () => {
      if (busy || document.hidden) return;
      busy = true;
      try {
        const { data } = await apiClient.get("/option-engine/lab/monitor-bars", {
          params: { symbol, session, instrument_key }, timeout: 3000, signal: controller.signal,
        });
        const received = Date.now();
        if (controller.signal.aborted) return;
        if (data?.instrument_key !== instrument_key || data.timeframe !== "1m" ||
            journalDay(data.as_of_ms) !== session || data.as_of_ms > received || !Array.isArray(data.bars) ||
            (expiry && data.bars.length && (data.expiry !== expiry || data.side !== option_type || data.strike !== strike))) {
          throw new Error("Unexpected monitor scope");
        }
        const bars = normalizeBars(data.bars).filter(b => b.time % 60 === 0 && b.low > 0 &&
          b.time * 1000 <= data.as_of_ms && journalDay(b.time * 1000) === session);
        const current = bars.at(-1)?.time === Math.floor(received / 60000) * 60;
        setSnapshot(old => ({ bars, asOf: data.as_of_ms, first: old.first || (bars.length ? received : null),
          firstLive: old.firstLive || (current ? received : null) }));
      } catch {
        if (!controller.signal.aborted) setSnapshot(old => ({ ...old, bars: empty, failed: true }));
      } finally {
        busy = false;
      }
    };
    poll();
    const timer = setInterval(poll, 2000);
    return () => { clearInterval(timer); controller.abort(); };
  }, [symbol, session, instrument_key, expiry, option_type, strike]);
  return snapshot;
}

function Pane({ index, session, feed, pin }) {
  const e = pin?.event;
  const symbol = index.symbol;
  const instrument = e ? { kind: "option", instrument_key: e.instrument_key, underlying_key: index.instrument_key,
    symbol: symbol + " " + e.strike + " " + e.side, expiry: e.expiry, strike: e.strike, option_type: e.side,
    exchange: index.exchange, segment: index.exchange + "_FO" } : index;
  const contract = e?.contract_key || "";
  const pane = e ? "option" : "index";
  const scope = useMemo(() => ({ symbol, session, pane, contract, timeframe: "1m", source: "monitor" }),
    [symbol, session, pane, contract]);
  const { bars, asOf, first, firstLive, failed } = useMonitorBars(symbol, session, instrument);
  const now = Date.now();
  const subject = { ...instrument, symbol, timeframe: "1m", option: !!e };
  const view = liveView(feed.data, subject, scope, bars, now, defaults, feed.tickFrame, feed.tickDelayed);
  const latest = bars.at(-1)?.time;
  // The production chart preserves the user's visible range when old history
  // rolls off. This isolated monitor must instead follow the newest minute.
  const scale = useRef(null);
  useEffect(() => {
    if (latest && scale.current) scale.current.setVisibleLogicalRange({ from: 0, to: bars.length + 5 });
  }, [latest, bars.length]);
  const status = failed ? "unavailable" : !first ? "warming" : !latest || latest < Math.floor(now / 60000) * 60
    ? "bar delayed" : "current";
  return <section className="min-h-0 min-w-0 overflow-hidden rounded-lg border border-slate-700 bg-[#0c111b]"
    data-symbol={symbol} data-pane={pane} data-contract={contract} data-instrument={instrument.instrument_key}
    data-bars={bars.length} data-status={status} data-latest-time={latest} data-as-of-ms={asOf}
    data-first-bar-ms={first} data-first-live-ms={firstLive} data-selected-ms={pin?.selected}
    data-selected-id={e?.id} data-events={view.signals.length}>
    <header className="flex items-center justify-between gap-2 border-b border-slate-800 px-3 py-1.5 text-xs">
      <b>{instrument.symbol} {e && "· " + e.expiry}</b>
      <span className={status === "current" ? "text-teal-300" : "text-amber-300"}>
        {status === "warming" ? (e ? "Option warm-up" : "Waiting for bars") : "Monitor · " + status}
        {e && firstLive && " · Warm-up " + (firstLive - pin.selected) + " ms"}
      </span>
    </header>
    <ChartCanvas instrument={instrument} timeframe="1m" bars={bars} now={now} configs={empty}
      positions={empty} tradingDisabled showDrawingTools={false} showFullscreenControl={false}
      onRuntime={runtime => { scale.current = runtime?.timeScale; }} paired liveSignals={view.signals} liveLatency={scope} />
  </section>;
}

function Pair({ index, session }) {
  const feed = useAstraLive({ symbol: index.symbol, session }, true, true);
  const [pin, setPin] = useState(null);
  const { data, tickFrame, tickDelayed, error } = feed;
  useEffect(() => {
    const now = Date.now();
    setPin(previous => choose(previous, { data, tickFrame, tickDelayed, error }, now));
  }, [data, tickFrame, tickDelayed, error]);
  const status = error ? "unavailable" : data?.status !== "ENABLED" ? data?.status || "waiting"
    : tickDelayed ? "ticks delayed" : "connected";
  return <section data-pair={index.symbol} data-feed={status} data-session={session} data-feed-ms={data?.as_of_ms}
    className="grid min-h-0 min-w-0 grid-rows-[auto_1fr_1fr] gap-2">
    <header className="flex items-center justify-between px-1 text-xs">
      <b className="text-sm">{index.symbol}</b>
      <span className="text-slate-400">ASTRA · {status} {data?.as_of_ms && journalTime(data.as_of_ms, true)}</span>
    </header>
    <Pane index={index} session={session} feed={feed} />
    {pin ? <Pane key={pin.event.contract_key} index={index} session={session} feed={feed} pin={pin} />
      : <section data-symbol={index.symbol} data-pane="option" data-status="unselected" data-bars="0"
        className="grid place-items-center rounded-lg border border-dashed border-slate-700 text-slate-400">
        Waiting for an exact option from ASTRA
      </section>}
  </section>;
}

export default function AstraLatencyMonitor() {
  const [visible, setVisible] = useState(!document.hidden);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const sync = () => { setVisible(!document.hidden); setNow(Date.now()); };
    const clock = setInterval(sync, 1000);
    document.addEventListener("visibilitychange", sync);
    return () => { clearInterval(clock); document.removeEventListener("visibilitychange", sync); };
  }, []);
  const session = journalDay(now);
  return <main data-testid="astra-latency-monitor" data-visible={visible} data-session={session}
    className="chart-terminal grid h-screen grid-rows-[auto_1fr] gap-2 bg-[#080e18] p-3 tabular-nums">
    <style>{`
      [data-testid=astra-latency-monitor] .chart-surface {height:calc(100% - 30px)}
      [data-testid=astra-latency-monitor] .chart-canvas-wrap {min-height:0; flex:1}
      [data-testid=astra-latency-monitor] .chart-canvas {height:100%}
    `}</style>
    <header className="flex flex-wrap items-center justify-between gap-2 px-1">
      <strong>ASTRA · Live timing monitor</strong>
      <span className="text-xs text-slate-400">Read only · Local bars every 2s · {session} · {journalTime(now, true).slice(0,8)} IST</span>
    </header>
    <div className="grid min-h-0 grid-cols-2 gap-3">
      {visible && indices.map(index => <Pair key={session + index.symbol} index={index} session={session} />)}
    </div>
  </main>;
}
