import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import PairedSignalBar from './PairedSignalBar';
import AstraSessionStrategies from './AstraSessionStrategies';
import * as Dialog from '@radix-ui/react-dialog';
import { ChevronDown, ChevronLeft, ChevronUp, Maximize2, Minimize2, RefreshCw, SlidersHorizontal, TriangleAlert, X } from 'lucide-react';
import ChartCanvas from './ChartCanvas';
import ChartShortcuts from './ChartShortcuts';
import { S5Status, s5Subject, useS5Observations } from './S5Observations';
import { AstraStatus, useAstraOverlay } from './AstraOverlay';
import { AstraLiveStatus, useLiveOverlay } from './AstraLiveOverlay';
import { TestCallControls, TestCallDetails, useTestCalls } from './AstraExperiments';
import AstraSignalDock from './AstraSignalDock';
import { liveModel, replayModel } from './astraInspection';
import { useReversalZones, ReversalZoneSummary } from './ReversalZones';
import { DURATIONS as REVERSAL_DURATIONS } from '../../lib/reversalZones';
import BarReplayControls from './BarReplayControls';
import useBarReplay from './useBarReplay';
import IndicatorSettings from './IndicatorSettings';
import useChartData from './useChartData';
import useChartAnalysis from './useChartAnalysis';
import usePremiumSignals, { premiumContract } from './usePremiumSignals';
import ChartAnalysisPanel from './ChartAnalysisPanel';
import StrategyResultsPane from './StrategyResultsPane';
import { FlowHistory, PremiumResults } from './PremiumResults';
import { FlowComparison, FlowStatus, pressureSymbol, useOrderFlow } from './OrderFlow';
import ReplayOptionSignals from './ReplayOptionSignals';
import OptionSignalJournal, { CompactResearchState, useOptionSignalJournal } from './OptionSignalJournal';
import { liveBuyPlan, reviewedBuyPlan } from './OptionBuyProjection';
import { journalDay, journalSymbol, journalView } from '../../lib/optionSignalJournal';
import { CHART_BACKGROUNDS } from './chartTheme';
import { chartApi } from '../../lib/chartApi';
import { defaultAnalysisSettings, normalizeAnalysisSettings } from '../../lib/chartAnalysisSettings';
import { ctsSymbol, matchingPositions, priceText, readable, sessionQuote, streamFreshness, TIMEFRAMES, timeText } from './chartPresentation';
import { instrumentIdentity, normalizeBars } from '../../lib/chartModel';
import { optionId } from '../../lib/pairedContract';

const NO_BARS = [];

// The paired panel and classic tile share the same controls. Collapsing a
// section changes visibility only, never the selected studies or their feeds.
function ChartControlBar({ children, research, display, studies, expandedResearch, tests }) {
  const [open, setOpen] = useState(null);
  const id = useId();
  const controls = useRef(null);
  useLayoutEffect(() => {
    const panel = controls.current?.closest('.pair-panel');
    if (!open || !panel) return;
    // The paired drawer is height-limited. Reveal its controls without
    // scrolling the page or moving either price chart.
    if (open === 'Research' && expandedResearch) {
      const trigger = controls.current.querySelector('.chart-control-panel > button[aria-expanded=true]');
      if (trigger) {
        const top = panel.querySelector('header')?.getBoundingClientRect().bottom ?? panel.getBoundingClientRect().top;
        panel.scrollTop += trigger.getBoundingClientRect().top - top - 6;
        return;
      }
    }
    const overflow = controls.current.getBoundingClientRect().bottom - panel.getBoundingClientRect().bottom;
    if (overflow > 0) panel.scrollTop += overflow;
  }, [open, expandedResearch]);
  const disclosure = (name, title) => <button type="button" className="chart-control-trigger"
    title={title} aria-expanded={open === name} aria-controls={id + name.replaceAll(' ', '')}
    onClick={() => setOpen(current => current === name ? null : name)}>
    {name}
    {name === 'Research' && studies.length > 0 && <span className="chart-study-count"
      aria-label={studies.length + ' studies enabled'}>{studies.length}</span>}
    <ChevronDown size={13} aria-hidden="true" />
  </button>;
  return <div ref={controls} className="chart-data-actions chart-research-actions">
    {children}
    {tests && disclosure('Test calls', 'Experimental BUY markers and visibility by rule')}
    {disclosure('Research', studies.length ? 'Enabled · ' + studies.join(', ') : 'Overlays, forecast and independent studies')}
    {disclosure('Display', 'Chart appearance and data controls')}
    {tests && <div hidden={open !== 'Test calls'} id={id + 'Testcalls'} role="group" aria-label="Test call visibility" className="chart-control-panel">
      <TestCallControls layer={tests} />
    </div>}
    <div hidden={open !== 'Research'} id={id + 'Research'} role="group" aria-label="Research controls" className="chart-control-panel">
      {research}
    </div>
    <div hidden={open !== 'Display'} id={id + 'Display'} role="group" aria-label="Chart display" className="chart-control-panel">
      {display}
    </div>
  </div>;
}

