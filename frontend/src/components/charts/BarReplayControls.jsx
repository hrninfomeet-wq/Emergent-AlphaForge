import { Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { timeText } from "./chartPresentation";

export default function BarReplayControls({ replay }) {
  const { mode, canOpen, frame, loading, error, playing, canBack, canForward } = replay;
  if (mode === "live") {
    return <button type="button" className="chart-replay-launch" disabled={!canOpen} onClick={replay.open}>Bar replay</button>;
  }
  const exit = <button type="button" onClick={replay.exit}>Exit replay</button>;
  if (mode === "picking") {
    const startLabel = replay.fallbackBarsBack > 0 ? `Start ${replay.fallbackBarsBack} bars back` : "Start at available candle";
    return <div className="chart-replay-controls" role="group" aria-label="Bar replay controls">
      <div className="chart-replay-actions">
        <button type="button" autoFocus disabled={!canOpen} onClick={replay.startFallback}>{startLabel}</button>
        {exit}
      </div>
      <span className="chart-replay-status" role="status">Pick a candle on the chart.</span>
    </div>;
  }
  const playLabel = playing ? "Pause" : "Play";
  return <div className="chart-replay-controls" role="group" aria-label="Bar replay controls">
    <div className="chart-replay-actions">
      <button type="button" disabled={!canBack} onClick={() => replay.step(-1)} aria-label="Previous bar" title="Previous bar">
        <SkipBack size={14} aria-hidden="true" />
      </button>
      <button type="button" disabled={!playing && !canForward} onClick={replay.togglePlaying} aria-label={playLabel} title={playLabel}>
        {playing ? <Pause size={14} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />}
      </button>
      <button type="button" disabled={!canForward} onClick={() => replay.step(1)} aria-label="Next bar" title="Next bar">
        <SkipForward size={14} aria-hidden="true" />
      </button>
      <label>Speed <select value={replay.speed} onChange={event => replay.setSpeed(Number(event.target.value))}>
        {[1, 2, 4].map(value => <option key={value} value={value}>{value}×</option>)}
      </select></label>
      <button type="button" onClick={replay.chooseAgain}>Pick another candle</button>
      {exit}
    </div>
    <span className="chart-replay-status" role="status">
      <span>
        {frame && `Replay close ${timeText(frame.clock_ms / 1000)} IST`}
        {loading && (frame ? " · Loading candle…" : "Loading candle…")}
      </span>
    </span>
    {error && <div className="chart-replay-error">
      <span role="alert">{error}</span>
      <button type="button" onClick={replay.retry}>Retry</button>
    </div>}
  </div>;
}
