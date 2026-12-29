import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createSeriesMarkers, LineSeries } from "lightweight-charts";
import { chartApi } from "../../lib/chartApi";
import { journalDay, journalTime } from "../../lib/optionSignalJournal";
import { DURATIONS } from "../../lib/reversalZones";
import { settlementFor } from "../ExpirySettlement";
import { ctsSymbol, priceText } from "./chartPresentation";
import { chartInk } from "./chartTheme";

const color = (row, theme) => chartInk(row.status === "final" ? "#60baff" : "#fbbf24", theme);

// The index can stop printing before publication. Give each observation its
// own timestamp, never the preceding candle or the start of the averaging window.
export function ctsPoints(rows, symbol, firstDay, day, through, history, duration = 60) {
  const samples = new Map();
  for (const row of rows) {
    const expiry = journalDay(row?.cutoff_ms);
    if (!expiry || expiry < firstDay || expiry > day) continue;
    // A truncated 30m or 1h candle cannot expose post-close receipts.
    const clock = history && expiry === day ? Math.min(through, row.cutoff_ms) : through;
    const value = settlementFor(row, symbol, expiry, clock, true);
    if (!value?.cts_vwap) continue;
    const time = Math.ceil(value.available_at_ms / 1000);
    // Limit the number of points added to the time axis on higher timeframes.
    // Keep the actual receipt timestamp, including a separate final observation.
    const bucket = Math.floor((value.available_at_ms - row.cutoff_ms) / (duration * 1000));
    const key = [expiry, value.status, bucket].join("/");
    if (!samples.has(key) || samples.get(key).available_at_ms < value.available_at_ms) {
      samples.set(key, { ...value, time });
    }
  }
  const points = new Map(), finals = new Set();
  for (const row of [...samples.values()].sort((a, b) => a.available_at_ms - b.available_at_ms)) {
    if (finals.has(row.expiry)) continue;
    if (row.status === "final") finals.add(row.expiry);
    if (points.get(row.time)?.status !== "final") points.set(row.time, row);
  }
  return [...points.values()];
}

export default function CtsVwapOverlay({ chart, theme, instrument, timeframe, bars, now, replaying, historyCandle }) {
  const symbol = ctsSymbol(instrument, timeframe);
  const day = journalDay((historyCandle || bars.at(-1))?.time * 1000);
  const firstDay = journalDay(bars[0]?.time * 1000);
  const through = historyCandle ? Math.min(now, (historyCandle.time + DURATIONS[timeframe]) * 1000) : now;
  const history = Boolean(historyCandle || replaying);
  const asOfMs = history ? through : undefined;
  const [response, setResponse] = useState(null);
  const layer = useRef(null);
  const ready = Boolean(symbol && firstDay && day && Number.isSafeInteger(through) && through > 0);
  useEffect(() => {
    if (!ready) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    let timer;
    async function refresh() {
      try {
        const data = await chartApi.settlementHistory(symbol, { signal, asOfMs });
        if (!Array.isArray(data?.points) || (data.symbol && data.symbol !== symbol)) throw new Error("Invalid settlement history");
        if (!signal.aborted) setResponse({ symbol, points: data.points });
      } catch {
        if (!signal.aborted) setResponse({ symbol, error: true });
      }
      if (!signal.aborted && !history) timer = setTimeout(refresh, 15000);
    }
    refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [ready, symbol, history, asOfMs]);

  const points = useMemo(() => ready && response?.symbol === symbol && response.points
    ? ctsPoints(response.points, symbol, firstDay, day, through, history, DURATIONS[timeframe]) : [],
  [ready, response, symbol, firstDay, day, through, history, timeframe]);
  // Keep the marker plugin off the candle series and out of the drawings,
  // ASTRA receipts and order controls. Never interpolate between observations.
  const visible = points.length > 0;
  useLayoutEffect(() => {
    if (!visible) return undefined;
    const series = chart.addSeries(LineSeries, { lineVisible: false, priceLineVisible: false,
      lastValueVisible: false, crosshairMarkerVisible: false });
    const markers = createSeriesMarkers(series, [], { autoScale: false });
    layer.current = { series, markers };
    return () => {
      layer.current = null;
      markers.detach();
      chart.removeSeries(series);
    };
  }, [chart, visible]);
  useLayoutEffect(() => {
    if (!layer.current) return;
    layer.current.series.setData(points.map(row => ({ time: row.time, value: row.cts_vwap })));
    layer.current.markers.setMarkers(points.map(row => ({
      time: row.time, price: row.cts_vwap, position: "atPriceMiddle", color: color(row, theme),
      shape: row.status === "final" ? "square" : "circle",
      // Keep this short at the right edge. The legend shows the price and receipt.
      text: row.status === "final" ? "CTS final" : "",
    })));
  }, [chart, points, theme]);
  if (!ready) return null;
  const latest = points.findLast(row => row.expiry === day);
  if (!latest) return <span>CTS VWAP · {response?.symbol !== symbol ? "Loading…" : response.error
    ? "History unavailable" : "No value available for this session"}</span>;
  const stale = latest.status === "indicative" && through - (latest.provider_ms ?? latest.available_at_ms) > 60000;
  return <span title={latest.source}>
    <i style={{ background: color(latest, theme) }} />
    CTS VWAP <b>{priceText(latest.cts_vwap)}</b> · {latest.status === "final" ? "Final settlement" : stale ? "Indicative · stale" : "Indicative"}
    {" · "}{journalTime(latest.available_at_ms)} IST
  </span>;
}
