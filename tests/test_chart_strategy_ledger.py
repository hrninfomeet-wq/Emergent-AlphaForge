import asyncio
from datetime import datetime
from uuid import uuid4

import pytest
import httpx
from fastapi import FastAPI
from motor.motor_asyncio import AsyncIOMotorClient
from tests import disposable_mongo_url

from app.chart_data import IST
from app.chart_strategy_ledger import StrategyLedger, resolve_outcome
from app.chart_research import ChartResearchService
from app.routers import chart_research


KEY = 'NSE_INDEX|Nifty 50'
SMC = 'smc_liquidity_sweep_fvg'
FIB = 'fibonacci_pullback'
DAY = '2026-11-04'
START = int(datetime.fromisoformat(DAY + 'T09:15:00').replace(tzinfo=IST).timestamp())


def test_outcomes_intrabar_sequence_time_and_gap():
    row = dict(entry=100, stop=96, target=108, direction='CE', decision_time=120, deadline=180, session_end=240)
    def outcome(bar, **overrides):
        return resolve_outcome({**row, **overrides}, {120: bar} if bar else {}, 180)
    candle = {'open': 101, 'high': 109, 'low': 95, 'close': 105}
    assert outcome(candle)['status'] == 'ambiguous'
    assert outcome({**candle, 'open': 110})['result_points'] == 10
    assert outcome({**candle, 'open': 92})['result_points'] == -8
    assert outcome({**candle, 'high': 107, 'low': 98})['status'] == 'time_exit'
    assert outcome({**candle, 'high': 107, 'low': 98}, session_end=180)['status'] == 'session_exit'
    assert outcome(None)['status'] == 'data_gap'
    assert outcome(candle, direction='PE', stop=110, target=95)['result_points'] == 5
    assert resolve_outcome(row, {}, 151)['status'] == 'active'


@pytest.mark.asyncio
async def test_closed_worker_and_paged_multi_strategy_ledger_survive_restart(monkeypatch):
    # An isolated database also exercises upsert/index/cursor semantics on real Mongo.
    client = AsyncIOMotorClient(disposable_mongo_url(), serverSelectionTimeoutMS=1200)
    db = client['af_test_chart_research_' + uuid4().hex]
    clock = [START + 80 * 60 + 2]
    def candle(i, **overrides):
        stamp = (START + i * 60) * 1000
        return {'instrument': 'NIFTY', 'ts': stamp, 'open': 100., 'high': 101., 'low': 99., 'close': 100.,
                'volume': 0, 'bar_status': 'final', 'available_ms': stamp + 60000, 'bar_revision': 1, **overrides}
    try:
        data = [candle(i) for i in range(80)]
        data[65].update(low=93)
        data[79].update(low=90)
        await db.candles_1m.insert_many(data)
        ledger = StrategyLedger(db, lambda: clock[0])
        await ledger.advance(KEY)  # no UI subscribers
        first = await ledger.results(KEY, [SMC], 1)
        assert first['records'][0]['origin'] == 'observed'
        assert first['records'][0]['status'] == 'active'
        assert first['records'][0]['entry'] == 100
        assert first['records'][0]['stop'] == 86 and first['records'][0]['target'] == 130
        clock[0] += 130
        assert not (await ledger.results(KEY, [SMC], 5))['active']
        clock[0] -= 130
        next_page = await ledger.results(KEY, [SMC], 1, first['next_cursor'])
        assert next_page['records'][0]['source_time'] == START + 65*60
        assert next_page['records'][0]['origin'] == 'replay'
        assert next_page['session_records'] == first['session_records'] == first['records']
        await db.candles_1m.insert_one(candle(80, open=100, low=84, high=133))
        clock[0] += 60
        restarted = StrategyLedger(db, lambda: clock[0])
        views = await asyncio.gather(*(restarted.preview(KEY, tf, [SMC, FIB], None) for tf in ('1m', '5m')))
        assert views[0] == views[1]
        await restarted.advance(KEY)
        page = await restarted.results(KEY, [SMC], 50)
        assert all(r['status'] == 'ambiguous' for r in page['records'] if r['source_time'] < START+80*60)
        assert len(page['records']) == len({r['id'] for r in page['records']})
        original = next(r for r in page['records'] if r['source_time'] == START+79*60)
        assert original['origin'] == 'observed' and original['result_points'] is None
        assert not any(r['id'] == original['id'] for r in page['active'])
        class History:
            async def history(self, key, timeframe, *, limit, before):
                return {'instrument': {'instrument_key': key, 'kind':'index'}, 'bars': [],
                        'requested_at_ms': clock[0]*1000}
        service = ChartResearchService(clock=lambda: clock[0], history=History(), ledger=restarted)
        monkeypatch.setattr(chart_research, 'get_chart_research_service', lambda: service)
        app = FastAPI()
        app.include_router(chart_research.api)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://test') as http:
            params = {'instrument_key': KEY, 'timeframe':'5m'}
            response = await http.post('/analysis/observe', json={**params,'strategy_ids':[SMC,FIB]})
            assert response.status_code == 200
            assert [s['id'] for s in response.json()['strategies']] == [SMC,FIB]
            assert response.json()['strategies'][0]['signals']
            singleton = await http.post('/analysis/observe', json={**params,'strategy_id':SMC})
            assert singleton.json()['strategy'] == response.json()['strategies'][0]
            filtered = await http.get('/analysis/results', params={'instrument_key':KEY,'strategy_ids':SMC,'limit':1})
            assert filtered.json()['records'] == page['records'][:1]
            assert (await http.get('/analysis/results', params={'instrument_key':KEY,'before':'bad'})).status_code == 400
        # Without its source candle a replay cannot confirm or disprove its
        # original setup. A genuine correction with valid inputs can retract.
        await db.candles_1m.delete_one({'ts': data[65]['ts']})
        await StrategyLedger(db, lambda: clock[0]).day(KEY, DAY)
        previous = await db.chart_strategy_signals.find_one({'_id':next_page['records'][0]['id']})
        assert previous['status'] == 'ambiguous'
        await db.candles_1m.insert_one(candle(65))
        await StrategyLedger(db, lambda: clock[0]).day(KEY, DAY)
        previous = await db.chart_strategy_signals.find_one({'_id':previous['_id']})
        assert previous['status'] == 'retracted'
        # Removing a formerly conclusive post-signal candle cannot rewrite the
        # observed exit recorded before the interruption.
        await db.candles_1m.delete_one({'ts': (START + 80*60)*1000})
        await StrategyLedger(db, lambda: clock[0]).day(KEY, DAY)
        assert (await db.chart_strategy_signals.find_one({'_id':original['id']}))['status'] == 'ambiguous'
    finally:
        await client.drop_database(db.name)
        client.close()
