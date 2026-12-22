"""Pure selection and optional isolated Mongo 7 persistence/concurrency regressions."""
import asyncio
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import bar_events, candle_versions as cv


def test_asof_legacy_requires_opt_in_and_never_leaks_future_corrections():
    ts = 120_000
    legacy = {"ts": ts, "close": 42}
    assert cv.asof_candle(legacy, ts + 60_000) is None
    assert cv.asof_candle(legacy, ts + 59_999, allow_legacy=True) is None
    assert cv.asof_candle(legacy, ts + 60_000, allow_legacy=True)["close"] == 42
    row = {"ts": ts, "bar_revision": 2, "bar_status": "final", "close": 45, "available_ms": 300_000,
           "bar_history": [{"bar_revision": 1, "close": 44, "available_ms": 180_200,
                            "bar_status": "final", "repair_pending_ms": 220_000}]}
    assert cv.asof_candle(row, 180_100) is None
    assert cv.asof_candle(row, 200_000)["close"] == 44
    assert cv.asof_candle(row, 220_000) is None
    assert cv.asof_candle(row, 300_000)["close"] == 45


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("AF_DISPOSABLE_MONGO_URL"), reason="needs disposable Mongo 7")
async def test_mongo_roll_repair_replay_source_precedence_and_concurrent_hash(monkeypatch):
    from motor.motor_asyncio import AsyncIOMotorClient

    client = AsyncIOMotorClient(os.environ["AF_DISPOSABLE_MONGO_URL"])
    db = client["test_candle_versions_" + uuid.uuid4().hex]
    ts = int(pd.Timestamp("2026-05-27 10:00", tz="Asia/Kolkata").timestamp() * 1000)
    instrument = "NIFTY"
    day = "2026-05-27"

    def frame(t=ts, high=115, **extra):
        return pd.DataFrame([{"ts": t, "open": 110, "high": high, "low": 105,
                              "close": 112, "volume": 0, **extra}])

    async def write(df, source=cv.LIVE_SOURCE):
        return await cv.persist_minutes(db, instrument, df, source=source)

    key = {"ts": ts, "instrument": instrument}
    entered, release = threading.Event(), threading.Event()
    try:
        await db.candles_1m.create_index([("instrument", 1), ("ts", 1)], unique=True)
        await db.integrity_hashes.create_index([("instrument", 1), ("date", 1)], unique=True)
        async def current():
            return await db.candles_1m.find_one(key)
        with bar_events.subscribe_bar_closes() as close:
            await write(frame(bar_status="partial", bar_reason="shutdown"))
            assert await current() is None and not close.is_set()
            assert await db.candle_partials_1m.count_documents({}) == 1
            assert (await write(frame()))["upserted"] == 1
            assert close.is_set() and await db.integrity_hashes.count_documents({}) == 0
            close.clear()
            assert (await write(frame(high=117)))["modified"] == 0
            assert not close.is_set()
        original = await current()
        assert original["bar_revision"] == 1 and original["hash_pending"]
        await write(frame(high=118, bar_status="partial", bar_reason="late_tick"))
        pending = await current()
        assert pending["high"] == 115
        assert cv.asof_candle(pending, pending["repair_pending_ms"]) is None
        await write(frame(high=119), "upstox_intraday")
        corrected = await current()
        assert corrected["bar_revision"] == 2 and corrected["high"] == 119
        assert cv.asof_candle(corrected, original["available_ms"])["high"] == 115
        assert cv.asof_candle(corrected, corrected["available_ms"])["high"] == 119
        assert (await write(frame(high=122), "yfinance"))["modified"] == 0
        assert (await write(frame(high=119), "upstox_intraday"))["modified"] == 0
        await asyncio.sleep(0.02)
        newer = int(time.time() * 1000)
        matching = frame(high=119)
        matching.attrs["requested_ms"] = newer
        assert (await write(matching, "upstox_intraday"))["modified"] == 0
        stale = frame(high=122)
        stale.attrs["requested_ms"] = newer - 1
        assert (await write(stale, "upstox_intraday"))["modified"] == 0
        # A multi-chunk import may complete after a newer single-day fetch.
        # The older chunk must keep its own request time despite the late batch.
        assert (await write(frame(high=130, provider_requested_ms=newer-1), "upstox_historical"))["modified"] == 0
        assert (await current())["high"] == 119
        forming_at_fetch = frame(ts + 60_000)
        forming_at_fetch.attrs["requested_ms"] = ts + 65_000
        assert (await write(forming_at_fetch, "upstox_intraday"))["upserted"] == 0

        # Pause a slow hasher after its read, write another minute, and let a
        # different worker publish the newer snapshot before releasing the first.
        await write(frame(ts + 60_000))
        real_hash = cv._hash_day
        def delayed_hash(rows):
            if not entered.is_set():
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("timed out at hash barrier")
            return real_hash(rows)
        monkeypatch.setattr(cv, "_hash_day", delayed_hash)
        slow = asyncio.create_task(cv.refresh_integrity_day(db, instrument, day))
        assert await asyncio.to_thread(entered.wait, 5)
        await write(frame(ts + 120_000))
        await cv.refresh_integrity_day(db, instrument, day)
        release.set()
        await slow
        stored = await db.integrity_hashes.find_one({"instrument": instrument, "date": day})
        rows = await db.candles_1m.find({}).to_list(10)
        assert stored["candle_count"] == len(rows) == 3
        assert stored["hash"] == real_hash(pd.DataFrame(rows))
        assert not any(r.get("hash_pending") for r in rows)
    finally:
        release.set()
        await client.drop_database(db.name)
        client.close()
