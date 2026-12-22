const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const overlaps = (a, b) => a.x < b.x + b.w + 4 && b.x < a.x + a.w + 4 &&
  a.y < b.y + b.h + 4 && b.y < a.y + a.h + 4;
const titleFont = "600 12px Inter, system-ui, sans-serif";
const bodyFont = "600 11px Inter, system-ui, sans-serif";
const lineHeight = 14;

// Stack vertically instead of shifting a marker onto a different candle.
// On 5m the setup, entry and exit may all share one candle.
function placeMarkers(rows, height) {
  const markers = [];
  for (const row of [...rows].sort((a, b) => Number(a.missed) - Number(b.missed) || b.eventMs - a.eventMs)) {
    if (!Number.isFinite(row.tipY) || row.tipY < 0 || row.tipY > height) continue;
    const y = row.tipY - (row.up ? 0 : 12);
    const marker = { x: row.x - 6, y, w: 12, h: 12 };
    for (let distance = 0; distance <= height; distance += 16) {
      marker.y = y + (row.up ? distance : -distance);
      if (marker.y < 1 || marker.y + 13 > height) marker.y = 2 * y - marker.y;
      if (marker.y < 1 || marker.y + 13 > height || markers.some(m => overlaps(marker, m))) continue;
      markers.push({ ...marker, row, center: marker.y + 6 });
      break;
    }
  }
  return markers;
}

function measure(ctx, lines, maxWidth) {
  const text = [];
  let width = 0;
  lines.forEach((line, index) => {
    if (!line) return;
    ctx.font = index === 0 ? titleFont : bodyFont;
    let current = "";
    const words = index === 2 || index === 3 ? line.split(/\s{2,}| (?=· )/) : line.split(/\s+/);
    for (const word of words) {
      const next = current ? current + " " + word : word;
      if (current && ctx.measureText(next).width > maxWidth) {
        text.push({ value: current, index });
        current = word;
      } else current = next;
      width = Math.max(width, ctx.measureText(current).width);
    }
    text.push({ value: current, index });
  });
  return { text, w: Math.ceil(Math.min(maxWidth, width)) + 10, h: 6 + text.length * lineHeight };
}

// Try the adjacent quadrants first, then each free vertical gap. Retain
// markers when the pane has insufficient space for readable text.
function placeLabels(ctx, markers, width, height, bounds) {
  const labels = [], occupied = [...markers];
  const pairedExits = new Map();
  if (height < 245 || width < 410) {
    for (const { row } of markers) {
      if (!row.combined) continue;
      const exit = markers.find(marker => marker.row.id === row.pairedExit);
      if (exit) pairedExits.set(row.pairedExit, exit);
    }
  }
  const newest = markers.filter(m => m.row.showBox && !pairedExits.has(m.row.id)).sort((a, b) => b.row.eventMs - a.row.eventMs);
  for (const marker of newest) {
    const { row, center } = marker;
    const exitMarker = pairedExits.get(row.pairedExit);
    const measured = measure(ctx, exitMarker ? row.combined : row.lines, Math.min(225, width - 26));
    const { w, h } = measured;
    if (h > height - 8) continue;
    const ideal = row.up ? center + 14 : center - h - 14;
    const xs = [row.x + 15, row.x - w - 15, row.x - w / 2];
    const gaps = occupied.flatMap(o => [o.y + o.h + 5, o.y - h - 5]);
    let best, score = Infinity;
    for (const left of xs) {
      const x = clamp(left, 4, width - w - 4);
      const range = bounds?.(x, w);
      const ys = [ideal, ...gaps];
      if (range) ys.push(range.top - h - 7, range.bottom + 7);
      for (const top of ys) {
        const y = clamp(top, 4, height - h - 4);
        const coversAnchor = row.x >= x && row.x <= x + w;
        const overlap = range ? Math.max(0, Math.min(y+h, range.bottom+4) - Math.max(y, range.top-4)) : 0;
        const distance = Math.abs(y - ideal) + (coversAnchor ? 40 : 0) + Math.abs(x + w / 2 - row.x) * .1 +
          (overlap ? 90 + Math.min(90, overlap * 3) : 0);
        if (distance >= score || occupied.some(o => overlaps({ x, y, w, h }, o))) continue;
        best = { ...measured, x, y, marker, exitMarker };
        score = distance;
      }
    }
    if (best) { labels.push(best); occupied.push(best); }
  }
  return labels;
}

