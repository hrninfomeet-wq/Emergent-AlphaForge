import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { CandlestickSeries, createChart, createSeriesMarkers, CrosshairMode, HistogramSeries, LineSeries, LineStyle } from "lightweight-charts";
import { DrawingManager } from "lightweight-charts-drawing";
import { Crosshair, Minus, MoveVertical, ArrowUpRight, ArrowRight, ArrowUp, ArrowDown, Ruler, TrendingUp, Layers3, Trash2, Maximize, Minimize, ScanLine, Eye, EyeOff, SquareArrowUpRight, SquareArrowDownRight } from "lucide-react";
import { computeIndicators } from "../../lib/chartIndicators";
import { variantLabel } from "../../lib/astraVariants";
import { liveModel } from "./astraInspection";
import { astraBadges } from "./astraBadges";
import { markerTiming, mountLatency, nativeTiming } from "../../lib/astraLatency";
import { instrumentIdentity, isPositionDrawing, POSITION_DRAWING_STATS } from "../../lib/chartModel";
import { amountText, finiteValue, pluginDrawings, positionFresh, priceText, readDrawingEnvelope, saveDrawingEnvelope, timeText } from "./chartPresentation";
import ChartOrderLines from "./ChartOrderLines";
import ChartAnalysisOverlays from "./ChartAnalysisOverlays";
import ReversalZones from "./ReversalZones";
import CtsVwapOverlay from "./CtsVwapOverlay";
import ChartDateJump from "./ChartDateJump";
import LivePatternDrawings from "./LivePatternDrawings";
import ResearchSignalCallouts, { PremiumSignalCallouts } from "./ResearchSignalCallouts";
import OptionSignalOverlays from "./OptionSignalOverlays";
import OptionBuyProjection from "./OptionBuyProjection";
import { createRsiPaneLegend } from "./rsiPaneLegend";

import { candlePaint, chartInk, chartPaint } from "./chartTheme";
import { installDrawingTheme } from "./drawingTheme";

const TOOLS = [
  { id: null, label: "Select / crosshair", Icon: Crosshair },
  { id: "horizontal-line", label: "Horizontal line", Icon: Minus },
  { id: "vertical-line", label: "Vertical line", Icon: MoveVertical },
  { id: "trend-line", label: "Trend line", Icon: TrendingUp },
  { id: "ray", label: "Ray", Icon: ArrowUpRight },
  { id: "horizontal-ray", label: "Horizontal ray", Icon: ArrowRight },
  { id: "arrow", label: "Arrow", Icon: ArrowUpRight },
  { id: "arrow-mark-up", label: "Arrow up", Icon: ArrowUp },
  { id: "arrow-mark-down", label: "Arrow down", Icon: ArrowDown },
  { id: "date-and-price-range", label: "Ruler (price and time)", Icon: Ruler },
  { id: "fib-retracement", label: "Fibonacci retracement", Icon: Layers3 },
  { id: "long-position", label: "Long position projection", Icon: SquareArrowUpRight },
  { id: "short-position", label: "Short position projection", Icon: SquareArrowDownRight },
];
const ONE_CLICK_TOOLS = new Set(["horizontal-line", "horizontal-ray", "vertical-line", "arrow-mark-up", "arrow-mark-down"]);
const DRAWING_COLORS = ["#3b82f6", "#fbbf24", "#34d399", "#f472b6", "#f87171", "#ffffff"];
const EMPTY_STRATEGY_ROWS = [];
function restyleDrawing(drawing, patch) {
  return { ...drawing, style: { ...drawing.style, ...patch,
    ...(isPositionDrawing(drawing.kind) ? { positionStats: POSITION_DRAWING_STATS } : {}),
    ...(drawing.style?.levels ? { levels: drawing.style.levels.map(level => ({ ...level,
      ...(patch.color ? { color: patch.color } : {}), ...(patch.width ? { width: patch.width } : {}),
      ...(patch.lineStyle ? { style: patch.lineStyle } : {}) })) } : {}) } };
}
const chartTime = (time) => {
  const stamp = typeof time === "number" ? time : typeof time === "string" ? Date.parse(time) / 1000
    : Date.UTC(time.year, time.month - 1, time.day) / 1000;
  return timeText(stamp);
};

