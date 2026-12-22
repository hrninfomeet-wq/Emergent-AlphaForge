import copy
from datetime import datetime, timezone
import pandas as pd
import pytest
from app.chart_analysis import analyze_closed_bars, analysis_catalog

INST = {'instrument_key': 'NSE_INDEX|Nifty 50', 'kind': 'index'}
START = int(datetime(2026, 11, 4, 3, 45, tzinfo=timezone.utc).timestamp())

def candles(n=80):
    return [{'time': START + i*60, 'open': 100., 'high': 101., 'low': 99., 'close': 100., 'volume': None} for i in range(n)]

def test_catalog_scope_and_orderflow():
    catalog = analysis_catalog(INST, '1m')
    byid = {x['id']: x for x in catalog['strategies']}
    assert byid['smc_liquidity_sweep_fvg']['available']
    assert not byid['premium_momentum']['available'] and 'premium' in byid['premium_momentum']['reason']
    assert not next(x for x in catalog['overlays'] if x['id'] == 'volume_imbalance')['available']
    assert analysis_catalog(INST, '5m')['overlays'][0]['available']
    assert not analysis_catalog({'instrument_key':'NSE_EQ|ABC', 'kind':'equity'}, '1m')['strategies'][0]['available']

def test_deterministic_signal_closed_prefix_and_no_future_leak():
    bars = candles(); bars[-1].update(low=95., close=100.)
    result = analyze_closed_bars(bars, INST, '1m', 'smc_liquidity_sweep_fvg')
    sig = result['strategy']['signals'][0]
    assert sig['direction'] == 'CE' and sig['time'] == bars[-1]['time']
    assert 'sweep low+reclaim' in sig['reasons']
    extended = bars + [{'time': bars[-1]['time']+60, 'open':100., 'high':102., 'low':98., 'close':101., 'volume':None}]
    assert analyze_closed_bars(extended[:-1], INST, '1m', 'smc_liquidity_sweep_fvg') == result
    assert all(m['time'] <= bars[-1]['time'] for o in result['overlays'].values() for m in o['markers'])

def test_support_warmup_and_unsupported():
    for sid in ('premium_momentum', 'arbitrary_plugin'):
        result = analyze_closed_bars(candles(), INST, '1m', sid)['strategy']
        assert result['status'] == 'unavailable' and result['reason'] and not result['signals']
    assert analyze_closed_bars(candles(10), INST, '1m', 'fibonacci_pullback')['strategy']['status'] == 'unavailable'
    assert analyze_closed_bars(candles(), {'instrument_key':'BSE_FO|1','kind':'option'}, '1m', 'fibonacci_pullback')['strategy']['status'] == 'unavailable'
    assert analyze_closed_bars(candles(), INST, '5m', 'fibonacci_pullback')['strategy']['status'] == 'unavailable'


SENSEX = {'instrument_key': 'BSE_INDEX|SENSEX', 'kind': 'index'}
ATM_FLOW = 'atm_premium_flow_scalp'
SENSEX_VWAP = 'sensex_vwap_mean_reversion'


@pytest.mark.parametrize(('instrument', 'tf', 'allowed'), [
    (INST, '1m', {ATM_FLOW}),
    (SENSEX, '1m', {ATM_FLOW, SENSEX_VWAP}),
    ({'instrument_key': 'NSE_INDEX|Nifty Bank', 'kind': 'index'}, '1m', set()),
    ({'instrument_key': 'BSE_FO|1', 'kind': 'option'}, '1m', set()),
    (SENSEX, '5m', {ATM_FLOW, SENSEX_VWAP}),
])
def test_replay_scope_agrees_with_catalog(instrument, tf, allowed):
    items = analysis_catalog(instrument, tf)['strategies']
    assert {s['id'] for s in items if s['available']} & {ATM_FLOW, SENSEX_VWAP} == allowed
    for sid in [ATM_FLOW, SENSEX_VWAP]:
        # The 5m view requests the same server-side 1m signals.
        result = analyze_closed_bars([], instrument, '1m' if tf == '5m' else tf, sid)['strategy']
        assert result['signal_mode'] == 'snapshot'
        assert result['status'] == ('waiting' if sid in allowed else 'unavailable')


