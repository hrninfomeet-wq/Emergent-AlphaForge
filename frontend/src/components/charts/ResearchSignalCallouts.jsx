import { useLayoutEffect, useMemo, useRef } from "react";
import { DEFAULT_SIGNAL_BOX_TRANSPARENCY } from "../../lib/chartAnalysisSettings";
import { journalDay } from "../../lib/optionSignalJournal";
import { priceText, readable } from "./chartPresentation";
import { chartPalette } from "./chartTheme";
import { drawPremiumEvents } from "./premiumEventDrawing";

const positive = value => Number.isFinite(value) && value > 0;
const crossed = (row, low, high) => row.direction === "CE"
  ? low <= row.stop || high >= row.target : high >= row.stop || low <= row.target;

function indexAt(bars, time) {
  let left = 0, right = bars.length;
  while (left < right) {
    const middle = (left + right) >>> 1;
    if (bars[middle].time <= time) left = middle + 1;
    else right = middle;
  }
  return left - 1;
}

// Keep the signal's original timestamp in the ledger. Its chart anchor is the
// actual display candle containing that minute, including irregular sessions.
export function activeCallouts(rows, bars, timeframe, now, tick, touched, receipts = [], replaying = false) {
  const duration = { "1m": 60, "5m": 300 }[timeframe];
  if (!duration) return [];
  const today = journalDay(now);
  const activeIds = new Set(rows.filter(row => row.status === "active").map(row => row.id));
  const origin = replaying ? "replay" : "observed";
  const recorded = new Set(receipts.filter(row => row.origin === origin && row.status !== "retracted").map(row => row.id));
  for (const id of touched) if (!activeIds.has(id) && !recorded.has(id)) touched.delete(id);
  const signals = new Map(receipts.map(row => [row.id, row]));
  for (const row of rows) signals.set(row.id, row);
  const labels = [];
  for (const row of signals.values()) {
    const active = activeIds.has(row.id) && (!positive(row.deadline) || now < row.deadline * 1000) && !touched.has(row.id);
    if ((!active && !recorded.has(row.id)) || row.session !== today || !["CE","PE"].includes(row.direction) ||
        ![row.source_time,row.decision_time,row.entry,row.stop,row.target].every(positive) ||
        row.decision_time * 1000 > now || row.decision_time <= row.source_time) continue;
    const up = row.direction === "CE";
    if (!(up ? row.stop < row.entry && row.entry < row.target : row.target < row.entry && row.entry < row.stop)) continue;
    const anchorIndex = indexAt(bars, row.source_time);
    if (anchorIndex < 0 || bars[anchorIndex].time + duration <= row.source_time) continue;
    // A coarse OHLC containing pre-decision prices cannot settle the signal.
    // For that bucket a timestamped live tick can still retire the annotation.
    if (active && !replaying) {
      if (tick?.ts >= row.decision_time * 1000 && tick.ts <= now + 1000 &&
          positive(tick.last_price) && crossed(row, tick.last_price, tick.last_price)) touched.add(row.id);
      for (let i = anchorIndex + 1; i < bars.length && !touched.has(row.id); i++) {
        const bar = bars[i];
        if (bar.time >= row.decision_time && bar.time * 1000 <= now && positive(bar.low) && positive(bar.high) &&
            crossed(row, bar.low, bar.high)) touched.add(row.id);
      }
    }
    const showBox = active && !touched.has(row.id);
    if (!showBox && !recorded.has(row.id)) continue;
    const title = (row.origin === "replay" ? "Replay · " : "") + (up ? "Buy call" : "Buy put") + " · " + row.strategy_name;
    const levels = "Entry " + priceText(row.entry) + "   SL " + priceText(row.stop) + "   Target " + priceText(row.target);
    const candle = bars[anchorIndex];
    const wick = up ? candle.low : candle.high;
    labels.push({ id:row.id, anchor:candle.time, entry:row.entry, wick:positive(wick) ? wick : row.entry, up, title, levels, showBox });
  }
  return labels;
}

const eventTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" });

