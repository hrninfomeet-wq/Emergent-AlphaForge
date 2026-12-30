"""Observation-only, synthetic Phase U end-to-end checks, both dated series."""

import asyncio
import json
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from bson import BSON

from app.option_engine import tick_watch as watch, tick_levels as levels, config, live_view, journal, observer
from app.option_engine.terms import MissingEvidence
from app.routers import astra_lab
from app.upstox_stream import UpstoxMarketStreamManager, normalize_feed_response
from tests.test_astra_chart_watch import signal, quote, database, isolated, s, NIFTY, SENSEX, matrix
from tests.test_astra_api import client, URL


def enable(mp):
    for flag in (
        config.SHARED_FLAG,
        "ALPHAFORGE_ASTRA_LIVE_VIEW",
        "ALPHAFORGE_ASTRA_CHART_WATCH",
        "ALPHAFORGE_ASTRA_TICK_WATCH",
    ):
        mp.setenv(flag, "1")


def event(s, name="S1"):
    row, master = signal(s, name)
    row.update(signal_id=row["id"], session=s.day)
    if name == "S5":
        row["evidence"] = {"contract_key": row["contract_key"]}
    return row, master


def frame(s, e, bid, lag=50, **extra):
    t = e["decision_ms"] + lag
    row = quote(s, e, 845, bid)
    row.update(mode="full", stream_connection="c1", ts=s.at(840), received_ts=t, ingest_ts=t + 5)
    return dict(row, **extra)


def service(db=None):
    stream = UpstoxMarketStreamManager()
    stream.status = lambda: dict(stream._session, connected=True)
    return watch.Watch(db, stream), stream


@pytest.mark.parametrize(
    "name,bids,marks",
    [
        ("S1", [125, 105, 99, 200], [("target", 124), ("trail", 100.1), ("stop", 100.1)]),
        ("S1", [79, 105, 125], [("stop", 80)]),
        ("S2", [130, 100], [("target", 130), ("trail", 100), ("stop", 100)]),
        ("S3", [200, 260, 205], [("target", 200), ("trail", 100), ("trail", 208), ("stop", 208)]),
        ("S4", [620, 440], [("target", 300), ("target", 600), ("trail", 465), ("stop", 465)]),
        ("S5", [140, 190, 150, 250], [("trail", 100), ("trail", 152), ("stop", 152)]),
        ("S6", [120, 75], [("stop", 80)]),
    ],
)
def test_every_change_same_trade_time_same_millisecond(s, name, bids, marks):
    e, book = event(s, name)
    owner, stream = service()
    t = e["decision_ms"]
    owner.add(s, e, book, t)
    first = frame(s, e, bids[0])
    stream._broadcast([first, first] + [frame(s, e, bid) for bid in bids[1:]])
    owner.drain(t + 100)
    item = owner.tracks[e["id"]]
    assert item.view(t + 99)["samples"] == 0
    view = item.view(t + 100)
    assert [(m["kind"], m["price"]) for m in view["events"]] == marks
    assert all(m["quote_ms"] <= m["received_ms"] <= m["decision_ms"] == t + 100 for m in view["events"])
    assert view["status"] == "STOP_TOUCHED" and not owner.queue
    assert view["samples"] == bids.index(view["last_bid"]) + 1
    assert view["gaps"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        dict(initial_snapshot=True),
        dict(mode="ltpc"),
        dict(expiry_date="2030-01-01"),
        dict(expiry="2030-01-01"),
        dict(inferred_clock=True),
        dict(best_bid_quantity=0),
        dict(best_ask_price=99),
        dict(best_bid_price=None, last_price=1),
        dict(contract_key="x"),
        dict(incomplete_depth=True),
        dict(source="archive"),
        dict(received_ts=1),
        dict(best_bid_price=125.01),
        dict(side="PE"),
        dict(strike=1),
        dict(stream_connection=None),
    ],
)
def test_no_ltp_backfill_wrong_contract_or_invalid_depth(s, bad):
    e, book = event(s)
    t = e["decision_ms"]
    owner, stream = service()
    owner.add(s, e, book, t)
    stream._broadcast([frame(s, e, 130, **bad)])
    owner.drain(t + 100)
    view = owner.tracks[e["id"]].view(t + 100)
    assert view["status"] == "BID_GAP" and view["samples"] == 0 and not view["events"]


