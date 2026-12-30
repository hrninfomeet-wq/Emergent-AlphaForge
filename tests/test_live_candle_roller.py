"""Tests for the live tick -> 1m OHLC roller (slice 6.5).

Validates bucket aggregation, minute rollover flush, idempotency on re-flush,
and stale-bucket flush after tick pauses. Uses a fake stream manager (asyncio
queue) and a fake persister so no Mongo or Upstox is touched.
"""
from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
import pytest


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.live_candle_roller import LiveCandleRoller, minute_floor_ms  # noqa: E402


# ---- helpers ---------------------------------------------------------------


class FakeStream:
    """Mimics UpstoxMarketStreamManager.subscribe()/unsubscribe() pub-sub."""

    def __init__(self):
        self._queues: List[asyncio.Queue] = []

    def subscribe(self, *, max_queue: int = 256, instrument_keys=None) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=max_queue)
        self._queues.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._queues:
            self._queues.remove(q)

    async def push(self, tick: Dict[str, Any]) -> None:
        for q in list(self._queues):
            await q.put(tick)


class FakePersister:
    """Records each persist call so tests can assert flush behavior."""

    def __init__(self):
        self.calls: List[Dict[str, Any]] = []

    async def __call__(self, instrument: str, df: pd.DataFrame, db: Any) -> Dict[str, Any]:
        # df should be a single-row DataFrame
        row = df.iloc[0].to_dict() if not df.empty else {}
        self.calls.append({
            "instrument": instrument,
            "row": row,
        })
        return {"upserted": 1, "modified": 0, "matched": 0, "dates": [row.get("session_date")]}


def fake_db():
    return object()


def tick(instrument_key: str, last_price: float, ts_ms: int) -> Dict[str, Any]:
    return {
        "instrument_key": instrument_key,
        "last_price": last_price,
        "received_ts": ts_ms,
        "ts": ts_ms,
    }


def ist_ts(date_str: str, hh: int, mm: int) -> int:
    t = pd.Timestamp(f"{date_str} {hh:02d}:{mm:02d}", tz="Asia/Kolkata")
    return int(t.tz_convert("UTC").value // 10**6)


# ---- pure helpers ----------------------------------------------------------


def test_minute_floor_ms_aligns_to_minute_boundary():
    # 1779875985000 is some random ms in IST 15:29:45
    ts = 1779875985000
    floor = minute_floor_ms(ts)
    assert floor % 60_000 == 0
    assert ts - floor < 60_000


@pytest.mark.asyncio
@pytest.mark.parametrize("key,symbol", [("NSE_INDEX|Nifty 50","NIFTY"), ("BSE_INDEX|SENSEX","SENSEX")])
async def test_upstox_minute_is_by_price_event_not_delivery(key, symbol):
    saved = FakePersister()
    roller = LiveCandleRoller(stream_manager=FakeStream(), db_factory=fake_db, persister=saved)
    start = ist_ts("2026-12-22", 11, 9)

    async def send(second, px):
        event = start + second * 1000
        await roller._handle_tick(dict(tick(key, px, event), source="upstox_ws_v3",
                                       received_ts=event+1058, ingest_ts=event+1107))

    for i in (0, 10, 20, 30, 40, 50, 58):
        await send(i, 25418.55)
    await send(59, 25418.45)
    assert saved.calls == [] and roller.forming_bar(symbol)["close"] == 25418.45
    await send(60, 25418.25)
    row = saved.calls[0]["row"]
    assert row["ts"] == start and row["bar_status"] == "final"
    assert row["close"] == row["low"] == 25418.45
    assert roller.forming_bar(symbol)["open"] == 25418.25
    await send(59, 25417.00)
    assert saved.calls[-1]["row"]["bar_reason"] == "late_tick"
    assert roller.forming_bar(symbol)["close"] == 25418.25


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [{"inferred_clock": True}, {"ts": None}, {"ts": True},
                                 {"ts": 32503680000001}])
async def test_upstox_unproven_clock_never_seals_or_creates_a_price(bad):
    saved = FakePersister()
    roller = LiveCandleRoller(stream_manager=FakeStream(), db_factory=fake_db, persister=saved)
    start = ist_ts("2026-12-22", 11, 9)
    key = "NSE_INDEX|Nifty 50"
    for i in range(0, 60, 10):
        await roller._handle_tick(dict(tick(key, 100, start+i*1000), source="upstox_ws_v3"))
    await roller._handle_tick(dict(tick(key, 111, start+60000), source="upstox_ws_v3", **bad))
    assert saved.calls == [] and roller.forming_bar("NIFTY")["close"] == 100
    await roller._handle_tick(dict(tick(key, 102, start+61000), source="upstox_ws_v3"))
    assert saved.calls[0]["row"]["bar_status"] == "partial"
    assert saved.calls[0]["row"]["bar_reason"] == "unproven_clock"
    assert roller.forming_bar("NIFTY")["open"] == 102


