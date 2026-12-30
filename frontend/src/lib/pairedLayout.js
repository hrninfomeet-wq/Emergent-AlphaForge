import { defaultLayout, normalizeTile, readLayout, validTileSettings } from "./chartLayouts";
import { PAIR_INDICES, validPin } from "./pairedContract";

export const MODE_KEY = "alphaforge.chart.workspace.v1";
export const PAIR_KEY = "alphaforge.chart.pair.v1";

export function readMode() {
  try { return window.localStorage.getItem(MODE_KEY) === "classic" ? "classic" : "paired"; }
  catch { return "paired"; }
}

function freshState(storage) {
  const { state } = readLayout(storage);
  const previous = state.tiles[state.active].instrument;
  const index = PAIR_INDICES.find(item => item.instrument_key === previous.instrument_key || validPin(item, previous));
  const pairs = {};
  for (const item of PAIR_INDICES) {
    const tiles = defaultLayout().tiles.slice(0, 2);
    tiles[0].instrument = item;
    tiles[1].instrument = validPin(item, previous) ? previous : null;
    tiles.forEach(tile => { tile.analysis.showSignalBoxes = false; });
    pairs[item.symbol] = tiles;
  }
  return { version: 1, symbol: index?.symbol || "NIFTY", pairs };
}

function parsePair(raw) {
  const state = JSON.parse(raw);
  if (state.version !== 1 || !PAIR_INDICES.some(item => item.symbol === state.symbol)) throw Error();
  const pairs = {};
  for (const item of PAIR_INDICES) {
    const tiles = state.pairs[item.symbol];
    if (!Array.isArray(tiles) || tiles.length !== 2 || !tiles.every(validTileSettings) ||
        tiles[0].timeframe !== tiles[1].timeframe || tiles[0].instrument.instrument_key !== item.instrument_key ||
        (tiles[1].instrument !== null && !validPin(item, tiles[1].instrument))) throw Error();
    pairs[item.symbol] = tiles.map(normalizeTile);
    pairs[item.symbol][0].instrument = item;
  }
  return { version: 1, symbol: state.symbol, pairs };
}
export function readPair() {
  try {
    const raw = window.localStorage.getItem(PAIR_KEY);
    return { state: raw === null ? freshState(window.localStorage) : parsePair(raw), warning: "" };
  } catch {
    return { state: freshState(null), warning: "Saved pair unavailable. Changes stay in this tab and the original is untouched." };
  }
}

export function savePair(state) {
  try {
    const raw = JSON.stringify(state);
    parsePair(raw);
    window.localStorage.setItem(PAIR_KEY, raw);
    return "";
  } catch { return "Could not save this pair. Changes stay in this tab."; }
}