def test_out_of_order_duplicate_and_silent_feed(s):
    e, book = event(s)
    t = e["decision_ms"]
    owner, stream = service()
    owner.add(s, e, book, t)
    owner.add(s, e, book, t)
    stream._broadcast([frame(s, e, 130, 0), frame(s, e, 110, 90), frame(s, e, 65, 30)])
    owner.drain(t + 100)
    item = owner.tracks[e["id"]]
    assert item.active and item.state["gap_reason"] == "OUT_OF_ORDER"
    assert item.state["samples"] == 1
    stream._broadcast([frame(s, e, 111, 150)])
    owner.drain(t + 200)
    owner.check(t + 6000)
    assert item.state["gap_reason"] == "QUOTE_SILENCE" and item.state["gaps"] == 2
    stream._session["reconnect_count"] = 1
    owner.check(t + 6050)
    stream._broadcast([frame(s, e, 105, 6100)])
    owner.drain(t + 6200)
    assert item.active and item.state["samples"] == 3 and item.state["high"] == 11100
    assert item.state["gaps"] == 2 and not item.changes


@pytest.mark.asyncio
async def test_budget_both_indices_owner_isolation_and_close(monkeypatch):
    owner, stream = service()
    other = stream.subscribe(max_queue=2)
    nifty = config.Session("NIFTY", SENSEX.day)
    a, book = event(nifty)
    b, bbook = event(SENSEX)
    key = a["instrument_key"]
    other_lease = await stream.acquire_quote_batch([key])
    t = a["decision_ms"]
    owner.add(nifty, a, book, t)
    stream._broadcast([frame(nifty, a, 125)])
    owner.add(SENSEX, b, bbook, b["decision_ms"])
    stream._broadcast([frame(SENSEX, b, 99)])
    owner.drain(max(t, b["decision_ms"]) + 80)
    assert owner.tracks[b["id"]].state["samples"] == owner.tracks[a["id"]].state["samples"] == 1
    await owner.lease_once(t)
    assert set(owner.leased) == {key, b["instrument_key"]} and len(stream._quote_leases) == 2
    assert not stream._persistent_ticks([frame(SENSEX, b, 104)])
    owner.check(max(item.spec["close"] for item in owner.tracks.values()))
    assert not owner.by_token and owner.queue is None
    await owner.lease_once(t + 5000)
    assert set(stream._quote_leases) == {other_lease}
    assert other in stream._tick_subscribers and other.qsize() == 2
    assert all(not item.active for item in owner.tracks.values())


@pytest.mark.asyncio
async def test_budget_and_overflow_are_observable(s, monkeypatch):
    monkeypatch.setattr(watch, "MAX_QUEUE", 2)
    owner, stream = service()
    e, book = event(s)
    t = e["decision_ms"]
    stream._session["instrument_keys"] = [str(n) for n in range(1300)]
    owner.add(s, e, book, t)
    await owner.lease_once(t)
    assert not stream._quote_leases
    stream._broadcast([frame(s, e, b, i) for i, b in enumerate((124, 120, 118), 1)])
    owner.drain(t + 100)
    item = owner.tracks[e["id"]]
    assert item.state["gap_reason"] == "QUEUE_OVERFLOW" and item.state["samples"] == 2
    stream._session["instrument_keys"] = []
    await owner.lease_once(t + 3000)
    assert len(stream._quote_leases) == 1
    await owner.lease_once(t + 6000)
    assert len(stream._quote_leases) == 1


