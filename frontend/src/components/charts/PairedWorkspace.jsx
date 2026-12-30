import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeftRight, CandlestickChart, ChevronDown, Columns2, Link2, ListTree, X } from "lucide-react";
import { useTheme } from "../../lib/theme";
import { markChartOrders } from "../../lib/chartOrderMarks";
import { optionId, PAIR_INDICES, sessionDate, validPin } from "../../lib/pairedContract";
import { readPair, savePair } from "../../lib/pairedLayout";
import { pairedTimeline } from "../../lib/pairedTimeline";
import ChartTile from "./ChartTile";
import AstraSessionStrategies from "./AstraSessionStrategies";
import { chartKeyAvailable } from "./ChartShortcuts";
import ChartOptionChain from "./ChartOptionChain";
import ChartWatchlist from "./ChartWatchlist";
import InstrumentSearch from "./InstrumentSearch";
import ChartPositions from "./ChartPositions";
import ChartTrading from "./ChartTrading";
import useChartTrading from "./useChartTrading";
import { matchingPositions, sessionQuote, TIMEFRAMES } from "./chartPresentation";
import "./pairedWorkspace.css";

const SHORTCUTS = ["1m", "5m"];
const PANELS = { symbols: "Watchlist & search", signals: "Signals & research", indicators: "Indicators", trade: "Trade" };

