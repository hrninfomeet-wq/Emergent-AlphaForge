"""Full-feed candles are an independent and opt-in local input, never synthetic volume."""
import asyncio
import logging
from unittest.mock import AsyncMock

import pytest

from app import upstox_client
from app.option_engine import local_ws, market_inputs as inputs
from app.option_engine.config import GRACE_MS, MINUTE, OPEN
from app.option_engine.directional_data import _support_bars
from app.option_engine.market import BOOKS, MarketCut
from app.option_engine.terms import MissingEvidence
from app.upstox_stream import (
    UpstoxMarketStreamManager, _day_ohlc_from_feed, decode_market_data_feed, normalize_feed_response,
)
from tests.test_astra_local_ws import Stream
from tests.test_astra_market_inputs import Clock, SENSEX, _book, _payload, active, database

S = SENSEX
M = OPEN + 1
END = S.at(M)


def feed(price=2, **changes):
    row = dict(interval="I1", open=price, low=price, high=price, close=price,
               vol=13, ts=END - MINUTE)
    row.update(changes)
    return {"fullFeed": {"marketFF": {"marketOHLC": {"ohlc": [row]}}}}


def tick(token, **changes):
    return dict(dict(instrument_key=token, received_ts=END + 100, ingest_ts=END + 200,
                     stream_connection="live", stream_connected_ms=END - MINUTE,
                     initial_snapshot=False, mode="full", source="upstox_ws_v3"), **changes)


def test_one_minute_bucket_can_never_supply_a_daily_high_or_low():
    packet = feed()
    assert _day_ohlc_from_feed(packet) is None
    packet["fullFeed"]["marketFF"]["marketOHLC"]["ohlc"].append(
        dict(interval="1d", high=6, low=1, open=3))
    assert _day_ohlc_from_feed(packet) == dict(high=6, low=1, open=3)
    assert _day_ohlc_from_feed(feed(interval="I30")) is None


def test_decoded_binary_minute_volume_is_not_day_volume_or_last_trade_quantity():
    from tests.test_upstox_stream import _double, _feed_map_entry, _int, _ltpc, _message, _string

    token = "BSE_FO|999"
    minute = (_string(1, "I1") + _double(2, 110) + _double(3, 111) + _double(4, 109)
              + _double(5, 110) + _int(6, 13) + _int(7, END - MINUTE))
    market = (_message(1, _ltpc(111, END - 100, 2, 100)) + _message(4, _message(1, minute))
              + _int(6, 123456))
    entry = _feed_map_entry(token, _message(2, _message(1, market)) + _int(4, 1))
    decoded = decode_market_data_feed(_int(1, 1) + _message(2, entry) + _int(3, END + 100))
    normalized, = normalize_feed_response(decoded)
    assert normalized["last_trade_quantity"] == 2 and "high" not in normalized
    stream = UpstoxMarketStreamManager()
    with stream.watch_i1([token], END - MINUTE) as rows:
        stream._observe_i1({**tick(token), **normalized}, decoded["feeds"][token])
        assert rows[token]["bar"]["volume"] == 13
        assert rows[token]["bar"]["close"] == 110


@pytest.mark.parametrize("bad_tick,bad_bar", [
    (dict(initial_snapshot=True), {}), (dict(inferred_clock=True), {}),
    (dict(mode="ltpc"), {}), (dict(received_ts=END - 1), {}),
    (dict(received_ts=END + 201), {}), (dict(stream_connection=""), {}),
    ({}, dict(interval="1d")), ({}, dict(ts=END)), ({}, dict(ts=END - 2 * MINUTE)),
])
def test_never_infer_a_final_exchange_candle(bad_tick, bad_bar):
    stream = UpstoxMarketStreamManager()
    with stream.watch_i1(["A"], END - MINUTE) as rows:
        stream._observe_i1(tick("A", **bad_tick), feed(**bad_bar))
        stream._observe_i1(tick("B"), feed())
        assert not rows
    assert not stream._i1_windows