@pytest.mark.asyncio
async def test_compact_persistence_cleanup_cursors_integrity_and_restart(database, s, monkeypatch):
    e, book = event(s)
    db = database
    owner, stream = service(db)
    t = e["decision_ms"]
    owner.add(s, e, book, t)
    stream._broadcast([frame(s, e, 101 + i % 2, i + 1) for i in range(4000)])
    for i in range(16):
        owner.drain(t + 4050)
    await owner.save(t + 4100)
    key = e["id"]
    table = db[levels.COLLECTION]
    row = await table.find_one({})
    assert row["state"]["samples"] == 4000 and len(BSON.encode(row)) < 2000
    assert await db.ticks.count_documents({}) == 0 and not row.get("changes")
    stream._broadcast([frame(s, e, 125, 4200)])
    owner.drain(t + 4250)
    await owner.save(t + 4260)
    assert await table.count_documents({}) == 1
    before = (await watch.load(db, s, [e], t + 4249))[key]
    # Only the first receipt and crossings survive. No fabricated minute high
    # and no use of the final state after this historical cursor.
    assert before["high_bid"] == 101 and before["samples"] == 1 and not before["events"]
    after = (await watch.load(db, s, [e], t + 4250))[key]
    assert after["samples"] == 4001 and after["mfe"] == 25
    assert [x["id"] for x in after["events"]] == [key + ":tick:1", key + ":tick:2"]
    monkeypatch.setattr(live_view, "load", AsyncMock(return_value={"events": [e]}))
    restarted, feed = service(db)
    await restarted.restore(s, t + 8000)
    await restarted.restore(s, t + 8000)
    item = restarted.tracks[key]
    assert item.state["gap_reason"] == "RESTART"
    feed._broadcast([frame(s, e, 99, 8100), frame(s, e, 200, 8200)])
    restarted.drain(t + 8250)
    await restarted.save(t + 8300)
    final = (await watch.load(db, s, [e], t + 8500))[key]
    assert final["status"] == "STOP_TOUCHED" and final["gaps"] == 1 and final["samples"] == 4002
    assert final["events"][:-1] == after["events"]
    assert (await watch.load(db, s, [e], t + 4250))[key] == after
    await table.update_one({}, {"$set": {"state.high": 90000}})
    assert (await watch.load(db, s, [e], t + 8500))[key] == {"status": "UNAVAILABLE"}


@pytest.mark.asyncio
async def test_real_s5_writer_publishes_after_commit_only(s, monkeypatch, isolated):
    enable(monkeypatch)
    tape = await matrix._s5(monkeypatch, s, "CE", False)
    owner, stream = service()
    monkeypatch.setattr(watch, "_active", owner)
    notify = watch.confirmed
    calls = []

    def record(db, session, events, *rest):
        confirmed = [e for e in events if e["kind"] == "signal"]
        assert len(confirmed) == 1
        e = confirmed[0]
        term = {k: e[k] for k in ("side", "expiry", "instrument_key", "strike", "symbol")}
        term.update(contract_key=e["evidence"]["contract_key"], tick_paise=5)
        book = dict(terms=[term], expiry=e["expiry"], symbol=s.symbol, session=s.day, known_ms=s.at(540))
        owner.db = db
        monkeypatch.setattr(watch, "now_ms", lambda: e["decision_ms"])
        watch.master(db, s, book)
        notify(db, session, events, *rest)
        calls.append(e)

    monkeypatch.setattr(watch, "confirmed", record)
    for m in range(config.REFERENCE, config.FIRST_SIGNAL + 1):
        assert await tape.collect(m) and await tape.decide(m)
    assert len(calls) == 1 and list(owner.tracks) == [tape.signals[0]["id"]]
    e = calls[0]
    assert owner.tracks[e["id"]].spec["strategy"] == "S5"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["S1", "S2", "S3", "S4", "S6"])