def rising_candles(n=110):
    bars = candles(n)
    for i, row in enumerate(bars):
        p = 1000 + i * .7 - (1.8 if i % 7 == 0 else 0)
        row.update(open=p - .1, high=p + .4, low=p - .7, close=p)
    return bars


def test_atm_flow_replays_exact_minutes_and_withdraws_corrected_signals():
    bars = rising_candles()
    flow = pd.DataFrame([{
        'ts': b['time'] * 1000, 'ce_volume_z': 4 if i in (45, 95) else 0,
        'pe_volume_z': 0, 'ce_oi_delta_z': 0, 'pe_oi_delta_z': 0,
        'ce_volume': 110, 'pe_volume': 100, 'atm_volume_median_20d': 200,
    } for i, b in enumerate(bars)])
    def replay(data, window=bars):
        return analyze_closed_bars(window, INST, '1m', ATM_FLOW, option_flow=data)['strategy']
    full = replay(flow.iloc[::-1])
    assert full['status'] == 'ready'
    assert [(s['time'], s['direction'], s['price']) for s in full['signals']] == [
        (bars[i]['time'], 'CE', bars[i]['close']) for i in (45, 95)]
    assert replay(flow, bars[:46])['signals'] == full['signals'][:1]
    # Missing data for the last candle is distinct from a valid quiet minute.
    # The previous qualifying minutes remain visible. A corrected earlier
    # z-score removes its arrow from the next authoritative snapshot.
    waiting = replay(flow.iloc[:-1])
    assert waiting['status'] == 'waiting' and 'ATM option data' in waiting['reason']
    assert waiting['signals'] == full['signals']
    flow.loc[45, 'ce_volume_z'] = 0
    assert replay(flow)['signals'] == full['signals'][1:]
    assert replay(None)['status'] == 'waiting'


def test_sensex_vwap_uses_default_plugin_without_option_flow_and_respects_session_gaps():
    from app.chart_analysis import _frame
    from app.indicators import precompute_all_indicators
    from app.strategies.base import build_live_eval_ctx
    from app.strategies.plugins.sensex_vwap_mean_reversion import SensexVWAPMeanReversion

    bars = rising_candles()
    def replay(window):
        return analyze_closed_bars(window, SENSEX, '1m', SENSEX_VWAP)['strategy']
    full = replay(bars)
    assert full['status'] == 'ready' and full['signals']
    marker = full['signals'][len(full['signals']) // 2]
    cutoff = next(i for i, b in enumerate(bars) if b['time'] == marker['time'])
    prefix = bars[:cutoff + 1]
    # Re-evaluate the same closed prefix directly through the plugin and its
    # canonical single-bar context, independently of the chart replay loop.
    plugin = SensexVWAPMeanReversion()
    params = plugin.default_params()
    frame = precompute_all_indicators(_frame(prefix), params)
    ctx = build_live_eval_ctx(plugin, frame, cutoff, 'SENSEX', params)
    signal = plugin.evaluate(frame.iloc[-1], frame.iloc[-2], params, ctx)
    assert marker['direction'] == signal.direction and marker['reasons'] == signal.reasons
    assert replay(prefix)['signals'] == [s for s in full['signals'] if s['time'] <= marker['time']]
    assert replay(bars[1:])['status'] == 'waiting' and not replay(bars[1:])['signals']
    gap = replay(prefix + bars[cutoff + 2:])
    assert gap['status'] == 'waiting' and gap['signals'] == replay(prefix)['signals']

def test_invalid_inputs_rejected_and_gap_prevents_signal():
    bars = candles(); bars[20]['time'] = bars[19]['time']
    with pytest.raises(ValueError): analyze_closed_bars(bars, INST, '1m')
    bars = candles(); bars[-1]['high'] = 90
    with pytest.raises(ValueError): analyze_closed_bars(bars, INST, '1m')
    bars = candles(); bars = bars[:50] + [{**b, 'time':b['time']+60} for b in bars[50:]]
    result = analyze_closed_bars(bars, INST, '1m', 'fibonacci_pullback')
    assert result['strategy']['status'] == 'unavailable' and 'gap' in result['strategy']['reason']

def test_fvg_zone_begins_at_detection_not_prior_bar():
    bars = candles(); bars[-1] = {**bars[-1], 'open':104., 'high':106., 'low':103., 'close':105.}
    zone = analyze_closed_bars(bars, INST, '1m')['overlays']['fvg']['zones'][0]
    assert zone['start'] == bars[-1]['time'] and zone['low'] == 101. and zone['high'] == 103.


def test_higher_timeframe_patterns_and_derivative_auction_are_not_suppressed():
    bars = candles(30)
    for i, b in enumerate(bars): b['time'] = START + 300 * i
    bars[-1].update(open=104., high=106., low=103., close=105.)
    result = analyze_closed_bars(bars, INST, '5m', 'smc_liquidity_sweep_fvg')
    assert result['overlays']['fvg']['zones'][0]['start'] == bars[-1]['time']
    assert result['strategy']['status'] == 'unavailable'
    bars = candles(30)
    for i, b in enumerate(bars): b['time'] = START + (335 + i) * 60
    bars[-1].update(open=104., high=106., low=103., close=105.)
    derivative = analyze_closed_bars(bars, {'kind':'option'}, '1m')
    assert derivative['overlays']['fvg']['zones'][0]['start'] == bars[-1]['time']

def test_historical_markers_are_prefix_invariant_and_imports_are_read_only():
    import ast
    from pathlib import Path
    bars = candles()
    bars[50].update(open=100., high=101., low=95., close=100.)
    prefix = analyze_closed_bars(bars[:60], INST, '1m')
    full = analyze_closed_bars(bars, INST, '1m')
    cutoff = bars[59]['time']
    for concept in ('patterns', 'displacement', 'structure_breaks'):
        assert prefix['overlays'][concept]['markers'] == [m for m in full['overlays'][concept]['markers'] if m['time'] <= cutoff]
    tree = ast.parse(Path('backend/app/chart_analysis.py').read_text())
    imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module]
    assert not any(x.startswith(('app.runtime', 'app.live', 'app.backtest', 'app.strategy_deployments', 'app.upstox_client')) for x in imports)

