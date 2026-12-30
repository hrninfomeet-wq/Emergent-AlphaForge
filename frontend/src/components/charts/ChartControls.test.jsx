import React, { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import ChartTile from './ChartTile';
import { defaultAnalysisSettings } from '../../lib/chartAnalysisSettings';
import { INDEX_SHORTCUTS } from './chartPresentation';

jest.mock('./ChartCanvas', () => props => <canvas data-plan={props.selectedPlan?.id} data-projection={props.projectionPlan?.id} />);
jest.mock('./useChartData', () => instrument => ({
  instrument, positions: [], bars: [], warnings: [], hasMore: mockHasMore, loadOlder: mockLoad, refresh: mockRefresh,
}));
jest.mock('./useChartAnalysis', () => ({ __esModule: true, default: () => ({ strategyIds: [] }), useResearchRequest: () => ({}) }));
jest.mock('./useBarReplay', () => () => ({ mode: 'live' }));
jest.mock('./OptionSignalJournal', () => ({ __esModule: true, ...jest.requireActual('./OptionSignalJournal'),
  useOptionSignalJournal: (...args) => mockJournal(...args), CompactResearchState: () => null }));
jest.mock('./S5Observations', () => ({ s5Subject: () => ({}), useS5Observations: () => ({ enabled: false }) }));
jest.mock('./AstraLiveOverlay', () => ({ useLiveOverlay: () => ({ signals: [], enabled: false }) }));
jest.mock('./AstraOverlay', () => ({ useAstraOverlay: () => ({ signals: [], enabled: false }) }));
jest.mock('./OrderFlow', () => ({ useOrderFlow: () => ({ signals: [] }), pressureSymbol: () => 'NIFTY',
  FlowStatus: () => <span>Paper status</span>, FlowComparison: () => null }));

const index = INDEX_SHORTCUTS[0];
const option = { kind: 'option', symbol: 'NIFTY 25000 CE', strike: 25000, option_type: 'CE',
  instrument_key: 'NSE_FO|123', underlying_key: index.instrument_key, expiry: '2099-01-01' };
const mockRefresh = jest.fn(), mockLoad = jest.fn();
const mockJournal = jest.fn(() => ({ items: [] }));
let root, host, portal, mockHasMore;
const query = selector => host.querySelector(selector);
const named = label => query('[aria-label="' + label + '"]');
const button = text => [...host.querySelectorAll('button')].find(el => el.textContent.startsWith(text));
const click = element => act(async () => element.click());
const visible = element => !!element && !element.closest('[hidden]');

function Tile({ instrument, paired, verified = option }) {
  const [tile, setTile] = useState({ instrument, configs: [], timeframe: '1m',
    analysis: { ...defaultAnalysisSettings(), showSignalBoxes: false } });
  return <ChartTile active tile={tile} now={Date.now()} index={instrument === index ? 0 : 1}
    onData={() => {}} onChange={patch => setTile(previous => ({ ...previous, ...patch }))}
    trading={{}} tradingRows={[]} pair={paired ? { research: portal, toolbar: portal, panel: 'signals', option: verified } : undefined} />;
}

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  mockJournal.mockReturnValue({ items: [] });
  mockHasMore = true;
  host = document.createElement('div');
  const mount = document.createElement('div');
  portal = document.createElement('div');
  portal.className = 'pair-panel';
  host.append(mount, portal);
  root = createRoot(mount);
});
afterEach(() => act(() => root.unmount()));

test.each([index, option])('paired %j reveals the chosen panel below its trigger and retains settings', async instrument => {
  const contract = { instrument_key: option.instrument_key, strike: option.strike, expiry: option.expiry, side: 'CE' };
  const plan = { symbol: 'NIFTY', id: 'matching', status: 'research', setup: 'sweep_retest', side: 'CE', decision_ms: Date.now(), contract };
  const others = [{ instrument_key: 'NSE_FO|456' }, { strike: 25100 }, { expiry: '2099-01-08' }, { side: 'PE' }]
    .map((patch, i) => ({ ...plan, id: String(i), contract: { ...contract, ...patch } }));
  mockJournal.mockReturnValue({ items: [plan, ...others], snapshot: {} });
  await act(async () => root.render(<Tile paired instrument={instrument} />));
  const canvas = query('canvas');
  await click(button('Research'));
  const overlay = button('Overlays & forecast'), journal = button('Option signals');
  for (const trigger of [overlay, journal]) trigger.getBoundingClientRect = () => ({ top: 255 - portal.scrollTop });
  await click(overlay);
  expect(portal.scrollTop).toBeGreaterThan(0);
  expect(visible(named('Next-close forecast'))).toBe(true);
  expect(named('Next-close forecast').closest('.chart-research-body').id).toBe(overlay.getAttribute('aria-controls'));
  await click(named('Next-close forecast'));
  portal.scrollTop = 0;
  await click(journal);
  expect(portal.scrollTop).toBeGreaterThan(0);
  expect(visible(named('Next-close forecast'))).toBe(false);
  expect(visible(named('NIFTY option signal journal'))).toBe(true);
  expect(named('Journaled plans').querySelectorAll('button')).toHaveLength(instrument === option ? 1 : 5);
  expect(mockJournal).toHaveBeenLastCalledWith('NIFTY', instrument === index, instrument === option);
  if (instrument === option) {
    expect(canvas.hasAttribute('data-plan')).toBe(false);
    expect(canvas.hasAttribute('data-projection')).toBe(false);
    expect(query('.option-journal').textContent).toContain('NIFTY 25000 CE');
  }
  await click(button('Display'));
  expect(visible(named('NIFTY option signal journal'))).toBe(false);
  await click(button('Research'));
  expect(visible(named('NIFTY option signal journal'))).toBe(true);
  await click(overlay);
  expect(named('Next-close forecast').checked).toBe(true);
  expect(visible(named('NIFTY option signal journal'))).toBe(false);
  await click(overlay);
  expect(visible(named('Next-close forecast'))).toBe(false);
  expect(query('canvas')).toBe(canvas);
});

test('the contract journal is suppressed for unverified or stale paired pins', async () => {
  for (const verified of [null, { ...option, expiry: '2099-01-08' }]) {
    await act(async () => root.render(<Tile paired instrument={option} verified={verified} />));
    expect(button('Option signals')).toBeUndefined();
  }
});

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
