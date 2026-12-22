"""Causal breadth deadlines and current-session reporting in the paper journal."""
from datetime import datetime
from uuid import uuid4

from motor.motor_asyncio import AsyncIOMotorClient
from tests import disposable_mongo_url
import pytest

from app.shadow_journal import MINUTE, ShadowJournal, session_clock, session_observation
from app.shadow_market import BUCKET, ShadowMarket
from tests.test_shadow_market import members
from tests.test_shadow_setups import OPEN, flat


def test_missed_open_and_strict_entry_cutoff_count_observed_closes_once():
    stamp = int(datetime.fromisoformat("2026-11-26T16:00:00+05:30").timestamp()*1000)
    _, midnight, spec = session_clock(stamp)
    first = midnight + (14*60 + 32)*MINUTE
    observed = [first+i*MINUTE for i in range(42)]
    summary = session_observation(stamp, midnight, spec, {"observed": observed + [first]})
    assert summary["first_close_ms"] == first+MINUTE
    assert summary["last_close_ms"] == first+42*MINUTE
    assert (summary["observed_closes"], summary["entry_observed_closes"],
            summary["entry_elapsed_closes"]) == (42, 17, 334)
    for date in ["2026-11-24T12:00:00+05:30", "2026-11-26T09:10:00+05:30"]:
        early = int(datetime.fromisoformat(date).timestamp()*1000)
        _, midnight, spec = session_clock(early)
        summary = session_observation(early, midnight, spec, None)
        assert summary["first_close_ms"] is None
        assert summary["entry_elapsed_closes"] == summary["entry_observed_closes"] == 0
        assert summary["regular_session"] == date.startswith("2026-11-26")


@pytest.mark.asyncio
async def test_available_late_basket_and_current_session_reset():
    client = AsyncIOMotorClient(disposable_mongo_url(), serverSelectionTimeoutMS=1500)
    db = client["test_shadow_breadth_" + uuid4().hex]
    symbol, edge = "SENSEX", OPEN+20*MINUTE
    day, midnight, spec = session_clock(edge)
    now = [edge+43_000]
    clock = lambda: now[0]
    market = ShadowMarket(db, clock=clock)
    journal = ShadowJournal(db, market, clock=clock)
    keys = members(symbol)
    identity = f"{day}:{symbol}"

    async def basket(end, receipt, count=len(keys)):
        await db.shadow_constituent_closes.insert_one({
            "_id": f"{identity}:{end}", "membership_id": identity, "through_ms": end,
            "observed_ms": end+receipt, "bars": {k: {"close": 100.0} for k in keys[:count]},
        })

    async def evaluate():
        await journal.evaluate(symbol, day, midnight, spec.open_min, now[0])

    try:
        await db.candles_1m.insert_many([dict(row, instrument=symbol, bar_status="final", bar_revision=1,
             available_ms=row["ts"]+MINUTE, bar_end_ms=row["ts"]+MINUTE) for row in flat(30)])
        await db.shadow_index_membership.insert_one({"_id": identity, "observed_ms": OPEN,
                                                     "sources": ["fixture"], "keys": keys})
        await basket(edge-BUCKET, 16_000)
        await evaluate()
        assert not await db.chart_option_breadth_asof.find_one({"end_ms": edge})
        # BSE captures during the real late-receipt window must still be usable.
        await basket(edge, 49_400)
        now[0] = edge+50_800
        await evaluate()
        row = await db.chart_option_breadth_asof.find_one({"end_ms": edge})
        assert row["snapshot"]["coverage"] == 1
        assert row["snapshot"]["observed_ms"] == edge+49_400 < row["observed_ms"]
        # A response outside the producer cutoff cannot rehabilitate a frozen decision.
        following = edge+BUCKET
        await basket(following, 55_001)
        now[0] = following+56_000
        await evaluate()
        row = await db.chart_option_breadth_asof.find_one({"end_ms": following})
        assert row["snapshot"]["coverage"] == 0
        assert journal.last_bar[symbol] == following-MINUTE
        summary = await journal.snapshot(symbol, 10)
        assert summary["current_session"] == day and summary["session_observation"]["observed_closes"] == 2
        now[0] += 86400000
        next_session = await journal.snapshot(symbol, 10)
        assert next_session["current_session"] != day
        assert next_session["observed_through_ms"] is None
        assert next_session["session_observation"]["observed_closes"] == 0
        assert next_session["status"] == "waiting"
    finally:
        await client.drop_database(db.name)
        client.close()
