import { useLayoutEffect, useMemo, useRef } from "react";
import { journalDay, validMs } from "../../lib/optionSignalJournal";
import { priceText } from "./chartPresentation";
import { chartInk, chartPalette } from "./chartTheme";

const terminal = new Set(["closed", "expired", "unresolved"]);
const positive = value => Number.isFinite(value) && value > 0;

export function buyPlan(plan, symbol) {
  if (!plan || plan.kind !== "candidate" || plan.research_only || plan.symbol !== symbol || plan.blocker ||
      !["CE", "PE"].includes(plan.side) || plan.contract?.side !== plan.side ||
      !plan.contract?.instrument_key || !validMs(plan.decision_ms)) return false;
  const direction = plan.side === "CE" ? 1 : -1;
  return [plan.entry_spot, plan.invalid_spot, plan.target_spot].every(positive) &&
    direction * (plan.entry_spot - plan.invalid_spot) > 0 && direction * (plan.target_spot - plan.entry_spot) > 0;
}

export function liveBuyPlan(journal, symbol, now, setup) {
  const day = journalDay(now);
  if (!day || journal.error || journal.transport !== "open" || journal.snapshot?.symbol !== symbol ||
      journal.snapshot.current_session !== day || journal.snapshot.status === "outside_session" ||
      !validMs(journal.snapshot.as_of_ms) || now - journal.snapshot.as_of_ms > 90000) return null;
  return journal.items.find(plan => {
    if (!buyPlan(plan, symbol) || (setup && plan.setup !== setup) || plan.session !== day ||
        journalDay(plan.decision_ms) !== day || plan.decision_ms > now) return false;
    if (plan.status === "pending") return validMs(plan.expires_ms) && now < plan.expires_ms;
    // A snapshot carries the worker's last accepted quote clock. Clients receive
    // lifecycle events without a separate message for every quote heartbeat.
    return plan.status === "filled" && validMs(plan.last_seen_ms) && now >= plan.last_seen_ms &&
      journal.snapshot.as_of_ms - plan.last_seen_ms <= 30000 && validMs(plan.square_ms) && now < plan.square_ms;
  }) || null;
}

export function reviewedBuyPlan(selected, selectedId, symbol) {
  return selected?.id === selectedId && terminal.has(selected?.status) && buyPlan(selected, symbol) ? selected : null;
}

export function projectionData(plan, timeframe, lastBar, liveSpot) {
  const step = { "1m": 60, "5m": 300 }[timeframe];
  if (!plan || !step || !positive(lastBar?.time)) return null;
  const start = Math.floor(plan.decision_ms / (step * 1000)) * step;
  if (lastBar.time < start) return null;
  const done = terminal.has(plan.status);
  const ended = done && (plan.exit_ms || plan.events?.find(event => event.status === plan.status)?.at_ms || plan.updated_ms);
  if (done && (!validMs(ended) || ended < plan.decision_ms)) return null;
  const end = done ? Math.floor(ended / (step * 1000)) * step : lastBar.time;
  const risk = Math.abs(plan.entry_spot - plan.invalid_spot);
  const spot = !done && positive(liveSpot) ? liveSpot : null;
  const moveR = spot == null ? null : (plan.side === "CE" ? 1 : -1) * (spot - plan.entry_spot) / risk;
  const stage = { pending: "Pending entry", filled: "Filled", closed: "Closed", expired: "Expired", unresolved: "Unresolved" }[plan.status];
  const label = plan.probability?.eligible ? "Validated paper buy" : "Paper buy";
  return { start, end, entry: plan.entry_spot, stop: plan.invalid_spot, target: plan.target_spot, spot,
    title: `${label} ${plan.side} · ${stage}`, contract: `${plan.contract.strike} ${plan.side} · ${plan.contract.expiry}`,
    levels: `Index entry ${priceText(plan.entry_spot)} · SL ${priceText(plan.invalid_spot)} · Target ${priceText(plan.target_spot)}`,
    progress: moveR === null ? null : `Index ${priceText(spot)} · ${moveR >= 0 ? "+" : "−"}${Math.abs(moveR).toFixed(2)}R` };
}

