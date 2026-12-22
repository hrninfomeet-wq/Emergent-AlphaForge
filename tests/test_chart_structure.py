from datetime import datetime

import pytest

from app.chart_analysis import analyze_closed_bars
from app.chart_structure import live_structure
from app.chart_data import _aggregate
from app.chart_research import closed_bars


START = int(datetime.fromisoformat('2026-12-03T09:15:00+05:30').timestamp())
NIFTY = {'kind': 'index', 'instrument_key': 'NSE_INDEX|Nifty 50'}


def candles(highs, lows, step=60):
    return [dict(time=START + i * step, open=100., high=high, low=low, close=100.)
            for i, (high, low) in enumerate(zip(highs, lows))]


def triangle_candles(step):
    return candles([101, 102, 115, 104, 103, 102, 101, 103, 110, 104, 103, 102, 101, 101],
                   [99, 98, 97, 96, 92, 85, 91, 95, 98, 96, 94, 90, 95, 97], step)


@pytest.mark.parametrize(('tf', 'step'), [('1m', 60), ('5m', 300)])
def test_triangle_becomes_known_only_after_both_pivots_confirm(tf, step):
    bars = triangle_candles(step)
    early = [live_structure(bars[:i], NIFTY, tf) for i in range(1, len(bars))]
    assert not any(s['pattern'] or s['triangle_break'] for s in early)
    assert not early[3]['lines']
    assert early[4]['lines'][0]['to_time'] == bars[2]['time']
    assert early[4]['lines'][0]['confirmed_time'] == bars[4]['time']
    final = analyze_closed_bars(bars, NIFTY, tf)['live_structure']
    pattern = final['pattern']
    assert pattern['kind'] == 'converging_triangle'
    assert pattern['time'] == bars[-1]['time']
    assert pattern['lower'] < 100 < pattern['upper']
    # A close outside the converging guides ends this formation, even if it
    # subsequently returns inside the two original horizontal swing prices.
    breach = {**bars[-1], 'time': bars[-1]['time'] + step, 'close': 107., 'high': 108.}
    retrace = {**bars[-1], 'time': breach['time'] + step}
    assert not live_structure([*bars, breach, retrace], NIFTY, tf)['pattern']


@pytest.mark.parametrize(('tf', 'step'), [('1m', 60), ('5m', 300)])
@pytest.mark.parametrize(('close', 'kind', 'boundary'), [
    (107., 'triangle_up', 105.), (91., 'triangle_down', 92.5),
    (111., 'triangle_up', 105.), (89., 'triangle_down', 92.5),
])
def test_triangle_break_uses_previous_guides_only_on_first_closed_exit(tf, step, close, kind, boundary):
    bars = triangle_candles(step)
    stamp = bars[-1]['time'] + step
    breach = dict(time=stamp, open=100., high=max(101., close), low=min(97., close), close=close)
    history = dict(bars=[*bars, breach], requested_at_ms=(stamp + step) * 1000, instrument=NIFTY)
    before = live_structure(closed_bars(history, tf, stamp + step - 1), NIFTY, tf)
    assert before['pattern'] and not before['triangle_break']
    after = live_structure(closed_bars(history, tf, stamp + step), NIFTY, tf)
    assert after['triangle_break'] == dict(kind=kind, time=stamp, price=boundary, close=close)
    assert not after['pattern']
    # Only the more extreme closes also retire a horizontal pivot at 110 or 90.
    assert bool(after['event']) == (close > 110 or close < 90)
    later = live_structure([*bars, breach, dict(breach, time=stamp + step)], NIFTY, tf)
    assert not later['triangle_break']
    assert not live_structure([*bars, dict(breach, time=stamp + step)], NIFTY, tf)['triangle_break']


@pytest.mark.parametrize('close', [100., 105., 92.5])
def test_triangle_wicks_and_exact_touches_do_not_confirm_a_direction(close):
    bars = triangle_candles(60)
    wick = dict(time=bars[-1]['time'] + 60, open=100., high=109., low=91., close=close)
    assert not live_structure([*bars, wick], NIFTY, '1m')['triangle_break']


def test_decimal_touch_is_not_a_break_despite_binary_roundoff():
    bars = triangle_candles(60)
    bars[2]['high'], bars[8]['high'] = 115.05, 110.10
    # Six bars later the guide is exactly 110.10 - (115.05 - 110.10).
    touch = dict(time=bars[-1]['time'] + 60, open=100., high=106., low=99., close=105.15)
    assert live_structure(bars, NIFTY, '1m')['pattern']
    assert not live_structure([*bars, touch], NIFTY, '1m')['triangle_break']


def test_guides_meeting_at_apex_cannot_establish_break_direction():
    bars = triangle_candles(60)
    bars[8]['high'] = 107.5
    bars[10]['low'], bars[11]['low'], bars[12]['low'] = 96., 95., 96.
    assert live_structure(bars, NIFTY, '1m')['pattern']
    # Both guides reach 100 on this bar.
    apex = dict(time=bars[-1]['time'] + 60, open=100., high=104., low=99., close=103.)
    assert not live_structure([*bars, apex], NIFTY, '1m')['triangle_break']


def test_rejection_break_and_reset_on_data_gap():
    rows = candles([101, 102, 105, 103, 102, 106, 108], [99] * 7)
    snapshot = live_structure(rows[:6], NIFTY, '1m')
    assert snapshot['event'] == {'kind': 'high_rejection', 'time': rows[5]['time'], 'price': 105}
    rows[6]['close'] = 107
    broken = live_structure(rows, NIFTY, '1m')
    assert broken['event'] == {'kind': 'bullish_break', 'time': rows[6]['time'], 'price': 105}
    assert not any(line['kind'] == 'resistance' for line in broken['lines'])
    for gap in (120, 86400):
        reset = live_structure([*rows, {**rows[-1], 'time': rows[-1]['time'] + gap}], NIFTY, '1m')
        assert not reset['lines'] and not reset['event'] and not reset['pattern']


def test_simultaneous_reclaims_and_unconfirmed_flat_prices_do_not_pick_a_side():
    rows = candles([101, 102, 105, 103, 102, 103], [99, 98, 95, 97, 98, 98])
    rows[-1].update(high=106, low=94)
    assert live_structure(rows, NIFTY, '1m')['event'] is None
    flat = candles([100] * 9, [100] * 9)
    assert not live_structure(flat, NIFTY, '1m')['lines']
    assert live_structure(flat, NIFTY, '1d') is None


def test_missing_inner_minute_is_visible_as_history_but_excluded_from_research():
    rows = [dict(row, volume=None) for row in candles([101] * 10, [99] * 10)]
    saved = _aggregate([*rows[:2], *rows[3:]], '5m', from_minutes=True)
    assert len(saved) == 2 and saved[0]['incomplete_minutes']
    assert 'incomplete_minutes' not in saved[1]
    now = START + 600
    history = dict(bars=_aggregate(saved, '5m'), incomplete_buckets=[START], requested_at_ms=now * 1000, instrument=NIFTY)
    assert [r['time'] for r in closed_bars(history, '5m', now)] == [START + 300]
