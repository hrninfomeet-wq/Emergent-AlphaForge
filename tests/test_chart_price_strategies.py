from datetime import datetime
from uuid import uuid4

import pytest
from bson.int64 import Int64
from motor.motor_asyncio import AsyncIOMotorClient
from tests import disposable_mongo_url

from app.chart_analysis import analysis_catalog, analyze_closed_bars, research_strategies
from app.chart_price_strategies import evaluate_price_strategy
from app.chart_strategy_ledger import StrategyLedger, resolve_outcome, signal_doc


START = int(datetime.fromisoformat('2026-12-03T09:15:00+05:30').timestamp())
NIFTY = 'nifty_trend_retest'
SENSEX = 'sensex_sweep_reclaim'
INSTRUMENTS = {'NIFTY': 'NSE_INDEX|Nifty 50', 'SENSEX': 'BSE_INDEX|SENSEX'}


def trend():
    bars = []
    for i in range(16):
        mid = 100 + i * .2
        bars.append(dict(time=START + i * 60, open=mid, high=mid + 1, low=mid - 1, close=mid))
    bars[14].update(open=102.8, close=102.8)
    bars[15].update(open=103., high=106., low=102.8, close=105.5)
    bars.append(dict(time=START + 16 * 60, open=103.7, high=105., low=103.6, close=104.5))
    return bars


def sweep():
    bars = [dict(time=START + i * 60, open=100., high=101., low=99., close=100.) for i in range(16)]
    bars[-1].update(open=98.8, high=101., low=98.5, close=100.6)
    return bars


@pytest.mark.parametrize('symbol,sid,factory', [('NIFTY', NIFTY, trend), ('SENSEX', SENSEX, sweep)])
@pytest.mark.parametrize('direction', ['CE', 'PE'])
def test_price_strategies_use_only_the_closed_prefix(symbol, sid, factory, direction):
    bars = factory()
    if direction == 'PE':
        for row in bars:
            row.update(open=200-row['open'], close=200-row['close'], low=200-row['high'], high=200-row['low'])
    signal, = evaluate_price_strategy(symbol, sid, bars)['signals']
    assert signal['time'] == bars[-1]['time']
    assert signal['direction'] == direction
    assert signal['time_stop_minutes'] == 25
    assert abs(signal['target'] - signal['entry']) == pytest.approx(2 * abs(signal['entry'] - signal['stop']))
    assert not evaluate_price_strategy(symbol, sid, bars[:-1])['signals']
    later = {**bars[-1], 'time': bars[-1]['time'] + 60}
    assert evaluate_price_strategy(symbol, sid, [*bars, later])['signals'][0] == signal
    assert evaluate_price_strategy(symbol, sid, bars, from_time=signal['time'])['signals'] == [signal]
    doc = signal_doc(INSTRUMENTS[symbol], sid, signal, signal['time'] + 61, '2026-12-03', START + 360 * 60)
    assert doc['decision_time'] == signal['time'] + 60
    assert doc['deadline'] == doc['decision_time'] + 25 * 60
    assert resolve_outcome(doc, {signal['time']: bars[-1]}, doc['decision_time'])['status'] == 'active'


def test_gaps_bad_identity_bad_time_and_zero_volatility():
    bars = sweep()
    assert evaluate_price_strategy('SENSEX', SENSEX, bars[:4] + bars[5:])['status'] == 'waiting'
    assert evaluate_price_strategy('NIFTY', SENSEX, bars)['status'] == 'unavailable'
    assert evaluate_price_strategy('SENSEX', SENSEX, [{**bars[0], 'instrument': 'NIFTY'}, *bars[1:]])['status'] == 'unavailable'
    assert evaluate_price_strategy('SENSEX', SENSEX, [bars[0], *bars])['status'] == 'unavailable'
    flat = [{**row, **dict.fromkeys(('open', 'high', 'low', 'close'), 100.)} for row in bars]
    assert not evaluate_price_strategy('SENSEX', SENSEX, flat)['signals']


def test_bson_integer_timestamps_match_chart_seconds_and_reject_boolean():
    bars = sweep()
    expected = evaluate_price_strategy('SENSEX', SENSEX, bars)
    bson_seconds = [{**bar, 'time': Int64(bar['time'])} for bar in bars]
    bson_milliseconds = [dict({k: v for k, v in bar.items() if k != 'time'}, ts=Int64(bar['time'] * 1000))
                         for bar in bars]
    assert expected['signals']
    assert evaluate_price_strategy('SENSEX', SENSEX, bson_seconds) == expected
    assert evaluate_price_strategy('SENSEX', SENSEX, bson_milliseconds) == expected
    assert evaluate_price_strategy('SENSEX', SENSEX, [{'time': True}])['status'] == 'unavailable'
    assert evaluate_price_strategy('SENSEX', SENSEX, [{'ts': True}])['status'] == 'unavailable'


@pytest.mark.parametrize('symbol,sid,factory', [('NIFTY', NIFTY, trend), ('SENSEX', SENSEX, sweep)])
def test_catalog_isolates_indices_and_reuses_canonical_chart_evaluator(symbol, sid, factory):
    instrument = {'instrument_key': INSTRUMENTS[symbol], 'kind': 'index'}
    for timeframe in ('1m', '5m', '15m'):
        available = {row['id'] for row in analysis_catalog(instrument, timeframe)['strategies'] if row['available']}
        assert available & {NIFTY, SENSEX} == ({sid} if timeframe in ('1m', '5m') else set())
    ledger, = research_strategies(factory(), instrument, [sid], START)
    preview = analyze_closed_bars(factory(), instrument, '1m', sid)['strategy']
    assert ledger['signals'] == preview['signals']
    assert ledger['signals'] and ledger['_evaluated']


@pytest.mark.asyncio
async def test_durable_price_signals_are_shared_by_one_and_five_minute_views():
    client = AsyncIOMotorClient(disposable_mongo_url(), serverSelectionTimeoutMS=1200)
    db = client['af_test_price_strategies_' + uuid4().hex]
    now = START + 17 * 60 + 2
    try:
        for symbol, sid, factory in [('NIFTY', NIFTY, trend), ('SENSEX', SENSEX, sweep)]:
            bars = factory()
            await db.candles_1m.insert_many([
                {**bar, 'ts': bar['time'] * 1000, 'instrument': symbol, 'bar_status': 'final',
                 'bar_revision': 1, 'available_ms': (bar['time'] + 60) * 1000} for bar in bars
            ])
            ledger = StrategyLedger(db, lambda: now)
            key = INSTRUMENTS[symbol]
            one = await ledger.preview(key, '1m', [sid], None)
            five = await ledger.preview(key, '5m', [sid], None)
            assert one == five and one[0]['signals']
            records = (await ledger.results(key, [sid], 5))['records']
            assert len(records) == 1 and records[0]['source_time'] == bars[-1]['time']
    finally:
        await client.drop_database(db)
        client.close()
