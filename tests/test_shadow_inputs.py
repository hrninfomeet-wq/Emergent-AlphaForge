"""Verify the Mongo reader, derivative time join and frozen quotes through BSON."""

import asyncio
from uuid import uuid4

from bson import BSON
from motor.motor_asyncio import AsyncIOMotorClient
from tests import disposable_mongo_url
import pytest

from app.shadow_derivatives import observe
from app.shadow_inputs import SessionInputs, replay_decision_minutes
from app.shadow_journal import fresh


def test_freshness_survives_bson_quote_round_trip():
    stamp = 1795148100000
    quote = dict(bid=100, ask=101, bid_qty=10, ask_qty=20, quote_ms=stamp, received_ms=stamp)
    assert fresh(BSON(BSON.encode(quote)).decode(), stamp)


def test_current_repair_and_asof_replay_from_cold_cache():
    async def run():
        client = AsyncIOMotorClient(disposable_mongo_url(), serverSelectionTimeoutMS=1500)
        db = client["test_shadow_point_in_time_" + uuid4().hex]
        start, step = 1795059900000, 60_000
        try:

            def minute(i):
                ts = start + i * step
                return dict(
                    ts=ts,
                    instrument="NIFTY",
                    bar_status="final",
                    available_ms=ts + step + 100,
                    bar_revision=1,
                    bar_source="test",
                    open=10,
                    high=11,
                    low=9,
                    close=10,
                )

            a, b, c = (minute(i) for i in range(3))
            await db.candles_1m.insert_many([a, c])
            reader = SessionInputs(db)

            async def prefix(stamp, reader=reader):
                return await reader.through("NIFTY", "test", start, c["ts"], stamp)

            stamp = c["available_ms"]
            assert await prefix(stamp) is None
            await db.candles_1m.insert_one(b)
            original = await prefix(stamp)
            assert [r["close"] for r in original] == [10, 10, 10]
            await db.candles_1m.update_one({"ts": start}, {"$set": {"repair_pending_ms": stamp + 1}})
            assert await prefix(stamp + 1) is None
            prior = {**a, "repair_pending_ms": stamp + 1}
            await db.candles_1m.update_one(
                {"ts": start},
                {
                    "$set": {
                        "bar_history": [prior],
                        "high": 12,
                        "bar_revision": 2,
                        "available_ms": stamp + 4,
                        "repair_pending_ms": None,
                    }
                },
            )
            assert (await prefix(stamp + 4))[0]["high"] == 12
            assert await prefix(stamp + 2, SessionInputs(db)) is None
            assert (await prefix(stamp, SessionInputs(db)))[0]["high"] == original[0]["high"]
            # Two vendor corrections reached Mongo in the same millisecond.
            # The decision saw revision 2; a wall-clock-only replay now sees 3.
            same_ms = stamp + 4
            second = dict(a, bar_revision=2, available_ms=same_ms, high=12)
            await db.candles_1m.update_one(
                {"ts": start},
                {
                    "$set": {
                        "bar_history": [prior, second],
                        "bar_revision": 3,
                        "high": 15,
                    }
                },
            )
            decision = dict(
                _id="same-ms",
                session="2026-11-19",
                symbol="NIFTY",
                bar_ms=c["ts"],
                inputs_as_of_ms=same_ms,
                minute_revisions=[2, 1, 1],
            )
            await db.chart_option_decisions.insert_one(decision)
            assert (await prefix(same_ms))[0]["high"] == 15
            pinned = await replay_decision_minutes(db, "same-ms")
            assert [(r["bar_revision"], r["high"]) for r in pinned] == [(2, 12), (1, 11), (1, 11)]
            await db.chart_option_decisions.insert_one(dict(decision, _id="future", inputs_as_of_ms=stamp))
            with pytest.raises(ValueError, match="unavailable at the decision cutoff"):
                await replay_decision_minutes(db, "future")
            await db.chart_option_decisions.insert_one(
                dict(decision, _id="missing-rev", minute_revisions=[9, 1, 1])
            )
            with pytest.raises(ValueError, match="Missing or ambiguous minute"):
                await replay_decision_minutes(db, "missing-rev")
            await db.candles_1m.delete_one({"ts": b["ts"]})
            with pytest.raises(ValueError, match="prefix is incomplete"):
                await replay_decision_minutes(db, "same-ms")
            assert await prefix(stamp + 10) is None
            b.pop("_id", None)
            await db.candles_1m.insert_one(dict(b, high=21))
            assert (await prefix(stamp + 10))[1]["high"] == 21

            key = "NSE_FO|123"
            quote = dict(instrument_key=key, expiry="2026-11-24", side="CE")
            vkey = "NSE_INDEX|India VIX"
            ticks = {
                vkey: dict(
                    instrument_key=vkey,
                    received_ts=stamp,
                    ingest_ts=stamp,
                    ts=stamp,
                    source="ws",
                    last_price=15.3,
                )
            }
            chain = dict(
                instrument="NIFTY",
                expiry_date=quote["expiry"],
                requested_expiry_date=quote["expiry"],
                ts=stamp - 1000,
                source="chain",
                captured_at_ms=stamp - 100,
                strikes=[
                    {
                        "ce": {
                            "instrument_key": key,
                            "iv": 12.1,
                            "delta": 0.5,
                            "gamma": 0,
                            "vega": 1,
                            "theta": -5,
                        }
                    }
                ],
            )
            await db.chain_snapshots.insert_one(dict(chain, received_at_ms=stamp + 1))
            assert (await observe(db, ticks.get, "NIFTY", quote, stamp))["option"]["status"] == "unavailable"
            data = await observe(db, ticks.get, "NIFTY", quote, stamp + 1)
            assert data["option"]["gamma"] == 0 and data["option"]["status"] == "ready"
            assert data["vix"]["value"] == 15.3
            assert (
                await observe(db, ticks.get, "NIFTY", dict(quote, instrument_key="NSE_FO|999"), stamp + 1)
            )["option"]["status"] == "unavailable"
        finally:
            await client.drop_database(db.name)
            client.close()

    asyncio.run(run())