@pytest.mark.asyncio
async def test_sensex_early_delivery_waits_for_wall_clock_before_publish(monkeypatch):
    from types import SimpleNamespace
    from app import live_candle_roller

    start = ist_ts("2026-12-21", 11, 9)
    clock = SimpleNamespace(time=lambda: now/1000, monotonic=lambda: now/1000)
    monkeypatch.setattr(live_candle_roller, "time", clock)
    saved = FakePersister()
    roller = LiveCandleRoller(stream_manager=FakeStream(), db_factory=fake_db, persister=saved)
    for i in (0, 10, 20, 30, 40, 50, 59, 60):
        event = start + i*1000
        now = event - 721
        await roller._handle_tick(dict(tick("BSE_INDEX|SENSEX", 80000+i, event),
                                       received_ts=event+25, ingest_ts=now, source="upstox_ws_v3"))
    assert not saved.calls and roller.status()["pending_writes"] == 1
    now = start + 60279
    await roller._retry_pending()
    assert len(saved.calls) == 1 and saved.calls[0]["row"]["bar_status"] == "final"
    assert saved.calls[0]["row"]["close"] == 80059
    assert roller.forming_bar("SENSEX")["open"] == 80060


@pytest.mark.asyncio
async def test_event_order_and_late_frame_never_reopen_a_closed_minute():
    saved = FakePersister()
    roller = LiveCandleRoller(stream_manager=FakeStream(), db_factory=fake_db, persister=saved)
    start = ist_ts("2026-05-27", 10, 0)
    key = "NSE_INDEX|Nifty 50"
    for second, price in [(2, 105), (0, 99), (9, 111), (6, 95),
                          (20, 110), (33, 106), (47, 107), (57, 103), (60, 120)]:
        await roller._handle_tick(tick(key, price, start + second * 1000))
    final = saved.calls[0]["row"]
    assert final["bar_status"] == "final"
    assert [final[k] for k in ("open", "high", "low", "close")] == [99, 111, 95, 103]
    for price in (80, 81):
        await roller._handle_tick(tick(key, price, start + 55_000))
    assert len(saved.calls) == 2
    assert saved.calls[-1]["row"]["bar_reason"] == "late_tick"
    assert saved.calls[-1]["row"]["bar_status"] == "partial"
    assert roller.forming_bar("NIFTY")["close"] == 120


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["midminute_start", "reconnect", "queue_drop", "gap", "snapshot", "shutdown"])
async def test_discontinuous_observations_are_never_published_as_final(failure):
    saved = FakePersister()
    roller = LiveCandleRoller(stream_manager=FakeStream(), db_factory=fake_db, persister=saved)
    start = ist_ts("2026-05-27", 10, 0)
    roller._started_ms = start + 1_000 if failure == "midminute_start" else start - 1
    roller._queue = asyncio.Queue()
    key = "BSE_INDEX|SENSEX"
    for second in range(0, 61, 5):
        frame = tick(key, 82_000 + second, start + second * 1000)
        frame["stream_connection"] = "a" if failure != "reconnect" or second < 30 else "b"
        if failure == "gap" and 15 <= second <= 35:
            continue
        if failure == "snapshot" and second == 0:
            frame["initial_snapshot"] = True
            await roller._handle_tick(frame)
            assert roller.forming_bar("SENSEX") is None
            continue
        if failure == "snapshot" and second <= 15:
            continue
        if failure == "queue_drop" and second == 30:
            roller._queue.dropped_count = 1
        if failure == "shutdown" and second == 30:
            await roller.stop()
            break
        await roller._handle_tick(frame)
    assert len(saved.calls) == 1
    assert saved.calls[0]["row"]["bar_status"] == "partial"


@pytest.mark.asyncio
@pytest.mark.parametrize("late", [False, True])
async def test_failed_write_survives_rollover_until_retry(late):
    saved = FakePersister()
    failure = True

    async def write(inst, df, db):
        nonlocal failure
        if failure:
            failure = False
            raise RuntimeError("disconnected")
        return await saved(inst, df, db)

    roller = LiveCandleRoller(stream_manager=FakeStream(), db_factory=fake_db, persister=write)
    start = ist_ts("2026-05-27", 10, 0)
    for second in range(0, 61, 10):
        await roller._handle_tick(tick("NSE_INDEX|Nifty 50", 110, start + second * 1000))
    assert roller.status()["pending_writes"] == 1
    assert roller.forming_bar("NIFTY")["ts"] == start + 60_000
    if late:
        await roller._handle_tick(tick("NSE_INDEX|Nifty 50", 105, start + 59_000))
    await roller._retry_pending(force=True)
    assert roller.status()["pending_writes"] == 0
    assert all(call["row"]["bar_status"] == ("partial" if late else "final") for call in saved.calls)