@pytest.mark.parametrize("side", ["CE", "PE"])
async def test_shared_commit_identity_and_ui_stream(database, monkeypatch, s, isolated, tmp_path, name, side):
    enable(monkeypatch)
    owner, stream = service(database)
    monkeypatch.setattr(watch, "_active", owner)
    notify = watch.confirmed

    def record(db, session, events, book=None):
        for row in events:
            monkeypatch.setattr(watch, "now_ms", lambda: row["decision_ms"])
            notify(db, session, [row], book)

    monkeypatch.setattr(watch, "confirmed", record)
    await matrix.test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, name, side)
    monkeypatch.setattr(watch, "now_ms", lambda: s.at(910))
    (item,) = owner.tracks.values()
    key = item.spec["id"]
    view = await live_view.load(database, s, s.at(910))
    (event,) = [e for e in view["events"] if e["kind"] == "signal"]
    assert event["id"] == key
    assert view["tick_updates"][key]["status"] == "AWAITING_BID"
    t = event["decision_ms"]
    early = event["plan"]["stop"]
    row = frame(s, event, early, 100)
    row["best_ask_price"] = round(early + 1, 2)
    stream._broadcast([row])
    owner.drain(t + 110)
    body = watch.messages(database, s)
    data = json.loads((await anext(body)).removeprefix("data: "))
    await body.aclose()
    assert data["session"] == s.day and data["tick_updates"][key]["events"][0]["kind"] == "stop"
    assert (await live_view.load(database, s, s.at(910)))["tick_updates"] == data["tick_updates"]
    assert view["events"] == (await live_view.load(database, s, s.at(910)))["events"]
    # Membership applies to the originating decision, not the time of the bid.
    from app.option_engine import session_strategies
    for at, visible in [(t-1, False), (t+1, True)]:
        async def scope(db, session):
            return [dict(from_ms=at, enabled=[])], 1
        monkeypatch.setattr(session_strategies, "read", scope)
        body = watch.messages(database, s, session_scope=True)
        scoped = json.loads((await anext(body)).removeprefix("data: "))
        await body.aclose()
        assert (key in scoped["tick_updates"]) == visible


@pytest.mark.asyncio
async def test_disabled_and_current_only_route(monkeypatch):
    today = datetime.now(config.IST).date().isoformat()
    params = {"session": today, "symbol": "SENSEX"}
    monkeypatch.delenv("ALPHAFORGE_ASTRA_TICK_WATCH", raising=False)
    assert not config.tick_watch_enabled()
    async with client(monkeypatch) as c:
        assert (await c.get(URL + "/tick-stream", params=params)).status_code == 204
        enable(monkeypatch)
        assert (
            await c.get(URL + "/tick-stream", params=dict(params, session="2000-01-01"))
        ).status_code == 422
        marker = object()
        monkeypatch.setattr(astra_lab, "get_db", lambda: marker)

        async def demo(db, s, *, session_scope):
            assert session_scope
            assert db is marker and s.day == today
            yield "data: {}\n\n"

        monkeypatch.setattr(watch, "messages", demo)
        reply = await c.get(URL + "/tick-stream", params=params)
        assert reply.headers["cache-control"] == "no-store" and reply.headers["x-accel-buffering"] == "no"
        assert reply.text == "data: {}\n\n"


@pytest.mark.asyncio
async def test_lost_ack_with_live_bids_does_not_duplicate_a_crossing(database, s):
    e, book = event(s)
    owner, stream = service(database)
    t = e["decision_ms"]
    owner.add(s, e, book, t)
    stream._broadcast([frame(s, e, 125)])
    owner.drain(t + 100)
    item = owner.tracks[e["id"]]
    table = database[levels.COLLECTION]

    class Lost:
        async def update_one(self, *args, **kwargs):
            await table.update_one(*args, **kwargs)
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await item.flush({levels.COLLECTION: Lost()}, t + 110)
    stream._broadcast([frame(s, e, 90, 200)])
    owner.drain(t + 210)
    await owner.save(t + 220, force=True)
    row = await table.find_one({})
    restored = levels.Track.restore(item.spec, row)
    assert restored.view(t + 230) == item.view(t + 230)
    assert [change[1] for change in restored.changes] == ["target", "trail", "stop"]
    assert row["revision"] == 2
    await owner.save(item.spec["close"] + 60_000)
    assert not owner.tracks
    assert (await watch.load(database, s, [e], item.spec["close"]))[e["id"]]["status"] == "STOP_TOUCHED"