def test_first_seen_clock_is_not_refreshed_and_conflicts_stay_blocked():
    stream = UpstoxMarketStreamManager()
    with stream.watch_i1(["A"], END - MINUTE) as rows:
        stream._observe_i1(tick("A"), feed())
        stream._observe_i1(tick("A", ingest_ts=END + 300), feed())
        assert rows["A"]["received_ms"] == END + 200
        stream._observe_i1(tick("A", ingest_ts=END + 400), feed(3))
        stream._observe_i1(tick("A", ingest_ts=END + 500), feed())
        assert rows["A"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["blocked", "partial", "disabled", "zero", "late", "mismatch", "stale_connection"])
async def test_only_local_uses_timed_full_feed_and_rest_stays_independent(database, active, monkeypatch, problem, caplog):
    db, s = database, S
    caplog.set_level(logging.INFO, logger=inputs.__name__)
    if problem != "disabled":
        monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    book, _ = await _book(db, s, s.day)
    key, token = book["future"]["contract_key"], book["future"]["instrument_key"]
    term = book["terms"][0]
    stream = UpstoxMarketStreamManager()
    clock = Clock(END)
    reader = AsyncMock()
    dispatched = asyncio.Event()

    def response(keys):
        dispatched.set()
        return _payload([k for k in keys if k != token], END, 7)

    reader.previous.side_effect = response
    if problem == "blocked":
        monkeypatch.setattr(upstox_client, "market_read_pressure", lambda: (0, 90))

    async def sleep(seconds):
        target = clock() + round(seconds * 1_000)
        # Concurrent sleepers share a virtual wall clock. The 9 s observation
        # must not move it forward while a 3 s database lease is still pending.
        if target > END + 3_000 and problem != "blocked":
            await asyncio.wait_for(dispatched.wait(), 1)
        clock.now = max(clock.now, target)
        if clock() >= END + 200:
            for k in (s.index_key, token, term["instrument_key"]):
                arrive = END + GRACE_MS + 1 if problem == "late" else END + 200
                stream._observe_i1(tick(k, ingest_ts=arrive), feed(vol=0 if problem == "zero" else 13))
            if problem == "stale_connection":
                stream._clear_i1()

    async def capture():
        return await inputs.capture_once(db, s.day, M, reader=reader, stream=stream, clock=clock, sleep=sleep)

    if problem == "blocked":
        with pytest.raises(MissingEvidence, match="RATE_LIMITED"):
            await capture()
        reader.previous.assert_not_called()
    else:
        await capture()
        reader.previous.assert_awaited_once()
    assert not stream._i1_windows
    cut = MarketCut(db, s, M, book)
    assert not await _support_bars(cut, [key])
    local = MarketCut(db, s, M, book)
    local.local = {}
    if problem == "mismatch":
        await db[BOOKS].update_one({"source": inputs.WS_SOURCE}, {"$set": {"expiry": "2027-01-01"}})
    support = await _support_bars(local, [key])
    if problem in ("blocked", "partial"):
        assert inputs.WS_SOURCE + " spot=OK future=OK" in caplog.text
        if problem == "partial":
            assert inputs.SOURCE + " spot=OK future=MISSING_TOKEN" in caplog.text
        assert token not in caplog.text
        assert support[key][0]["volume"] == 13 and support[key][0]["received_ms"] == END + 200
        assert support[key][0]["source"] == inputs.WS_SOURCE
        assert (await local.spot_bars())[0]["close"] == (200 if problem == "blocked" else 700)
        assert (await local.option_bars([term["contract_key"]]))[term["contract_key"]][0]["volume"] == (
            13 if problem == "blocked" else 100
        )
    else:
        assert not support


@pytest.mark.asyncio
@pytest.mark.parametrize("remaining", [0, 12])
async def test_front_future_viewer_is_temporary_and_respects_reserved_capacity(database, active, monkeypatch, remaining):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_COVERAGE", "1")
    book, _ = await _book(database, S, S.day)
    tracker = local_ws.Tracker(S, book)
    stream = Stream(local_ws.LIMIT - local_ws.RESERVE - len(tracker.keys) - remaining)
    token = book["future"]["instrument_key"]

    async def inspect(*args):
        assert (token in stream.status()["instrument_keys"]) is bool(remaining)
        assert token not in tracker.keys
        assert len(stream.status()["instrument_keys"]) <= local_ws.LIMIT - local_ws.RESERVE

    monkeypatch.setattr(local_ws, "_drain", inspect)
    await local_ws.watch(database, stream, tracker, Clock(END))
    assert not stream.leases
