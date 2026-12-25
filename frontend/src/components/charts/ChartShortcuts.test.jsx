import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import ChartTerminal from '../../pages/ChartTerminal';
import { defaultLayout, LAYOUT_KEY } from '../../lib/chartLayouts';
import { MODE_KEY, PAIR_KEY, readPair, savePair } from '../../lib/pairedLayout';
import { chartApi } from '../../lib/chartApi';

// Keep the real workspaces, tiles and instrument selection paths. Isolate all feeds.
const mockEmpty = [], mockTrading = { rows: [], mode: 'paper', requestChange: jest.fn() };
let mockReplay;
jest.mock('../../lib/chartApi', () => ({ chartApi: { instruments: jest.fn() } }));
jest.mock('./useChartData', () => instrument => ({ instrument, bars: mockEmpty, positions: mockEmpty, warnings: mockEmpty }));
jest.mock('./useChartTrading', () => () => mockTrading);
jest.mock('./useChartAnalysis', () => ({ __esModule: true, default: () => ({ strategyIds: [] }), useResearchRequest: () => ({}) }));
jest.mock('./useBarReplay', () => () => ({ mode: mockReplay }));
jest.mock('./OptionSignalJournal', () => ({ useOptionSignalJournal: () => ({ items: [] }), CompactResearchState: () => null }));
jest.mock('./S5Observations', () => ({ s5Subject: () => null, useS5Observations: () => ({}) }));
jest.mock('./AstraLiveOverlay', () => ({ useLiveOverlay: () => ({ signals: [] }) }));
jest.mock('./AstraOverlay', () => ({ useAstraOverlay: () => ({ signals: [] }) }));
jest.mock('./PairedSignalBar', () => () => null);
jest.mock('./ChartCanvas', () => () => <canvas />);
jest.mock('./ChartTrading', () => () => <div className="ct-panel"><button>Review ticket</button></div>);
jest.mock('./ChartPositions', () => () => null);
jest.mock('./ChartWatchlist', () => () => null);

const option = { symbol: 'NIFTY 25000 CE', strike: 25000, option_type: 'CE', expiry: '2099-01-01',
  instrument_key: 'NSE_FO|100', kind: 'option', underlying_key: 'NSE_INDEX|Nifty 50', exchange: 'NSE', segment: 'NSE_FO' };
let root, host;
const query = selector => document.querySelector(selector);
const key = async (value, options = {}, target = document.activeElement) => {
  const event = new KeyboardEvent('keydown', { key: value, bubbles: true, cancelable: true, ...options });
  await act(async () => { target.dispatchEvent(event); });
  return event.defaultPrevented;
};
const render = async (mode = 'paired') => {
  localStorage.setItem(MODE_KEY, mode);
  if (mode === 'classic') localStorage.setItem(LAYOUT_KEY, JSON.stringify({ ...defaultLayout(), layout: 'two-columns', active: 1 }));
  else {
    const { state } = readPair();
    state.pairs.NIFTY[1].instrument = option;
    expect(savePair(state)).toBe('');
  }
  await act(async () => root.render(<ChartTerminal />));
};
const settle = () => act(async () => { jest.advanceTimersByTime(250); });
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  localStorage.clear();
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  mockReplay = 'live';
  mockTrading.busy = false;
  chartApi.instruments.mockResolvedValue({ items: [] });
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  expect(mockTrading.requestChange).not.toHaveBeenCalled();
  jest.clearAllMocks();
  jest.useRealTimers();
});

test.each(['paired', 'classic'])('%s acts on the focused chart and Escape restores one layer at a time', async mode => {
  await render(mode);
  const second = query('[data-testid="chart-tile-1"]');
  await act(async () => { second.dispatchEvent(new Event('pointerdown', { bubbles: true })); });
  expect(await key('f')).toBe(true);
  const expanded = () => query('[aria-label="Restore chart 2 to layout"]');
  expect(expanded()).toBeTruthy();
  expect(await key('/')).toBe(true);
  expect(query('.chart-indicator-settings')).toBeTruthy();
  await key('Escape');
  expect(query('.chart-indicator-settings')).toBeNull();
  expect(expanded()).toBeTruthy();
  await key('F');
  expect(expanded()).toBeNull();
  expect(query('[data-testid="chart-tile-1"]')).toBe(second);
  await key('f');
  await key('Escape');
  expect(expanded()).toBeNull();
});