@pytest.mark.asyncio
async def test_real_worker_receives_normalized_quotes_without_a_chart_and_releases(database, s, monkeypatch):
    enable(monkeypatch)
    _, stream = service()
    e, book = event(s)
    t = e["decision_ms"]
    clock = [t]
    monkeypatch.setattr(watch, "now_ms", lambda: clock[0])
    monkeypatch.setattr(live_view, "load", AsyncMock(return_value={"events": []}))
    job = asyncio.create_task(watch.run(database, stream))
    try:
        await asyncio.sleep(0)
        watch.confirmed(database, s, [dict(e, kind="setup"), dict(e, kind="armed")], book)
        assert not stream._tick_subscribers
        watch.confirmed(database, s, [e], book)
        owner = watch._active
        assert len(stream._tick_subscribers) == 1

        async def until(check):
            while not check():
                await asyncio.sleep(0.01)

        await asyncio.wait_for(until(lambda: owner.lease), 2)
        token = e["instrument_key"]
        ticks = []
        for i, b in enumerate([101, 125, 105], 1):
            level = dict(bidQ=50, bidP=b, askQ=50, askP=b + 1)
            market = dict(ltpc=dict(ltp=1, ltt=t - 3000), marketLevel=dict(bidAskQuote=[level]))
            packet = dict(currentTs=t + i, feeds={token: dict(fullFeed=dict(marketFF=market))})
            (tick,) = normalize_feed_response(packet)
            ticks.append(dict(tick, ingest_ts=t + i + 1, stream_connection="live", initial_snapshot=False))
        clock[0] += 100
        stream._broadcast(ticks)
        item = owner.tracks[e["id"]]
        await asyncio.wait_for(until(lambda: item.state["samples"] == 3), 2)
        assert item.state["high"] == 12500 and item.state["last"] == 10500 and item.active
        assert item.changes[0][5:7] == [t + 2, t + 3]
    finally:
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
    assert watch._active is None and not stream._tick_subscribers and not stream._quote_leases
    saved = await database[levels.COLLECTION].find_one({})
    assert saved["state"]["gap_reason"] == "SHUTDOWN"
    assert saved["state"]["samples"] == 3
    assert not await database.ticks.count_documents({})


def test_unverified_contracts_and_late_terms_are_never_watched(s):
    owner, stream = service()
    e, book = event(s)
    t = e["decision_ms"]
    for bad in [
        dict(book, session="2020-01-01"),
        dict(book, known_ms=t + 1),
        dict(book, terms=[]),
        dict(book, expiry="2031-01-01"),
        dict(book, terms=book["terms"] * 2),
    ]:
        with pytest.raises(MissingEvidence):
            owner.add(s, e, bad, t)
    assert not owner.tracks and not stream._tick_subscribers


def test_abrupt_laptop_shutdown_does_not_imply_coverage_to_close(s):
    owner, stream = service()
    e, book = event(s)
    t = e["decision_ms"]
    owner.add(s, e, book, t)
    stream._broadcast([frame(s, e, 105)])
    owner.drain(t + 100)
    item = owner.tracks[e["id"]]
    before = item.view(t + 100)
    view = item.view(item.spec["close"])
    assert view["status"] == "CLOSED" and view["gap_reason"] == "END_UNOBSERVED"
    assert view["samples"] == 1 and not view["events"]
    assert before == item.view(t + 100) and before["gaps"] == 0
    owner.check(s.at(1440) + 10_000)
    prior = item.view(s.at(1440) - 1)
    assert prior["high_bid"] == 105 and prior["through_ms"] == item.spec["close"]
    assert prior["gap_reason"] == "END_UNOBSERVED" and not prior["active"]
