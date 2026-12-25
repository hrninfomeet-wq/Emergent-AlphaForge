import React, { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import ChartTile from './ChartTile';
import { defaultAnalysisSettings } from '../../lib/chartAnalysisSettings';
import { INDEX_SHORTCUTS } from './chartPresentation';

jest.mock('./ChartCanvas', () => () => <canvas />);
jest.mock('./useChartData', () => instrument => ({
  instrument, positions: [], bars: [], warnings: [], hasMore: mockHasMore, loadOlder: mockLoad, refresh: mockRefresh,
}));
jest.mock('./useChartAnalysis', () => ({ __esModule: true, default: () => ({ strategyIds: [] }), useResearchRequest: () => ({}) }));
jest.mock('./useBarReplay', () => () => ({ mode: 'live' }));
jest.mock('./OptionSignalJournal', () => ({ useOptionSignalJournal: () => ({ items: [] }), CompactResearchState: () => null }));
jest.mock('./S5Observations', () => ({ s5Subject: () => ({}), useS5Observations: () => ({ enabled: false }) }));
jest.mock('./AstraLiveOverlay', () => ({ useLiveOverlay: () => ({ signals: [], enabled: false }) }));
jest.mock('./AstraOverlay', () => ({ useAstraOverlay: () => ({ signals: [], enabled: false }) }));
jest.mock('./OrderFlow', () => ({ useOrderFlow: () => ({ signals: [] }), pressureSymbol: () => 'NIFTY',
  FlowStatus: () => <span>Paper status</span>, FlowComparison: () => null }));

const index = INDEX_SHORTCUTS[0];
const option = { kind: 'option', symbol: 'NIFTY 25000 CE', strike: 25000, option_type: 'CE',
  instrument_key: 'NSE_FO|123', underlying_key: index.instrument_key, expiry: '2099-01-01' };
const mockRefresh = jest.fn(), mockLoad = jest.fn();
let root, host, portal, mockHasMore;
const query = selector => host.querySelector(selector);
const named = label => query('[aria-label="' + label + '"]');
const button = text => [...host.querySelectorAll('button')].find(el => el.textContent.startsWith(text));
const click = element => act(async () => element.click());
const visible = element => !!element && !element.closest('[hidden]');

function Tile({ instrument, paired }) {
  const [tile, setTile] = useState({ instrument, configs: [], timeframe: '1m',
    analysis: { ...defaultAnalysisSettings(), showSignalBoxes: false } });
  return <ChartTile active tile={tile} now={Date.now()} index={instrument === index ? 0 : 1}
    onData={() => {}} onChange={patch => setTile(previous => ({ ...previous, ...patch }))}
    trading={{}} tradingRows={[]} pair={paired ? { research: portal, toolbar: portal, panel: 'signals' } : undefined} />;
}

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  mockHasMore = true;
  host = document.createElement('div');
  const mount = document.createElement('div');
  portal = document.createElement('div');
  host.append(mount, portal);
  root = createRoot(mount);
});
afterEach(() => act(() => root.unmount()));

test.each([[true, index], [true, option], [false, index], [false, option]])(
  'paired=%s, %j keeps independent controls secondary and preserves their state',
  async (paired, instrument) => {
    await act(async () => root.render(<Tile paired={paired} instrument={instrument} />));
    const canvas = query('canvas');
    expect(visible(named('ASTRA Live'))).toBe(true);
    expect(visible(named('ASTRA Replay'))).toBe(true);
    expect(visible(named('Drawing tools'))).toBe(true);
    expect(visible(button('Indicators'))).toBe(true);
    expect(query('.chart-details')).toBeNull();
    const premium = instrument === index ? 'Premium signals · Flow v2' : 'Premium signals';
    for (const label of [premium, 'S5 current expiry observations', 'Order flow · Paper', 'Live pattern analysis']) {
      expect(visible(named(label))).toBe(false);
    }
    expect(visible(named('Strategy research signal display'))).toBe(false);
    await click(button('Research'));
    expect(visible(named('Independent studies'))).toBe(true);
    expect(visible(button('Overlays & forecast'))).toBe(true);
    expect(visible(named(premium))).toBe(true);
    expect(visible(named('Order flow · Paper'))).toBe(true);
    await click(named(premium));
    if (instrument === option) {
      const study = named('Premium signal study');
      expect(study.value).toBe('pullback');
      await act(async () => {
        study.value = 'flow';
        study.dispatchEvent(new Event('change', { bubbles: true }));
      });
    }
    expect(visible(named('Strict sideways filter'))).toBe(true);
    await click(named('Order flow · Paper'));
    expect(query('.chart-study-count').textContent).toBe('2');
    await click(button('Display'));
    expect(visible(named('Independent studies'))).toBe(false);
    expect(visible(named('Strategy research signal display'))).toBe(true);
    expect(named('Signal box transparency')).toBeNull();
    await click(query('.chart-signal-box-controls input[type=checkbox]'));
    expect(visible(named('Signal box transparency'))).toBe(true);
    await click(named('Refresh chart history and positions'));
    await click(button('Load earlier'));
    expect(mockRefresh).toHaveBeenCalledTimes(1);
    expect(mockLoad).toHaveBeenCalledTimes(1);
    await click(button('Research'));
    expect(visible(named('Signal box transparency'))).toBe(false);
    expect(named('Order flow · Paper').checked).toBe(true);
    expect(named(premium).checked).toBe(true);
    expect(query('canvas')).toBe(canvas);
  });

test('a complete history omits the inactive load button and keeps the source visible on demand', async () => {
  mockHasMore = false;
  await act(async () => root.render(<Tile paired instrument={index} />));
  await click(button('Display'));
  expect(button('Load earlier')).toBeUndefined();
  expect(visible(query('.chart-history-status'))).toBe(true);
});
