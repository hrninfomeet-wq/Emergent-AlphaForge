import { useLayoutEffect, useMemo } from "react";
import { priceText } from "./chartPresentation";
import { chartInk, chartPalette } from "./chartTheme";

const SECONDS = { "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600 };
const EVENTS = {
  bullish_break: ["Bullish break", "up"],
  bearish_break: ["Bearish break", "down"],
  low_reclaim: ["Low reclaim", "up"],
  high_rejection: ["High rejection", "down"],
  triangle_up: ["Triangle break up", "up"],
  triangle_down: ["Triangle break down", "down"],
};
const valid = (...values) => values.every(Number.isFinite);
const onScreen = (coordinate, size) => Number.isFinite(coordinate) && coordinate >= 0 && coordinate <= size;

function forecastGeometry(prediction, bars, structure, now, timeframe, replaying) {
  if (prediction?.status !== (replaying ? "replay" : "logged")) return null;
  const { source_time, target_time, target_end, predicted_close, zone_low, zone_high } = prediction;
  const step = SECONDS[timeframe];
  if (!step || !valid(now, source_time, target_time, target_end, predicted_close, zone_low, zone_high) ||
    target_time !== source_time + step || target_end !== target_time + step ||
    now < target_time * 1000 || now >= target_end * 1000 ||
    zone_low > predicted_close || predicted_close > zone_high ||
    (prediction.timeframe != null && prediction.timeframe !== timeframe) ||
    (structure && structure.as_of !== source_time)) return null;
  const latest = bars.at(-1);
  const target = latest?.time === target_time ? latest : null;
  const source = target ? bars.at(-2) : latest;
  return source?.time === source_time && valid(source.close) ? { prediction, source, target } : null;
}

function stroke(context, ink, x1, y1, x2, y2, dash = []) {
  context.strokeStyle = ink;
  context.setLineDash(dash);
  context.beginPath();
  context.moveTo(x1, y1);
  context.lineTo(x2, y2);
  context.stroke();
}

function drawLevel(context, { ink, background, left, right, priceY, support, width, height }) {
  // Indicator titles such as EMA 41 occupy the right edge of the price pane.
  const arrowX = Math.min(right - 6, width - Math.min(72, width * 0.18));
  stroke(context, ink, Math.max(0, Math.min(left, arrowX)), priceY, right, priceY);

  const arrowHeight = 10;
  if (height < arrowHeight + 2 || right < 11) return;

  // Keep the arrow in the pane even when the price line is at an edge.
  const tipY = support ? Math.min(priceY, height - arrowHeight - 1) : Math.max(priceY, arrowHeight + 1);
  const direction = support ? 1 : -1;
  const wingY = tipY + direction * 5;
  const baseY = tipY + direction * arrowHeight;
  context.save();
  context.beginPath();
  context.moveTo(arrowX, tipY);
  context.lineTo(arrowX - 5, wingY);
  context.lineTo(arrowX - 1.5, wingY);
  context.lineTo(arrowX - 1.5, baseY);
  context.lineTo(arrowX + 1.5, baseY);
  context.lineTo(arrowX + 1.5, wingY);
  context.lineTo(arrowX + 5, wingY);
  context.closePath();
  context.lineWidth = 2.5;
  context.strokeStyle = background;
  context.stroke();
  context.fillStyle = ink;
  context.fill();
  context.restore();
}

function drawLabelArrow(context, ink, background, fromX, fromY, x, y) {
  const distance = Math.hypot(x - fromX, y - fromY);
  const dx = (x - fromX) / distance;
  const dy = (y - fromY) / distance;
  const baseX = x - dx * 5;
  const baseY = y - dy * 5;
  context.beginPath();
  context.moveTo(fromX, fromY);
  context.lineTo(x, y);
  context.moveTo(baseX - dy * 3, baseY + dx * 3);
  context.lineTo(x, y);
  context.lineTo(baseX + dy * 3, baseY - dx * 3);
  context.lineWidth = 3;
  context.strokeStyle = background;
  context.stroke();
  context.lineWidth = 1.25;
  context.strokeStyle = ink;
  context.stroke();
}

function drawLabels(context, labels, palette, width, height) {
  context.font = "600 12px Inter, system-ui, sans-serif";
  context.textAlign = "left";
  context.textBaseline = "middle";
  context.lineJoin = "round";
  context.setLineDash([]);
  // Native indicator titles (e.g. EMA 20) extend left of the right price scale.
  const rightLimit = width - Math.min(100, width * 0.23) - 4;
  const occupied = [];
  for (const { text, detail = "", x, y, ink, offset = 0 } of labels) {
    const full = text + detail;
    const caption = width >= 420 && context.measureText(full).width <= rightLimit - 4 ? full : text;
    const textWidth = Math.ceil(context.measureText(caption).width);
    if (textWidth > rightLimit - 4 || height < 26) continue;
    const beside = x + 18 + textWidth <= rightLimit ? x + 18 : x - 18 - textWidth;
    const left = Math.max(4, Math.min(rightLimit - textWidth, beside));
    const right = left + textWidth;
    const center = [0, -21, 21, -42, 42, -63, 63, -84, 84].map(shift =>
      Math.max(12, Math.min(height - 12, y + offset + shift))
    ).find(candidate =>
      // Leave space for an arrow when the label must sit above or below its anchor.
      (x < left - 10 || x > right + 10 || Math.abs(candidate - y) > 16) &&
      !occupied.some(label => left < label.right + 4 && right + 4 > label.left &&
        Math.abs(candidate - label.center) < 18)
    );
    if (center === undefined) continue;
    occupied.push({ left, right, center });

    const fromX = Math.max(left - 4, Math.min(right + 4, x));
    const fromY = Math.max(center - 10, Math.min(center + 10, y));
    drawLabelArrow(context, ink, palette.background, fromX, fromY, x, y);
    // Outline the glyphs for contrast over candles and shaded zones.
    context.lineWidth = 2.5;
    context.strokeStyle = palette.background;
    context.strokeText(caption, left, center);
    context.fillStyle = ink;
    context.fillText(caption, left, center);
  }
}

/** A pane primitive adds no series data, scale extent, or editable drawings. */
class PatternPrimitive {
  constructor() {
    this.views = [{ zOrder: () => "top", renderer: () => ({ draw: target => this.draw(target) }) }];
  }
  attached(runtime) { this.runtime = runtime; runtime.requestUpdate(); }
  detached() { this.runtime = null; }
  paneViews() { return this.views; }
  updateAllViews() {}
  update(data) { this.data = data; this.runtime?.requestUpdate(); }

  draw(target) {
    if (!this.runtime || !this.data) return;
    const { chart, series } = this.runtime;
    const { structure, forecast, theme } = this.data;
    const scale = chart.timeScale();
    const x = time => valid(time) ? scale.timeToCoordinate(time) : null;
    const y = price => valid(price) ? series.priceToCoordinate(price) : null;
    const palette = chartPalette(theme);
    target.useMediaCoordinateSpace(({ context, mediaSize: { width, height } }) => {
      const currentX = x(structure?.as_of);
      const forecastX = x(forecast?.source.time);
      const showStructure = onScreen(currentX, width);
      const showForecast = onScreen(forecastX, width);
      if (!showStructure && !showForecast) return;

      const labels = [];
      context.save();
      context.beginPath();
      context.rect(0, 0, width, height);
      context.clip();
      context.lineWidth = 1.25;

      if (showForecast) {
        const { prediction, source, target: targetBar } = forecast;
        const index = targetBar ? null : scale.timeToIndex(source.time);
        const targetX = targetBar ? x(targetBar.time) : valid(index) ? scale.logicalToCoordinate(index + 1) : null;
        const startY = y(source.close), targetY = y(prediction.predicted_close);
        const upper = y(prediction.zone_high), lower = y(prediction.zone_low);
        if (valid(targetX, startY, targetY, upper, lower) && targetX > forecastX) {
          const ink = chartInk("#a995ff", theme);
          const halfSlot = Math.max(0.5, (targetX - forecastX) / 2);
          context.fillStyle = ink + "38";
          context.fillRect(targetX - halfSlot, upper, halfSlot * 2, Math.max(1, lower - upper));
          stroke(context, ink, forecastX, startY, targetX, targetY, [4, 3]);
          if (onScreen(targetX, width) && onScreen(targetY, height)) labels.push({
            text: (prediction.status === "replay" ? "Replay forecast " : "Forecast ") + priceText(prediction.predicted_close),
            detail: " · " + priceText(prediction.zone_low) + "–" + priceText(prediction.zone_high),
            x: targetX, y: targetY, ink,
          });
        }
      }

      if (showStructure) {
        const pattern = structure.pattern;
        if (pattern?.kind === "converging_triangle" && pattern.time === structure.as_of &&
          valid(pattern.lower, pattern.upper) && pattern.lower < pattern.upper) {
          const lowerY = y(pattern.lower), upperY = y(pattern.upper);
          const legs = [["support", lowerY], ["resistance", upperY]].map(([kind, targetY]) => {
            const pair = structure.lines?.find(line => line.kind === kind);
            return { fromX: x(pair?.from_time), pivotX: x(pair?.to_time), pivotY: y(pair?.to_price), targetY };
          });
          if (legs.every(({ fromX, pivotX, pivotY, targetY }) =>
            valid(fromX, pivotX, pivotY, targetY) && fromX < pivotX && pivotX < currentX
          )) {
            const ink = chartInk("#5ad4de", theme);
            context.lineWidth = 1;
            for (const { pivotX, pivotY, targetY } of legs) {
              stroke(context, ink, pivotX, pivotY, currentX, targetY, [3, 4]);
            }
            context.lineWidth = 1.25;
            const midY = (upperY + lowerY) / 2;
            if (onScreen(midY, height)) labels.push({
              text: "Converging triangle",
              detail: " · " + priceText(pattern.lower) + "–" + priceText(pattern.upper),
              x: currentX, y: midY, ink,
            });
          }
        }

        for (const line of structure.lines || []) {
          if (line.kind !== "support" && line.kind !== "resistance") continue;
          const levelY = y(line.price);
          if (!onScreen(levelY, height)) continue;
          const support = line.kind === "support";
          const ink = support ? palette.up : palette.down;
          const startX = x(line.from_time), startY = y(line.from_price);
          const endX = x(line.to_time), endY = y(line.to_price);
          if (valid(startX, startY, endX, endY) && startX < endX && endX <= currentX) {
            stroke(context, ink, startX, startY, endX, endY, [2, 4]);
          }
          const confirmedX = x(line.confirmed_time);
          const left = Math.max(0, currentX - 76, confirmedX ?? 0);
          const right = Math.min(width, currentX + 28);
          drawLevel(context, { ink, background: palette.background, left, right, priceY: levelY, support, width, height });
        }

        // Prioritize the new close over historical wick labels in a crowded pane.
        for (const event of [structure.triangle_break, structure.event]) {
          const eventKind = event && EVENTS[event.kind];
          if (!Array.isArray(eventKind)) continue;
          const [text, side] = eventKind;
          const triangle = event.kind === "triangle_up" || event.kind === "triangle_down";
          if (triangle && (event.time !== structure.as_of || !valid(event.close, event.price) ||
            !(side === "up" ? event.close > event.price : event.close < event.price))) continue;
          const eventX = x(event.time), eventY = y(event.price);
          if (onScreen(eventX, width) && eventX <= currentX && onScreen(eventY, height)) {
            const ink = palette[side], offset = (side === "up" ? 12 : -12) * (triangle ? -1 : 1);
            const level = priceText(event.price);
            let detail = " · " + level;
            if (triangle) {
              const close = priceText(event.close);
              const direction = side === "up" ? "above" : "below";
              // A sloping guide can fall between price ticks.
              detail = ` · Close ${close} ${direction} ${level === close ? "guide" : level}`;
            }
            const label = { text, detail, x: eventX, y: eventY, ink, offset };
            if (triangle) labels.unshift(label);
            else labels.push(label);
          }
        }
      }
      drawLabels(context, labels, palette, width, height);
      context.restore();
    });
  }
}

export default function LivePatternDrawings({ chart, series, bars = [], structure, prediction, now, timeframe, theme, replaying = false }) {
  // Attachment follows the active series in the layout effect below.
  const primitive = useMemo(() => new PatternPrimitive(), []);
  const forecast = forecastGeometry(prediction, bars, structure, now, timeframe, replaying);
  const visibleStructure = structure && bars.some(bar => bar.time === structure.as_of) ? structure : null;
  const active = Boolean(visibleStructure || forecast);
  const forecastSource = forecast?.source;
  const forecastTarget = forecast?.target;
  const activePrediction = forecast?.prediction;
  useLayoutEffect(() => {
    if (!chart || !series || !active) return undefined;
    series.attachPrimitive(primitive);
    return () => series.detachPrimitive(primitive);
  }, [chart, series, active, primitive]);
  useLayoutEffect(() => {
    primitive.update({ structure: visibleStructure, forecast: activePrediction && {
      prediction: activePrediction, source: forecastSource, target: forecastTarget,
    }, theme });
  }, [primitive, visibleStructure, activePrediction, forecastSource, forecastTarget, theme]);
  return null;
}
