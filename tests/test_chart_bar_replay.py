from datetime import datetime
from types import SimpleNamespace

import pytest

from app.chart_analysis import analyze_closed_bars
from app.chart_data import _aggregate
from app.chart_research import ChartResearchService, forecast_candidate
from app.chart_strategy_ledger import StrategyLedger


START = int(datetime.fromisoformat('2026-12-03T09:15:00+05:30').timestamp())
SENSEX = {'kind': 'index', 'instrument_key': 'BSE_INDEX|SENSEX'}
RULE = 'sensex_sweep_reclaim'


def candle(i, step=60, **kwargs):
    return {**dict(time=START + i * step, open=100., high=101., low=99., close=100., volume=None), **kwargs}


class History:
    def __init__(self, bars, read_time, incomplete=()):
        self.bars, self.read_time, self.incomplete = bars, read_time, incomplete

    async def resolve(self, key):
        assert key == SENSEX['instrument_key']
        return SENSEX

    async def history(self, key, timeframe, *, before, limit):
        return dict(instrument=SENSEX, bars=self.bars, requested_at_ms=self.read_time * 1000,
                    incomplete_buckets=self.incomplete, volume_available=False)


@pytest.mark.asyncio
async def test_replay_forecast_and_drawings_see_only_closed_prefix():
    bars = [candle(i, 300, high=102 + i % 7, low=93 + i % 5, close=98 + i % 4) for i in range(60)]
    cursor, end, now = bars[49]['time'], bars[58]['time'], bars[-1]['time'] + 300
    service = ChartResearchService(history=History(bars, now), clock=lambda: now, journal=object())
    frame = await service.replay(SENSEX['instrument_key'], '5m', cursor, end, [], True)
    assert frame['clock_ms'] == (cursor + 300) * 1000
    assert frame['timeline'] == [bar['time'] for bar in bars[:59]]
    assert frame['bars'] == bars[:50]
    expected = analyze_closed_bars(bars[:50], SENSEX, '5m')
    for field in ('overlays', 'live_structure'):
        assert frame['analysis'][field] == expected[field]
    forecast = forecast_candidate(bars[:50], '5m', cursor + 300, SENSEX)
    assert forecast['status'] == 'candidate'
    assert frame['analysis']['prediction'] == {**forecast, 'status': 'replay', 'timeframe': '5m'}
    bars[50].update(open=12300., high=12400., low=12200., close=12350.)
    assert await service.replay(SENSEX['instrument_key'], '5m', cursor, end, [], True) == frame


@pytest.mark.asyncio
async def test_five_minute_replay_reconstructs_minute_signals_and_exits_without_journal_writes(monkeypatch):
    minutes = [candle(i) for i in range(26)]
    minutes[17] = candle(17, open=98.8, low=98.5, close=100.6)
    minutes[22] = candle(22, open=103., high=107., low=101., close=106.)
    bars = _aggregate(minutes, '5m', from_minutes=True)
    now = START + 29 * 60
    incomplete = [bars[-1]['time']]
    ledger = StrategyLedger(SimpleNamespace(chart_strategy_signals=object()), clock=lambda: now)
    queries = []

    async def read_minutes(symbol, start, end, actual_now):
        assert (symbol, start, actual_now) == ('SENSEX', START, now)
        queries.append(end)
        return minutes  # adversarial fixture also returns minute rows after the bound

    async def archived(db, instrument, first, cutoff):
        assert (instrument, first, cutoff) == (SENSEX, START, queries[-1])
        return []

    monkeypatch.setattr(ledger, '_bars', read_minutes)
    monkeypatch.setattr('app.chart_replay_options.replay_option_signals', archived)
    service = ChartResearchService(history=History(bars, now, incomplete), clock=lambda: now, ledger=ledger, journal=object())
    ending = bars[-1]['time']

    async def frame(index):
        return await service.replay(SENSEX['instrument_key'], '5m', bars[index]['time'], ending, [RULE], False)

    before = await frame(2)
    assert not before['ledger']['records']
    entry = await frame(3)
    signal, = entry['ledger']['active']
    assert (signal['origin'], signal['direction'], signal['decision_time']) == ('replay', 'CE', minutes[17]['time'] + 60)
    assert signal['exit_time'] is None and signal['result_points'] is None
    assert entry['bars'][-1]['high'] < minutes[22]['high']
    exited = await frame(4)
    assert not exited['ledger']['active']
    updated, = exited['ledger']['records']
    assert updated['id'] == signal['id'] and updated['status'] == 'target' and updated['result_points'] > 0
    assert await frame(3) == entry
    assert queries == [START + m * 60 for m in (15, 20, 25, 20)]
    with pytest.raises(ValueError, match='still forming'):
        await frame(5)
    service.clock = lambda: now + 60
    with pytest.raises(ValueError, match='incomplete'):
        await frame(5)


@pytest.mark.asyncio
async def test_chart_history_fills_warehouse_gaps_but_cannot_replace_saved_minutes(monkeypatch):
    saved_signal = candle(17, open=98.8, low=98.5, close=100.6)
    provider = [candle(i) for i in range(25)]
    provider[22] = candle(22, open=103., high=107., low=101., close=106.)
    now = START + 25 * 60
    ledger = StrategyLedger(SimpleNamespace(chart_strategy_signals=object()), clock=lambda: now)

    async def read_sparse(*args):
        return [saved_signal]

    monkeypatch.setattr(ledger, '_bars', read_sparse)
    history = History(provider, now)
    _, replay = await ledger.replay(SENSEX, '5m', [RULE], START + 20 * 60, history)
    signal, = replay['active']
    assert signal['source_time'] == saved_signal['time'] and signal['entry'] == saved_signal['close']
    assert signal['exit_time'] is None
