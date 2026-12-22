import { ANALYSIS_OVERLAYS, defaultAnalysisSettings, normalizeAnalysisSettings } from "../../lib/chartAnalysisSettings";
import { finiteValue, priceText, timeText } from "./chartPresentation";
import "./chartAnalysis.css";

const metric = value => finiteValue(value) ? Number(value).toFixed(3) : "—";
const probability = value => finiteValue(value) && Number(value) >= 0 && Number(value) <= 1 ? `${(Number(value) * 100).toFixed(1)}%` : "—";
const rupees = amount => (amount < 0 ? "−₹" : "+₹") + Math.abs(amount).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function ExpiryComparison({ rows }) {
  if (!rows?.length) return null;
  return <details className="preset-expiry">
    <summary>Leaders by expiry · DTE 0, 1, 2</summary>
    <p>Simulated net per strategy, one lot after costs. DTE counts trading days to expiry.</p>
    {rows.map(row => <div key={row.dte}>
      <strong>DTE {row.dte} · {row.strategy}</strong>
      <div><span>10 Sep–30 Nov</span><b>{rupees(row.net)}</b></div>
      <small>{row.trades} trades across {row.dates} sessions</small>
      <div><span>1–18 Dec</span><b>{rupees(row.later_net)}</b></div>
      <small>{row.later_trades} trades across {row.later_dates} {row.later_dates === 1 ? "session" : "sessions"}</small>
    </div>)}
    <p>Ranked on Sep–Nov 2026 results under higher costs, delayed fills and removal of the best day. Required 30 priced trades and 95% coverage. December was checked separately.</p>
    <p>For comparison only. The chart keeps your selected strategy.</p>
  </details>;
}
export default function ChartAnalysisPanel({ settings: supplied, onChange, analysis, now = Date.now(), replaying = false, option = false }) {
  const settings = normalizeAnalysisSettings(supplied) || defaultAnalysisSettings();
  const { data, catalog, catalogError, loading, stale, error } = analysis;
  const prediction = data?.prediction;
  const logged = prediction?.status === "logged";
  const calculated = replaying ? prediction?.status === "replay" : logged;
  const leading = Object.entries(prediction?.probabilities || {}).filter(([key, value]) => ["up", "flat", "down"].includes(key) && finiteValue(value)).sort((a, b) => b[1] - a[1])[0];
  const strategies = catalog?.strategies || [];
  const optimized = strategies.filter(item => item.available && item.preset);
  const standard = strategies.filter(item => !item.available || !item.preset);
  const selected = settings.strategyIds;
  const choose = id => onChange({ ...settings, strategyIds: selected.includes(id)
    ? selected.filter(item => item !== id) : [...selected, id] });
  const targetEnd = prediction?.target_end ?? prediction?.target_time;
  const horizonClosed = logged && finiteValue(targetEnd) && Number(targetEnd) * 1000 <= now;
  const scores = data?.scores;
  return <section className="chart-analysis-panel" aria-label="Read-only chart research">
    <div className="chart-analysis-controls" role="group" aria-label="Independent concept overlays">
      {Object.entries(ANALYSIS_OVERLAYS).map(([id, label]) => {
        const item = catalog?.overlays?.find(row => row.id === id);
        return <label key={id} title={item?.reason || (!item ? "Waiting for catalogue availability" : "")}><input type="checkbox" aria-label={label} checked={settings.overlays[id]} disabled={!item?.available} onChange={event => onChange({ ...settings, overlays: { ...settings.overlays, [id]: event.target.checked } })} />{label}{item && !item.available && <small>{item.reason || "Unavailable"}</small>}</label>;
      })}
      <label><input type="checkbox" aria-label="Next-close forecast" checked={settings.forecast} onChange={event => onChange({ ...settings, forecast: event.target.checked })} />{replaying ? "Replay next-close forecast" : "Next-close forecast · logs while enabled"}</label>
      {option ? <span className="chart-analysis-meta">Index strategies are paused here. Use Premium signals on a 1m or 5m NIFTY or SENSEX option.</span> : <details className="strategy-picker">
        <summary aria-label="Strategy research">Strategy research <strong>{selected.length ? selected.length + " selected" : "Off"}</strong></summary>
        <fieldset><legend className="sr-only">Choose research strategies</legend>
          {analysis.catalogLoading && <span role="status">Loading strategies…</span>}
          {optimized.map(item => <div className="strategy-preset" key={item.id}>
            <label>
              <input type="checkbox" aria-label={item.name} checked={selected.includes(item.id)} onChange={() => choose(item.id)} />
              <span>{item.name} <b>Optimized</b>
                <small>{item.preset.schedule}</small>
                {item.research_note && <small>{item.research_note}</small>}
              </span>
            </label>
            <details>
              <summary>Backtest and later check</summary>
              <p>{item.preset.name}</p>
              <p>{item.preset.backtest}</p>
              <p>{item.preset.follow_up}</p>
              <p>{item.preset.caveat}</p>
            </details>
            <ExpiryComparison rows={item.preset.expiry} />
          </div>)}
          {standard.length > 0 && <small>Other strategies use their built-in parameters.</small>}
          {standard.map(item => <label key={item.id}>
            <input type="checkbox" checked={selected.includes(item.id)} disabled={!item.available && !selected.includes(item.id)} onChange={() => choose(item.id)} />
            <span>{item.name}
              {item.available && item.research_note && <small>{item.research_note}</small>}
              {!item.available && <small>{item.reason || "Unavailable"}</small>}
            </span>
          </label>)}
          {selected.filter(id => !strategies.some(item => item.id === id)).map(id => <label key={id}>
            <input type="checkbox" checked onChange={() => choose(id)} />{id.replaceAll("_", " ")}
          </label>)}
          {selected.length > 0 && <button type="button" onClick={() => onChange({ ...settings, strategyIds: [] })}>Clear selection</button>}
        </fieldset>
      </details>}
    </div>
    {(catalogError || error) && <p className="chart-analysis-warning" role="status">{catalogError || error}{stale ? " · STALE" : ""}</p>}
    {loading && <p role="status">Loading closed-bar research…</p>}
    {data && <div className="chart-analysis-meta">{replaying ? "Replay at " + timeText(now / 1000) + " IST"
      : (stale ? "Stale research" : "Closed-bar research") + " · Through " + (finiteValue(data.closed_through) ? timeText(data.closed_through) + " IST" : "unavailable")}</div>}
    {settings.overlays.premium_discount && <p className="chart-analysis-meta">Premium / Discount shows the current confirmed swing range across the chart. The midpoint is 50%. Panning displays this current reference range over earlier candles.</p>}
    {(data?.strategies || []).filter(row => row.reason && selected.includes(row.id)).map(row =>
      <p key={row.id} role="status" className="chart-analysis-warning">{strategies.find(item => item.id === row.id)?.name || row.id} · {row.reason}</p>)}
    {settings.forecast && <article className="chart-research-card" aria-label="Next-close research forecast">
      <strong>AI view · experimental statistical research · model probability, not accuracy</strong>
      {!calculated ? <p>{prediction?.reason || (replaying ? "Waiting for a replay forecast." : "No logged forecast available for this instrument and closed candle.")}</p> : <>
        <p>{prediction.model} · {replaying ? "Recomputed at the replay close" : "Logged before display · " + (stale ? "STALE" : "Research")} · Samples {finiteValue(prediction.sample_size) ? prediction.sample_size : "—"}</p>
        {horizonClosed && <p role="status" className="chart-analysis-warning">Forecast horizon closed — retained historical forecast; awaiting the next logged forecast or target score.</p>}
        {leading && <p>Leading outcome: <strong>{leading[0]}</strong> · Model probability {probability(leading[1])}</p>}
        <p>Target close {finiteValue(targetEnd) ? `${timeText(targetEnd)} IST` : "unavailable"} · {horizonClosed ? "Historical next-close zone" : "Next-close zone"} {finiteValue(prediction.zone_low) ? priceText(prediction.zone_low) : "—"} – {finiteValue(prediction.zone_high) ? priceText(prediction.zone_high) : "—"}</p>
        <p>Up {probability(prediction.probabilities?.up)} · Flat {probability(prediction.probabilities?.flat)} · Down {probability(prediction.probabilities?.down)} · Flat threshold {finiteValue(prediction.flat_threshold_points) ? `${priceText(prediction.flat_threshold_points)} points` : "unavailable"}</p>
        <p>Predicted close {finiteValue(prediction.predicted_close) ? priceText(prediction.predicted_close) : "—"} · No-change close {finiteValue(prediction.baseline_close) ? priceText(prediction.baseline_close) : "—"}</p>
        <ul>{(prediction.reasons || []).filter(reason => typeof reason === "string").map((reason, i) => <li key={i}>{reason}</li>)}</ul>
      </>}
      <p>Historical analogues; probabilities are not calibrated accuracy. Zone concerns the next close, not intrabar extremes.</p>
      {!replaying && <div aria-label="Forecast scores">Evaluated {scores?.evaluated ?? "—"} · Pending {scores?.pending ?? "—"} · MAE model / no-change {metric(scores?.model_mae)} / {metric(scores?.baseline_mae)} points · Brier model / baseline {metric(scores?.model_brier)} / {metric(scores?.baseline_brier)} · Interval coverage {probability(scores?.coverage)}</div>}
    </article>}
    {(data?.warnings || []).length > 0 && <p className="chart-analysis-warning">{data.warnings.filter(value => typeof value === "string").join(" · ")}</p>}
  </section>;
}