export default function PairedWorkspace({ onClassic }) {
  const terminal = useRef(null);
  const { systemTheme } = useTheme();
  const [initial] = useState(readPair);
  const [state, setState] = useState(initial.state);
  const [warning, setWarning] = useState(initial.warning);
  const [selectionError, setSelectionError] = useState("");
  const [now, setNow] = useState(Date.now);
  const [reports, setReports] = useState([]);
  const [focused, setFocused] = useState(0);
  const [expanded, setExpanded] = useState(null);
  const [chain, setChain] = useState(null);
  const [markets, setMarkets] = useState(false);
  const [panel, setPanel] = useState(null);
  const [toolbar, setToolbar] = useState(null);
  const [footer, setFooter] = useState(null);
  const [inspector, setInspector] = useState(null);
  const [inspection, setInspection] = useState(null);
  const [research, setResearch] = useState(null);
  const [indicators, setIndicators] = useState(null);
  const [timeline] = useState(pairedTimeline);
  const [liveChoice, setLiveChoice] = useState(null);
  const [replayChoice, setReplayChoice] = useState(false);
  const [origin, setOrigin] = useState("all");
  const [showPositions, setShowPositions] = useState(true);

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!initial.warning && state !== initial.state) setWarning(savePair(state));
  }, [state, initial]);

  const { symbol, pairs } = state;
  const tiles = pairs[symbol];
  const { instrument: index, timeframe } = tiles[0];
  const pin = tiles[1].instrument;
  const expired = !!pin && pin.expiry < sessionDate(now);
  const option = expired ? null : pin;
  const receive = useCallback((pane, key, period, data) => {
    setReports(previous => {
      if (previous[pane]?.data === data) return previous;
      const next = previous.slice();
      next[pane] = { key, period, data };
      return next;
    });
  }, []);
  const current = (pane, instrument) => instrument && reports[pane]?.key === instrument.instrument_key &&
    reports[pane].period === timeframe ? reports[pane].data : null;
  const spot = current(0, index);
  const premium = current(1, option);
  const historyPane = spot?.historyOnly ? 0 : premium?.historyOnly ? 1 : null;
  const historyOnly = historyPane !== null;
  const solo = historyPane ?? (expanded === 1 && !option ? null : expanded);
  const active = solo ?? (option ? focused : 0);
  const verified = option && !premium?.error && validPin(index, premium?.instrument) &&
    optionId(option) === optionId(premium.instrument) ? premium.instrument : null;
  const tradable = !historyOnly && !!verified;
  const trading = useChartTrading(tradable ? verified : null, { paired: true });
  const locked = trading.busy || !!trading.pending;
  const rows = tradable ? markChartOrders(trading.rows, premium.snapshot, trading.asOf, now, trading.stale) : [];
  const visiblePanel = trading.pending ? "trade" : historyOnly && ["trade", "symbols"].includes(panel) ? null : panel;
  const toggle = useCallback(name => setPanel(previous => previous === name ? null : name), []);
  const quote = tradable ? sessionQuote(premium.snapshot, verified.instrument_key, premium.bars?.at(-1), now) : null;

  const hasBoth = !!(spot?.bars?.length && premium?.bars?.length && verified && solo === null);
  useLayoutEffect(() => { timeline.sync(hasBoth); }, [timeline, hasBoth, timeframe, symbol, option]);
  useEffect(() => {
    if (historyOnly || !option) {
      setPanel(value => value === "trade" || (historyOnly && value === "symbols") ? null : value);
      setExpanded(value => !option && value === 1 ? null : value);
    }
  }, [historyOnly, option]);
  useEffect(() => {
    const escape = event => {
      if (event.key !== "Escape" || chain || locked || !chartKeyAvailable(event, terminal.current)) return;
      if (panel) setPanel(null);
      else if (!historyOnly) setExpanded(null);
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [chain, panel, locked, historyOnly]);

  const activate = pane => {
    if (solo !== null && solo !== pane) return;
    timeline.lead(pane);
    setFocused(pane);
  };
  const reset = () => {
    setInspection(null);
    setPanel(null);
    setSelectionError("");
    setExpanded(null);
    setReports([]);
  };
  const switchIndex = next => {
    if (next === symbol || historyOnly || locked) return;
    reset();
    timeline.lead(0);
    setFocused(0);
    setState(previous => ({ ...previous, symbol: next }));
  };
  const change = (pane, patch, target = symbol) => setState(previous => ({
    ...previous, symbol: target === symbol ? previous.symbol : target, pairs: { ...previous.pairs, [target]: previous.pairs[target].map((tile, i) =>
      pane === i || patch.timeframe ? { ...tile, ...patch } : tile) },
  }));
  const interval = value => {
    if (value === timeframe || historyOnly || locked) return;
    reset();
    change(0, { timeframe: value });
  };
  const openChain = () => {
    if (historyOnly || locked) return;
    setPanel(null);
    setChain(index);
  };
  const selectOption = (instrument, target = index) => {
    if (historyOnly || locked) return;
    if (!validPin(target, instrument) || instrument.expiry < sessionDate(Date.now())) {
      setSelectionError("The selected option is expired or does not match this index. Select a listed contract.");
      return;
    }
    setSelectionError("");
    setExpanded(null);
    if (target.symbol !== symbol || optionId(instrument) !== optionId(option)) {
      setInspection(null);
      setReports(previous => target.symbol === symbol ? [previous[0]] : []);
      // Commit the browsed index and its contract together, preserving the other pair.
      change(1, { instrument }, target.symbol);
    }
    setFocused(1);
    timeline.lead(0);
  };
  const routeInstrument = (instrument, chainOnly = false) => {
    if (historyOnly || locked) return;
    const underlying = PAIR_INDICES.find(item => item.instrument_key === instrument?.instrument_key ||
      validPin(item, instrument));
    if (!underlying) {
      setSelectionError("This instrument opens in Classic layout. The current pair is unchanged.");
      return;
    }
    if (underlying.symbol !== symbol && instrument.kind === "option" && !chainOnly) {
      setSelectionError("Select " + underlying.name + " first to pair this option. The current pair is unchanged.");
      return;
    }
    setSelectionError("");
    setPanel(null);
    if (chainOnly) setChain(underlying);
    else if (instrument.kind === "index") switchIndex(underlying.symbol);
    else selectOption(instrument);
  };
  const showSignals = useCallback(() => toggle("signals"), [toggle]);
  const focusName = active ? option?.strike + " " + option?.option_type : index.name;
  const optionName = option && symbol + " " + option.strike + " " + option.option_type + " · " + option.expiry;

  return <div ref={terminal} className="chart-terminal paired-terminal" data-testid="chart-terminal" data-markets={markets}>
    <div className="pair-command" aria-label="Paired chart controls" role="group">
      <div className="pair-group pair-symbols" role="group" aria-label="Underlying">
        {PAIR_INDICES.map(item => <button key={item.symbol} type="button" aria-pressed={symbol === item.symbol}
          disabled={historyOnly || locked} onClick={() => switchIndex(item.symbol)}>{item.name}</button>)}
      </div>
      <button type="button" className="pair-chain" disabled={historyOnly || locked} onClick={openChain}
        title={optionName || "Choose a listed expiry, strike and side"}><ListTree size={15}/>Option chain</button>
      <div className="pair-group pair-intervals" role="group" aria-label="Linked timeframe">
        <Link2 size={14} aria-hidden="true"/>
        {SHORTCUTS.map(value => <button type="button" key={value} aria-pressed={value === timeframe}
          disabled={historyOnly || locked} onClick={() => interval(value)}>{value}</button>)}
        <label className="pair-more"><select aria-label="Other linked timeframes" disabled={historyOnly || locked}
          value={SHORTCUTS.includes(timeframe) ? "" : timeframe} onChange={event => interval(event.target.value)}>
          <option value="" disabled>More</option>
          {TIMEFRAMES.filter(value => !SHORTCUTS.includes(value)).map(value => <option key={value}>{value}</option>)}
        </select><ChevronDown size={12}/></label>
      </div>
      <div ref={setToolbar} className="pair-tools" aria-label={"Chart tools for " + focusName} />
      <div className="pair-secondary">
        <button type="button" aria-expanded={visiblePanel === "symbols"} disabled={historyOnly || locked}
          title="Watchlist and instrument search" onClick={() => toggle("symbols")}>Watchlist</button>
        <button type="button" aria-pressed={markets} onClick={() => setMarkets(value => !value)}>Markets</button>
        <button type="button" onClick={onClassic} disabled={locked} title="Open saved layouts, watchlist and instrument search">
          <Columns2 size={14}/>Classic layout</button>
        <button type="button" className="pair-trade" aria-expanded={visiblePanel === "trade"} disabled={!tradable || locked}
          title={tradable ? "Trade " + optionName : "Select and verify an option in live view"}
          onClick={() => toggle("trade")}>Trade {trading.mode === "live" ? "· LIVE" : ""}{trading.instant ? " · Instant" : ""}</button>
      </div>
    </div>

    {(warning || selectionError || (option && premium && !verified && premium.instrument && !historyOnly)) &&
      <div className="chart-inline-warning" role="alert">{warning || selectionError ||
        "Option identity unavailable. Trading disabled until the pinned contract is verified."}</div>}

    <div className="pair-stage">
      <div className="pair-charts chart-layout-multi" data-solo={solo !== null}>
        {tiles.map((tile, pane) => {
          if (pane === 1 && !option) return <section key="picker" className="pair-empty" hidden={solo !== null} aria-label="Choose paired option">
            <div className="pair-placeholder-icon"><CandlestickChart size={24}/></div>
            <h2>{expired ? "Pinned option expired" : "Pair a " + symbol + " option"}</h2>
            <p>{expired ? pin.strike + " " + pin.option_type + " · " + pin.expiry : "Choose the expiry, strike and side to track beside the index."}</p>
            <button type="button" disabled={historyOnly || locked} onClick={openChain}><ArrowLeftRight size={15}/>Choose option</button>
          </section>;
          const hidden = solo !== null && solo !== pane;
          const background = tile.chartBackground;
          return <div key={pane === 0 ? symbol : optionId(option)} className="paired-pane" hidden={hidden}
            onWheelCapture={() => timeline.lead(pane)}>
            <ChartTile key={timeframe} tile={tile} index={pane} active={pane === active} now={now}
              chartBackground={background === "system" ? (systemTheme === "light" ? "white" : "default") : background || "default"}
              onChange={patch => change(pane, patch)} onActivate={event => {
                // The shared tools and receipt bar are portals. Their React events
                // bubble to the tile even though the user did not click its chart.
                if (event.currentTarget.contains(event.target)) activate(pane);
              }}
              expanded={expanded === pane} onToggleExpanded={() => setExpanded(value => value === pane ? null : pane)}
              onData={receive} onRuntime={runtime => timeline.attach(pane, runtime)}
              onCrosshair={time => timeline.crosshair(pane, time)} origin={origin} showPositions={showPositions}
              trading={trading} tradingRows={rows}
              pair={{ toolbar, footer: pane === (solo ?? 0) ? footer : null, inspector, research, indicators,
                pane, inspection, setInspection, panel: visiblePanel, toggle, hidden,
                peerS5: historyOnly ? null : (pane ? spot : premium)?.s5Evidence,
                option: verified, tradable, historyOnly, replaying: !!(spot?.replaying || premium?.replaying),
                onSearchSelect: routeInstrument, onOpenChain: openChain, onShowSignals: showSignals, liveChoice, setLiveChoice, replayChoice, setReplayChoice }} />
          </div>;
        })}
      </div>
      <div ref={setInspector} className="pair-inspector"/>
    </div>
    <div className="pair-edge" ref={setFooter}/>
    {visiblePanel && <section className="pair-panel" aria-label={PANELS[visiblePanel]}>
      <header><h2>{PANELS[visiblePanel]} <span>· {visiblePanel === "trade" ? optionName : focusName}</span></h2>
        <button type="button" aria-label="Close panel" disabled={locked} onClick={() => { setSelectionError(""); setPanel(null); }}><X size={16}/></button>
      </header>
      {visiblePanel === "symbols" && <div className="pair-symbol-panel">
        <div>
          <InstrumentSearch onSelect={item => routeInstrument(item)} label="Search for index or option"/>
          <p>Choose an index for the left pane or a listed {symbol} option for the right. Other instruments are available in Classic layout.</p>
        </div>
        <ChartWatchlist activeInstrument={active ? option : index} onSelect={item => routeInstrument(item)}
          onOptionChain={item => routeInstrument(item, true)}/>
      </div>}
      {visiblePanel === "signals" && <div className="pair-research" ref={setResearch}>
        <AstraSessionStrategies />
        {!SHORTCUTS.includes(timeframe) && <p>Choose 1m or 5m for ASTRA observations and strategy research.</p>}
      </div>}
      {visiblePanel === "indicators" && <div ref={setIndicators}/>}
      {visiblePanel === "trade" && tradable && <>
        <ChartTrading instrument={verified} lastPrice={quote.price} trading={{ ...trading, rows }} />
        <ChartPositions positions={matchingPositions(premium.positions, verified, origin)}
          positionsAt={premium.positionsAt} now={now} warnings={premium.positionWarnings || []}
          error={premium.positionError || ""} origin={origin} setOrigin={setOrigin}
          visible={showPositions} setVisible={setShowPositions}/>
      </>}
    </section>}
    {chain && !historyOnly && <ChartOptionChain instrument={chain} onIndexChange={setChain}
      onSelect={instrument => selectOption(instrument, chain)} onClose={() => setChain(null)}/>}
  </div>;
}
