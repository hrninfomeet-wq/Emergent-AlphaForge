import { useEffect, useState } from "react";
import { useAstraLive } from "../../lib/astraLive";
import { chartApi } from "../../lib/chartApi";
import { instrumentIdentity, normalizeBars } from "../../lib/chartModel";
import { journalDay } from "../../lib/s5JournalTime";
import { validSessionDate } from "../../lib/s5Observation";
import { INDEX_SHORTCUTS } from "./chartPresentation";
import { optionMatches } from "./AstraLiveOverlay";
import AstraSignalCard from "./AstraSignalCard";
import { liveModel } from "./astraInspection";
import { s5Subject } from "./S5Observations";
import ChartCanvas from "./ChartCanvas";

function parseReceipt(query) {
  const keys = ["astra", "symbol", "session", "view", "as_of_ms"];
  if (keys.some(key => query.getAll(key).length !== 1)) return null;
  const [id, symbol, session, view, stamp] = keys.map(key => query.get(key));
  const as_of_ms = Number(stamp);
  if (!id || !["NIFTY", "SENSEX"].includes(symbol) || !["spot", "option"].includes(view) ||
      !validSessionDate(session) || !/^\d+$/.test(stamp) || as_of_ms > Date.now() ||
      journalDay(as_of_ms) !== session) return null;
  return { id, symbol, session, as_of_ms, option: view === "option" };
}

// Fetch a historical chart only after resolving a verified, immutable receipt.
// A recycled token, different expiry, or neighboring minute is never a substitute.
function DecisionCandle({ event, option }) {
  const [snapshot, setSnapshot] = useState(null);
  const [attempt, retry] = useState(0);
  const time = Math.floor(event.decision_ms / 60000) * 60;
  const key = option ? event.instrument_key : INDEX_SHORTCUTS.find(row => row.symbol === event.symbol).instrument_key;
  const price = option ? event.premium : event.spot;
  useEffect(() => {
    if (!price) return;
    const controller = new AbortController();
    const { signal } = controller;
    setSnapshot(null);
    chartApi.around(key, "1m", time, { signal }).then(data => {
      if (signal.aborted) return;
      const subject = s5Subject(data.instrument, instrumentIdentity(data.instrument), "1m");
      const bars = normalizeBars(data.bars).filter(bar => bar.time <= time);
      if (subject?.symbol !== event.symbol || subject.instrument_key !== key || subject.option !== option ||
          (option && !optionMatches(event, subject)) || data.timeframe !== "1m" ||
          data.candle_time !== time || bars.at(-1)?.time !== time) {
        setSnapshot({ unavailable: true });
        return;
      }
      setSnapshot({ bars, instrument: data.instrument, volumeAvailable: data.volume_available });
    }).catch(() => { if (!signal.aborted) setSnapshot({ unavailable: true }); });
    return () => controller.abort();
  }, [event, key, time, price, option, attempt]);
  if (!price) return <p role="status">This receipt lacks a recorded {option ? "premium" : "spot price"}.</p>;
  if (!snapshot) return <p role="status">Loading the decision candle…</p>;
  if (snapshot.unavailable) return <p role="status">The exact instrument or decision candle is unavailable.{" "}
    <button type="button" className="underline" onClick={() => retry(n => n + 1)}>Retry history</button></p>;
  return <>
    <p className="text-xs text-slate-400">The marker uses the recorded price. Historical OHLC can include later trades within the decision minute.</p>
    <ChartCanvas {...snapshot} timeframe="1m" now={event.decision_ms} positions={[]} configs={[]}
      replaying tradingDisabled showDrawingTools={false} showFullscreenControl={false}
      liveSignals={[{ event, price, time }]} liveDetail={event} />
  </>;
}

export default function AstraReceiptChart({ query }) {
  const scope = parseReceipt(query);
  const { data, loading, error, refresh } = useAstraLive(scope || {}, !!scope);
  const event = scope && data?.status === "ENABLED" && data.events.find(row =>
    row.id === scope.id && row.decision_ms === scope.as_of_ms);
  return <section aria-label="ASTRA decision chart" className="chart-terminal">
    <div className="space-y-3 rounded-lg bg-slate-900 p-4">
      <div className="flex flex-wrap justify-between gap-2">
        <strong>ASTRA · Decision candle · Observation only</strong>
        <a className="underline" href="/charts">Return to charts</a>
      </div>
      {!scope ? <p role="alert">Invalid ASTRA receipt link.</p>
        : loading ? <p role="status">Checking the receipt…</p>
        : error ? <button type="button" onClick={refresh}>Retry loading the receipt</button>
        : !event ? <p role="status">No matching receipt at this time.</p>
        : <>
          <div className="max-w-[360px]"><AstraSignalCard model={liveModel(event, scope.option)} /></div>
          <DecisionCandle event={event} option={scope.option} />
        </>}
    </div>
  </section>;
}
