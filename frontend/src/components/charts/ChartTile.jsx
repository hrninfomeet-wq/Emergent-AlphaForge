import { useEffect, useMemo, useState } from 'react';
import { ChevronLeft, Maximize2, Minimize2, RefreshCw, SlidersHorizontal } from 'lucide-react';
import ChartCanvas from './ChartCanvas';
import { useReversalZones, ReversalZoneSummary } from './ReversalZones';
import IndicatorSettings from './IndicatorSettings';
import useChartData from './useChartData';
import useChartAnalysis from './useChartAnalysis';
import ChartAnalysisPanel from './ChartAnalysisPanel';
import { S5Status, s5Subject, useS5Observations } from './S5Observations';
import { AstraStatus, useAstraOverlay } from './AstraOverlay';
import { defaultAnalysisSettings, normalizeAnalysisSettings } from '../../lib/chartAnalysisSettings';
import { matchingPositions, priceText, readable, sessionQuote, streamFreshness, TIMEFRAMES, timeText } from './chartPresentation';
import { instrumentIdentity } from '../../lib/chartModel';

export default function ChartTile({ tile, chartBackground, index, active, expanded = false, onToggleExpanded, onActivate, onChange, onData, onRuntime, onCrosshair, now, origin, showPositions, trading, tradingRows, replay = { mode: "live" } }) {
  const data = useChartData(tile.instrument, tile.timeframe, { positionsEnabled: active });
  const [settings, setSettings] = useState(false);
  const [tools, setTools] = useState(false);
  const analysisSettings = useMemo(() => normalizeAnalysisSettings(tile.analysis) || defaultAnalysisSettings(), [tile.analysis]);
  const [analysisOpen, setAnalysisOpen] = useState(() => Boolean(tile.analysis?.forecast));
  const effectiveAnalysis = useMemo(() => ({ ...analysisSettings, forecast: analysisOpen && analysisSettings.forecast }), [analysisSettings, analysisOpen]);
  const analysis = useChartAnalysis(tile.instrument, tile.timeframe, effectiveAnalysis);
  const selected = data.instrument || tile.instrument;
  const target = s5Subject(selected, instrumentIdentity(tile.instrument), tile.timeframe);
  const live = replay.mode === "live";
  const chartBars = live ? data.bars : replay.frame?.bars || [];
  const s5 = useS5Observations(target, chartBars, now, replay);
  const astra = useAstraOverlay(target, chartBars, now, replay);
  const reversalModel = useReversalZones({ instrument: selected, timeframe: tile.timeframe,
    bars: chartBars, configs: tile.configs, now, replay });
  const identity = `${JSON.stringify(instrumentIdentity(selected))}|${tile.timeframe}`;
  const { instrument: dataInstrument, snapshot, bars, positions: dataPositions, positionsAt, positionWarnings, positionError } = data;
  const activePayload = useMemo(() => ({ instrument: dataInstrument, snapshot, bars, positions: dataPositions, positionsAt, positionWarnings, positionError }), [dataInstrument, snapshot, bars, dataPositions, positionsAt, positionWarnings, positionError]);
  useEffect(() => { if (active) onData(index, tile.instrument.instrument_key, tile.timeframe, activePayload); }, [active, index, tile.instrument.instrument_key, tile.timeframe, activePayload, onData]);
  const positions = useMemo(() => matchingPositions(data.positions, selected, origin), [data.positions, selected, origin]);
  const freshness = streamFreshness(data.snapshot, data.transport, data.snapshotAt, now);
  const quote = sessionQuote(data.snapshot, selected.instrument_key, data.bars[data.bars.length - 1], now);
  const warnings = [...new Set([...(data.warnings || []), ...(data.snapshot?.warnings || [])].filter(Boolean))];
  return <section className={`chart-workspace chart-tile ${active ? 'chart-tile-active' : ''} ${tools ? 'chart-tile-tools-open' : ''}${expanded ? ' chart-tile-fullscreen' : ''}`} onPointerDownCapture={onActivate} onFocusCapture={onActivate} aria-label={`Chart ${index + 1}: ${selected.symbol}`} data-testid={`chart-tile-${index}`}>
    <div className="chart-instrument-header"><div className="chart-instrument-title"><span className="chart-instrument-badge">{selected.exchange}</span><div><h2>{selected.symbol}</h2><p>{selected.name} · {readable(selected.kind)}{selected.expiry ? ` · ${selected.expiry}` : ''}</p></div></div>
      <div className="chart-instrument-price"><strong>{quote.price === null ? '—' : priceText(quote.price)}</strong><span aria-label="Session change" title={quote.title} className={quote.change > 0 ? 'chart-positive' : quote.change < 0 ? 'chart-negative' : ''}>{quote.text}</span></div>
      <div className={`chart-status ${freshness.tone}`}><i />{freshness.label}{freshness.age != null && <small>· {Math.floor(freshness.age / 1000)}s</small>}</div>
    </div>
    <div className="chart-timeframe-bar"><div className="chart-timeframes" role="group" aria-label={`Chart ${index + 1} timeframe`}>{TIMEFRAMES.map(value => <button type="button" key={value} aria-pressed={tile.timeframe === value} className={tile.timeframe === value ? 'active' : ''} onClick={() => onChange({ timeframe: value })}>{value}</button>)}</div>
      <div className="chart-data-actions"><button type="button" className="chart-fullscreen-tile" onClick={onToggleExpanded} aria-label={expanded ? `Restore chart ${index + 1} to layout` : `Full screen chart ${index + 1}`} aria-pressed={expanded} title={expanded ? 'Restore chart to layout (Esc)' : 'Expand this chart to fill the window'}>{expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}</button><button type="button" className="chart-compact-tools-toggle" aria-expanded={tools} onClick={() => setTools(value => !value)}>Tools</button><button type="button" className={settings ? 'active' : ''} aria-expanded={settings} onClick={() => setSettings(value => !value)}><SlidersHorizontal size={14} />Indicators <span className="chart-count">{tile.configs.filter(row => row.enabled).length}</span></button><button type="button" aria-label="Refresh chart history and positions" disabled={data.loading || data.refreshing} onClick={data.refresh}><RefreshCw size={14} className={data.refreshing ? 'chart-spin' : ''} /></button></div>
    </div>
    {settings && <IndicatorSettings configs={tile.configs} setConfigs={value => onChange({ configs: typeof value === 'function' ? value(tile.configs) : value })} volumeAvailable={data.volumeAvailable} timeframe={tile.timeframe} onClose={() => setSettings(false)} />}
    <div className="chart-data-actions"><button type="button" aria-expanded={analysisOpen} onClick={() => setAnalysisOpen(value => !value)}>Research overlays &amp; forecast</button>
      {target && <label className="inline-flex items-center gap-1 text-xs">
        <input type="checkbox" role="switch" aria-label="S5 current expiry observations" checked={s5.enabled}
          onChange={e => s5.toggle(e.target.checked)} /> S5 current expiry
      </label>}
      {target && <label className="inline-flex items-center gap-1 text-xs">
        <input type="checkbox" role="switch" aria-label="ASTRA Replay" checked={astra.enabled}
          onChange={e => astra.toggle(e.target.checked)} /> ASTRA Replay
      </label>}
    </div>
    {target && s5.enabled && <S5Status layer={s5} />}
    {target && astra.enabled && <AstraStatus layer={astra} />}
    {analysisOpen && <ChartAnalysisPanel settings={analysisSettings} onChange={value => onChange({ analysis: value })} analysis={analysis} now={now} />}
    {!analysisOpen && analysis.error && <div className="chart-inline-warning" role="status">{analysis.error}</div>}
    {(data.error || warnings.length > 0) && <div className="chart-inline-warning" role="status">{[data.error, ...warnings].filter(Boolean).join(' · ')}</div>}
    <ReversalZoneSummary model={reversalModel} />
    <ChartCanvas reversalModel={reversalModel} chartBackground={chartBackground} showFullscreenControl={false} key={identity} instrument={selected} timeframe={tile.timeframe} bars={chartBars} configs={tile.configs} volumeAvailable={data.volumeAvailable} positions={live && active && showPositions ? positions : []}
      tradingRows={live && active ? tradingRows.filter(row => row.instrument_key === selected.instrument_key && row.mode === trading.mode) : []} onOrderChange={live && active ? trading.requestChange : undefined} tradingDisabled={!live || trading.stale || trading.busy}
      analysisData={live ? analysis.data : null} analysisSettings={effectiveAnalysis} analysisSignals={live ? analysis.signals : []}
      s5Signals={s5.signals} onSelectS5={s5.select}
      astraSignals={astra.signals} onSelectAstra={astra.select} astraSynthetic={astra.synthetic}
      positionsAt={data.positionsAt} now={now} loading={data.loading} loadingOlder={data.loadingOlder} hasMore={data.hasMore} loadOlder={data.loadOlder} error={data.error} onRuntime={onRuntime} onCrosshair={onCrosshair} />
    <div className="chart-history-status"><button type="button" onClick={data.loadOlder} disabled={!data.hasMore || data.loadingOlder || data.loading}><ChevronLeft size={14} />{data.loadingOlder ? 'Loading…' : 'Load earlier'}</button><span>{data.bars.length.toLocaleString('en-IN')} candles · {readable(data.source)}{data.receivedAt ? ` · Reconciled ${timeText(data.receivedAt / 1000)} IST` : ''}</span><span className="chart-provisional">Tick candles provisional · REST reconciliation every 60s</span></div>
  </section>;
}
