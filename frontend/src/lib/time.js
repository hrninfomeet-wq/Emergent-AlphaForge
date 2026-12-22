// Shared IST date<->epoch helpers.
//
// Previously dateToMs/msToDate were copy-pasted into BacktestLab, DataWarehouse
// and Optimizer with subtly different comments. Centralizing avoids drift: a
// fix here applies everywhere a date window is converted.
//
// IST = UTC+5:30. A trading "day" opens at 09:15 IST. dateToMs maps a
// YYYY-MM-DD to the IST session start (09:15) or end in epoch-ms UTC.
//
// These are query envelopes across segments. The chart and warehouse apply
// instrument-specific eligibility to the returned candles on the server.
const IST_OFFSET_MIN = 330;
const exceptionalSessions = {
  "2024-11-01": [1080, 1140],
  "2025-10-21": [825, 885],
  "2026-11-08": [860, 940],
};

export function dateToMs(s, endOfDay = false) {
  if (!s) return null;
  const [y, m, d] = String(s).split("-").map(Number);
  if (!y || !m || !d) return null;
  const close = s >= "2026-12-07" ? 945 : s >= "2026-08-03" ? 940 : 930;
  const [startMinute, endMinute] = exceptionalSessions[s] || [555, close];
  return Date.UTC(y, m - 1, d) + ((endOfDay ? endMinute : startMinute) - IST_OFFSET_MIN) * 60000;
}

export function msToDate(ms) {
  if (!ms) return "";
  const d = new Date(Number(ms) + IST_OFFSET_MIN * 60 * 1000);
  return d.toISOString().slice(0, 10);
}
