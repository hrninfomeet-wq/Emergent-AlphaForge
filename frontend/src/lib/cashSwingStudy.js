const IST_OFFSET = 19800000;
const DAY_MS = 86400000;
export const istDate = ms => new Date(ms + IST_OFFSET).toISOString().slice(0, 10);

export function parseCsv(text) {
  const lines = text.trim().split(/\r?\n/);
  const headers = lines.shift().split(',').map(x => x.trim().toLowerCase());
  const required = ['date', 'open', 'high', 'low', 'close', 'volume'];
  if (required.some(x => !headers.includes(x)) || new Set(headers).size !== headers.length) {
    throw Error('CSV requires date, open, high, low, close and volume headers.');
  }
  return lines.map(line => {
    const cells = line.split(',').map(x => x.trim());
    if (cells.length !== headers.length) throw Error('Malformed CSV row.');
    const row = Object.fromEntries(headers.map((h, i) => [h, cells[i]]));
    if (!/^\d{4}-\d{2}-\d{2}$/.test(row.date) ||
        required.slice(1).some(k => !/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(row[k]))) {
      throw Error('CSV has an invalid date or numeric field.');
    }
    const time = Date.parse(`${row.date}T00:00:00+05:30`) / 1000;
    if (!Number.isFinite(time) || istDate(time * 1000) !== row.date) throw Error('Invalid CSV date.');
    return { ...row, time };
  });
}

export function expectedSessions(now, calendars, count = 51) {
  const result = [];
  const today = istDate(now);
  let cursor = Date.parse(`${today}T00:00:00Z`) - DAY_MS;
  while (result.length < count) {
    const date = new Date(cursor).toISOString().slice(0, 10);
    const year = Number(date.slice(0, 4));
    const c = calendars[year];
    if (!c || c.year !== year || !Number.isInteger(c.verified_through) || c.verified_through < year ||
        !Array.isArray(c.holidays) || !Array.isArray(c.special_sessions)) {
      throw Error(`Verified exchange calendar unavailable for ${year}.`);
    }
    const special = c.special_sessions.some(x => x.date === date);
    const holiday = c.holidays.some(x => x.date === date);
    const weekday = new Date(cursor).getUTCDay();
    if (special || (!holiday && weekday !== 0 && weekday !== 6)) result.push(date);
    cursor -= DAY_MS;
  }
  return result.reverse();
}

export function evaluateCashSwing(raw, { now = Date.now(), incomplete = [], sessions = null } = {}) {
  if (!Array.isArray(raw)) throw Error('Daily bars unavailable.');
  const today = istDate(now);
  const incompleteSet = new Set(incomplete);
  const bars = raw.flatMap(b => {
    const t = Number(b.time);
    const date = Number.isFinite(t) && Math.abs(t * 1000) <= 8640000000000000 ? istDate(t * 1000) : '';
    if (!date || (b.date && b.date !== date)) throw Error('Invalid bar date.');
    if (date >= today || incompleteSet.has(t)) return [];
    const values = ['open', 'high', 'low', 'close', 'volume'].map(k =>
      b[k] === '' || b[k] == null ? NaN : Number(b[k]));
    const [open, high, low, close, volume] = values;
    if (values.some(x => !Number.isFinite(x)) || low <= 0 || open <= 0 || close <= 0 ||
        high < Math.max(open, close, low) || low > Math.min(open, close) || volume < 0) {
      throw Error('Malformed OHLCV bar.');
    }
    return { time: t, date, open, high, low, close, volume };
  }).sort((a, b) => a.time - b.time);
  if (bars.some((b, i) => i && b.date === bars[i - 1].date)) throw Error('Duplicate session date.');
  if (bars.length < 51) throw Error('Need at least 51 completed daily sessions.');
  const sample = bars.slice(-Math.min(150, sessions?.length ?? 51));
  const expected = sessions?.slice(-sample.length);
  if (expected && (expected.length < 51 || sample.some((b, i) => b.date !== expected[i]))) {
    throw Error('History must match at least 51 completed exchange sessions without missing dates.');
  }
  if (sample.some((b, i) => i && (b.open / sample[i - 1].close < 0.6 || b.open / sample[i - 1].close > 1.67))) {
    throw Error('Possible split or corporate action. Verify adjusted prices before research.');
  }
  const { checks, exitLow } = setup(sample.slice(-51));
  const replay = sessions ? simulate(sample) : null;
  const verdict = !sessions ? 'Historical study only'
    : replay.holding ? (sample.at(-1).close < exitLow ? 'Exit watch' : 'Already held in replay')
    : checks.every(x => x.pass) ? 'Research watch' : 'Wait';
  return { date: sample.at(-1).date, checks, exitLow, replay, verdict };
}

function setup(window) {
  const latest = window[50];
  const prior = window.slice(-21, -1);
  const high = Math.max(...prior.map(b => b.high));
  const volumes = prior.map(b => b.volume).sort((a, b) => a - b);
  const median = (volumes[9] + volumes[10]) / 2;
  if (median <= 0) throw Error('Prior volume median is unavailable.');
  const average = rows => rows.reduce((sum, b) => sum + b.close, 0) / 50;
  const ma = average(window.slice(-50));
  const previousMa = average(window.slice(0, 50));
  const checks = [
    { name: 'Close above prior 20-session high', pass: latest.close > high, value: latest.close, threshold: high },
    { name: '50-session average rising', pass: ma > previousMa, value: ma, threshold: previousMa },
    { name: 'Volume at least 1.5× prior median', pass: latest.volume >= 1.5 * median, value: latest.volume, threshold: 1.5 * median },
  ];
  return { checks, exitLow: Math.min(...window.slice(-11, -1).map(b => b.low)) };
}

function simulate(rows) {
  // An illustrative all-in percentage haircut, not the option fee model.
  const adjustedPaise = (price, bp) => Math.round(Math.round(price * 100) * (10000 + bp) / 10000);
  let holding = null;
  const closed = [];
  for (let i = 50; i + 1 < rows.length; i++) {
    const { checks, exitLow } = setup(rows.slice(i - 50, i + 1));
    const next = rows[i + 1];
    if (holding && rows[i].close < exitLow) {
      if (next.volume <= 0) throw Error('No trading volume on the modeled exit day.');
      const net = (adjustedPaise(next.open, -25) - adjustedPaise(holding.buy, 25)) / 100;
      closed.push({ ...holding, end: next.date, sell: next.open, net });
      holding = null;
    } else if (!holding && checks.every(x => x.pass)) {
      if (next.volume <= 0) throw Error('No trading volume on the modeled entry day.');
      holding = { start: next.date, buy: next.open };
    }
  }
  return { sessions: rows.length, holding, closed, net: closed.reduce((sum, trade) => sum + trade.net, 0) };
}