// Both CE and PE are long premium. Entry points up and exit points down.
// Never use the display candle's high/low to infer an outcome on a 5m chart.
export function premiumCallouts(signals, instrument, bars, timeframe, replaying) {
  const duration = { "1m": 60, "5m": 300 }[timeframe];
  if (!duration) return [];
  const candleAt = ms => {
    const bar = bars[indexAt(bars, ms / 1000)];
    return bar && ms / 1000 < bar.time + duration ? bar : null;
  };
  const labels = [];
  for (const row of signals) {
    const mode = row.pressure ? "Order flow · Paper" :
      row.candleStudy ? "Candles" : row.history === true ? "History" : replaying ? "Replay" : "Paper";
    const contract = row.contract || (typeof instrument === "object" ? instrument : null);
    const side = contract?.option_type || instrument;
    const underlying = contract?.underlying_key === "NSE_INDEX|Nifty 50" ? "NIFTY" :
      contract?.underlying_key === "BSE_INDEX|SENSEX" ? "SENSEX" : null;
    const name = underlying && positive(contract?.strike) ? `${underlying} ${contract.strike} ${side}` : side;
    const expiry = contract?.expiry ? ` · Exp ${contract.expiry}` : "";
    const spot = instrument?.kind === "index";
    const exact = instrument?.kind === "option";
    const contractLine = expiry ? `${name}${expiry}` : "";
    const heading = contractLine ? mode : mode + " · " + side;
    if (row.status === "unknown" && !row.filled) {
      const decision = candleAt(row.decision_ms - 60000);
      const time = eventTime.format(row.decision_ms);
      const levels = positive(row.limit) ? `Fill unknown · Limit ₹${priceText(row.limit)}` : "Fill unknown";
      if (decision) labels.push({
        id: row.id + "-setup", anchor: decision.time, eventMs: row.decision_ms, event: "unknown",
        up: true, missed: true, showBox: true, wick: decision.low, entry: decision.low,
        title: `${mode} · UNVERIFIED ${name}${expiry} · ${time}`, levels, reason: row.reason,
        lines: [`${heading} · UNVERIFIED · ${time}`, contractLine, levels, null, row.reason],
      });
      continue;
    }
    const entryBar = candleAt(row.entry_ms);
    const exitBar = row.status === "closed" && candleAt(row.exit_ms);
    // Only connect consecutive display candles. An unobserved interval is
    // never evidence that a simulated trade was active across that gap.
    const end = row.status === "open" ? bars.at(-1) : exitBar;
    const continuous = exact && entryBar && end && end.time > entryBar.time &&
      end.time - entryBar.time === duration * (indexAt(bars, end.time) - indexAt(bars, entryBar.time));
    const pending = row.status === "pending" || row.status === "missed";
    const action = row.status === "missed" ? "NO FILL" : pending ? "PENDING" : "BUY";
    const time = eventTime.format(pending ? row.decision_ms : row.entry_ms);
    const status = pending ? "" : " · " + (row.status === "unresolved" ? "exit unknown" : row.status);
    const trigger = !row.pressure && !pending && positive(row.limit) && candleAt(row.decision_ms - 60000);
    if (trigger) labels.push({
      id: row.id + "-setup", anchor: trigger.time, eventMs: row.decision_ms, up: true, event: "setup",
      entry: spot ? trigger.low : row.limit, wick: trigger.low, missed: true, showBox: false,
      title: `${mode} · ${name} limit ₹${priceText(row.limit)} · ${eventTime.format(row.decision_ms)}`,
    });
    if (entryBar) labels.push({
      // When both arrows are on a small pane, give each paired trade one
      // compact caption. Keep separate timestamps and preserve both markers.
      ...(row.pressure && exitBar ? { pairedExit: row.id + "-exit", combined: [
        `Paper BUY · ${name}`,
        `Exp ${contract.expiry} · ${time} Entry ₹${priceText(row.entry)}`,
        `SL ₹${priceText(row.stop)}  T1 ₹${priceText(row.target1)}${row.target1_hit ? " ✓" : ""}  T2 ₹${priceText(row.target2)}`,
        `EXIT ${eventTime.format(row.exit_ms)} ₹${priceText(row.exit)} · ${readable(row.exit_reason)}`,
      ] } : {}),
      id: row.id + (pending ? "-setup" : "-entry"), anchor: entryBar.time, eventMs: pending ? row.decision_ms : row.entry_ms, entry: spot ? entryBar.low : row.entry, wick: entryBar.low, up: true, missed: pending, showBox: true,
      event: pending ? row.status : "entry", exact,
      guides: continuous ? { end: end.time, stop: row.stop, t1: row.target1, t2: row.target2 } : null,
      lines: [`${heading} · ${action} · ${time}${status}`, contractLine,
        `${pending ? "Limit" : "Entry"} ₹${priceText(row.entry)}  SL ₹${priceText(row.stop)}`,
        `T1 ₹${priceText(row.target1)}${row.target1_hit ? " ✓" : ""}  T2 ₹${priceText(row.target2)}`, row.reason],
      title: `${mode} · ${row.status === "missed" ? "EXPIRED LIMIT" : pending ? "BUY LIMIT" : "BUY"} ${name}${expiry} · ${eventTime.format(pending ? row.decision_ms : row.entry_ms)} · ${row.status}`,
      levels: `Premium ${pending ? "limit" : "entry"} ₹${priceText(row.entry)}   SL ₹${priceText(row.stop)}`,
      targets: `T1 ₹${priceText(row.target1)}${row.target1_hit ? " ✓" : ""}   T2 ₹${priceText(row.target2)}`,
      reason: row.reason || null,
    });
    if (exitBar) labels.push({
      event: "exit", exact,
      lines: [`${heading} · EXIT · ${eventTime.format(row.exit_ms)}`, contractLine,
        `Exit ₹${priceText(row.exit)} · ${readable(row.exit_reason)}`],
      id: row.id + "-exit", anchor: exitBar.time, eventMs: row.exit_ms, entry: spot ? exitBar.high : row.exit, wick: exitBar.high, up: false, showBox: true,
      title: `${mode} · EXIT ${name}${expiry} · ${eventTime.format(row.exit_ms)}`,
      levels: `Premium exit ₹${priceText(row.exit)} · ${readable(row.exit_reason)}`,
    });
  }
  return labels;
}

