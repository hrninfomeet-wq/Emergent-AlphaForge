"""Upstox V3 expiry messages must never become executable trades."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.upstox_stream import (  # noqa: E402
    UpstoxMarketStreamManager, decode_market_data_feed,
    normalize_feed_response, normalize_settlement_events,
)
from tests.test_upstox_stream import FakeDb, _double, _feed_map_entry, _int, _message
from tests.test_upstox_stream_health import _Socket, _url


KEY = "NSE_INDEX|Nifty 50"
CLOSE = 1798538400000  # 2026-12-29 15:30 IST

# Synthetic frames serialized independently with the official PyPI
# upstox-python-sdk 2.32.0 MarketDataFeedV3_pb2 FeedResponse descriptor.
# Status strings are arbitrary test values, not an inferred exchange enum.
INFO = bytes.fromhex(
    "080218d7aaf889ac34226b0a0a0a064e53455f464f1002121c0a064e53455f455112120a09435453"
    "5f434c4f53451080a2f889ac34221e0a064253455f464f12140a0b4558414d504c455f4253451081"
    "a2f889ac34221f0a064e53455f464f12150a0c4e4f524d414c5f434c4f53451080a2f889ac34"
)
FULL = bytes.fromhex(
    "0801124d0a124e53455f494e4445587c4e696674792035301237123312310a2f0966666666b6aed840"
    "10bf9ff889ac342133333333c369d8402a0909000000002083d8403209099a9999996996d840200118d2abf889ac34"
)
CTS_ONLY = bytes.fromhex(
    "080112230a124e53455f494e4445587c4e69667479203530120d0a0b3209099a9999996996d84018d2abf889ac34"
)


def test_status_map_is_separate_from_cas_and_segment_status():
    packet = decode_market_data_feed(INFO)
    assert packet["marketInfo"] == {
        "segmentStatus": {"NSE_FO": "NORMAL_OPEN"},
        "expiringIndexStatus": {
            "NSE_FO": {"status": "NORMAL_CLOSE", "updatedTime": CLOSE},
            "BSE_FO": {"status": "EXAMPLE_BSE", "updatedTime": CLOSE + 1},
        },
    }
    events = normalize_settlement_events(packet, ingest_ts=CLOSE + 3400)
    assert {e["segment"]: e["updated_ms"] for e in events} == {"NSE_FO": CLOSE, "BSE_FO": CLOSE + 1}
    assert all(e["provider_ms"] == CLOSE + 1111 and e["ingest_ts"] == CLOSE + 3400 for e in events)
    assert normalize_feed_response(packet) == []


def test_binary_wrapper_uses_current_ts_and_receipt_separately_from_trade_time():
    for frame in (FULL, CTS_ONLY):
        packet = decode_market_data_feed(frame)
        assert normalize_settlement_events(packet, ingest_ts=CLOSE + 1500) == [{
            "kind": "cts_vwap", "instrument_key": KEY, "cts_vwap": 25177.65,
            "source": "upstox_ws_v3", "provider_ms": CLOSE + 1234,
            "ingest_ts": CLOSE + 1500, "initial_snapshot": False,
        }]
    (tick,) = normalize_feed_response(decode_market_data_feed(FULL))
    assert tick["ts"] == CLOSE - 321 and tick["last_price"] == 25274.85
    assert tick["close_price"] == 24999.05 and "cts_vwap" not in tick
    assert normalize_feed_response(decode_market_data_feed(CTS_ONLY)) == []
    without_trade_clock = {"feeds": {KEY: {"ltpc": {"ltp": 25274.85, "ctsVwap": 25177.65}}},
                           "currentTs": CLOSE + 1234}
    assert not normalize_feed_response(without_trade_clock)
    assert normalize_settlement_events(without_trade_clock, ingest_ts=CLOSE + 1500)


@pytest.mark.parametrize("path", [(1,), (2, 1, 1), (2, 2, 1), (3, 1)])
def test_every_ltpc_path_and_auction_iep_is_never_cts(path):
    def decode(ltpc):
        for number in reversed(path):
            ltpc = _message(number, ltpc)
        frame = _message(2, _feed_map_entry("BSE_INDEX|SENSEX", ltpc)) + _int(3, CLOSE)
        return normalize_settlement_events(decode_market_data_feed(frame), ingest_ts=CLOSE + 1)

    assert not decode(_message(5, _double(1, 85555)))
    assert not decode(_message(6, b""))
    (event,) = decode(_message(6, _double(1, 85678.9)))
    assert event["cts_vwap"] == 85678.9 and event["initial_snapshot"]


@pytest.mark.parametrize("invalid", [True, None, 0, -1, "NaN", "Inf", "abc"])
def test_ignore_invalid_vwap_and_unrelated_or_incomplete_events(invalid):
    packet = {
        "type": "market_info", "currentTs": "invalid",
        "marketInfo": {"expiringIndexStatus": {
            "NSE_EQ": {"status": "CTS_CLOSE", "updatedTime": CLOSE},
            "BSE_FO": {"status": "CLOSED", "updatedTime": "bad"},
            "NSE_FO": {"updatedTime": CLOSE},
        }},
        "feeds": {
            KEY: {"ltpc": {"ctsVwap": invalid}},
            "NSE_FO|123": {"ltpc": {"ctsVwap": 25177.65}},
            "BSE_EQ|TEST": {"ltpc": {"ctsVwap": 789, "ltt": CLOSE}},
        },
    }
    (event,) = normalize_settlement_events(packet, ingest_ts=CLOSE + 300)
    assert event["instrument_key"] == "BSE_EQ|TEST" and event["provider_ms"] is None


@pytest.mark.asyncio
async def test_stream_diagnostics_quotes_and_persistence_are_independent():
    batches = asyncio.Queue()
    db = FakeDb()

    class Socket(_Socket):
        async def recv(self):
            return await frames.get()

    frames = asyncio.Queue()
    manager = UpstoxMarketStreamManager(
        db_factory=lambda: db, authorize_url_fetcher=_url, websocket_connector=lambda _: Socket([]),
        settlement_handler=batches.put,
    )
    subscriber = manager.subscribe()
    await manager.start(instrument_keys=[KEY])
    try:
        async with asyncio.timeout(3):
            frames.put_nowait(INFO)
            assert all(e["persist"] for e in await batches.get())
            assert manager.status()["expiring_index_status"]["BSE_FO"]["status"] == "EXAMPLE_BSE"
            frames.put_nowait(CTS_ONLY)
            (event,) = await batches.get()
            assert event["instrument_key"] == KEY and event["persist"] and event["ingest_ts"] > 0
            assert not manager.latest_tick_map() and subscriber.empty() and not db.ticks.operations
            assert manager.status()["last_tick_at"] is None
            frames.put_nowait(FULL)
            await batches.get()
            first = manager.latest_tick_for(KEY)
            assert first["last_price"] == 25274.85 and subscriber.qsize() == 1
            frames.put_nowait(FULL + _int(3, CLOSE + 4000))
            (duplicate,) = await batches.get()
            assert duplicate["provider_ms"] == CLOSE + 4000 and first == manager.latest_tick_for(KEY)
            frames.put_nowait(json.dumps({"type": "market_info", "marketInfo": {"segmentStatus": {}}}))
            frames.put_nowait(json.dumps({
                "type": "live_feed", "currentTs": str(CLOSE + 5000), "feeds": {
                    KEY: {"ltpc": {"ctsVwap": 25177.65, "ltp": 25274.85, "ltt": str(CLOSE + 5000)}},
                    "BSE_INDEX|SENSEX": {"ltpc": {"ctsVwap": 80100}},
                    "NSE_EQ|TEST": {"fullFeed": {"marketFF": "malformed"}},
                },
            }))
            (repeat,) = await batches.get()
            assert repeat["provider_ms"] == CLOSE + 5000 and repeat["instrument_key"] == KEY
            assert not manager.status()["expiring_index_status"]
            assert manager.latest_tick_for(KEY) == first and subscriber.qsize() == 1
            assert manager.status()["tick_count"] == len(db.ticks.operations) == 1
    finally:
        await manager.stop()
        manager.unsubscribe(subscriber)


@pytest.mark.asyncio
async def test_json_status_and_sink_error_do_not_interrupt_the_quote_stream():
    seen = []
    processed = asyncio.Event()

    async def sink(batch):
        seen.extend(batch)
        if len(seen) == 1:
            raise RuntimeError("offline")
        processed.set()

    info = json.dumps({"type": "market_info", "currentTs": str(CLOSE + 1), "marketInfo": {
        "expiringIndexStatus": {"NSE_FO": {"status": "CLOSED", "updatedTime": str(CLOSE)}}
    }})
    manager = UpstoxMarketStreamManager(
        authorize_url_fetcher=_url, websocket_connector=lambda _: _Socket(["heartbeat", info, FULL]),
        settlement_handler=sink,
    )
    await manager.start(instrument_keys=[KEY], persist=False)
    try:
        await asyncio.wait_for(processed.wait(), 3)
        assert seen[0]["updated_ms"] == CLOSE and seen[0]["status"] == "CLOSED"
        assert all(not event["persist"] for event in seen)
        assert manager.status()["tick_count"] == 1 and manager.status()["reconnect_count"] == 0
    finally:
        await manager.stop()
    assert not manager.status()["expiring_index_status"]