# ---- bucket aggregation ----------------------------------------------------


@pytest.mark.asyncio
async def test_first_tick_seeds_bucket_with_open_high_low_close_equal_to_price():
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    try:
        await asyncio.sleep(0.05)  # let the loop subscribe before we push
        await stream.push(tick("NSE_INDEX|Nifty 50", 23900.5, 1779875985000))
        await asyncio.wait_for(roller.forming_event.wait(), timeout=1)
        preview = roller.forming_bar("NIFTY")
        preview["close"] = 1
        assert roller.forming_bar("NIFTY")["close"] == 23900.5
        s = roller.status()
        assert s["ticks_used"] == 1
        bucket = next(b for b in s["current_buckets"] if b["instrument"] == "NIFTY")
        assert bucket["open"] == 23900.5
        assert bucket["high"] == 23900.5
        assert bucket["low"] == 23900.5
        assert bucket["close"] == 23900.5
        assert bucket["tick_count"] == 1
    finally:
        await roller.stop()


@pytest.mark.asyncio
async def test_multiple_ticks_in_same_minute_update_high_low_close():
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    try:
        ts = 1779875985000  # IST 15:29:45 some day
        await stream.push(tick("NSE_INDEX|Nifty 50", 23900.0, ts))
        await stream.push(tick("NSE_INDEX|Nifty 50", 23905.0, ts + 1000))  # higher
        await stream.push(tick("NSE_INDEX|Nifty 50", 23898.5, ts + 2000))  # lower
        await stream.push(tick("NSE_INDEX|Nifty 50", 23901.0, ts + 3000))  # close
        await asyncio.sleep(0.05)
        s = roller.status()
        bucket = next(b for b in s["current_buckets"] if b["instrument"] == "NIFTY")
        assert bucket["open"] == 23900.0
        assert bucket["high"] == 23905.0
        assert bucket["low"] == 23898.5
        assert bucket["close"] == 23901.0
        assert bucket["tick_count"] == 4
        assert persister.calls == []  # bucket still in progress, no flush yet
    finally:
        await roller.stop()


@pytest.mark.asyncio
async def test_minute_rollover_flushes_previous_bucket_and_starts_new_one():
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    try:
        m1 = ist_ts("2026-05-27", 10, 0)  # exact minute boundary
        m2 = m1 + 60_000
        # First minute: 2 ticks
        await stream.push(tick("NSE_INDEX|Nifty 50", 23900.0, m1 + 5_000))
        await stream.push(tick("NSE_INDEX|Nifty 50", 23910.0, m1 + 30_000))
        # Cross into second minute - this triggers the previous bar's flush
        await stream.push(tick("NSE_INDEX|Nifty 50", 23912.0, m2 + 1_000))
        await asyncio.sleep(0.1)
        # Exactly one bar should have been flushed (the m1 bar)
        assert len(persister.calls) == 1
        flushed = persister.calls[0]
        assert flushed["instrument"] == "NIFTY"
        row = flushed["row"]
        assert int(row["ts"]) == m1
        assert float(row["open"]) == 23900.0
        assert float(row["high"]) == 23910.0
        assert float(row["low"]) == 23900.0
        assert float(row["close"]) == 23910.0
        # And the new bucket is the m2 bar with the latest tick as open/high/low/close
        s = roller.status()
        new_bucket = next(b for b in s["current_buckets"] if b["instrument"] == "NIFTY")
        assert new_bucket["ts"] == m2
        assert new_bucket["close"] == 23912.0
    finally:
        await roller.stop()


@pytest.mark.asyncio
async def test_unknown_instrument_keys_are_dropped():
    """Ticks for instruments outside our tracked indices are counted as dropped."""
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    try:
        await stream.push(tick("GLOBAL_INDEX|SGX NIFTY", 23900.0, 1779875985000))
        await stream.push(tick("GLOBAL_INDICATOR|USDINR", 95.7, 1779875985000))
        await asyncio.sleep(0.05)
        s = roller.status()
        assert s["ticks_seen"] == 2
        assert s["ticks_used"] == 0
        assert s["ticks_dropped"] == 2
        assert s["active_buckets"] == 0
        assert persister.calls == []
    finally:
        await roller.stop()


