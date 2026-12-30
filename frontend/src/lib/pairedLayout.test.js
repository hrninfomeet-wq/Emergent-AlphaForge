import { defaultLayout, LAYOUT_KEY } from "./chartLayouts";
import { MODE_KEY, PAIR_KEY, readMode, readPair, savePair } from "./pairedLayout";
import { PAIR_INDICES, validPin, sessionDate } from "./pairedContract";
import { pairedTimeline } from "./pairedTimeline";

const option = { kind: "option", instrument_key: "BSE_FO|825285", name: "SENSEX", symbol: "SENSEX 82400 PE",
  exchange: "BSE", segment: "BSE_FO", underlying_key: "BSE_INDEX|SENSEX", expiry: "2026-12-24", strike: 82400, option_type: "PE" };

beforeEach(() => localStorage.clear());
test("paired is the default, preserves Classic and can resume a previously selected exact option", () => {
  const original = defaultLayout();
  original.tiles[0].instrument = option;
  original.tiles[0].analysis.premiumSignals = true;
  const legacy = JSON.stringify(original);
  localStorage.setItem(LAYOUT_KEY, legacy);
  expect(readMode()).toBe("paired");
  const { state } = readPair();
  expect(state.symbol).toBe("SENSEX");
  expect(state.pairs.NIFTY[1].instrument).toBeNull();
  expect(state.pairs.SENSEX[1].instrument).toEqual(option);
  expect(state.pairs.SENSEX[1].analysis.premiumSignals).toBe(false);
  state.pairs.SENSEX.forEach(tile => { tile.timeframe = "5m"; });
  expect(savePair(state)).toBe("");
  expect(readPair().state.pairs.SENSEX[0].timeframe).toBe("5m");
  expect(readPair().state.pairs.NIFTY[0].timeframe).toBe("1m");
  localStorage.setItem(MODE_KEY, "classic");
  expect(readMode()).toBe("classic");
  expect(localStorage.getItem(LAYOUT_KEY)).toBe(legacy);
});

test("invalid saved identities and split timeframes never overwrite the last valid pair", () => {
  const { state } = readPair();
  expect(savePair(state)).toBe("");
  const good = localStorage.getItem(PAIR_KEY);
  state.pairs.NIFTY[1].instrument = option;
  expect(savePair(state)).toBeTruthy();
  state.pairs.NIFTY[1].instrument = null;
  state.pairs.NIFTY[0].timeframe = "5m";
  expect(savePair(state)).toBeTruthy();
  expect(localStorage.getItem(PAIR_KEY)).toBe(good);
  localStorage.setItem(PAIR_KEY, "{");
  expect(readPair().warning).toBeTruthy();
  expect(localStorage.getItem(PAIR_KEY)).toBe("{");
});

test("calendar and venue guard use the IST day, including midnight", () => {
  expect(sessionDate(Date.parse("2026-12-24T18:29:59Z"))).toBe("2026-12-24");
  expect(sessionDate(Date.parse("2026-12-24T18:30:00Z"))).toBe("2026-12-25");
  const sensex = PAIR_INDICES.find(item => item.symbol === "SENSEX");
  for (const bad of [{ expiry: "2026-02-30" }, { strike: 0 }, { option_type: "CALL" },
    { instrument_key: "NSE_FO|123" }, { segment: "NSE_FO" }, { underlying_key: null }]) {
    expect(validPin(sensex, { ...option, ...bad })).toBe(false);
  }
});

function runtime(times, bounds) {
  const result = { setCrosshair: jest.fn() };
  result.timeScale = {
    getVisibleRange: () => ({ from: 90, to: 150 }), getVisibleLogicalRange: () => bounds,
    timeToIndex: t => times[t] ?? null, setVisibleLogicalRange: jest.fn(),
    subscribeVisibleLogicalRangeChange: cb => { result.emit = cb; },
    unsubscribeVisibleLogicalRangeChange: jest.fn(),
  };
  return result;
}

test("time-link uses timestamp bounds, preserves right whitespace, and only follows the user-controlled pane", () => {
  const link = pairedTimeline();
  const a = runtime({ 90: 55, 150: 61 }, { from: 54.5, to: 66 });
  const b = runtime({ 90: 14, 150: 18 }, { from: 14, to: 18 });
  link.attach(0, a);
  link.attach(1, b);
  a.emit();
  expect(b.timeScale.setVisibleLogicalRange).toHaveBeenCalledWith({ from: 13.5, to: 23 });
  b.emit();
  expect(a.timeScale.setVisibleLogicalRange).not.toHaveBeenCalled();
  link.lead(1);
  b.emit();
  expect(a.timeScale.setVisibleLogicalRange).toHaveBeenCalledWith({ from: 55, to: 61 });
  link.crosshair(0, 103);
  expect(b.setCrosshair).toHaveBeenCalledWith(103);
  link.sync(false);
  link.crosshair(0, 104);
  b.emit();
  expect(a.timeScale.setVisibleLogicalRange).toHaveBeenCalledTimes(1);
  expect(b.setCrosshair).toHaveBeenCalledTimes(1);
  link.attach(1, null);
  expect(b.timeScale.unsubscribeVisibleLogicalRangeChange).toHaveBeenCalledWith(b.emit);
  const c = runtime({}, { from: 0, to: 10 });
  link.attach(1, c);
  link.lead(0);
  link.sync(true);
  expect(c.timeScale.setVisibleLogicalRange).not.toHaveBeenCalled();
});