test('search preserves the first key and requires explicit choice of a matching option', async () => {
  await render();
  const before = localStorage.getItem(PAIR_KEY);
  const wrong = { ...option, underlying_key: 'BSE_INDEX|SENSEX', exchange: 'BSE', instrument_key: 'BSE_FO|109', segment: 'BSE_FO' };
  const replacement = { ...option, symbol: 'NIFTY 25100 CE', strike: 25100, instrument_key: 'NSE_FO|110' };
  chartApi.instruments.mockResolvedValueOnce({ items: [wrong] }).mockResolvedValueOnce({ items: [replacement] });
  await key('n');
  const input = query('.chart-key-search input');
  expect(document.activeElement).toBe(input);
  expect(input.value).toBe('n');
  expect([input.selectionStart, input.selectionEnd]).toEqual([1, 1]);
  await key('Enter');
  await settle();
  expect(chartApi.instruments).toHaveBeenCalledWith('n', expect.anything());
  expect(localStorage.getItem(PAIR_KEY)).toBe(before);
  await key('Enter');
  expect(query('.chart-key-search')).toBeNull();
  expect(query('[role="alert"]').textContent).toContain('current pair is unchanged');
  expect(localStorage.getItem(PAIR_KEY)).toBe(before);
  await key('2');
  await settle();
  expect(localStorage.getItem(PAIR_KEY)).toBe(before);
  await key('Enter');
  expect(readPair().state.pairs.NIFTY.map(tile => tile.instrument.instrument_key)).toEqual(['NSE_INDEX|Nifty 50', 'NSE_FO|110']);
});

test('Shift+F preserves F, search Escape retains classic fullscreen, and ? shows shortcuts', async () => {
  await render('classic');
  await key('f');
  await key('F', { shiftKey: true });
  expect(query('.chart-key-search input').value).toBe('F');
  expect(await key('f')).toBe(false);
  await key('Escape');
  expect(query('.chart-key-search')).toBeNull();
  expect(query('.chart-tile-fullscreen')).toBeTruthy();
  await key('?', { shiftKey: true });
  expect(query('.chart-key-search').textContent).toContain('Shift+F');
});

test('classic selection goes through the active tile and Escape restores focus to the opener', async () => {
  await render('classic');
  const opener = query('.chart-tile-active .chart-fullscreen-tile');
  await act(async () => opener.focus());
  await key('s');
  await key('Escape');
  await settle();
  expect(document.activeElement).toBe(opener);
  chartApi.instruments.mockResolvedValueOnce({ items: [option] });
  await key('s');
  await settle();
  await key('Enter');
  const saved = JSON.parse(localStorage.getItem(LAYOUT_KEY));
  expect(saved.tiles.slice(0, 2).map(tile => tile.instrument.symbol)).toEqual(['NIFTY', option.symbol]);
});

test('the paired trade panel retains ownership while a ticket is open', async () => {
  await render();
  await act(async () => query('.pair-trade').click());
  expect(query('.ct-panel')).toBeTruthy();
  for (const value of ['f', '/', 's']) expect(await key(value)).toBe(false);
  expect(query('.ct-panel')).toBeTruthy();
});

test('modified, held, composing, editable, ticket, external focus and modal keys stay local', async () => {
  await render('classic');
  for (const options of [{ ctrlKey: true }, { metaKey: true }, { altKey: true }, { isComposing: true }, { repeat: true }]) {
    expect(await key('f', options)).toBe(false);
  }
  const external = document.createElement('button');
  host.appendChild(external);
  const editor = document.createElement('div');
  editor.setAttribute('contenteditable', 'true');
  query('.chart-terminal').appendChild(editor);
  for (const target of [editor, external, query('.chart-search input'), query('select'), query('.ct-panel button')]) {
    for (const value of ['/', 's', 'F']) expect(await key(value, {}, target)).toBe(false);
  }
  external.setAttribute('role', 'alertdialog');
  for (const value of ['/', 's', 'F']) expect(await key(value)).toBe(false);
  expect(query('.chart-tile-fullscreen, .chart-indicator-settings, .chart-key-search')).toBeNull();
});

test.each(['picking', 'replaying', 'busy'])('%s prevents shortcut changes', async mode => {
  if (mode === 'busy') mockTrading.busy = true;
  else mockReplay = mode;
  await render();
  for (const value of ['f', '/', 's']) expect(await key(value)).toBe(false);
});
