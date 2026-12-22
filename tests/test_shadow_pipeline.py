"""Public chart routes and forward journal with a private, disposable real Mongo DB."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import json
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from motor.motor_asyncio import AsyncIOMotorClient
from tests import disposable_mongo_url

from app.routers import chart_option_signals, charts
from app.shadow_evidence import CONTROL, SETUP
from app.shadow_journal import MINUTE, SYMBOLS, ShadowJournal
from tests.test_shadow_setups import OPEN, mirror, trend


class PaperFeed:
    """Scripted time, breadth and two-sided options. No broker or app runtime."""

    def __init__(self):
        self.stamp = OPEN + 145 * MINUTE + 1000
        self.bid = 100.0
        self.ask = 100.1
        self.forming = {}
        self.contracts = {}
        self.selections = []
        self.breadth_reads = []

    def clock(self):
        return self.stamp

    async def breadth(self, symbol, day, end):
        self.breadth_reads.append((symbol, end))
        up, down = (.80, .20) if symbol == "NIFTY" else (.20, .80)
        return dict(up=up, down=down, coverage=1.0, reason=None, through_ms=end,
                    observed_ms=self.stamp, membership_observed_ms=OPEN)

    async def option(self, symbol, side, spot, stamp):
        venue, spacing, lotsize = ("NSE_FO", 50, 50) if symbol == "NIFTY" else ("BSE_FO", 100, 20)
        key = f"{venue}|test-{side}"
        self.contracts[key] = dict(instrument_key=key, expiry="2026-11-26", side=side,
                                   strike=round(spot / spacing) * spacing, lot_size=lotsize,
                                   tick_size=.05, previous_low=98.0)
        self.selections.append((symbol, side))
        quote = await self.quote(key, stamp)
        return dict(quote, previous_bar_ms=(stamp // MINUTE - 1) * MINUTE,
                    previous_bar_source="upstox_intraday", previous_bar_fallback=True)

    async def quote(self, key, stamp):
        return dict(self.contracts[key], bid=self.bid, ask=self.ask, bid_qty=100, ask_qty=100,
                    quote_ms=stamp, received_ms=stamp)

    async def quotes(self, keys, stamp):
        return {key: await self.quote(key, stamp) for key in keys}


@asynccontextmanager
async def journal_stream(app, symbol):
    """Read the router's individual ASGI SSE frames without HTTP body buffering."""
    path = "/api/charts/option-signals/stream"
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()
    await incoming.put({"type": "http.request", "body": b"", "more_body": False})
    scope = dict(type="http", asgi={"version": "3.0", "spec_version": "2.3"},
                 method="GET", path=path, raw_path=path.encode(), query_string=f"symbol={symbol}".encode(),
                 scheme="http", http_version="1.1", headers=[], server=("chart.test", 80),
                 client=("test", 1), root_path="")
    task = asyncio.create_task(app(scope, incoming.get, outgoing.put))

    async def receive():
        frame = await asyncio.wait_for(outgoing.get(), 3)
        assert frame["type"] == "http.response.body"
        event_line, payload_line = frame["body"].decode().strip().splitlines()
        return event_line.removeprefix("event: "), json.loads(payload_line.removeprefix("data: "))

    try:
        response = await asyncio.wait_for(outgoing.get(), 3)
        assert response["status"] == 200
        assert (await receive()) == ("journal", {"symbol": symbol, "refresh": True})
        yield receive
    finally:
        await incoming.put({"type": "http.disconnect"})
        await asyncio.wait_for(task, 3)