def test_premium_discount_drawable_only_after_range_is_known():
    bars = candles()
    overlay = analyze_closed_bars(bars, INST, '1m')['overlays']['premium_discount']
    assert overlay['lines'][0]['price'] == 100
    discount, premium = overlay['zones']
    assert (discount['low'], discount['high'], premium['low'], premium['high']) == (99, 100, 100, 101)
    assert discount['start'] == bars[1]['time'] and discount['end'] == bars[-1]['time']
    assert premium['start'] == discount['start'] and all(z['color'].startswith('#') for z in overlay['zones'])
    assert analyze_closed_bars(bars[:1], INST, '1m')['overlays']['premium_discount']['zones'] == []

def test_transitive_analysis_run_blocks_execution_imports_and_discovery():
    import os
    import subprocess
    import sys
    source = r'''
import builtins
real_import = builtins.__import__
forbidden = ('app.runtime', 'app.live', 'app.backtest', 'app.strategy_deployments', 'app.upstox_client', 'app.optimizer', 'app.routers')
def guarded(name, *args, **kwargs):
    if any(name == prefix or name.startswith(prefix + '.') for prefix in forbidden):
        raise AssertionError('Forbidden import: ' + name)
    return real_import(name, *args, **kwargs)
builtins.__import__ = guarded
from app.strategies.base import StrategyRegistry
StrategyRegistry.auto_discover = lambda self: (_ for _ in ()).throw(AssertionError('Unexpected plugin discovery'))
from app.chart_analysis import analyze_closed_bars
bars = [dict(time=1793763900+i*60, open=100., high=101., low=99., close=100., volume=None) for i in range(80)]
bars[-1]['low'] = 95.
result = analyze_closed_bars(bars, {'instrument_key':'NSE_INDEX|Nifty 50','kind':'index'}, '1m', 'smc_liquidity_sweep_fvg')
assert result['strategy']['status'] == 'ready'
'''
    result = subprocess.run([sys.executable, '-c', source], env=os.environ.copy(), capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
