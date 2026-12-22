"""Compare the actual paper worker and Lab HTTP read path on a private Mongo fixture."""
import asyncio
from datetime import date, datetime, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from motor.motor_asyncio import AsyncIOMotorClient
from tests import disposable_mongo_url
from pymongo.errors import ServerSelectionTimeoutError

from app import db as db_module
from app.mtf_resumption import SETUP_VERSION
from app.routers import chart_option_signals
from app.shadow_journal import MINUTE, ShadowJournal
from tests.test_mtf_resumption import fixture
from tests.test_shadow_pipeline import PaperFeed


@pytest.mark.parametrize("symbol,day,expiry", [
    ("NIFTY", "2026-11-18", "2026-11-26"),
    ("SENSEX", "2026-12-03", "2026-12-03"),
])
def test_paper_restart_and_replay_agree_on_trigger_contract_and_exit(monkeypatch, symbol, day, expiry):
    class CompletedStudyDay(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 4, 12, tzinfo=tz)

    monkeypatch.setattr(chart_option_signals, "datetime", CompletedStudyDay)
    async def run():
        client = AsyncIOMotorClient(disposable_mongo_url(), serverSelectionTimeoutMS=1500)
        name = "test_mtf_chart_lab_" + uuid4().hex
        try:
            db = client[name]
            current, prior = fixture()
            shift = (date.fromisoformat(day) - date(2026, 11, 18)).days * 1440 * MINUTE
            start = current[0]["ts"] + shift
            stamps = [start + n * MINUTE for n in (76, 80)]
            frozen = [dict(b, ts=b["ts"] + shift, instrument=symbol, volume=100, bar_status="final", bar_revision=1,
                           available_ms=b["ts"] + shift + MINUTE, bar_end_ms=b["ts"] + shift + MINUTE)
                      for b in [*prior[0], *prior[1], *current]]
            last = frozen[-1]
            frozen.append({**last, "ts": last["ts"] + MINUTE, "available_ms": last["available_ms"] + MINUTE,
                           "bar_end_ms": last["bar_end_ms"] + MINUTE})
            await db.candles_1m.insert_many(frozen)
            feed = PaperFeed()
            venue, lot = ("NSE_FO", 50) if symbol == "NIFTY" else ("BSE_FO", 20)
            identity = f"{venue}|test-CE"
            market_option = feed.option

            async def option(symbol, side, spot, stamp, *, target_expiry=None):
                assert target_expiry == (day if expiry == day else None)
                quote = await market_option(symbol, side, spot, stamp)
                feed.contracts[identity]["expiry"] = expiry
                return dict(quote, expiry=expiry)

            feed.option = option
            await db.option_contracts.insert_many([
                dict(underlying=symbol, side="CE", strike=strike, expiry_date=expiry, instrument_key=key,
                     lot_size=lot, tick_size=.05, first_seen_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
                for strike, key in [(100, identity), (150, f"{venue}|other-CE")]
            ])
            options = []
            for t in stamps:
                for at, low in [(t - MINUTE, 98.0), (t, 97.0)]:
                    options.append(dict(underlying=symbol, strike=100, expiry_date=expiry, side="CE",
                                        instrument_key=identity, ts=at, bar_end_ts=at+MINUTE,
                                        open=100., high=100.5, low=low, close=100., volume=1000))
            await db.options_1m.insert_many(options)

            def new_worker():
                w = ShadowJournal(db, feed, clock=feed.clock)
                w.in_session = True
                monkeypatch.setattr(chart_option_signals, "_service", w)
                return w

            worker = new_worker()
            await worker.indexes()
            for i, t in enumerate(stamps):
                feed.stamp, feed.bid, feed.ask = t + 500, 99.6, 100.4
                if i:
                    # A repaired earlier candle would erase the original arm if reread on restart.
                    row = frozen[len(prior[0]) + len(prior[1]) + 74]
                    await db.candles_1m.update_one({"_id": row["_id"]}, {"$set": {
                        "low": 90., "bar_revision": 2, "available_ms": t,
                        "bar_history": [{k: v for k, v in row.items() if k != "_id"}],
                    }})
                    worker = new_worker()
                await worker.decide_resumptions(feed.stamp)
                await worker.decide_resumptions(feed.stamp)
                feed.stamp += 1000
                await worker.advance(feed.stamp)
                feed.stamp += 1000
                feed.bid, feed.ask = 98., 98.1
                await worker.advance(feed.stamp)

            # A later warehouse reimport has discarded the old minute revision.
            await db.candles_1m.update_one({"_id": row["_id"]}, {"$unset": {"bar_history": ""}})
            monkeypatch.setattr(db_module, "get_db", lambda: db)
            app = FastAPI()
            app.include_router(chart_option_signals.api, prefix="/api/charts")
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://fixture") as http:
                path = "/api/charts/option-signals"
                journal = (await http.get(path, params={"symbol": symbol})).json()
                history = journal["items"]
                assert journal["resumption_research"].get("target_expiry") == (day if expiry == day else None)
                result = await http.get(path + "/replay", params={"symbol": symbol, "start":day, "end":day})
                assert result.status_code == 200, result.text
                replay = result.json()
            assert replay["coverage"]["frozen_prefix_through_ms"][day] == stamps[-1]
            assert len(history) == len(replay["observed"]) == len(feed.selections) == 2
            assert {r["trigger_timeframe"] for r in history} == {"1m", "5m"}
            observed = {r["id"]: r for r in replay["observed"]}
            for plan in history:
                tf = plan["trigger_timeframe"]
                modeled, = replay["arms"][tf]["trades"]
                assert plan["setup_version"] == SETUP_VERSION and plan["probability"]["eligible"] is False
                assert plan["status"] == modeled["status"] == "closed"
                assert plan["signal_ms"] == modeled["decision_ts_ms"]
                assert plan["contract"]["instrument_key"] == modeled["instrument_key"] == identity
                assert plan["contract"]["expiry"] == modeled["expiry"] == expiry
                assert plan["fill_price"] == modeled["entry_premium"]
                assert plan["exit_reason"] == "Premium stop" and modeled["reason"] == "premium_stop"
                assert modeled["exit_minute_ms"] <= plan["exit_ms"] <= modeled["exit_ts_ms"]
                assert plan["exit_price"] == modeled["exit_premium"] == 98.
                assert plan["net_rupees"] == modeled["net_pnl_inr"]
                assert all(plan[key] == value for key, value in observed[plan["id"]].items())
        finally:
            try:
                await client.drop_database(name)
            except ServerSelectionTimeoutError:
                pass
            client.close()
    asyncio.run(run())