@pytest.mark.asyncio
async def test_non_session_ticks_are_dropped_before_bucket_creation():
    """The roller must not create warehouse candles outside regular index sessions."""
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    try:
        await stream.push(tick("NSE_INDEX|Nifty 50", 23900.0, ist_ts("2026-05-28", 9, 15)))   # holiday
        await stream.push(tick("NSE_INDEX|Nifty 50", 23901.0, ist_ts("2026-05-30", 9, 15)))   # Saturday
        await stream.push(tick("NSE_INDEX|Nifty 50", 23902.0, ist_ts("2026-05-31", 21, 15)))  # Sunday
        await stream.push(tick("NSE_INDEX|Nifty 50", 23903.0, ist_ts("2026-05-27", 15, 30)))  # close boundary
        await stream.push(tick("NSE_INDEX|Nifty 50", 23904.0, ist_ts("2026-05-27", 16, 0)))   # after close
        await asyncio.sleep(0.05)

        s = roller.status()
        assert s["ticks_seen"] == 5
        assert s["ticks_used"] == 0
        assert s["ticks_dropped"] == 5
        assert s["active_buckets"] == 0
        assert persister.calls == []
    finally:
        await roller.stop()


@pytest.mark.asyncio
async def test_close_boundary_tick_flushes_last_valid_bucket_without_starting_new_bar():
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    try:
        await stream.push(tick("NSE_INDEX|Nifty 50", 23900.0, ist_ts("2026-05-27", 15, 29)))
        await stream.push(tick("NSE_INDEX|Nifty 50", 23905.0, ist_ts("2026-05-27", 15, 30)))
        await asyncio.sleep(0.05)

        s = roller.status()
        assert s["ticks_seen"] == 2
        assert s["ticks_used"] == 1
        assert s["ticks_dropped"] == 1
        assert s["active_buckets"] == 0
        assert len(persister.calls) == 1
        assert int(persister.calls[0]["row"]["ts"]) == ist_ts("2026-05-27", 15, 29)
    finally:
        await roller.stop()


@pytest.mark.asyncio
async def test_stop_flushes_in_progress_buckets():
    """Buckets that exist at shutdown time must reach the persister, not be lost."""
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    ts = 1779875985000
    await stream.push(tick("NSE_INDEX|Nifty 50", 23900.0, ts))
    await stream.push(tick("BSE_INDEX|SENSEX", 75900.0, ts))
    await asyncio.sleep(0.05)
    await roller.stop()
    # Both buckets should have been flushed during shutdown
    instruments_flushed = sorted(c["instrument"] for c in persister.calls)
    assert instruments_flushed == ["NIFTY", "SENSEX"]


@pytest.mark.asyncio
async def test_three_indices_keep_independent_buckets():
    """NIFTY, BANKNIFTY and SENSEX must roll into separate per-instrument buckets."""
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    try:
        ts = 1779875985000
        await stream.push(tick("NSE_INDEX|Nifty 50", 23900.0, ts))
        await stream.push(tick("NSE_INDEX|Nifty Bank", 54900.0, ts))
        await stream.push(tick("BSE_INDEX|SENSEX", 75900.0, ts))
        await asyncio.sleep(0.05)
        s = roller.status()
        instruments = sorted(b["instrument"] for b in s["current_buckets"])
        assert instruments == ["BANKNIFTY", "NIFTY", "SENSEX"]
        assert s["ticks_used"] == 3
    finally:
        await roller.stop()


@pytest.mark.asyncio
async def test_stop_then_start_resumes_clean_state():
    """Restart resets stats but the next ticks resume normally."""
    stream = FakeStream()
    persister = FakePersister()
    roller = LiveCandleRoller(stream_manager=stream, db_factory=fake_db, persister=persister)
    await roller.start()
    await stream.push(tick("NSE_INDEX|Nifty 50", 23900.0, 1779875985000))
    await asyncio.sleep(0.05)
    await roller.stop()

    # Restart and feed more ticks for a different minute
    await roller.start()
    try:
        ts2 = ist_ts("2026-05-27", 10, 0)
        await stream.push(tick("NSE_INDEX|Nifty 50", 24000.0, ts2))
        await asyncio.sleep(0.05)
        s = roller.status()
        # Counter resets are not strictly required, but the bucket should be the new minute
        bucket = next(b for b in s["current_buckets"] if b["instrument"] == "NIFTY")
        assert bucket["close"] == 24000.0
    finally:
        await roller.stop()
