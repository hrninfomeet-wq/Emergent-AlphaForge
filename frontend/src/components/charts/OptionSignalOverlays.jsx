import { useLayoutEffect } from "react";
import { createSeriesMarkers, LineStyle } from "lightweight-charts";
import { journalTime, validMs } from "../../lib/optionSignalJournal";
import { chartInk } from "./chartTheme";
import { buyPlan } from "./OptionBuyProjection";

// Both supported timeframes have bucket boundaries aligned to 09:15 IST.
export function journalVisuals(plans, selected, timeframe, bars, theme, showDetails = true, replaying = false) {
  const seconds = { "1m": 60, "5m": 300 }[timeframe], times = new Set(bars.map(bar => bar.time));
  const markers = [], levels = [], planIds = new Map();
  const bucket = ms => Math.floor(ms / (seconds * 1000)) * seconds;
  const anchor = ms => replaying && ms % (seconds * 1000) === 0 && times.has(bucket(ms - 1)) ? bucket(ms - 1) : bucket(ms);
  function add(plan, event, ms, label, color, shape = "circle", candleMs = ms) {
    if (!validMs(ms) || !validMs(candleMs) || !times.has(anchor(candleMs))) return;
    const id = `journal:${event}:${plan.id}`;
    planIds.set(id, plan.id);
    markers.push({ id, time: anchor(candleMs), position: shape === "arrowUp" ? "belowBar" : "aboveBar",
      shape, color: chartInk(color, theme), text: plan.kind === "experiment" || plan.research_only === true ? "" : `${label} · ${journalTime(ms, true)}`, originalMs: ms });
  }
  for (const plan of plans) {
    const bullish = plan.side === "CE";
    const side = ["CE", "PE"].includes(plan.side) ? plan.side : "";
    const admitted = plan.status !== "blocked" && plan.status !== "research" && buyPlan(plan, plan.symbol);
    const actionable = admitted && plan.probability?.eligible === true;
    const experiment = plan.kind === "experiment" || plan.research_only === true;
    const signalMs = experiment && validMs(plan.signal_ms) ? plan.signal_ms : plan.decision_ms;
    const direction = bullish ? "arrowUp" : "arrowDown";
    const color = bullish ? "#6acaab" : "#ff8f8b";
    const entry = admitted ? `${actionable ? "BUY" : "Paper buy"} ${side}${plan.status === "pending" ? " · pending" : ""}`
      : plan.status === "blocked" ? `Blocked ${side}` : `Research setup ${side}`;
    if (showDetails || admitted) add(plan, "decision", signalMs, entry.trim(),
      admitted ? color : "#a9b9e2", admitted ? direction : "circle",
      experiment && validMs(plan.signal_ms) ? plan.signal_ms - 1 : signalMs);
    const filled = !plan.blocker && plan.status !== "blocked" && side && validMs(plan.filled_ms);
    if (filled) add(plan, "fill", plan.filled_ms, `Paper fill ${side}`, admitted ? "#67c7c3" : color, admitted ? "square" : direction);
    if (plan.status === "expired" && (showDetails || admitted)) {
      const expiry = plan.events?.find(event => event.status === "expired");
      add(plan, "expiry", expiry?.at_ms ?? plan.updated_ms, "Expired · no fill", "#9fabc1");
    }
    if (plan.status === "closed" && filled) add(plan, "exit", plan.exit_ms, "Sell to exit", "#edc381", "square");
    if (plan.status === "unresolved" && (showDetails || admitted || filled)) add(plan, "unresolved", plan.exit_ms ?? plan.updated_ms, "Outcome unresolved", "#dba981");
  }
  if (showDetails && selected && validMs(selected.decision_ms) && times.has(anchor((selected.kind === "experiment" && validMs(selected.signal_ms)) ? selected.signal_ms - 1 : selected.decision_ms))) {
    for (const [field, title, color] of [["entry_spot", "Index entry", "#9eafe9"], ["invalid_spot", "Index invalidation", "#ed8887"], ["target_spot", "Index target", "#6dc3a7"]]) {
      if (Number.isFinite(selected[field]) && selected[field] > 0) levels.push({ title, price: selected[field], color: chartInk(color, theme),
        lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true });
    }
    const barrier = selected.higher_timeframe?.nearest_level;
    if (Number.isFinite(barrier?.price) && barrier.price > 0 && !levels.some(line => line.price === barrier.price)) {
      levels.push({ title: "1D/1h level at decision", price: barrier.price, color: chartInk("#d3b67e", theme),
        lineStyle: LineStyle.Dotted, lineWidth: 1, axisLabelVisible: true });
    }
  }
  markers.sort((a, b) => a.originalMs - b.originalMs);
  return { markers, levels, planIds };
}

export default function OptionSignalOverlays({ chart, series, plans, selected, bars, timeframe, theme, onSelect, showDetails, replaying }) {
  // Only candle membership affects journal marker placement; tick prices don't.
  const times = bars.map(bar => bar.time).join(",");
  useLayoutEffect(() => {
    if (!chart || !series) return undefined;
    const { markers, levels, planIds } = journalVisuals(plans, selected, timeframe, bars, theme, showDetails, replaying);
    if (!markers.length && !levels.length) return undefined;
    const attached = createSeriesMarkers(series, markers);
    const lines = levels.map(priceLine => series.createPriceLine(priceLine));
    const select = event => { if (planIds.has(event.hoveredObjectId)) onSelect(planIds.get(event.hoveredObjectId)); };
    chart.subscribeClick(select);
    return () => { chart.unsubscribeClick(select); attached.detach(); lines.forEach(line => series.removePriceLine(line)); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chart, series, plans, selected, timeframe, theme, times, onSelect, showDetails, replaying]);
  return null;
}