// The archived contract stays inside replay. It cannot replace the active
// trading instrument, subscribe a recycled token or change a saved layout.
function PremiumReplay({ row, series, clock, pause, background, settings }) {
  const contract = row.contract;
  const symbol = contract.underlying_key === 'NSE_INDEX|Nifty 50' ? 'NIFTY' : 'SENSEX';
  const name = `${symbol} ${contract.strike} ${contract.option_type}`;
  const bars = useMemo(() => normalizeBars(series).filter(bar => (bar.time + 60) * 1000 <= clock), [series, clock]);
  if (!bars.length) return null;
  return <Dialog.Root onOpenChange={open => { if (open) pause(); }}>
    <Dialog.Trigger asChild><button type="button" className="premium-contract-link">
      View {contract.strike} {contract.option_type} chart
    </button></Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Overlay className="chart-date-jump-overlay" />
      <Dialog.Content className="premium-replay-dialog">
        <header><Dialog.Title>{name} · {contract.expiry}</Dialog.Title>
          <Dialog.Close aria-label="Close option chart"><X size={18} /></Dialog.Close>
        </header>
        <Dialog.Description>Option replay · 1m · Premium in ₹ · Reconstructed through {timeText(bars.at(-1).time)} IST</Dialog.Description>
        <ChartCanvas instrument={{ ...contract, symbol: name }} timeframe="1m" chartBackground={background}
          bars={bars} configs={NO_BARS} volumeAvailable positions={NO_BARS} now={clock}
          tradingDisabled replaying showDrawingTools={false} showFullscreenControl={false}
          premiumSignals={[row]} analysisSettings={settings} />
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}