export class ResearchCalloutPrimitive {
  constructor() { this.views = [{ zOrder: () => "top", renderer: () => ({ draw: target => this.draw(target) }) }]; }
  attached({chart, series, requestUpdate}) { Object.assign(this, {chart, series, requestUpdate}); }
  detached() { this.chart = this.series = this.requestUpdate = null; }
  paneViews() { return this.views; }
  updateAllViews() {}
  set(rows, theme, showBoxes, transparency, bars) {
    Object.assign(this, { rows, theme, showBoxes, transparency, bars });
    this.requestUpdate?.();
  }
  draw(target) {
    if (!this.chart || !this.series || !this.rows?.length) return;
    const scale = this.chart.timeScale(), palette = chartPalette(this.theme);
    target.useMediaCoordinateSpace(({context:ctx, mediaSize:{width,height}}) => {
      const visible = this.rows.map(row => {
        const wickY = this.series.priceToCoordinate(row.wick);
        const tipY = !Number.isFinite(wickY) ? null : row.up
          ? Math.min(height - 15, wickY + 4)
          : Math.max(15, wickY - 4);
        return { ...row, x: scale.timeToCoordinate(row.anchor), y: this.series.priceToCoordinate(row.entry), tipY };
      }).filter(row => Number.isFinite(row.x) && row.x >= 0 && row.x <= width);
      if (this.rows[0].event) {
        // Only inspect the handful of candle spans that a candidate label
        // would cover. Avoid projecting every historical bar on every tick.
        const bounds = (x, w) => {
          const bars = this.bars;
          if (!bars?.length || !scale.coordinateToTime) return null;
          const left = scale.coordinateToTime(x), right = scale.coordinateToTime(x + w);
          if (left == null && right == null) return null;
          const a = left == null ? 0 : Math.max(0, indexAt(bars, left));
          const b = right == null ? bars.length - 1 : Math.min(indexAt(bars, right) + 1, bars.length - 1);
          let high = -Infinity, low = Infinity;
          for (let i = a; i <= b; i++) {
            high = Math.max(high, bars[i].high);
            low = Math.min(low, bars[i].low);
          }
          if (!Number.isFinite(high) || !Number.isFinite(low)) return null;
          const top = this.series.priceToCoordinate(high), bottom = this.series.priceToCoordinate(low);
          return Number.isFinite(top) && Number.isFinite(bottom) ? { top, bottom } : null;
        };
        drawPremiumEvents(ctx, visible, width, height, palette, this.showBoxes, scale, this.series, bounds);
        return;
      }
      ctx.font="11px sans-serif";
      const boxH = 39, gap = 4;
      const capacity = Math.max(0, Math.floor((height-4)/(boxH+gap)));
      const eligible = this.showBoxes ? visible.filter(row => row.showBox && Number.isFinite(row.y) && row.y >= 0 && row.y <= height) : [];
      const preferredY = row => row.y - boxH / 2;
      const cards = eligible.sort((a,b) => preferredY(a) - preferredY(b) || a.id.localeCompare(b.id)).slice(0, capacity);
      ctx.save(); ctx.textBaseline="middle";
      let bottom = 0;
      cards.forEach((row, i) => {
        const color = row.up ? palette.up : palette.down;
        ctx.font="11px sans-serif";
        const boxW = Math.min(width-6, Math.max(ctx.measureText(row.title).width, ctx.measureText(row.levels).width)+16);
        if (boxW < 40) return;
        const x = Math.max(3, Math.min(width-boxW-3, row.x + boxW + 10 < width ? row.x + 8 : row.x - boxW - 8));
        const desiredY = preferredY(row);
        const y = Math.max(bottom+2, Math.min(desiredY, height-(cards.length-i)*(boxH+gap)));
        bottom = y + boxH + gap - 2;
        ctx.strokeStyle=color; ctx.beginPath(); ctx.moveTo(row.x,row.tipY ?? row.y);
        ctx.lineTo(Math.max(x,Math.min(x+boxW,row.x)),y+boxH/2); ctx.stroke();
        ctx.globalAlpha = 1 - this.transparency / 100;
        ctx.fillStyle=palette.background; ctx.fillRect(x,y,boxW,boxH);
        ctx.globalAlpha = 1;
        ctx.strokeStyle=palette.border; ctx.strokeRect(x,y,boxW,boxH);
        ctx.fillStyle=color; ctx.fillRect(x,y,3,boxH); ctx.font="600 11px sans-serif";
        ctx.fillText(row.title,x+8,y+11,boxW-14);
        ctx.font="11px sans-serif"; ctx.fillStyle=palette.legendText;
        ctx.fillText(row.levels,x+8,y+27,boxW-14);
      });
      for (const { x, tipY, up } of visible) {
        if (!Number.isFinite(tipY) || tipY < 0 || tipY > height) continue;
        const direction = up ? 1 : -1;
        ctx.fillStyle = up ? palette.up : palette.down;
        ctx.beginPath();
        ctx.moveTo(x, tipY);
        ctx.lineTo(x - 5, tipY + 6 * direction);
        ctx.lineTo(x - 2, tipY + 6 * direction);
        ctx.lineTo(x - 2, tipY + 12 * direction);
        ctx.lineTo(x + 2, tipY + 12 * direction);
        ctx.lineTo(x + 2, tipY + 6 * direction);
        ctx.lineTo(x + 5, tipY + 6 * direction);
        ctx.closePath();
        ctx.fill();
      }
      ctx.restore();
    });
  }
}

