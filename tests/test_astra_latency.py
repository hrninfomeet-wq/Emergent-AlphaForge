"""Prove passive timing cannot publish a signal or accept arbitrary events."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.option_engine import latency
from app.option_engine.config import Session
from app.routers import astra_lab
from scripts.astra_latency_status import stats, summarize
from tests.test_astra_shared_observer import database


@pytest.fixture
def recorder(monkeypatch):
    owner = latency.Recorder()
    monkeypatch.setattr(latency, "_active", owner)
    return owner


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol", ["NIFTY", "SENSEX"])
async def test_event_delivery_times_from_distinct_clocks(database, recorder, symbol, monkeypatch):
    s = Session(symbol, "2026-12-28")
    close = s.at(610)
    decision = close + 10_450
    e = dict(id="abc", decision_ms=decision, kind="signal", strategy="S1", session=s.day, symbol=s.symbol)
    monkeypatch.setattr(latency, "now_ms", lambda: decision+61)
    latency.commit(s, "strict", 610, decision, [e])
    latency.commit(s, "local", 610, decision, [])
    latency.produced(e)
    latency.routed({"master":{"signal_id":"abc"}})
    latency.routed({"master":{"signal_id":"abc"}})
    assert len(recorder.queue) == 4
    monkeypatch.setattr(latency, "now_ms", lambda: decision+4000)
    r = dict(page="page-abc", source="monitor", session=s.day, symbol=symbol, id="abc", pane="index",
             opened=close, arrival=decision+241, at=decision+241, stage="receipt", timeframe="1m")
    index = dict(r, stage="native_frame", at=decision+263)
    option = dict(index, pane="option", opened=decision+244, at=decision+2475)
    batch = [r, index, option, option, dict(r,id="fake"), dict(r,session="2026-01-01"),
             dict(r,source="chart",at=decision+5,arrival=decision+5), dict(r,at=decision+5000),
             dict(r,source="monitor",stage="order"), None, {}, ["a"]]
    assert latency.accept(batch) == 3
    assert latency.accept(batch) == 0
    collection = database[latency.COLLECTION]
    assert not await collection.count_documents({})
    await recorder.flush(collection)
    assert not recorder.queue and not recorder.dropped
    rows = await collection.find({}).to_list(length=None)
    assert len(rows) == 7
    assert all(x["expires_at"].date() == datetime(2027,1,4,tzinfo=timezone.utc).date() for x in rows)
    result = summarize(rows)
    assert result["master_winners_first_projected"] == 1
    assert result["observers"]["local"]["decision_to_ack"]["median_ms"] == 61
    assert result["generated"]["signal"]["close_to_available"]["median_ms"] == 10511
    assert result["panes"]["chart/index"]["counts"]["signal"]["no_frame"] == 1
    draws = result["panes"]["monitor/index"]["measurements"]["signal/native_frame/warm"]
    assert draws["decision_to_frame"]["p95_ms"] == 263
    assert draws["available_to_receipt"]["median_ms"] == 180
    assert draws["receipt_to_frame"]["max_ms"] == 22
    cold = result["panes"]["monitor/option"]["measurements"]["signal/native_frame/cold"]
    assert cold["receipt_to_frame"]["median_ms"] == 2234
    assert await database.list_collection_names() == [latency.COLLECTION]


def test_bounded_queue_and_diagnostics_cannot_raise(recorder,monkeypatch):
    from collections import deque

    monkeypatch.setattr(latency, "LIMIT", 2)
    recorder.queue = deque(maxlen=2)
    for i in range(5):
        latency.produced(dict(id=str(i),decision_ms=latency.now_ms(),kind="watch",symbol="SENSEX",
                              strategy="S2",session="2026-12-28"))
    assert len(recorder.queue) == len(recorder.known) == 2 and recorder.dropped == 3
    latency.produced(None)
    latency.commit(None, "", 1, 1, [])
    assert recorder.dropped == 5
    assert stats([]) == {"n":0} and stats(range(1,21))["p95_ms"] == 19


@pytest.mark.asyncio
async def test_storage_outage_loses_only_diagnostics(recorder):
    sink = AsyncMock()
    sink.bulk_write.side_effect = TimeoutError()
    recorder.enqueue("diagnostic", dict(session="2026-12-28"))
    await recorder.flush(sink)
    assert not recorder.queue and recorder.dropped == 1


@pytest.mark.asyncio
async def test_receipt_endpoint_ignores_unknown_rows_and_rejects_large_batches(recorder,monkeypatch):
    app = FastAPI()
    app.include_router(astra_lab.api)
    monkeypatch.setattr(astra_lab, "get_db", lambda: pytest.fail("must not enter Mongo"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        url = "/option-engine/lab/latency"
        assert (await client.post(url,json=[])).status_code == 403
        client.headers["origin"] = "http://localhost.attacker.invalid"
        assert (await client.post(url,json=[])).status_code == 403
        client.headers["origin"] = "http://127.0.0.1:3000"
        assert (await client.post(url,json=[dict(id="not-an-event")])).status_code == 204
        assert (await client.post(url,json=["x"]*33)).status_code == 400
        assert (await client.post(url,json=["x"*25000])).status_code == 413
        assert not recorder.queue
