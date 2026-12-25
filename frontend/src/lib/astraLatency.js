// Timings are optional. Never await a batch, trigger a React update, touch
// storage, or change an existing marker from this module.
import { journalDay } from "./s5JournalTime";
import { API } from "./api";

const panes = new Set();
const arrivals = new Map();
const reported = new Set();
const queue = [];
let timer, page;
const stamp = (symbol, session, id) => symbol + "/" + session + "/" + id;

function drain() {
  timer = null;
  try {
    const rows = queue.splice(0, 32);
    if (rows.length) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 4000);
      fetch(API + "/option-engine/lab/latency", {
        method: "POST", credentials: "omit", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(rows), signal: controller.signal,
      }).catch(() => {}).finally(() => clearTimeout(timeout));
    }
  } catch { /* Discard on failure. No synchronous retry on a rendering path. */ }
  if (queue.length) timer = setTimeout(drain, 750);
}

function sample(p, event, stage, at) {
  if (!p.visible || document.hidden || !event || (p.contract && event.contract !== p.contract) ||
      event.arrival > at || at - event.decision > 300000) return;
  const { symbol, session, pane, timeframe, source, opened } = p;
  const key = [event.key, source, pane, timeframe, stage].join("/");
  if (reported.has(key) || queue.length >= 256) return;
  if (reported.size >= 8192) reported.delete(reported.values().next().value);
  reported.add(key);
  queue.push({ id: event.id, arrival: event.arrival, at, opened, symbol, session, pane, timeframe, source, page, stage });
  if (!timer) timer = setTimeout(drain, 750);
}

// Called after dispatching the HTTP response or scheduling the SSE repaint.
// Keep the first client timestamp even if a marker needs a candle or consensus.
export function latencyFrame(data, at) {
  try {
    if (!panes.size || document.hidden || !data || journalDay(at) !== data.session) return;
    const targets = [...panes].filter(p => p.symbol === data.symbol && p.session === data.session && p.visible);
    if (!targets.length) return;
    for (const rows of [data.events, data.watch_events, data.early_events, data.shadow_events]) {
      if (!Array.isArray(rows)) continue;
      for (const e of rows) {
        if (e?.symbol !== data.symbol || e.session !== data.session || !e.id ||
            !Number.isSafeInteger(e.decision_ms) || e.decision_ms > at || at - e.decision_ms > 300000) continue;
        const key = stamp(data.symbol, data.session, e.id);
        if (arrivals.has(key)) continue;
        if (arrivals.size >= 4096) arrivals.delete(arrivals.keys().next().value);
        const event = { key, id: e.id, contract: e.contract_key, arrival: at, decision: e.decision_ms };
        arrivals.set(key, event);
        for (const p of targets) sample(p, event, "receipt", at);
      }
    }
  } catch { /* A malformed optional timing must never stop live receipt processing. */ }
}

export function mountLatency(ref, host, scope) {
  try {
    if (!host || !scope || !scope.session || (scope.pane === "option" && !scope.contract)) return;
    if (!page) page = crypto.randomUUID();
    const p = { ...scope, opened: Date.now(), visible: false };
    const update = visible => {
      if (visible && !p.visible) p.opened = Date.now();
      p.visible = visible;
    };
    const rect = host.getBoundingClientRect();
    let intersecting = rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.right > 0 &&
      rect.top < window.innerHeight && rect.left < window.innerWidth;
    const sync = () => update(intersecting && !document.hidden);
    sync();
    const observer = new IntersectionObserver(entries => {
      intersecting = entries.some(x => x.isIntersecting && x.intersectionRect.width > 0 && x.intersectionRect.height > 0);
      sync();
    });
    observer.observe(host);
    document.addEventListener("visibilitychange", sync);
    ref.current = p;
    panes.add(p);
    return () => {
      p.visible = false;
      panes.delete(p);
      ref.current = null;
      observer.disconnect();
      document.removeEventListener("visibilitychange", sync);
    };
  } catch { /* Unsupported browser. Chart functionality stays available. */ }
}

export function markerTiming(ref, receipts, id, stage) {
  try {
    const p = ref?.current;
    if (!p?.visible || document.hidden) return;
    const members = receipts.get(id);
    const at = Date.now();
    for (const key of Array.isArray(members) ? members : [members]) {
      sample(p, arrivals.get(stamp(p.symbol, p.session, key)), stage, at);
    }
  } catch { /* Render without diagnostics. */ }
}

// Native lightweight-charts arrows have no paint callback. Observe an eligible
// frame, never call it a pixel measurement or change the native hit target.
export function nativeTiming(chart, series, markers, report) {
  const draw = target => {
    try {
      target.useMediaCoordinateSpace(({ mediaSize }) => {
        const scale = chart.timeScale();
        for (const { time, price, id, position } of markers) {
          const i = scale.timeToIndex(time);
          const bar = i == null ? null : series.dataByIndex(i);
          if (bar?.time !== time) continue;
          const anchor = position === "aboveBar" ? bar.high : position === "belowBar" ? bar.low : price;
          const x = scale.timeToCoordinate(time), y = series.priceToCoordinate(anchor);
          if (Number.isFinite(x) && x >= 0 && x < mediaSize.width &&
              Number.isFinite(y) && y >= 0 && y < mediaSize.height) report(id, "native_frame");
        }
      });
    } catch { /* Timing must never break a frame. */ }
  };
  const views = [{ zOrder: () => "top", renderer: () => ({ draw }) }];
  return { paneViews: () => views };
}