export default function ResearchSignalCallouts({rows,receipts,bars,timeframe,now,tick,replaying,...display}) {
  const touched = useRef(new Set());
  const labels = useMemo(() => activeCallouts(rows,bars,timeframe,now,tick,touched.current,receipts,replaying), [rows,bars,timeframe,now,tick,receipts,replaying]);
  return <SignalCallouts {...display} labels={labels} name="Strategy signal arrows" />;
}

export function PremiumSignalCallouts({signals,instrument,side,bars,timeframe,replaying,...display}) {
  const labels = useMemo(() => premiumCallouts(signals, instrument || side, bars, timeframe, replaying), [signals,instrument,side,bars,timeframe,replaying]);
  return <SignalCallouts {...display} bars={bars} labels={labels} name="Premium signal arrows" />;
}

function SignalCallouts({series,labels,name,theme,bars,showBoxes = true,transparency = DEFAULT_SIGNAL_BOX_TRANSPARENCY}) {
  const view = useRef(null);
  useLayoutEffect(() => {
    const primitive = new ResearchCalloutPrimitive();
    view.current = primitive; series.attachPrimitive(primitive);
    return () => {series.detachPrimitive(primitive); view.current = null;};
  }, [series]);
  useLayoutEffect(() => {view.current?.set(labels,theme,showBoxes,transparency,bars);}, [series,labels,theme,showBoxes,transparency,bars]);
  return <ul className="sr-only" aria-label={name}>{labels.map(row =>
    <li key={row.id}>{row.title} · {row.showBox ? row.levels : "Recorded signal"}{row.targets && " · " + row.targets}{row.reason && " · " + row.reason}</li>)}</ul>;
}