const ink = (row, palette) => row.missed ? palette.legendText : row.up ? palette.up : palette.down;

function drawGuide(ctx, row, scale, series, palette) {
  const end = scale.timeToCoordinate(row.guides.end);
  if (!Number.isFinite(end) || end <= row.x) return;
  ctx.save();
  ctx.globalAlpha = .74;
  for (const [price, color, dash] of [[row.entry, palette.legendText, []], [row.guides.stop, palette.down, [4, 3]],
    [row.guides.t1, palette.up, [2, 3]], [row.guides.t2, palette.up, [6, 3]]]) {
    const y = series.priceToCoordinate(price);
    if (!Number.isFinite(y)) continue;
    ctx.setLineDash?.(dash);
    ctx.strokeStyle = color;
    ctx.beginPath(); ctx.moveTo(row.x, y); ctx.lineTo(end, y); ctx.stroke();
  }
  ctx.restore();
}

function drawLabel(ctx, { x, y, w, text, marker, exitMarker }, palette) {
  const exitIndex = exitMarker ? marker.row.combined.length - 1 : -1;
  ctx.strokeStyle = palette.background;
  ctx.lineWidth = 3;
  text.forEach(({ value, index }, i) => {
    const baseline = y + 10 + lineHeight * i;
    ctx.font = index === 0 ? titleFont : bodyFont;
    ctx.fillStyle = index === 0 ? ink(marker.row, palette) :
      index === exitIndex ? ink(exitMarker.row, palette) : palette.legendText;
    ctx.strokeText?.(value, x + 5, baseline, w - 10);
    ctx.fillText(value, x + 5, baseline, w - 10);
  });
}

function drawLeader(ctx, marker, palette, { x, y, w, h }) {
  ctx.beginPath();
  ctx.moveTo(marker.row.x, marker.center);
  ctx.lineTo(clamp(marker.row.x, x, x + w), clamp(marker.center, y, y + h));
  ctx.lineWidth = 1.25;
  ctx.strokeStyle = ink(marker.row, palette);
  ctx.stroke();
}

function drawMarker(ctx, { center, row }, palette) {
  const { x, up, missed, event } = row;
  const color = ink(row, palette);
  const direction = up ? 1 : -1;
  const points = missed ? [[0,-5],[-5,0],[0,5],[5,0]] : [[0,-6],[-6,1],[-2,1],[-2,6],[2,6],[2,1],[6,1]];
  ctx.beginPath();
  points.forEach(([dx, dy], i) => ctx[i ? "lineTo" : "moveTo"](x + dx, center + dy * direction));
  ctx.closePath();
  ctx.lineWidth = 3; ctx.strokeStyle = palette.background; ctx.stroke();
  ctx.lineWidth = 1.5; ctx.strokeStyle = color;
  if (missed) {
    ctx.stroke();
    if (event === "missed") {
      ctx.beginPath(); ctx.moveTo(x - 5, center + 5); ctx.lineTo(x + 5, center - 5); ctx.stroke();
    }
  } else {
    ctx.fillStyle = color; ctx.fill();
    if (row.exact && Number.isFinite(row.y)) {
      ctx.fillRect(x - 4, row.y - 1.5, 8, 3);
      ctx.strokeStyle = palette.background; ctx.lineWidth = 1; ctx.strokeRect(x - 4, row.y - 1.5, 8, 3);
    }
  }
}

export function drawPremiumEvents(ctx, rows, width, height, palette, showLabels, scale, series, bounds) {
  const markers = placeMarkers(rows, height);
  ctx.save(); ctx.lineJoin = "round"; ctx.textBaseline = "middle";
  if (showLabels && width >= 100) {
    for (const row of rows) if (row.guides) drawGuide(ctx, row, scale, series, palette);
    const labels = placeLabels(ctx, markers, width, height, bounds);
    for (const label of labels) {
      drawLeader(ctx, label.marker, palette, label);
      if (label.exitMarker) drawLeader(ctx, label.exitMarker, palette, label);
    }
    for (const label of labels) drawLabel(ctx, label, palette);
  }
  for (const marker of markers) drawMarker(ctx, marker, palette);
  ctx.restore();
}