async def history(http, symbol, **params):
    response = await http.get("/api/charts/option-signals", params={"symbol": symbol, **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_chart_plans_fills_restarts_retractions_and_loss_reviews(monkeypatch):
    async def run():
        client = AsyncIOMotorClient(disposable_mongo_url(), serverSelectionTimeoutMS=1500)

        name = "test_shadow_pipeline_" + uuid4().hex
        db = client[name]
        feed = PaperFeed()

        def worker():
            journal = ShadowJournal(db, feed, clock=feed.clock, forming=feed.forming.get)
            monkeypatch.setattr(chart_option_signals, "_service", journal)
            return journal

        try:
            journal = worker()
            await journal.indexes()
            bars = trend()
            for symbol in SYMBOLS:
                series = bars if symbol == "NIFTY" else mirror(bars)
                await db.candles_1m.insert_many([dict(b, instrument=symbol, bar_status="final",
                    bar_revision=1, bar_source="fixture", bar_end_ms=b["ts"]+MINUTE,
                    available_ms=b["ts"]+MINUTE) for b in series])
            app = FastAPI()
            app.include_router(charts.api, prefix="/api")
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://chart.test") as http:
                await journal.train(feed.stamp)
                await journal.decide(feed.stamp)
                for symbol in SYMBOLS:
                    assert not (await history(http, symbol))["items"]

                edge = OPEN + 150 * MINUTE
                feed.stamp = edge + 1000
                risk_check = journal.risk_block
                async def interrupt_one_plan(day, symbol, values):
                    if symbol == "NIFTY":
                        raise RuntimeError("simulated interruption after frozen quote")
                    return await risk_check(day, symbol, values)
                monkeypatch.setattr(journal, "risk_block", interrupt_one_plan)
                await journal.decide(feed.stamp)
                incomplete = await db.chart_option_sessions.find_one({"symbol": "NIFTY"})
                assert edge-MINUTE not in incomplete["htf_v1_observed"]
                monkeypatch.setattr(journal, "risk_block", risk_check)
                await journal.decide(feed.stamp)
                await journal.advance(feed.stamp)  # the decision quote cannot fill itself
                for symbol in SYMBOLS:
                    snapshot = await history(http, symbol)
                    assert {r["setup"] for r in snapshot["items"]} == {CONTROL, SETUP}
                    assert len(snapshot["items"]) == 2
                    for row in snapshot["items"]:
                        assert row["status"] == "pending" and row["bar_ms"] == edge-MINUTE
                        assert row["side"] == ("CE" if symbol == "NIFTY" else "PE")
                        assert row["probability"]["eligible"] is False
                        assert row["features"]["trigger_level"] > 0 and row["entry_limit"] == 100.15
                        assert row["option_candle"] == {"expected_ms": edge-MINUTE, "source": "upstox_intraday",
                                                        "fallback_attempted": True}
                        assert row["higher_timeframe"]["as_of_ms"] == edge+1000
                        assert row["challenger"]["decision"] == "unknown"
                        assert row["derivatives"]["as_of_ms"] == row["decision_ms"]
                    evidence = await db.chart_option_decisions.find_one({"bar_ms": edge-MINUTE, "symbol": symbol})
                    assert evidence["minute_revisions"] == [1]*150
                    assert snapshot["latency"]["samples"] == 2
                assert len(feed.selections) == 2  # one same-side quote shared across each pair

                feed.stamp += 1000
                await journal.advance(feed.stamp)
                filled = {}
                for symbol in SYMBOLS:
                    filled[symbol] = (await history(http, symbol))["items"]
                    assert all(r["status"] == "filled" and r["fill_price"] == 100.1 for r in filled[symbol])
                # Same clean lease release as ShadowJournal.run's shutdown path.
                released = await journal.state.delete_one({"_id": "worker", "owner": journal.owner})
                assert released.deleted_count == 1
                journal = worker()
                await journal.indexes()
                await journal.train(feed.stamp)
                await journal.decide(feed.stamp)
                await journal.advance(feed.stamp)
                for symbol in SYMBOLS:
                    assert (await history(http, symbol))["items"] == filled[symbol]
                assert len(feed.selections) == 2 and len(feed.breadth_reads) == 4

                async with AsyncExitStack() as streams:
                    receive = {s: await streams.enter_async_context(journal_stream(app, s)) for s in SYMBOLS}
                    for symbol, ref in journal.references.items():
                        p = ref["prior_close"]
                        bullish = symbol == "NIFTY"
                        extreme = ref["swing_high"]+10 if bullish else ref["swing_low"]-10
                        feed.forming[symbol] = dict(ts=edge, open=p, high=max(p, extreme), low=min(p, extreme),
                                                    close=extreme, last_tick_ts=feed.stamp)
                    await journal.recognize(feed.stamp)
                    for symbol in SYMBOLS:
                        event, data = await receive[symbol]()
                        assert (event, data["symbol"]) == ("pattern", symbol)
                        live = data["live_pattern"]
                        assert live == (await history(http, symbol))["live_pattern"]
                        assert any(p["pattern"] == "bos" for p in live["patterns"])
                    feed.stamp += 500
                    for b in feed.forming.values():
                        b.update(close=b["open"], last_tick_ts=feed.stamp)
                    await journal.recognize(feed.stamp)
                    for symbol in SYMBOLS:
                        event, data = await receive[symbol]()
                        assert event == "pattern"
                        assert all(p["pattern"] != "bos" for p in data["live_pattern"]["patterns"])
                        assert all(r["status"] == "filled" for r in (await history(http, symbol))["items"])
                assert not any(journal.listeners.values())

                feed.forming.clear()
                feed.stamp += 2500
                feed.bid, feed.ask = 97.8, 97.9
                await journal.advance(feed.stamp)
                for symbol in SYMBOLS:
                    result = await history(http, symbol)
                    assert len(result["items"]) == 2
                    for row in result["items"]:
                        assert [e["status"] for e in row["events"]] == ["pending", "filled", "closed"]
                        assert row["exit_reason"] == "Premium stop" and row["exit_price"] == 97.8
                        gross = (row["exit_price"] - row["fill_price"]) * row["quantity"]
                        assert row["charges"] > 0 and row["net_rupees"] == round(gross-row["charges"], 2)
                        assert row["review"]["outcome"] == "loss" and row["review"]["false_positive"] is None
                feed.stamp += 2500
                await journal.advance(feed.stamp)
                await journal.advance(feed.stamp)
                assert await journal.plans.count_documents({"status": "closed", "stress_pending": False}) == 4
                feed.stamp += 86_400_000
                await journal.train(feed.stamp)
                for symbol in SYMBOLS:
                    result = await history(http, symbol)
                    assert result["feedback"]["losses"] == result["feedback"]["samples"] == 1
                    assert result["feedback"]["loss_reasons"] == {"Premium stop": 1}
                    assert len(result["items"]) == 2
        finally:
            await client.drop_database(name)
            client.close()

    asyncio.run(run())
