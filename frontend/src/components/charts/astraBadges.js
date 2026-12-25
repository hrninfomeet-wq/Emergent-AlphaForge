import { chartPalette } from "./chartTheme";

// The built-in series marker hit test runs beneath indicator lines. A preview
// needs the same hit box as its text, even over an EMA or beside the price axis.
export function astraBadges(chart, series, markers, theme, report, buys = []) {
  const boxes = [];
  const height = 18;
  const draw = target => target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
    boxes.length = 0;
    ctx.save();
    ctx.font = "600 10px system-ui, sans-serif";
    ctx.textBaseline = "middle";
    const scale = chart.timeScale();
    // Native arrows and preview labels are separate chart primitives. Reserve
    // the outside of each visible wick before placing any preview or hit box.
    // The library scales its marker spacing with the 12–30 px bar-size range.
    const pad = Math.max(12, Math.min(30, scale.options?.()?.barSpacing || 12)) + 2;
    const reserved = [];
    for (const { time, position, size, text } of buys) {
      const x = scale.timeToCoordinate(time);
      if (x == null || x < 0 || x > mediaSize.width) continue;
      const index = scale.timeToIndex(time);
      const bar = index == null ? null : series.dataByIndex(index);
      if (bar?.time !== time) continue;
      const dir = position === "belowBar" ? 1 : -1;
      const edge = series.priceToCoordinate(dir > 0 ? bar.low : bar.high);
      if (edge == null) continue;
      const depth = Math.ceil(pad * size) + 5;
      const half = Math.max(depth, text ? ctx.measureText(text).width : 0) / 2;
      const prior = reserved.at(-1);
      const origin = prior?.x === x && prior.dir === dir ? prior.end : edge;
      const end = origin + dir * (depth + (text ? 18 : 0));
      reserved.push({ x, dir, end, left: x - half, right: x + half,
        top: Math.min(edge, end), bottom: Math.max(edge, end) });
    }
    for (const { time, badge, color, text, id } of markers) {
      const index = scale.timeToIndex(time);
      const bar = index == null ? null : series.dataByIndex(index);
      const x = scale.timeToCoordinate(time);
      if (bar?.time !== time || x == null || x < 0 || x > mediaSize.width) continue;
      const high = series.priceToCoordinate(bar.high), low = series.priceToCoordinate(bar.low);
      if (high == null || low == null) continue;
      const width = Math.ceil(ctx.measureText(text).width) + 12;
      const left = Math.max(2, Math.min(mediaSize.width - width - 2, Math.round(x - width / 2)));
      const overlaps = b => left < b.right + 3 && left + width + 3 > b.left;
      const nearby = reserved.filter(overlaps);
      const place = dir => {
        let edge = dir > 0 ? low : high;
        for (const area of nearby) {
          if (area.dir === dir && x >= area.left - 4 && x <= area.right + 4 &&
              (area.end - edge) * dir > 0) edge = area.end;
        }
        const dot = edge + dir * 6;
        let y = Math.round(dot + dir * (height / 2 + 7));
        while (y >= height / 2 && y + height / 2 <= mediaSize.height) {
          const covered = nearby.some(a => y + height / 2 + 3 > a.top && y - height / 2 - 3 < a.bottom);
          if (!covered && !boxes.some(b => overlaps(b) && Math.abs(b.y - y) < height + 3))
            return { dot, y, dir };
          y += dir * (height + 3);
        }
        return null;
      };
      const preferred = high < 38 || (["watch", "early"].includes(badge) && low + 38 <= mediaSize.height) ? 1 : -1;
      const spot = place(preferred) || place(-preferred);
      if (!spot) continue;
      const { dot, y, dir } = spot;
      // Labels on the same side of a candle share one stem. Paint every
      // connector first so a later badge never draws across earlier text.
      if (!boxes.some(b => b.x === x && b.dot === dot)) {
        ctx.fillStyle = ctx.strokeStyle = color;
        ctx.beginPath();
        ctx.moveTo(x, dot);
        ctx.lineTo(x, y - dir * height / 2);
        ctx.stroke();
        ctx.beginPath();
        if (badge === "shadow") ctx.rect(x - 3, dot - 3, 6, 6);
        else if (badge === "early") {
          ctx.moveTo(x, dot - 4);
          ctx.lineTo(x + 4, dot);
          ctx.lineTo(x, dot + 4);
          ctx.lineTo(x - 4, dot);
        } else ctx.arc(x, dot, 3, 0, 2 * Math.PI);
        ctx.fill();
      }
      boxes.push({ left, right: left + width, y, x, dot, id, color, width, text });
    }
    for (const { left, y, width, color, text } of boxes) {
      ctx.fillStyle = chartPalette(theme).background;
      ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.roundRect(left, y - height / 2, width, height, 4);
      ctx.fill();
      ctx.globalAlpha = 0.6;
      ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.fillStyle = color;
      ctx.fillText(text, left + 6, y);
    }
    ctx.restore();
    if (report) for (const box of boxes) report(box.id, "badge");
  });
  const views = [{ zOrder: () => "top", renderer: () => ({ draw }) }];
  return {
    paneViews: () => views,
    hitTest(x, y) {
      const hit = boxes.find(b => (b.left <= x && x <= b.right && Math.abs(b.y - y) <= height / 2) ||
        (Math.abs(b.x - x) <= 5 && Math.abs(b.dot - y) <= 5));
      return hit ? { externalId: hit.id, zOrder: "top", itemType: "marker", cursorStyle: "pointer" } : null;
    },
  };
}