// Match a source time to the target candle interval without projecting beyond loaded data.
export function crosshairTarget(bars, time, timeframe) {
  if (typeof time !== "number") return bars.find(bar => bar.time === time) || null;
  const durations = { "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "1d": 86400, "1w": 604800 };
  const duration = durations[timeframe];
  if (!duration) return null;
  let lo = 0, hi = bars.length - 1, candidate = null;
  while (lo <= hi) { const mid = Math.floor((lo + hi) / 2); if (bars[mid].time <= time) { candidate = bars[mid]; lo = mid + 1; } else hi = mid - 1; }
  return candidate && time < candidate.time + duration ? candidate : null;
}

// Receipt markers live on the candle series only. Their IDs are independent of
// drawings, order lines and the existing option journal.
function ReceiptMarkers({ chart, series, signals = [], theme, onSelect, onHover, astra = false, synthetic = false,
  live = false, lifecycle, paired = false, option = false, timing, testCalls }) {
  // Price ticks do not change a receipt. Keep its click handler and markers
  // attached until the visible set or the selected series actually changes.
  // Concurrent legs can share the same index point. The inspector retains both receipts.
  const points = new Map();
  const rows = lifecycle?.length ? [...signals, ...lifecycle].sort((a, b) => a.time - b.time) : signals;
  for (const { event, time, price } of rows) {
    // One label per state on a candle. Strict/local copies and simultaneous
    // legs share a click target without merging with a BUY at the same price.
    const key = live && event.chartOnly ? [time, event.kind, event.mode === "shadow" ? event.variant : "",
      event.strategy === "S7" ? event.contract_key : ""].join("/")
      : time + "/" + price;
    if (!points.has(key)) points.set(key, { time, price, sides: [], ids: [], events: [] });
    const point = points.get(key);
    const replayLabel = lifecycleLabels[event.kind]?.[0] ?? (event.strategy + " " + event.side);
    point.sides.push(astra ? replayLabel : event.side);
    const owner = live && event.signal_id ? event.signal_id : event.id;
    if (!point.ids.includes(owner)) point.ids.push(owner);
    if (live || astra) point.events.push(event);
  }
  const payload = JSON.stringify(Array.from(points.values(), ({ ids, time, price, sides, events }) =>
    events.length && events.every(e => lifecycleLabels[e.kind]) ? {
      id: "astra-step:" + events[0].id, ids, time, price, position: "atPriceMiddle", shape: "circle",
      color: chartInk(lifecycleLabels[events[0].kind][1], theme),
      // Trail changes already have a named guide and inspector. A dot leaves
      // room for the BUY label when protection advances close to entry.
      text: events.every(e => e.kind === "status" || e.kind === "trail") ? "" : (astra ? "Replay · " : "") + [...new Set(events.map(e =>
        e.kind === "target" ? "T" + e.stage + " touch" : lifecycleLabels[e.kind][0]))].join(" + "),
    } : live ? {
    id: "astra-live:" + ids[0], ids, time, price, position: "atPriceMiddle",
    // A trail can move to entry on the same candle. Keep the original
    // strategy, variant and signal count on the shared BUY marker.
    ...livePoint(events.filter(e => !lifecycleLabels[e.kind]), theme, paired, option),
  } : ({
    id: (astra ? "astra:" : "s5:") + ids.join("|"), ids, time, price, position: "atPriceMiddle", shape: astra ? "square" : "circle",
    color: chartInk(astra ? "#f2c14e" : "#c4a3ff", theme),
    text: astra ? `ASTRA ${sides.join(" + ")} · ${synthetic ? "synthetic" : "offline"}` : `S5 ${sides.join(" + ")} · observed`,
  })));
  // Test calls share collision avoidance only. They have a separate click
  // target and are never counted as live receipts or latency samples.
  const testPayload = JSON.stringify(testCalls?.markers || []);
  const selectTest = testCalls?.select;
  useLayoutEffect(() => {
    const receipts = new Map(), tests = new Map();
    const markers = JSON.parse(payload).map(({ ids, ...marker }) => {
      receipts.set(marker.id, ids.length === 1 ? ids[0] : ids);
      return marker;
    });
    const notes = markers.filter(m => m.badge);
    for (const marker of JSON.parse(testPayload)) {
      tests.set(marker.id, marker.ids[0]);
      notes.push({ ...marker, color: chartInk(marker.color, theme) });
    }
    const attached = createSeriesMarkers(series, markers.filter(m => !m.badge), { autoScale: false });
    const report = timing ? (id, stage) => receipts.has(id) && markerTiming(timing, receipts, id, stage) : null;
    const badges = notes.length ? astraBadges(chart, series, notes, theme, report,
      markers.filter(m => m.shape === "arrowUp" || m.shape === "arrowDown")) : null;
    if (badges) series.attachPrimitive(badges);
    let probe;
    if (report) {
      const arrows = markers.filter(m => !m.badge && m.id.startsWith("astra-live:"));
      if (arrows.length) {
        try {
          probe = nativeTiming(chart, series, arrows, report);
          series.attachPrimitive(probe);
        } catch { probe = null; }
      }
    }
    const inspect = ({ hoveredObjectId }) => {
      if (tests.has(hoveredObjectId)) selectTest(tests.get(hoveredObjectId));
      if (receipts.has(hoveredObjectId)) onSelect?.(receipts.get(hoveredObjectId));
    };
    chart.subscribeClick(inspect);
    const preview = ({ hoveredObjectId }) => onHover(receipts.get(hoveredObjectId) ?? null);
    if (onHover) chart.subscribeCrosshairMove(preview);
    return () => {
      if (onHover) { chart.unsubscribeCrosshairMove(preview); onHover(null); }
      chart.unsubscribeClick(inspect);
      if (badges) series.detachPrimitive(badges);
      attached.detach();
      if (probe) {
        try { series.detachPrimitive(probe); } catch { /* chart already disposed */ }
      }
    };
  }, [chart, series, payload, onSelect, onHover, theme, timing, testPayload, selectTest]);
  return null;
}

const lifecycleLabels = {
  fill: ["Entry", "#70b8ef"], partial: ["Partial", "#34d399"], exit: ["Exit", "#fb7185"],
  status: ["Trail", "#fbbf24"], target: ["Target", "#34d399"], stop: ["Stop touch", "#fb7185"], trail: ["Trail", "#fbbf24"],
};

// Keep every receipt at a shared point addressable, with one compact marker.
function livePoint(events, theme, paired, option) {
  if (events[0]?.chartOnly) {
    const { kind, variant, strategy, strike } = events[0];
    const side = [...new Set(events.map(e => e.side))].sort().join("/");
    if (kind === "shadow" && strategy === "S7") {
      return { badge: kind, color: chartInk("#c4a3ff", theme),
        text: "S7 SHADOW BUY " + strike + " " + side + (events.length > 1 ? " +" + (events.length - 1) : "") };
    }
    const [label, ink] = {
      watch: ["WATCH", "#fbbf24"],
      early: ["1m EARLY", "#67e8f9"],
      invalidated: ["INVALIDATED", "#fb7185"],
      shadow: [variant === "controlled_pullback_1m" ? "S3 1m SHADOW" : "S3 SHADOW", "#c4a3ff"],
    }[kind];
    const caution = events.some(e => e.tickCaution);
    return { badge: kind, color: chartInk(ink, theme), text: label + " " + side + (caution ? " !" : "") };
  }
  const signals = events.filter(e => e.kind === "signal");
  const first = signals[0] || events[0];
  const local = events.every(e => e.mode === "local_ws_v1");
  const conflict = signals.some(e => e.side !== first.side || e.arbitration === "SIDE_CONFLICT" || e.reason === "SIDE_CONFLICT");
  if (signals.length && !conflict) {
    // Use the outside of the wick for visibility. Keep time, price and the
    // exact receipt on the marker for inspection and the premium guides.
    const call = first.side === "CE", up = option || call;
    const color = theme === "white" ? (call ? "#0757bd" : "#7723af") : (call ? "#55bdff" : "#ffe45d");
    const variant = local && events.every(e => e.variant === first.variant) && variantLabel(first.variant);
    const text = paired ? "" : (local && !variant ? "WS " : "") + first.strategy + " BUY " + first.side +
      (variant ? " · " + variant : "") + (events.length > 1 ? " +" + (events.length - 1) : "");
    return { position: up ? "belowBar" : "aboveBar", shape: up ? "arrowUp" : "arrowDown", size: 1.4, color, text };
  }
  if (paired) {
    // Live rows are chronological. Keep a signal visible through any later
    // state changes at its price. Opening contract pins are neutral setups.
    const event = signals[0] || events[events.length - 1];
    const muted = { shape: "circle", color: chartInk("#8996ab", theme), size: 0.5, text: "" };
    if (event.kind === "setup") return muted;
    if (event.kind === "invalidated") return { ...muted, size: 0, text: "×" };
    if (conflict || (event.kind === "armed" && events.some(e => e.kind === "armed" && e.side !== event.side)))
      return { shape: "square", color: chartInk("#70b8ef", theme), size: 0.75, text: "" };
    // A long put points down on the index and up on its premium chart.
    const up = option || event.side === "CE";
    const position = up ? "atPriceBottom" : "atPriceTop";
    // A zero-size shape leaves just the hollow glyph and its native text hit area.
    return { position, shape: "circle", size: 0, text: up ? "△" : "▽",
      color: chartInk("#fbbf24", theme) };
  }
  const kind = { setup: "Setup", armed: "Armed", signal: "BUY", invalidated: "Void" }[first.kind];
  const color = first.kind === "invalidated" ? "#a4acbd" : "#70b8ef";
  const label = conflict ? "Conflict" : first.strategy + " " + kind + " " + first.side;
  const variant = local && events.every(e => e.variant === first.variant) && variantLabel(first.variant);
  return { shape: conflict ? "square" : "circle",
    color: chartInk(color, theme), text: (local && !variant ? "WS " : "") + label + (variant ? " · " + variant : "")
      + (events.length > 1 ? " +" + (events.length - 1) : "") };
}

// Temporary inspection guides. These never enter position, drawing or order state.
function LiveGuides({ series, theme, model, test = false }) {
  const { entry, stop, targets, trail, replay, indicative, shadowLevels } = model;
  const first = targets[0]?.price, second = targets[1]?.price;
  useLayoutEffect(() => {
    const rows = [[entry, replay ? "Sim entry" : "Entry ref", "#70b8ef"], [stop, "Stop", "#fb7185"],
      [first, second ? "Target 1" : "Target", "#34d399"], [second, "Target 2", "#34d399"],
      [trail, "Trail", "#fbbf24"]];
    const lines = rows.filter(([price]) => Number.isFinite(price) && price > 0).map(([price, label, ink]) =>
      series.createPriceLine({ price, color: chartInk(ink, theme), lineStyle: LineStyle.Dashed,
        lineWidth: 1, axisLabelVisible: true, title: (test ? "TEST" : replay ? "Replay" : shadowLevels ? "S7 SHADOW" : "ASTRA") + " · " + label +
          (indicative && price !== entry ? " (indicative)" : "") }));
    return () => lines.forEach(line => series.removePriceLine(line));
  }, [series, theme, entry, stop, first, second, trail, replay, indicative, shadowLevels, test]);
  return null;
}

/** Owns the imperative chart. A keyed page instance separates every contract
 * and timeframe; durable drawings are shared only by full contract identity. */
export default function ChartCanvas({ instrument, timeframe, chartBackground = "default", bars, configs, volumeAvailable, positions,
  positionsAt, now, loading, loadingOlder, hasMore, loadOlder, error, tradingRows = [], onOrderChange, tradingDisabled = false,
  onRuntime, onCrosshair, showFullscreenControl = true, showDrawingTools = true, analysisData, analysisSettings, patternData, strategyLedger, strategyTick,
  premiumSignals, journalPlans, journalDetailsOpen, selectedPlan, onSelectPlan, projectionPlan, projectionSpot,
  s5Signals, onSelectS5, astraSignals, onSelectAstra, onHoverAstra, astraSynthetic, astraLifecycle,
  liveSignals, liveLifecycle, liveDetail, liveLatency, onSelectLive, onHoverLive, guideModel, paired = false,
  testCalls, testDetails,
  reversalModel, showCtsVwap = false, replaying = false, onReplayPick, replayControls, detailsControl, onDateJump, onOpenDateJump, historyCandle, onReturnLatest }) {
  const themeRef = useRef(chartBackground);
  const guides = guideModel || (liveDetail && liveModel(liveDetail, true));
  const guideEvent = guides?.event;
  const tests = !replaying && !historyCandle && !onReplayPick ? testCalls : null;
  const testEvent = tests?.detail && !tests.detail.expired ? tests.detail.event : null;
  themeRef.current = chartBackground;
  const host = useRef(null);
  const timing = useRef(null);
  const timingKey = !replaying && !onReplayPick && liveLatency ? JSON.stringify(liveLatency) : "";
  useLayoutEffect(() => timingKey ? mountLatency(timing, host.current, JSON.parse(timingKey)) : undefined, [timingKey]);
  const surface = useRef(null);
  const runtime = useRef(null);
  const syncCallbacks = useRef({ onRuntime, onCrosshair, onReplayPick });
  syncCallbacks.current = { onRuntime, onCrosshair, onReplayPick };
  const syncing = useRef(false);
  const latest = useRef({ bars, loadOlder, hasMore, loadingOlder, historyCandle });
  latest.current = { bars, loadOlder, hasMore, loadingOlder, historyCandle };
  const [hover, setHover] = useState(null);
  const [tool, setTool] = useState(null);
  const [selection, setSelection] = useState([]);
  const [defaultDrawingStyle, setDefaultDrawingStyle] = useState({ color: "#3b82f6", width: 2, lineStyle: "solid" });
  const drawingStyleRef = useRef(defaultDrawingStyle);
  drawingStyleRef.current = defaultDrawingStyle;
  const [selectedStyle, setSelectedStyle] = useState(null);
  const [hidden, setHidden] = useState(false);
  const [drawingCount, setDrawingCount] = useState(0);
  const [warning, setWarning] = useState("");
  const [renderError, setRenderError] = useState("");
  const [fullscreen, setFullscreen] = useState(false);
  const [latestButton, setLatestButton] = useState(null);
  const [orderRuntime, setOrderRuntime] = useState(null);
  const calculated = useMemo(() => {
    const daily = ["1d", "1w"].includes(timeframe);
    const output = computeIndicators(bars, daily ? configs.map((config) => config.id === "vwap" ? { ...config, enabled: false } : config) : configs, volumeAvailable);
    if (daily && configs.some((config) => config.id === "vwap" && config.enabled)) output.warnings.push("Session VWAP is unavailable on daily or weekly candles; choose an intraday timeframe.");
    return output;
  }, [bars, configs, volumeAvailable, timeframe]);
  const identity = JSON.stringify(instrumentIdentity(instrument));

  useEffect(() => {
    let chart;
    let manager;
    let resize;
    let resizeFallback;
    let disposed = false;
    const disposers = [];
    setRenderError("");
    setLatestButton(null);
    try {
      const paint = chartPaint(themeRef.current);
      chart = createChart(host.current, {
        ...paint,
        width: host.current.clientWidth || 800, height: host.current.clientHeight || 540,
        layout: { ...paint.layout, fontFamily: "Inter, ui-sans-serif, system-ui", fontSize: 11, attributionLogo: true,
          panes: { ...paint.layout.panes, enableResize: true } },
        rightPriceScale: { ...paint.rightPriceScale, scaleMargins: { top: 0.12, bottom: 0.1 } },
        timeScale: { ...paint.timeScale, timeVisible: !["1d", "1w"].includes(timeframe), secondsVisible: false, rightOffset: 5,
          tickMarkFormatter: (time) => {
            if (typeof time !== "number") return chartTime(time);
            return new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", ...(["1d", "1w"].includes(timeframe)
              ? { day: "2-digit", month: "short" } : { hour: "2-digit", minute: "2-digit", hour12: false }) }).format(time * 1000);
          } },
        localization: { locale: "en-IN", timeFormatter: chartTime, priceFormatter: (price) => priceText(price) },
        crosshair: { ...paint.crosshair, mode: CrosshairMode.Normal },
      });
      const candles = chart.addSeries(CandlestickSeries, { ...candlePaint(themeRef.current), borderVisible: false,
        priceFormat: { type: "price", precision: 2, minMove: Number(instrument.tick_size) || 0.01 } });
      manager = new DrawingManager(chart, candles, { bars: () => latest.current.bars, interval: timeframe,
        timeInfo: () => ({ timeZone: "Asia/Kolkata", intraday: !["1d", "1w"].includes(timeframe) }) });
      installDrawingTheme(manager, () => themeRef.current);
      let stored;
      try { stored = replaying || liveLatency?.source === "monitor" ? { drawings: [], writable: false, warning: "" } : readDrawingEnvelope(window.localStorage, instrument); }
      catch { stored = { drawings: [], writable: false, warning: "Browser storage unavailable. Drawings remain in this tab only." }; }
      manager.importJSON(pluginDrawings(stored.drawings));
      setWarning(stored.warning);
      setDrawingCount(stored.drawings.length);
      disposers.push(manager.on("add", drawing => manager.update(restyleDrawing(drawing, drawingStyleRef.current))), manager.on("change", (drawings) => {
        if (disposed) return;
        setDrawingCount(drawings.length);
        if (stored.writable) {
          let result;
          try { result = saveDrawingEnvelope(window.localStorage, instrument, drawings); }
          catch { result = { warning: "Browser storage unavailable. Drawings remain in this tab only." }; }
          setWarning(result.warning);
        }
      }), manager.on("tool", setTool), manager.on("selection", (ids) => {
        setSelection([...ids]);
        setSelectedStyle(ids.length ? manager.get(ids[0])?.style || null : null);
      }), manager.on("visibility", (visible) => setHidden(!visible)));
      const cursor = { logical: null };
      const crosshair = (event) => {
        if (latest.current.historyCandle && event.time != null && !event.sourceEvent) return;
        cursor.logical = event.logical ?? null;
        setHover(event.time ? event.seriesData.get(candles) || null : null);
        // Mouse leave has no sourceEvent. Clear sibling cursors too; the runtime
        // guard below prevents programmatic clears from bouncing between tiles.
        if (!syncing.current && (event.sourceEvent || event.time == null)) syncCallbacks.current.onCrosshair?.(event.time ?? null);
      };
      chart.subscribeCrosshairMove(crosshair);
      disposers.push(() => chart.unsubscribeCrosshairMove(crosshair));
      const pickCandle = event => {
        if (typeof event.time === "number" && event.seriesData?.has(candles)) syncCallbacks.current.onReplayPick?.(event.time);
      };
      chart.subscribeClick(pickCandle);
      disposers.push(() => chart.unsubscribeClick(pickCandle));
      const scale = chart.timeScale();
      const updateLatestButton = (range = scale.getVisibleLogicalRange()) => {
        if (disposed) return;
        const time = latest.current.bars.at(-1)?.time;
        const index = range && time != null ? scale.timeToIndex(time) : null;
        if (index == null || (index >= range.from && index <= range.to)) {
          setLatestButton(null);
          return;
        }
        const right = chart.priceScale("right").width() + 8, bottom = scale.height() + 8;
        setLatestButton(old => old?.right === right && old?.bottom === bottom ? old : { right, bottom });
      };
      const rangeChanged = (range) => {
        updateLatestButton(range);
        if (range && range.from < 12 && latest.current.hasMore && !latest.current.loadingOlder) latest.current.loadOlder();
      };
      chart.timeScale().subscribeVisibleLogicalRangeChange(rangeChanged);
      disposers.push(() => chart.timeScale().unsubscribeVisibleLogicalRangeChange(rangeChanged));
      const fitSize = () => {
        if (!disposed && host.current) {
          chart.resize(host.current.clientWidth || 800, host.current.clientHeight || 540);
          updateLatestButton();
        }
      };
      if (typeof ResizeObserver !== "undefined") { resize = new ResizeObserver(fitSize); resize.observe(host.current); }
      else { resizeFallback = fitSize; window.addEventListener("resize", fitSize); }
      runtime.current = { chart, candles, manager, cursor, updateLatestButton, theme: themeRef.current, indicators: new Map(), priceLines: [], initialized: false, firstTime: null };
      setOrderRuntime({ chart, series: candles });
      syncCallbacks.current.onRuntime?.({ timeScale: scale, focusPaperFill(ms) {
        const bar = crosshairTarget(latest.current.bars, ms / 1000, timeframe);
        const index = bar && scale.timeToIndex(bar.time);
        if (index == null) return false;
        // Stay in the live series. The regular latest-bar button returns to the edge.
        scale.setVisibleLogicalRange({ from: index - 18, to: index + 18 });
        chart.clearCrosshairPosition();
        cursor.logical = null;
        setHover(null);
        updateLatestButton();
        return true;
      }, setCrosshair(time) {
        syncing.current = true;
        try {
          const bar = crosshairTarget(latest.current.bars, time, timeframe);
          // The library omits crosshair events for programmatically positioned cursors.
          cursor.logical = bar ? chart.timeScale().timeToIndex(bar.time) : null;
          if (paired) setHover(bar);
          if (bar) chart.setCrosshairPosition(bar.close, bar.time, candles);
          else chart.clearCrosshairPosition();
        } finally { syncing.current = false; }
      } });
    } catch {
      setRenderError("The chart could not start in this browser. Reload the page or use a current desktop browser.");
    }
    return () => {
      disposed = true;
      syncCallbacks.current.onRuntime?.(null);
      resize?.disconnect();
      if (resizeFallback) window.removeEventListener("resize", resizeFallback);
      disposers.forEach((dispose) => dispose());
      manager?.destroy();
      chart?.remove();
      runtime.current = null;
    };
    // The page keys this component by full instrument identity and timeframe.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [identity, timeframe, replaying]);

  useEffect(() => {
    const r = runtime.current;
    if (!r || r.theme === chartBackground) return;
    r.chart.applyOptions(chartPaint(chartBackground));
    r.candles.applyOptions(candlePaint(chartBackground));
    r.manager.redraw();
    r.theme = chartBackground;
  }, [chartBackground]);

  useEffect(() => {
    const r = runtime.current;
    if (!r) return;
    try {
      const scale = r.chart.timeScale();
      const replayTime = replaying ? bars.at(-1)?.time : null;
      const moved = replayTime != null && r.replayTime !== replayTime;
      const previousRange = moved ? scale.getVisibleLogicalRange() : null;
      const visible = !replaying && r.initialized && r.firstTime !== bars[0]?.time ? scale.getVisibleRange() : null;
      r.candles.setData(bars);
      if (bars.length && !r.initialized) {
        scale.setVisibleLogicalRange({ from: Math.max(0, bars.length - 100), to: bars.length + 5 });
        r.initialized = true;
      } else if (moved) {
        const span = previousRange ? previousRange.to - previousRange.from : 100;
        const latestIndex = scale.timeToIndex(replayTime) ?? bars.length - 1;
        scale.setVisibleLogicalRange({ from: latestIndex + 5 - span, to: latestIndex + 5 });
        r.cursor.logical = null;
        r.chart.clearCrosshairPosition();
        setHover(null);
      } else if (visible) scale.setVisibleRange(visible);
      r.replayTime = replayTime;
      r.firstTime = bars[0]?.time;
      r.updateLatestButton();
      r.manager.redraw();
    } catch { setRenderError("The chart rejected candle data. Refresh history before relying on this view."); }
  }, [bars, identity, timeframe, replaying]);

  const jumpToLatest = () => {
    const scale = runtime.current?.chart.timeScale();
    const range = scale?.getVisibleLogicalRange();
    const time = latest.current.bars.at(-1)?.time;
    if (!range || time == null) return;
    const index = scale.timeToIndex(time);
    if (index == null) return;
    // Pan the current window to the actual candle; studies can extend the time scale.
    const padding = Math.min(scale.options().rightOffset, (range.to - range.from) / 2);
    scale.scrollToPosition(scale.scrollPosition() + index + padding - range.to, false);
  };

  useEffect(() => {
    const r = runtime.current;
    if (!r) return;
    try {
      const wanted = new Set(calculated.series.map((item) => item.id));
      for (const [id, item] of r.indicators) {
        if (!wanted.has(id)) { r.chart.removeSeries(item.series); r.indicators.delete(id); }
      }
      const panes = [...new Set(calculated.series.filter((item) => item.pane !== "price").map((item) => item.pane))];
      for (const item of calculated.series) {
        const pane = item.pane === "price" ? 0 : panes.indexOf(item.pane) + 1;
        const ink = chartInk(item.color, chartBackground);
        let existing = r.indicators.get(item.id);
        if (!existing) {
          const series = r.chart.addSeries(item.type === "histogram" ? HistogramSeries : LineSeries, {
            color: ink, title: item.name, lineWidth: item.lineWidth || 1, priceLineVisible: false,
            lastValueVisible: item.pane === "price", crosshairMarkerVisible: item.type !== "histogram",
            ...(item.indicatorId === "volume" ? { priceFormat: { type: "volume" } } : {}),
          }, pane);
          existing = { series, pane: item.pane };
          if (item.indicatorId === "rsi") {
            existing.legend = createRsiPaneLegend(series, r.cursor);
            series.attachPrimitive(existing.legend);
          }
          r.indicators.set(item.id, existing);
        } else if (existing.series.getPane().paneIndex() !== pane) existing.series.moveToPane(pane);
        existing.series.applyOptions({ color: ink, title: item.name, ...(item.type === "line" ? { lineWidth: item.lineWidth || 1 } : {}) });
        const points = chartBackground === "white"
          ? item.data.map(point => point.color ? { ...point, color: chartInk(point.color, chartBackground) } : point)
          : item.data;
        existing.series.setData(points);
        existing.legend?.update(item, chartBackground);
      }
      r.chart.panes().forEach((pane, index) => pane.setStretchFactor(index === 0 ? 4 : 1));
    } catch { setRenderError("An indicator could not be rendered. Disable the indicator and refresh history."); }
  }, [calculated, chartBackground]);

  useEffect(() => {
    const r = runtime.current;
    if (!r || !historyCandle) return;
    const scale = r.chart.timeScale();
    const index = scale.timeToIndex(historyCandle.time);
    if (index == null) return;
    const range = scale.getVisibleLogicalRange();
    const half = range ? (range.to - range.from) / 2 : 50;
    scale.setVisibleLogicalRange({ from: index - half, to: index + half });
    r.chart.clearCrosshairPosition();
    r.cursor.logical = index;
    setHover(null);
  }, [historyCandle, identity, timeframe]);

  useLayoutEffect(() => {
    if (!orderRuntime || !historyCandle) return undefined;
    const marker = createSeriesMarkers(orderRuntime.series, [{
      time: historyCandle.time, position: "aboveBar", shape: "square",
      color: chartInk("#829def", chartBackground), text: "Selected candle",
    }], { autoScale: false });
    return () => marker.detach();
  }, [orderRuntime, historyCandle, chartBackground]);

  useEffect(() => {
    const r = runtime.current;
    if (!r) return;
    r.priceLines.forEach((line) => r.candles.removePriceLine(line));
    r.priceLines = [];
    for (const position of positions) {
      const fresh = positionFresh(position, positionsAt, now);
      const prefix = `${position.origin === "paper" ? "Paper" : "Broker"}${fresh ? "" : " · stale"}`;
      const levels = Array.isArray(position.protection_levels) && position.protection_levels.length
        ? position.protection_levels.filter((level) => ["stop", "target"].includes(level.kind)).map((level) => ({ price: level.price, label: `${level.kind === "stop" ? "SL" : "Target"}${level.quantity ? ` ×${level.quantity}` : ""}${level.label ? ` · ${level.label}` : ""}`, color: level.kind === "stop" ? "#fb7185" : "#5ee0b5" }))
        : [{ price: position.stop_price, label: "SL", color: "#fb7185" }, { price: position.target_price, label: "Target", color: "#5ee0b5" }];
      for (const { price, label, color } of [{ price: position.entry_price, label: "Entry", color: "#a5b4fc" }, ...levels]) {
        if (!finiteValue(price)) continue;
        r.priceLines.push(r.candles.createPriceLine({ price: Number(price), color: chartInk(color, chartBackground), lineWidth: 1,
          lineStyle: fresh ? LineStyle.Dashed : LineStyle.Dotted, axisLabelVisible: true, title: `${prefix} ${label}` }));
      }
    }
  }, [positions, positionsAt, now, chartBackground]);

  useEffect(() => {
    const changed = () => setFullscreen(document.fullscreenElement === surface.current);
    document.addEventListener("fullscreenchange", changed);
    return () => document.removeEventListener("fullscreenchange", changed);
  }, []);

  useEffect(() => {
    if (!showDrawingTools && tool) runtime.current?.manager.setTool(null);
  }, [showDrawingTools, tool]);

  const shownBar = (replaying && hover ? bars.find(bar => bar.time === hover.time) : hover) || historyCandle || bars.at(-1);
  const jumpLabel = historyCandle ? "Jump to end of loaded history" : "Jump to latest bar";
  const drawingStyle = selection.length && selectedStyle ? selectedStyle : defaultDrawingStyle;
  const changeDrawingStyle = patch => {
    const manager = runtime.current?.manager;
    if (selection.length && manager) {
      selection.forEach(id => { const drawing = manager.get(id); if (drawing) manager.update(restyleDrawing(drawing, patch)); });
      setSelectedStyle(manager.get(selection[0])?.style || null);
    } else setDefaultDrawingStyle(style => ({ ...style, ...patch }));
  };
  const toggleFullscreen = async () => {
    try {
      if (document.fullscreenElement === surface.current) await document.exitFullscreen();
      else if (surface.current.requestFullscreen) await surface.current.requestFullscreen();
      else setWarning("Fullscreen is unavailable in this browser.");
    } catch { setWarning("Fullscreen could not be opened in this browser."); }
  };
  return <section className={chartBackground === "white" ? "chart-surface chart-surface-white" : "chart-surface"} ref={surface} aria-label={`${instrument.symbol} ${timeframe} candlestick chart`}>
    {showDrawingTools && <>
      <div className="chart-canvas-toolbar">
        <div className="chart-tools" role="toolbar" aria-label="Drawing tools">
          {TOOLS.map(({ id, label, Icon }) => <button type="button" key={id || "cursor"} title={label} aria-label={label} aria-pressed={tool === id}
            className={tool === id ? "active" : ""} onClick={() => { runtime.current?.manager.select([]); runtime.current?.manager.setTool(id); }}><Icon size={16} /></button>)}
          <span className="chart-tool-divider" />
          <button type="button" title={hidden ? "Show drawings" : "Hide drawings"} aria-label={hidden ? "Show drawings" : "Hide drawings"} onClick={() => runtime.current?.manager.setDrawingsVisible(hidden)}>{hidden ? <EyeOff size={16} /> : <Eye size={16} />}</button>
          <button type="button" title="Delete selected drawing" aria-label="Delete selected drawing" disabled={!selection.length} onClick={() => selection.forEach((id) => runtime.current?.manager.remove(id))}><Trash2 size={15} /></button>
        </div>
        <span className="chart-drawing-hint">{tool
          ? `${isPositionDrawing(tool) ? "Click entry, then drag target and stop" : ONE_CLICK_TOOLS.has(tool) ? "Click to place" : "Click start, then end"} · Esc to cancel`
          : `${drawingCount} saved drawing${drawingCount === 1 ? "" : "s"}`}</span>
        <div className="chart-tools chart-tools-end">
          <button type="button" onClick={() => runtime.current?.chart.timeScale().fitContent()} aria-label="Fit all candles" title="Fit all candles"><ScanLine size={16} /></button>
          {showFullscreenControl && <button type="button" onClick={toggleFullscreen} aria-label={fullscreen ? "Exit fullscreen" : "Fullscreen chart"} title="Fullscreen chart">{fullscreen ? <Minimize size={16} /> : <Maximize size={16} />}</button>}
        </div>
      </div>
      <div className="chart-drawing-style" role="group" aria-label="Drawing style">
        <span>{selection.length ? "Selected drawing" : "New drawings"}</span>
        <label>Color<input type="color" aria-label="Drawing color" value={/^#[0-9a-f]{6}$/i.test(drawingStyle.color || "") ? drawingStyle.color : "#3b82f6"} onChange={event => changeDrawingStyle({ color: event.target.value })} /></label>
        <div className="chart-color-swatches">{DRAWING_COLORS.map(color => <button key={color} type="button" style={{ backgroundColor: color }} aria-label={`Drawing color ${color}`} title={color} onClick={() => changeDrawingStyle({ color })} />)}</div>
        <label>Width<select aria-label="Drawing line width" value={drawingStyle.width || 2} onChange={event => changeDrawingStyle({ width: Number(event.target.value) })}>{[1, 2, 3, 4, 5, 6].map(width => <option key={width} value={width}>{width} px</option>)}</select></label>
        <label>Line<select aria-label="Drawing line style" value={drawingStyle.lineStyle || "solid"} onChange={event => changeDrawingStyle({ lineStyle: event.target.value })}><option value="solid">Solid</option><option value="dashed">Dashed</option><option value="dotted">Dotted</option></select></label>
      </div>
    </>}
    <div className="chart-ohlc" aria-live="off">
      <span className="chart-legend-symbol">{instrument.symbol} <small>· {timeframe}</small></span>
      {shownBar ? <><span>{timeText(shownBar.time)} <small>IST</small></span>{["open", "high", "low", "close"].map((field) => <span key={field}><small>{field[0].toUpperCase()}</small> <b className={field === "close" ? shownBar.close >= shownBar.open ? "chart-positive" : "chart-negative" : ""}>{priceText(shownBar[field])}</b></span>)}</> : <span>OHLC unavailable</span>}
    </div>
    <div className="chart-canvas-wrap">
      <div ref={host} className={onReplayPick ? "chart-canvas chart-replay-picker" : "chart-canvas"} data-testid="chart-canvas"
        onMouseLeave={() => { onHoverLive?.(null); onHoverAstra?.(null); }} />
      {orderRuntime && !onReplayPick && !!s5Signals?.length && <ReceiptMarkers {...orderRuntime} theme={chartBackground}
        signals={s5Signals} onSelect={onSelectS5} />}
      {orderRuntime && !onReplayPick && !!astraSignals?.length && <ReceiptMarkers {...orderRuntime} theme={chartBackground}
        astra synthetic={astraSynthetic} signals={astraSignals} lifecycle={astraLifecycle} onSelect={onSelectAstra} onHover={onHoverAstra} />}
      {orderRuntime && !onReplayPick && (!!liveSignals?.length || !!tests?.markers?.length) && <ReceiptMarkers {...orderRuntime} theme={chartBackground}
        live paired={paired} option={instrument.kind === "option"} signals={liveSignals} lifecycle={liveLifecycle} testCalls={tests}
        timing={timingKey ? timing : undefined}
        onSelect={onSelectLive} onHover={onHoverLive} />}
      {orderRuntime && tests && testDetails}
      {orderRuntime && !guides && testEvent && instrument.kind === "option" &&
        instrument.instrument_key === testEvent.instrument_key && instrument.expiry === testEvent.expiry &&
        instrument.option_type === testEvent.side && instrument.strike === testEvent.strike &&
        <LiveGuides test series={orderRuntime.series} theme={chartBackground}
          model={{ entry: testEvent.entry, stop: testEvent.stop, targets: [{ price: testEvent.target }] }} />}
      {orderRuntime && !onReplayPick && instrument.kind === "option" && (guideEvent?.kind === "signal" || guides?.shadowLevels) &&
        guideEvent.arbitration !== "SIDE_CONFLICT" && guideEvent.reason !== "SIDE_CONFLICT" &&
        instrument.instrument_key === guideEvent.instrument_key && instrument.expiry === guideEvent.expiry &&
        instrument.option_type === guideEvent.side && Number(instrument.strike) === guideEvent.strike &&
        <LiveGuides series={orderRuntime.series} theme={chartBackground} model={guides} />}
      {orderRuntime && reversalModel && <ReversalZones {...orderRuntime} model={reversalModel} theme={chartBackground} />}
      {orderRuntime && analysisData && <ChartAnalysisOverlays theme={chartBackground} {...orderRuntime} data={analysisData} settings={analysisSettings} bars={bars} />}
      {orderRuntime && patternData && <LivePatternDrawings {...orderRuntime} bars={bars} timeframe={timeframe}
        now={now} theme={chartBackground} structure={patternData.live_structure} prediction={patternData.prediction} replaying={replaying} />}
      {orderRuntime && !!premiumSignals?.length && <PremiumSignalCallouts series={orderRuntime.series}
        signals={premiumSignals} instrument={instrument} timeframe={timeframe} bars={bars}
        theme={chartBackground} replaying={replaying} showBoxes={analysisSettings?.showSignalBoxes}
        transparency={analysisSettings?.signalBoxTransparency} />}
      {orderRuntime && strategyLedger?.data && <ResearchSignalCallouts series={orderRuntime.series}
        rows={strategyLedger.stale ? EMPTY_STRATEGY_ROWS : strategyLedger.data.active} receipts={strategyLedger.data.session_records}
        timeframe={timeframe} bars={bars} now={now} tick={strategyTick} theme={chartBackground} replaying={replaying}
        showBoxes={analysisSettings?.showSignalBoxes} transparency={analysisSettings?.signalBoxTransparency} />}
      {orderRuntime && journalPlans && <OptionSignalOverlays {...orderRuntime} plans={journalPlans} selected={selectedPlan}
        bars={bars} timeframe={timeframe} theme={chartBackground} onSelect={onSelectPlan} showDetails={journalDetailsOpen} replaying={replaying} />}
      {orderRuntime && projectionPlan && <OptionBuyProjection series={orderRuntime.series} plan={projectionPlan}
        timeframe={timeframe} lastBar={bars[bars.length - 1]} liveSpot={projectionSpot} theme={chartBackground} />}
      {orderRuntime && onOrderChange && <ChartOrderLines {...orderRuntime} rows={tradingRows} tickSize={Number(instrument.tick_size) || .05} onRequestChange={onOrderChange} disabled={tradingDisabled} />}
      {!!positions.length && <div className="chart-position-overlay" aria-label="On-chart unrealized profit and loss">{positions.map((position) => {
        const fresh = positionFresh(position, positionsAt, now);
        return <span key={position.id} title={position.label || position.symbol} className={`chart-position-chip ${fresh ? "" : "stale"}`}>
          <b>{position.origin === "paper" ? "Paper" : "Broker"} ×{position.quantity}</b>
          <strong className={finiteValue(position.pnl) ? Number(position.pnl) >= 0 ? "chart-positive" : "chart-negative" : ""}>{amountText(position.pnl)}</strong>
          <small>{fresh ? "Unrealized" : "Stale · unrealized"}</small>
        </span>;
      })}</div>}
      {(loading || renderError || (!bars.length && !loading)) && <div className="chart-empty" role="status"><div className="chart-empty-icon"><TrendingUp size={28} /></div><strong>{renderError || (replaying ? (loading ? "Loading replay candles…" : "Replay candles unavailable") : (loading ? "Loading candle history…" : error ? "History unavailable" : "No candles for this instrument"))}</strong>{!replaying && <span>{loading ? "Fetching history and connecting the market feed" : "Try another timeframe or refresh after connecting Upstox."}</span>}</div>}
      {loadingOlder && <div className="chart-loading-older">Loading earlier candles…</div>}
      {latestButton && !loading && !renderError && <button className="chart-jump-latest" style={latestButton}
        type="button" aria-label={jumpLabel} title={jumpLabel} onClick={jumpToLatest}>
        <ArrowRight size={16} aria-hidden="true" />
      </button>}
    </div>
    {(calculated.series.length > 0 || replayControls || detailsControl || onDateJump || showCtsVwap) && <div className="chart-indicator-legend">
      {showCtsVwap && orderRuntime && !onReplayPick && <CtsVwapOverlay chart={orderRuntime.chart} theme={chartBackground}
        bars={bars} instrument={instrument} timeframe={timeframe} now={now} replaying={replaying} historyCandle={historyCandle} />}
      {calculated.series.map(item => {
        const point = historyCandle
          ? item.data.find(row => row.time === shownBar?.time)
          : item.data.filter(row => finiteValue(row.value)).at(-1);
        return <span key={item.id}><i style={{ background: chartInk(item.color, chartBackground) }} />{item.name} <b>{priceText(point?.value)}</b></span>;
      })}
      {replayControls}
      {(detailsControl || onDateJump) && <div className="chart-footer-actions">
        {detailsControl}
        {onDateJump && <ChartDateJump timeframe={timeframe} referenceTime={shownBar?.time} onJump={onDateJump} onOpen={onOpenDateJump} />}
        {onReturnLatest && <button type="button" className="chart-date-jump-trigger" onClick={onReturnLatest}>Return to latest</button>}
      </div>}
    </div>}
    {(warning || calculated.warnings.length > 0) && <div className="chart-inline-warning" role="status">{[warning, ...calculated.warnings].filter(Boolean).join(" · ")}</div>}
    <footer className="chart-canvas-footer"><span>All times IST · Drag to pan · Scroll to zoom</span><a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noreferrer">Charts by TradingView Lightweight Charts™</a></footer>
  </section>;
}
