import { evaluateCashSwing, expectedSessions, parseCsv } from './cashSwingStudy';

const now = Date.parse('2026-12-18T12:00:00+05:30');
const calendar = {
  2026: {
    year: 2026,
    verified_through: 2026,
    holidays: ['2026-10-02', '2026-10-20', '2026-11-10', '2026-11-24'].map(date => ({ date })),
    special_sessions: [{ date: '2026-11-08' }],
  },
};
const sessions = expectedSessions(now, calendar);
const bars = () => sessions.map((date, i) => ({
  time: Date.parse(`${date}T00:00:00+05:30`) / 1000,
  open: 100 + i,
  high: 100.5 + i,
  low: 99 + i,
  close: 100 + i,
  volume: i === 50 ? 200 : 100,
}));

test('includes special Sunday and excludes exchange holiday', () => {
  expect(sessions).toContain('2026-11-08');
  expect(sessions).not.toContain('2026-11-24');
  expect(sessions[sessions.length - 1]).toBe('2026-12-17');
  expect(() => expectedSessions(now, {})).toThrow(/calendar unavailable/);
});

test('checks breakout, average and volume on exact completed sessions', () => {
  const input = bars();
  expect(evaluateCashSwing(input, { now, sessions }).verdict).toBe('Research watch');
  input[50].volume = 100;
  expect(evaluateCashSwing(input, { now, sessions }).verdict).toBe('Wait');
  expect(evaluateCashSwing(input, { now }).verdict).toBe('Historical study only');
});

test('withholds missing, malformed and possible split bars', () => {
  const input = bars();
  expect(() => evaluateCashSwing(input.slice(1), { now, sessions })).toThrow(/51/);
  input[10].close = -1;
  expect(() => evaluateCashSwing(input, { now, sessions })).toThrow(/Malformed/);
  input[10].close = 110;
  input[50].open = 60;
  input[50].low = 59;
  expect(() => evaluateCashSwing(input, { now, sessions })).toThrow(/split/);
});

test('withholds incomplete and current sessions', () => {
  const input = bars();
  expect(() => evaluateCashSwing(input, { now, sessions, incomplete: [input[50].time] })).toThrow(/51/);
  expect(() => evaluateCashSwing(input, { now: input[50].time * 1000 + 3600000, sessions })).toThrow(/51/);
});

test('validates CSV dates and numeric fields', () => {
  expect(parseCsv('date,open,high,low,close,volume\n2026-12-17,1,2,1,2,10')).toHaveLength(1);
  expect(() => parseCsv('date,open,high,low,close,volume\n2026-02-30,1,2,1,2,10')).toThrow();
  expect(() => parseCsv('date,open,high,low,close,volume\n2026-12-17,0x1,2,1,2,10')).toThrow();
});

test('executes only at later opens, never pyramids and excludes an open holding from net', () => {
  const dates = expectedSessions(now, calendar, 54);
  const input = dates.map((date, i) => ({
    time: Date.parse(`${date}T00:00:00+05:30`) / 1000,
    open: 100+i, high: 100.5+i, low: 99+i, close: 100+i, volume: i >= 50 ? 200 : 100,
  }));
  const replay = () => evaluateCashSwing(input, { now, sessions: dates }).replay;
  expect(replay().holding).toEqual({ start: dates[51], buy: 151 });
  expect(replay().closed).toEqual([]);
  expect(replay().net).toBe(0);
  Object.assign(input[52], { close: 130, low: 129 });
  Object.assign(input[53], { open: 127, low: 127 });
  expect(replay().closed).toEqual([{ start: dates[51], buy: 151, end: dates[53], sell: 127, net: -24.70 }]);
  expect(replay().holding).toBeNull();
});