export default function ChartTile({ tile, pair, chartBackground, index, active, maximized = false, expanded = false, onToggleExpanded, onActivate, onChange, onData, onRuntime, onCrosshair, now, origin, showPositions, trading, tradingRows }) {
  const paired = !!pair;
  const tradePane = paired ? index === 1 && pair.tradable : active;
  const data = useChartData(tile.instrument, tile.timeframe, { positionsEnabled: paired ? index === 1 : active, paired });
  const slot = (host, content) => !paired ? content : active && host ? createPortal(content, host) : null;
  const statusHost = paired ? (active ? pair.research : null) : undefined;
  const [settings, setSettings] = useState(false);
  const tileRef = useRef(null);
  const indicatorsOpen = paired ? pair.panel === 'indicators' : settings;
  const toggleIndicators = () => paired ? pair.toggle('indicators') : setSettings(value => !value);
  const [detailsExpanded, setDetailsExpanded] = useState(false);
  const [showResearchStatus, setShowResearchStatus] = useState(false);
  const detailsId = useId();
  const compactHeader = paired || maximized || expanded;
  const toolsVisible = tile.drawingToolsVisible ?? !compactHeader;
  const [noticesOpen, setNoticesOpen] = useState(false);
  const warningsHidden = paired ? !noticesOpen : tile.warningsHidden === true;
  const warningButton = useRef(null);
  const restoreWarningFocus = useRef(false);

  useLayoutEffect(() => {
    if (!restoreWarningFocus.current) return;
    restoreWarningFocus.current = false;
    warningButton.current?.focus({ preventScroll: true });
  }, [warningsHidden]);

  const toggleWarnings = () => {
    restoreWarningFocus.current = true;
    if (paired) { setNoticesOpen(value => !value); return; }
    onChange({ warningsHidden: warningsHidden ? undefined : true });
  };
  const analysisSettings = useMemo(() => normalizeAnalysisSettings(tile.analysis) || defaultAnalysisSettings(), [tile.analysis]);
  const [analysisOpen, setAnalysisOpen] = useState(() => Boolean(tile.analysis?.forecast));
  const patternTimeframe = tile.timeframe === '1m' || tile.timeframe === '5m';
  const livePatterns = patternTimeframe && analysisSettings.livePatterns;
  const effectiveAnalysis = useMemo(() => ({ ...analysisSettings, livePatterns,
    strategyIds: tile.instrument.kind === 'option' ? [] : analysisSettings.strategyIds,
    forecast: livePatterns || (analysisOpen && analysisSettings.forecast) }), [analysisSettings, analysisOpen, livePatterns, tile.instrument.kind]);
  const contract = instrumentIdentity(tile.instrument);
  const navigationKey = `${JSON.stringify(contract)}|${tile.timeframe}`;
  const currentNavigation = useRef(navigationKey);
  currentNavigation.current = navigationKey;
  const [navigation, setNavigation] = useState(null);
  const historyWindow = navigation?.key === navigationKey ? navigation : null;
  useEffect(() => {
    setNavigation(previous => previous?.key === navigationKey ? previous : null);
  }, [navigationKey]);
  const availableBars = historyWindow?.bars ?? data.bars;
  const replay = useBarReplay(tile.instrument, tile.timeframe, availableBars, effectiveAnalysis);
  const replaying = replay.mode === 'replaying';
  const picking = replay.mode === 'picking';
  const viewingHistory = Boolean(historyWindow && !replaying);
  const historyOnly = replaying || viewingHistory;
  const replayFrame = replay.frame;
  const chartNow = replaying ? replayFrame?.clock_ms || 0 : now;
  const chartBars = replaying ? replayFrame?.bars || NO_BARS : availableBars;
  const liveAnalysis = useChartAnalysis(tile.instrument, tile.timeframe, effectiveAnalysis, { paused: historyOnly });
  const analysis = replaying ? { ...liveAnalysis, data: replay.analysisPending ? null : replayFrame?.analysis,
    loading: replay.loading && (!replayFrame || replay.analysisPending),
    ledger: { loading: replay.loading && (!replayFrame || replay.analysisPending), data: replay.analysisPending ? null : replayFrame?.ledger } }
    : liveAnalysis;
  const selected = historyWindow?.instrument || data.instrument || tile.instrument;
  const ctsSupported = Boolean(ctsSymbol(selected, tile.timeframe));
  const showCtsVwap = ctsSupported && tile.showCtsVwap === true;
  // In a date-jump view the surrounding history can extend past the chosen
  // candle. Restrict reversal analysis to the chosen completed candle.
  const reversalBars = useMemo(() => viewingHistory ? historyWindow?.candle
    ? chartBars.filter(bar => bar.time <= historyWindow.candle.time) : NO_BARS : chartBars,
    [viewingHistory, historyWindow, chartBars]);
  const reversalNow = viewingHistory ? Math.min(now, ((historyWindow?.candle?.time ?? 0) + (REVERSAL_DURATIONS[tile.timeframe] || 0)) * 1000) : now;
  const reversalModel = useReversalZones({instrument:selected,timeframe:tile.timeframe,bars:reversalBars,
    configs:tile.configs,now:reversalNow,replay,hours:data.sessionHours,
    historyOnly:historyOnly || pair?.historyOnly || pair?.replaying});
  const target = s5Subject(selected, contract, tile.timeframe);
  const s5 = useS5Observations(target, chartBars, now, replay, historyWindow?.candle);
  const astra = useAstraOverlay(target, chartBars, now, replay, historyWindow?.candle, pair);
  const live = useLiveOverlay(target, chartBars, now, replay, historyWindow?.candle, pair, s5.receipts);
  const testScope = replay.mode === 'live' && !historyWindow && !pair?.hidden && !pair?.replaying && !pair?.historyOnly &&
    (!paired || !target?.option || optionId(pair.option) === optionId(selected));
  const tests = useTestCalls(testScope ? target : null, chartBars, now);
  const liveCard = liveModel(live.detail, target?.option, live.updates?.get(live.detail?.id), live.error);
  const replayCard = replayModel(astra, target?.option);
  const inspectReplay = astra.hovered != null || (live.hovered == null && live.selected == null);
  // Paired Live owns the canvas even before its first response. A missing
  // or filtered receipt cannot fall through to the independent S5 reader.
  const independent = paired && live.enabled ? [] :
    s5.signals?.filter(row => !live.signals.some(l => l.event.id === row.event.id));
  const selectS5 = s5.select;
  const showS5 = pair?.panel === 'signals' ? null : pair?.onShowSignals;
  const inspectS5 = useCallback(id => {
    selectS5(id);
    if (id) showS5?.();
  }, [selectS5, showS5]);
  const historySubject = premiumContract(selected, tile.timeframe);
  const basePremiumSubject = viewingHistory ? null : historySubject;
  const flowStudy = selected.kind === 'index' || analysisSettings.premiumStudy === 'flow';
  const premiumEnabled = !!basePremiumSubject && (selected.kind === 'index' ? analysisSettings.premiumFlowSignals : analysisSettings.premiumSignals);
  const strictChop = premiumEnabled && flowStudy && analysisSettings.premiumStrictChop;
  const premiumSubject = basePremiumSubject && { ...basePremiumSubject, ...(flowStudy ? { study: 'flow' } : {}), ...(strictChop ? { strict_chop: true } : {}) };
  const premium = usePremiumSignals(premiumSubject, premiumEnabled, replaying, chartNow);
  const hasStrategyResults = !viewingHistory && selected.kind === 'index' && analysisSettings.strategyIds.length > 0;
  const returnLatest = () => {
    replay.exit();
    setNavigation(null);
  };
  const goToCandle = async (at, action, { signal }) => {
    let response;
    try {
      response = await chartApi.around(tile.instrument.instrument_key, tile.timeframe, at, { signal });
    } catch (error) {
      const detail = error?.response?.data?.detail;
      throw new Error(typeof detail === 'string' ? detail : 'Could not load this candle. Try again.');
    }
    if (signal.aborted || currentNavigation.current !== navigationKey) return;
    const actual = instrumentIdentity(response?.instrument);
    const matches = actual && contract && actual.instrument_key === contract.instrument_key && actual.kind === contract.kind &&
      ['expiry', 'strike', 'option_type'].every(field => contract[field] == null || contract[field] === actual[field]);
    const bars = normalizeBars(response?.bars);
    const candle = bars.find(bar => bar.time === response?.candle_time);
    if (!matches || response.timeframe !== tile.timeframe || !candle) {
      throw new Error('History did not return the requested candle.');
    }
    if (action === 'replay') {
      if (response.replay_available !== true || !replay.startAt(candle.time, bars)) {
        throw new Error(response.replay_reason || 'Choose a completed 1m or 5m candle for replay.');
      }
    } else replay.exit();
    setNavigation({ key: navigationKey, instrument: response.instrument, candle, bars,
      volumeAvailable: response.volume_available === true });
  };
  const [journalOpen, setJournalOpen] = useState(false);
  const [planId, setPlanId] = useState(null);
  const [journalSetup, setJournalSetup] = useState('');
  const [historyKey, setHistoryKey] = useState(null);
  const symbol = journalSymbol(selected, tile.timeframe);
  // The paired option is verified by the workspace. Never project index
  // prices or activate index alerts on a premium chart.
  const journalContract = paired && selected.kind === 'option' && !historyOnly && !picking && pair.option &&
    optionId(pair.option) === optionId(selected) && optionId(pair.option) === optionId(tile.instrument) ? pair.option : null;
  const journalIndex = symbol || (journalContract && journalSymbol({ kind: 'index', instrument_key: journalContract.underlying_key }, tile.timeframe));
  const showJournal = journalOpen && !!journalIndex && !viewingHistory;
  const canShowResearchStatus = !historyOnly && !!symbol && !showJournal;
  const journal = useOptionSignalJournal(historyOnly || (paired && !showJournal) || (journalContract && (!active || !pair.research))
    ? null : journalIndex, showJournal && !historyOnly && !journalContract, !!journalContract);
  const sessionDay = journalDay(now) || journal.snapshot?.current_session;
  const sessionKey = journalIndex + '/' + sessionDay;
  const history = showJournal && historyKey === sessionKey;
  const overlaySetup = showJournal ? journalSetup : '';
  const view = useMemo(() => {
    const plans = journalContract ? journal.items.filter(plan => plan.symbol === journalIndex &&
      plan.contract?.instrument_key === journalContract.instrument_key && plan.contract.expiry === journalContract.expiry &&
      plan.contract.strike === journalContract.strike && plan.contract.side === journalContract.option_type &&
      plan.side === journalContract.option_type) : journal.items;
    return journalView(journalIndex, plans, overlaySetup, planId, { day: sessionDay, history });
  }, [journalIndex, journalContract, journal.items, overlaySetup, planId, sessionDay, history]);
  const selectChartPlan = useCallback(id => {
    if (!showJournal) {
      setHistoryKey(null);
      setJournalSetup('');
      setJournalOpen(true);
    }
    setPlanId(id);
  }, [showJournal]);
  const [replayPlanId, setReplayPlanId] = useState(null);
  const selectReplayPlan = useCallback(id => {
    setReplayPlanId(id);
    setJournalOpen(true);
  }, []);
  const replayPlans = replayFrame?.option_signals;
  const replayPlan = replayPlans?.find(plan => plan.id === replayPlanId);
  const identity = `${JSON.stringify(instrumentIdentity(selected))}|${tile.timeframe}`;
  const { instrument: dataInstrument, snapshot, bars, positions: dataPositions, positionsAt, positionWarnings, positionError } = data;
  const inspecting = historyOnly || (paired && picking);
  const shortcuts = active && !historyOnly && replay.mode === 'live' && !trading.busy && !trading.pending &&
    !pair?.historyOnly && !pair?.hidden && pair?.panel !== 'trade';
  const s5Evidence = paired && !inspecting ? s5.receipts : undefined;
  const activePayload = useMemo(() => ({ instrument: dataInstrument, snapshot, bars, positions: dataPositions,
    positionsAt, positionWarnings, positionError, historyOnly: inspecting, replaying, error: data.error, s5Evidence }),
  [dataInstrument, snapshot, bars, dataPositions, positionsAt, positionWarnings, positionError, inspecting, replaying, data.error, s5Evidence]);
  useLayoutEffect(() => {
    if (paired || active) onData(index, tile.instrument.instrument_key, tile.timeframe, activePayload);
  }, [paired, active, index, tile.instrument.instrument_key, tile.timeframe, activePayload, onData]);
  const positions = useMemo(() => matchingPositions(data.positions, selected, origin), [data.positions, selected, origin]);
  const freshness = streamFreshness(data.snapshot, data.transport, data.snapshotAt, now);
  const quote = sessionQuote(data.snapshot, selected.instrument_key, data.bars[data.bars.length - 1], now);
  const headerPrice = replaying ? chartBars.at(-1)?.close ?? null : historyWindow?.candle.close ?? quote.price;
  const sameInstrument = tile.instrument.instrument_key === selected?.instrument_key;
  const canShowFlow = sameInstrument && historySubject && !historyOnly && !picking && pressureSymbol(selected) &&
    ['expiry', 'strike', 'option_type'].every(key => contract?.[key] == null || contract[key] === selected[key]);
  const orderFlowOn = !!canShowFlow && analysisSettings.paperOrderFlow;
  const showOptionHint = !premiumEnabled && selected.kind === 'option' && !historyOnly && analysisSettings.strategyIds.length > 0;
  const hasChartDetails = hasStrategyResults || premiumEnabled || orderFlowOn || showOptionHint;
  const orderFlow = useOrderFlow(selected, orderFlowOn, chartNow);
  const tileRuntime = useRef(null);
  const attachRuntime = useCallback(value => {
    tileRuntime.current = value;
    onRuntime?.(value);
  }, [onRuntime]);
  const visiblePremium = sameInstrument && premiumEnabled ? premium.signals : null;
  const displayedSignals = useMemo(() => orderFlow.signals.length
    ? [...(visiblePremium || NO_BARS), ...orderFlow.signals] : visiblePremium, [visiblePremium, orderFlow.signals]);
  const patternData = sameInstrument && !analysis.stale ? analysis.data : null;
  const structure = patternData?.live_structure;
  const patternLabel = structure?.triangle_break
    ? `Triangle break ${structure.triangle_break.kind === 'triangle_up' ? '↑' : '↓'} at ${priceText(structure.triangle_break.price)}`
    : structure?.pattern?.kind === 'converging_triangle'
      ? `Triangle · ${priceText(structure.pattern.lower)}–${priceText(structure.pattern.upper)}`
      : structure?.lines?.length || structure?.event ? 'Structure' : 'Awaiting pivots';
  const livePlan = !journalContract && (!paired || showJournal) && !historyOnly && sameInstrument && !(showJournal && history)
    ? liveBuyPlan(journal, symbol, now, showJournal ? view.setup : "") : null;
  const projection = livePlan || (!journalContract && !historyOnly && sameInstrument && showJournal && reviewedBuyPlan(view.selected, planId, symbol));
  const liveSpot = !historyOnly && freshness.tone === "success" && data.snapshot?.instrument_key === selected.instrument_key
    ? data.snapshot?.tick?.last_price : null;
  const warnings = [...new Set([...(data.warnings || []), ...(data.snapshot?.warnings || [])].filter(Boolean))];
  const instrumentDescription = `${selected.name} · ${readable(selected.kind)}${selected.expiry ? ` · ${selected.expiry}` : ''}`;
  const refreshControl = !historyOnly && <button type="button" aria-label="Refresh chart history and positions"
    disabled={data.loading || data.refreshing} onClick={data.refresh}>
    <RefreshCw size={14} className={data.refreshing ? 'chart-spin' : ''} />Refresh chart history
  </button>;
  const backgroundControl = <label className="chart-tile-background">
    <span>Background</span>
    <select aria-label={`Chart ${index + 1} background`} value={tile.chartBackground ?? ''}
      onChange={event => onChange({ chartBackground: event.target.value || undefined })}>
      <option value="">Workspace</option>
      {Object.entries(CHART_BACKGROUNDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select>
  </label>;
  const patternStatus = livePatterns && !viewingHistory && <small className="chart-pattern-status" title={patternData?.prediction?.reason}>
    {analysis.stale ? 'Analysis stale' : structure?.as_of
      ? `${patternLabel} · ${timeText(structure.as_of + (tile.timeframe === '5m' ? 300 : 60))} IST`
      : 'Waiting for closed candles'}
    {structure && patternData.prediction?.status === 'waiting' && ' · Forecast waiting'}
    {structure && patternData.prediction?.status === 'unavailable' && ' · Forecast unavailable'}
  </small>;
  const overlays = analysisOpen && <ChartAnalysisPanel settings={analysisSettings} onChange={value => onChange({ analysis: value })} analysis={analysis} now={chartNow} replaying={replaying} option={selected.kind === 'option'} />;
  const signals = showJournal && (replaying ? <ReplayOptionSignals plans={replayPlans} loading={replay.loading}
    selected={replayPlan} onSelect={selectReplayPlan} /> : <OptionSignalJournal symbol={journalIndex} contract={journalContract} journal={journal} view={view} selected={view.selected}
    onScope={past => { setHistoryKey(past ? sessionKey : null); setPlanId(null); }}
    onSelect={setPlanId} onSetup={setJournalSetup} now={now} />);
  const expandedResearch = showJournal ? 'signals' : analysisOpen ? 'overlays' : null;
  const signalDisplay = patternTimeframe && <div className="chart-signal-box-controls" role="group" aria-label="Strategy research signal display">
    <label><input type="checkbox" checked={analysisSettings.showSignalBoxes}
      onChange={event => onChange({ analysis: { ...analysisSettings, showSignalBoxes: event.target.checked } })} />Show signal text boxes</label>
    {analysisSettings.showSignalBoxes && <label className="chart-signal-box-transparency">
      <span>Signal box transparency</span>
      <input type="range" min="0" max="100" step="1" value={analysisSettings.signalBoxTransparency}
        aria-label="Signal box transparency" aria-valuetext={analysisSettings.signalBoxTransparency + "%"}
        onChange={event => onChange({ analysis: { ...analysisSettings, signalBoxTransparency: event.target.valueAsNumber } })} />
      <span aria-hidden="true">{analysisSettings.signalBoxTransparency}%</span>
    </label>}
  </div>;
  return <section ref={tileRef} className={`chart-workspace chart-tile${active ? ' chart-tile-active' : ''}${expanded && !paired ? ' chart-tile-fullscreen' : ''}`}
    onPointerDownCapture={onActivate} onFocusCapture={onActivate} aria-label={`Chart ${index + 1}: ${selected.symbol}`} data-testid={`chart-tile-${index}`}>
    {shortcuts && <ChartShortcuts tileRef={tileRef} onExpand={onToggleExpanded} onIndicators={toggleIndicators}
        indicatorsOpen={indicatorsOpen} label={paired ? 'Search index or paired option' : `Search · Chart ${index + 1}`}
        onSelect={paired ? pair.onSearchSelect : instrument => onChange({ instrument })} />}
    {pair?.footer && createPortal(<PairedSignalBar layer={live} option={pair.option}
      now={now} historyOnly={pair.historyOnly || inspecting} replaying={pair.replaying || replaying}
      onOpenChain={pair.onOpenChain} onShowSignals={pair.onShowSignals} />, pair.footer)}
    <div className={`chart-tile-header${compactHeader ? ' chart-tile-header-compact' : ''}`}>
      <div className="chart-instrument-header">
        <div className="chart-instrument-title" title={instrumentDescription}>
          <span className="chart-instrument-badge">{paired ? (index ? 'OPTION' : 'INDEX') : selected.exchange}</span><div><h2>{paired ? (index ? `${tile.instrument.strike} ${tile.instrument.option_type} · ${tile.instrument.expiry}` : tile.instrument.name) : selected.symbol}</h2><p>{instrumentDescription}</p></div>
        </div>
        <div className="chart-instrument-price"><strong>{headerPrice === null ? '—' : priceText(headerPrice)}</strong>{!historyOnly && (!paired || quote.change != null) && <span aria-label="Session change" title={quote.title} className={quote.change > 0 ? 'chart-positive' : quote.change < 0 ? 'chart-negative' : ''}>{quote.text}</span>}</div>
        {paired && !historyOnly && warnings.length > 0 && <button type="button" ref={warningButton}
          className="pair-notices" aria-expanded={!warningsHidden} aria-label={warningsHidden ? "Show data warnings" : "Collapse data warnings"}
          title={warnings.join(" · ")} onClick={toggleWarnings}><TriangleAlert size={13}/>Data note</button>}
        {historyOnly ? <div className="chart-status chart-replay-badge">{replaying ? 'Bar replay' : 'Historical view'}</div>
          : <div className={`chart-status ${freshness.tone}`} title={paired ? `History source · ${readable(data.source)}` : undefined}><i />{freshness.label}{freshness.age != null && <small>· {Math.floor(freshness.age / 1000)}s</small>}</div>}
      </div>
      {slot(pair?.toolbar, <div className="chart-timeframe-bar">
        {!paired && <div className="chart-timeframes" role="group" aria-label={`Chart ${index + 1} timeframe`}>{TIMEFRAMES.map(value => <button type="button" key={value}
          aria-pressed={tile.timeframe === value} className={tile.timeframe === value ? 'active' : ''} onClick={() => onChange({ timeframe: value })}>{value}</button>)}</div>}
        <div className="chart-data-actions chart-tile-actions">
          {(!paired || !inspecting) && <button type="button" className="chart-fullscreen-tile" onClick={onToggleExpanded}
            aria-label={expanded ? `Restore chart ${index + 1} to layout` : `Full screen chart ${index + 1}`}
            aria-pressed={expanded} aria-keyshortcuts={shortcuts ? 'F' : undefined}
            title={expanded ? 'Restore chart to layout (Esc)' : shortcuts ? 'Expand this chart (F) · Shortcuts (?)' : 'Expand this chart to fill the window'}>
            {expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
          </button>}
          {!replaying && <button type="button" className="chart-tools-toggle" aria-label="Drawing tools" aria-expanded={toolsVisible}
            title={toolsVisible ? 'Hide drawing tools' : 'Show drawing tools'}
            onClick={() => onChange({ drawingToolsVisible: !toolsVisible })}>Tools</button>}
          <button type="button" className={indicatorsOpen ? 'active' : ''} aria-expanded={indicatorsOpen}
            aria-keyshortcuts={shortcuts ? '/' : undefined} title={shortcuts ? 'Indicators (/) · Shortcuts (?)' : undefined} onClick={toggleIndicators}>
            <SlidersHorizontal size={14} />Indicators <span className="chart-count">{tile.configs.filter(row => row.enabled).length + Number(showCtsVwap)}</span>
          </button>
          {patternTimeframe && replay.mode === 'live' && <BarReplayControls replay={replay} />}
        </div>
      </div>)}
      {slot(pair?.research, <ChartControlBar tests={tests} expandedResearch={paired && expandedResearch}
        studies={[target && s5.enabled && 'S5 current expiry', premiumEnabled && (flowStudy ? 'Flow v2' : 'Premium pullback'),
          orderFlowOn && 'Order flow', livePatterns && 'Patterns'].filter(Boolean)}
        research={<>
          <button type="button" aria-expanded={analysisOpen} aria-controls={paired && analysisOpen ? detailsId + 'overlays' : undefined}
            onClick={() => { if (paired) setJournalOpen(false); setAnalysisOpen(value => !value); }}>Overlays &amp; forecast</button>
          {journalIndex && !viewingHistory && <button type="button" aria-expanded={showJournal} aria-controls={paired && showJournal ? detailsId + 'signals' : undefined}
            onClick={() => { if (paired) setAnalysisOpen(false); setJournalOpen(value => !value); }}>Option signals</button>}
          {paired && expandedResearch && <div className="chart-research-body" id={detailsId + expandedResearch}>
            {signals || overlays}
          </div>}
          {patternTimeframe && <label className="chart-pattern-switch"
            title={replaying ? "Draw confirmed levels and the replay forecast" : "Draw confirmed levels and log the next-close forecast on this chart"}>
            <input type="checkbox" role="switch" aria-label="Live pattern analysis" checked={livePatterns}
              onChange={event => onChange({ analysis: { ...analysisSettings, livePatterns: event.target.checked } })} />
            <span aria-hidden="true" className="chart-switch-track" />{compactHeader ? 'Patterns' : 'Live pattern analysis'}
          </label>}
          {patternStatus}
          {(target || premiumSubject || canShowFlow || (historySubject && !replaying && !picking)) &&
            <div className="chart-independent-studies" role="group" aria-label="Independent studies">
              <span title="Separate from ASTRA strategy selection and voting">Independent studies</span>
              {target && <label className="chart-pattern-switch" title="Observed signals for the nearest listed expiry on the selected session">
                <input type="checkbox" role="switch" aria-label="S5 current expiry observations" checked={s5.enabled}
                  onChange={event => s5.toggle(event.target.checked)} />
                <span aria-hidden="true" className="chart-switch-track" />S5 current expiry
              </label>}
              {premiumSubject && <label className="chart-pattern-switch"
                title={selected.kind === 'index' ? 'Ranks CE/PE options for paper research only. Flow v2 is unproven and requires forward observation.' : 'Paper research only. Flow study is unproven and requires forward observation.'}>
                <input type="checkbox" role="switch" aria-label={selected.kind === 'index' ? 'Premium signals · Flow v2' : 'Premium signals'} checked={premiumEnabled}
                  onChange={event => onChange({ analysis: { ...analysisSettings, [selected.kind === 'index' ? 'premiumFlowSignals' : 'premiumSignals']: event.target.checked } })} />
                <span aria-hidden="true" className="chart-switch-track" />{selected.kind === 'index' ? 'Premium signals · Flow v2' : 'Premium signals'}
              </label>}
              {premiumEnabled && selected.kind === 'option' && <label>Study <select aria-label="Premium signal study" value={analysisSettings.premiumStudy}
                onChange={event => onChange({ analysis: { ...analysisSettings, premiumStudy: event.target.value } })}>
                <option value="pullback">Afternoon pullback</option><option value="flow">Flow v2 · unproven research</option>
              </select></label>}
              {premiumEnabled && flowStudy && <label className="chart-pattern-switch"
                title="Require sustained index movement in the trade direction over the last 20 minutes. This can also skip winning trades.">
                <input type="checkbox" role="switch" aria-label="Strict sideways filter" checked={analysisSettings.premiumStrictChop}
                  onChange={event => onChange({ analysis: { ...analysisSettings, premiumStrictChop: event.target.checked } })} />
                <span aria-hidden="true" className="chart-switch-track" />Strict sideways filter
              </label>}
              {canShowFlow && <label className="chart-pattern-switch"
                title="Paper comparison only. Watch the current ATM call and put. This switch controls display only.">
                <input type="checkbox" role="switch" aria-label="Order flow · Paper" checked={orderFlowOn}
                  onChange={event => onChange({ analysis: { ...analysisSettings, paperOrderFlow: event.target.checked } })} />
                <span aria-hidden="true" className="chart-switch-track" />Order flow · Paper
              </label>}
              {historySubject && !replaying && !picking && <FlowHistory key={navigationKey}
                subject={historySubject} initialDay={viewingHistory ? journalDay(historyWindow.candle.time * 1000) : null}
                strict={analysisSettings.premiumStrictChop} background={chartBackground} settings={analysisSettings} />}
            </div>}
        </>}
        display={<>
          {backgroundControl}{signalDisplay}
          {!paired && compactHeader && canShowResearchStatus && <label className="chart-research-status-control">
            <input type="checkbox" checked={showResearchStatus} onChange={event => setShowResearchStatus(event.target.checked)} />
            Show research status
          </label>}
          {refreshControl}
          {!historyOnly && <div className="chart-history-status">
            {(data.hasMore || data.loadingOlder) &&
              <button type="button" onClick={data.loadOlder} disabled={data.loadingOlder || data.loading}>
                <ChevronLeft size={14} />{data.loadingOlder ? 'Loading…' : 'Load earlier'}
              </button>}
            <span>{data.bars.length.toLocaleString('en-IN')} candles · {readable(data.source)}{data.sessionHours && ` · ${data.sessionHours.open}–${data.sessionHours.close} IST`}{data.receivedAt ? ` · Reconciled ${timeText(data.receivedAt / 1000)} IST` : ''}</span>
            <span className="chart-provisional">Tick candles provisional · REST reconciliation every 60s</span>
          </div>}
        </>}>
        {target && <label className="chart-pattern-switch" title="Observe recorded signals on exact decision candles">
          <input type="checkbox" role="switch" aria-label="ASTRA Live" checked={live.enabled}
            onChange={event => live.toggle(event.target.checked)} />
          <span aria-hidden="true" className="chart-switch-track" />ASTRA Live
        </label>}
        {!paired && target && <AstraSessionStrategies compact />}
        {target && <label className="chart-pattern-switch" title="Show the saved ASTRA simulation on matching candles">
          <input type="checkbox" role="switch" aria-label="ASTRA Replay" checked={astra.enabled}
            onChange={event => astra.toggle(event.target.checked)} />
          <span aria-hidden="true" className="chart-switch-track" />ASTRA Replay
        </label>}
        {!paired && !historyOnly && warningsHidden && warnings.length > 0 && <button type="button" className="chart-show-warnings" ref={warningButton} onClick={toggleWarnings}>
          <TriangleAlert size={13} />Show warnings
        </button>}
      </ChartControlBar>)}
    </div>
    {slot(pair?.indicators, (paired || settings) && <IndicatorSettings configs={tile.configs}
      showCtsVwap={showCtsVwap} onCtsVwap={ctsSupported ? enabled => onChange({ showCtsVwap: enabled || undefined }) : null}
      setConfigs={value => onChange({ configs: typeof value === 'function' ? value(tile.configs) : value })} volumeAvailable={data.volumeAvailable} timeframe={tile.timeframe} onClose={() => paired ? pair.toggle('indicators') : setSettings(false)} />)}
    {slot(pair?.research, <>
    {!paired && overlays}
    {premiumEnabled && <div className="chart-premium-status" role="status">
      <strong>{replaying ? 'Replay research' : 'Paper research'} · {flowStudy ? 'Flow v2 · unproven' : 'Afternoon pullback'}{premiumSubject.option_type ? ` · ${premiumSubject.option_type}` : ''}{strictChop ? ' · Strict sideways filter' : ''}</strong>
      <span>{premium.message}</span>
      {replaying && premium.signals?.map(row => premium.replaySeries?.[row.id] &&
        <PremiumReplay key={row.id} row={row} series={premium.replaySeries[row.id]} clock={chartNow}
          pause={replay.pause} background={chartBackground} settings={analysisSettings} />)}
    </div>}
    {orderFlowOn && <FlowStatus key={'paper-status|' + identity} view={orderFlow.view} loading={orderFlow.loading}
      onFocus={ms => tileRuntime.current?.focusPaperFill(ms)} />}
    {canShowResearchStatus && (!compactHeader || showResearchStatus) && <CompactResearchState journal={journal} symbol={symbol} now={now} />}
    {!paired && signals}
    {!analysisOpen && analysis.error && <div className="chart-inline-warning" role="status">{analysis.error}</div>}
    {target && s5.enabled && <S5Status layer={s5} />}
    </>)}
    {!historyOnly && data.error && <div className="chart-inline-warning" role="status">{data.error}</div>}
    {!historyOnly && !warningsHidden && warnings.length > 0 && <div className="chart-inline-warning chart-warning-banner">
      <span role="status">{warnings.join(' · ')}</span>
      <button type="button" className="chart-hide-warnings" ref={paired ? undefined : warningButton} aria-label="Hide warnings" title="Hide warnings" onClick={toggleWarnings}>
        <X size={15} />
      </button>
    </div>}
    {target && live.enabled && <AstraSignalDock dockHost={pair?.inspector} statusHost={statusHost} Status={AstraLiveStatus} layer={live}
      model={liveCard} visible={!inspectReplay && !pair?.hidden} />}
    {target && astra.enabled && <AstraSignalDock dockHost={pair?.inspector} statusHost={statusHost} Status={AstraStatus} layer={astra}
      model={replayCard} visible={inspectReplay && !pair?.hidden} replay />}
    <ReversalZoneSummary model={reversalModel} />
    <ChartCanvas paired={paired} showCtsVwap={showCtsVwap} reversalModel={reversalModel} chartBackground={chartBackground} showDrawingTools={toolsVisible && !picking && !replaying} showFullscreenControl={false}
      key={identity + (replaying ? '|replay' : viewingHistory ? '|history' : '')} instrument={selected} timeframe={tile.timeframe} bars={chartBars}
      configs={tile.configs} volumeAvailable={replaying ? replayFrame?.volume_available : historyWindow?.volumeAvailable ?? data.volumeAvailable}
      replaying={replaying} onReplayPick={picking ? replay.pick : undefined}
      replayControls={patternTimeframe && replay.mode !== 'live' && <BarReplayControls replay={{ ...replay, exit: returnLatest }} />}
      detailsControl={!paired && compactHeader && hasChartDetails && <button type="button"
        aria-expanded={detailsExpanded} aria-controls={detailsId} onClick={() => setDetailsExpanded(open => !open)}>
        {detailsExpanded ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}Chart Signals
      </button>}
      onDateJump={goToCandle} onOpenDateJump={replay.pause} historyCandle={viewingHistory ? historyWindow.candle : null}
      onReturnLatest={viewingHistory ? returnLatest : undefined}
      positions={!historyOnly && tradePane && showPositions ? positions : []}
      tradingRows={!historyOnly && tradePane ? tradingRows.filter(row => row.instrument_key === selected.instrument_key && row.mode === trading.mode) : []}
      onOrderChange={!historyOnly && tradePane ? trading.requestChange : undefined} tradingDisabled={trading.stale || trading.busy}
      analysisData={analysis.data} analysisSettings={effectiveAnalysis} patternData={livePatterns ? patternData : null}
      strategyLedger={sameInstrument ? analysis.ledger : null}
      premiumSignals={displayedSignals}
      s5Signals={independent} onSelectS5={paired ? inspectS5 : s5.select}
      liveSignals={live.signals} onSelectLive={live.select} onHoverLive={live.hover}
      testCalls={tests} testDetails={tests?.detail && <TestCallDetails layer={tests} />}
      liveLatency={paired && !pair.hidden && !pair.historyOnly && !pair.replaying && replay.mode === "live" &&
        !historyWindow && live.enabled && !live.historical && target && live.session ? {
          source: "chart", symbol: target.symbol, session: live.session, pane: target.option ? "option" : "index",
          contract: target.option ? target.instrument_key + "|" + target.expiry : "", timeframe: target.timeframe,
        } : null}
      liveLifecycle={!paired || live.detail || pair.panel === 'signals' ? live.lifecycle : null} guideModel={inspectReplay ? replayCard : liveCard}
      astraSignals={astra.signals} onSelectAstra={astra.select} astraSynthetic={astra.synthetic}
      onHoverAstra={astra.hover} astraLifecycle={astra.lifecycle}
      strategyTick={liveSpot != null ? data.snapshot.tick : null}
      journalPlans={(!paired || showJournal) && sameInstrument && symbol && !viewingHistory ? (replaying ? replayPlans : picking ? null : view.plans) : null} journalDetailsOpen={showJournal && !journalContract}
      selectedPlan={showJournal && !journalContract ? (replaying ? replayPlan : view.selected) : null} onSelectPlan={journalContract ? undefined : replaying ? selectReplayPlan : selectChartPlan}
      projectionPlan={projection} projectionSpot={liveSpot}
      positionsAt={data.positionsAt} now={chartNow} loading={replaying ? !replayFrame && replay.loading : !viewingHistory && data.loading}
      loadingOlder={!historyOnly && data.loadingOlder} hasMore={!historyOnly && data.hasMore} loadOlder={data.loadOlder}
      error={replaying ? replay.error : viewingHistory ? '' : data.error} onRuntime={historyOnly ? undefined : attachRuntime} onCrosshair={historyOnly ? undefined : onCrosshair} />
    {slot(pair?.research, hasChartDetails && <div id={detailsId} className="chart-details" hidden={!paired && compactHeader && !detailsExpanded}>
      {paired && <h3>Chart Signals</h3>}
      {orderFlowOn && <FlowComparison view={orderFlow.view} instrument={selected} />}
      {premiumEnabled && <PremiumResults signals={sameInstrument ? premium.signals : null} message={premium.message}
        instrument={selected} flow={flowStudy} replaying={replaying} strict={strictChop} />}
      {showOptionHint &&
        <p className="premium-option-hint">Saved strategies use index points. {historySubject
          ? 'Open Research to turn on Premium signals for this option or view Flow history.'
          : 'Choose a 1m or 5m NIFTY or SENSEX option for premium signals.'}</p>}
      {hasStrategyResults && <StrategyResultsPane ledger={analysis.ledger}
        catalog={analysis.catalog} enabled={analysis.strategyIds.length > 0} replaying={replaying} />}
    </div>)}
  </section>;
}