/** Indexed to the candle series, so pans, scale drags and pane resizes all repaint the same geometry. */
export class BuyProjectionPrimitive {
  constructor() {
    this.views = [{ zOrder: () => "bottom", renderer: () => ({ draw: target => this.draw(target, false) }) },
      { zOrder: () => "top", renderer: () => ({ draw: target => this.draw(target, true) }) }];
  }
  attached({ chart, series, requestUpdate }) { Object.assign(this, { chart, series, requestUpdate }); }
  detached() { this.chart = this.series = this.requestUpdate = null; }
  paneViews() { return this.views; }
  updateAllViews() {}
  set(data, theme) { this.data = data; this.theme = theme; this.requestUpdate?.(); }
  draw(target, label) {
    const p = this.data;
    if (!p || !this.chart || !this.series) return;
    const scale = this.chart.timeScale();
    const start = scale.timeToCoordinate(p.start), end = scale.timeToCoordinate(p.end);
    const [entry, stop, goal] = [p.entry, p.stop, p.target].map(v => this.series.priceToCoordinate(v));
    if (![start, end, entry, stop, goal].every(Number.isFinite)) return;
    const pad = Math.max(5, scale.options().barSpacing / 2);
    const left = start - pad, right = end + pad;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize: { width, height } }) => {
      if (right < 0 || left > width || Math.min(stop, goal) > height || Math.max(stop, goal) < 0) return;
      const x = Math.max(0, left), span = Math.min(right, width) - x;
      const up = chartInk("#37cba1", this.theme), down = chartInk("#f17780", this.theme);
      const palette = chartPalette(this.theme);
      ctx.save();
      if (!label) {
        for (const [y, color] of [[goal, up], [stop, down]]) {
          ctx.fillStyle = color + "34";
          ctx.fillRect(x, Math.min(entry, y), span, Math.abs(y - entry));
          ctx.strokeStyle = color;
          ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + span, y); ctx.stroke();
        }
        ctx.strokeStyle = palette.legendText;
        ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(x, entry); ctx.lineTo(x + span, entry); ctx.stroke();
      } else {
        const lines = [p.title, p.contract, p.levels, p.progress].filter(Boolean);
        ctx.font = "12px sans-serif";
        const boxW = Math.min(width - 4, Math.ceil(Math.max(...lines.map(line => ctx.measureText(line).width))) + 18);
        const boxH = lines.length * 16 + 12;
        if (boxW > 10 && height >= boxH) {
          const boxX = Math.max(2, Math.min(width - boxW - 2, right - boxW));
          const above = Math.min(entry, goal, stop) - boxH - 8;
          const boxY = Math.max(1, Math.min(height - boxH - 1, above >= 1 ? above : Math.max(entry, stop, goal) + 8));
          ctx.fillStyle = palette.background + "f2"; ctx.fillRect(boxX, boxY, boxW, boxH);
          ctx.strokeStyle = palette.text; ctx.strokeRect(boxX, boxY, boxW, boxH);
          ctx.textBaseline = "top";
          lines.forEach((line, i) => {
            ctx.fillStyle = i === 0 ? chartInk("#87aedf", this.theme) : palette.legendText;
            ctx.fillText(line, boxX + 8, boxY + 6 + i * 16, boxW - 16);
          });
        }
        if (p.spot != null) {
          const y = this.series.priceToCoordinate(p.spot);
          if (Number.isFinite(y)) {
            ctx.fillStyle = palette.legendText; ctx.beginPath();
            ctx.arc(Math.max(x, Math.min(width - 3, end)), y, 3, 0, 2 * Math.PI); ctx.fill();
          }
        }
      }
      ctx.restore();
    });
  }
}

export default function OptionBuyProjection({ series, plan, timeframe, lastBar, liveSpot, theme }) {
  const primitive = useRef(null);
  useLayoutEffect(() => {
    const view = new BuyProjectionPrimitive();
    series.attachPrimitive(view); primitive.current = view;
    return () => { series.detachPrimitive(view); primitive.current = null; };
  }, [series]);
  const barTime = lastBar?.time;
  const data = useMemo(() => projectionData(plan, timeframe, { time: barTime }, liveSpot),
    [plan, timeframe, barTime, liveSpot]);
  useLayoutEffect(() => {
    primitive.current?.set(data, theme);
  }, [data, theme, series]);
  return data ? <span className="sr-only">{[data.title, data.contract, data.levels, data.progress].filter(Boolean).join(". ")}</span> : null;
}
