"""Pre-close passive listener and explicit zero-volume front futures."""
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from app import upstox_client
from app.option_engine import future_windows, market_inputs as mi
from app.option_engine.config import OPEN, MINUTE, Session
from app.option_engine.directional_data import _support_bars
from app.option_engine.market import BOOKS, MarketCut
from app.option_engine.strategies.directional import _bars
from app.option_engine.terms import MissingEvidence
from app.upstox_stream import UpstoxMarketStreamManager
from tests.test_astra_market_inputs import Clock, NIFTY, SENSEX, _book, _payload, active, database
from tests.test_astra_ws_minutes import feed, tick


@pytest.fixture
def adaptive(active, monkeypatch):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    monkeypatch.setenv(future_windows.FLAG, "1")


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("fault", ["none", "conflict", "disconnect"])
async def test_first_frame_precedes_postclose_plan_and_survives_busy_rest(database, adaptive, monkeypatch, s, fault):
    db, m = database, OPEN + 1
    book, _ = await _book(db, s, s.day)
    stream = UpstoxMarketStreamManager()
    end = s.at(m)
    assert mi._arm_due(s, m, stream) and not mi._arm_due(s, OPEN, stream)
    assert not mi._arm_due(s, m, None)
    pins, armed = await mi._prearm(db, s.day, m)
    token = book["future"]["instrument_key"]
    assert not pins and {s.index_key, token} <= armed
    clock = Clock(end + 50)
    monkeypatch.setattr(upstox_client, "market_read_pressure", lambda: (0, 90))
    reader = AsyncMock()
    with stream.watch_i1(armed, end - MINUTE) as rows:
        # The only update arrived before the worker even starts planning at +50 ms.
        for k in (token, s.index_key):
            stream._observe_i1(tick(k, received_ts=end+3, ingest_ts=end+9, stream_connected_ms=end-MINUTE),
                               feed(ts=end-MINUTE))
        if fault == "conflict":
            stream._observe_i1(tick(token, received_ts=end+20, ingest_ts=end+21, stream_connected_ms=end-MINUTE),
                               feed(price=4, ts=end-MINUTE))
        elif fault == "disconnect":
            stream._clear_i1()
        with pytest.raises(MissingEvidence, match="RATE_LIMITED"):
            await mi.capture_once(db, s.day, m, stream=stream, reader=reader, clock=clock, sleep=clock.sleep,
                                  early=(pins, rows, armed))
    assert not stream._i1_windows
    reader.previous.assert_not_called()
    key = book["future"]["contract_key"]
    cut = MarketCut(db, s, m, book)
    assert not await _support_bars(cut, [key])
    cut.local = {}
    support = await _support_bars(cut, [key])
    if fault == "none":
        assert support[key][0]["received_ms"] == end+9
        assert (await cut.spot_bars())[0]["received_ms"] == end+9
    else:
        assert not support


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("source", [mi.SOURCE, mi.WS_SOURCE])
async def test_quiet_minutes_are_local_only_without_a_window_get(database, adaptive, s, source):
    book, _ = await _book(database, s, s.day)
    token = book["future"]["instrument_key"]
    key = book["future"]["contract_key"]
    stream = UpstoxMarketStreamManager()
    for i, volume in enumerate([12, 0, 3, 0, 0], 1):
        m = OPEN + i
        end = s.at(m)
        item = await mi.plan(database, s, m)
        if source == mi.SOURCE:
            quotes = list(_payload([token], end, 2)["data"].values())
            quotes[0]["prev_ohlc"]["volume"] = volume
            await mi._save(database, item, quotes, m, end, end+4000)
        else:
            clock = Clock(end+100)
            with stream.watch_i1([token], end-MINUTE) as early:
                stream._observe_i1(tick(token, received_ts=end+5, ingest_ts=end+10, stream_connected_ms=end-MINUTE),
                                   feed(ts=end-MINUTE, vol=volume))
                await mi._observe(database, stream, [item], [token], m, end, clock, clock.sleep,
                                  ({}, early, {token}))
    if source == mi.SOURCE:
        reader = AsyncMock()
        clock = Clock(s.at(m)+4500)
        await future_windows.observe(database, item, m, clock, clock.sleep, reader)
        reader.assert_not_awaited()
    cut = MarketCut(database, s, m, book)
    assert not await _support_bars(cut, [key])
    cut.local = {}
    bars = (await _support_bars(cut, [key]))[key]
    assert [b["volume"] for b in bars] == [12, 0, 3, 0, 0]
    assert bars[1]["quiet_i1"] == source
    assert _bars(s, bars, key, m, cut.now, local_future=True)[0]["volume"] == 15
    with pytest.raises(MissingEvidence):
        _bars(s, bars, key, m, cut.now)
    changed = deepcopy(bars)
    changed[1].update(low=201, high=201, open=201, close=201)
    with pytest.raises(MissingEvidence, match="UNVERIFIED_QUIET_MINUTE"):
        _bars(s, changed, key, m, cut.now, local_future=True)
    flat = [dict(r, volume=0, quiet_i1=source) for r in bars]
    with pytest.raises(MissingEvidence, match="UNVERIFIED_QUIET_MINUTE"):
        _bars(s, flat, key, m, cut.now, local_future=True)
    next_flat = [dict(r, end_ms=r["end_ms"]+5*MINUTE, received_ms=r["received_ms"]+5*MINUTE,
                      frame_ms=r.get("frame_ms", 0)+5*MINUTE) for r in flat]
    with pytest.raises(MissingEvidence, match="NO_CURRENT_FUTURE_TRADES"):
        _bars(s, bars+next_flat, key, m+5, cut.now+5*MINUTE, local_future=True)
    await database[BOOKS].delete_many({"source": source, "minute": OPEN+2})
    cut.cache.clear()
    assert not await _support_bars(cut, [key])


@pytest.mark.parametrize("vol,high,fid", [(None, 10, "F"), (False, 10, "F"), (0, 11, "F"),
                                           (0, 10, "OPTION"), (0, 10, None)])
def test_never_impute_volume_or_apply_quiet_exception_to_other_contracts(vol, high, fid):
    s = Session("NIFTY", "2026-12-28")
    bar = dict(ts=s.at(OPEN), open=10, low=10, high=high, close=10, volume=vol)
    with pytest.raises(MissingEvidence, match="NO_TRADED_VOLUME"):
        mi._completed(s, "F", bar, s.at(OPEN+1), s.at(OPEN+1), future_key=fid)
