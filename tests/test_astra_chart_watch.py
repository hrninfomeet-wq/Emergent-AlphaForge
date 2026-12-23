"""Phase T. Compact, isolated chart measurements tied to committed journal IDs."""

import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from app.option_engine import chart_watch as watch, live_view, market, observer
from app.option_engine.chart_levels import price_plan
from app.option_engine.config import SHARED_FLAG, SHARED_JOURNAL, GRACE_MS
from app.option_engine.observation_store import digest, report
from app.option_engine.terms import MissingEvidence
from app.upstox_stream import UpstoxMarketStreamManager, normalize_feed_response
from tests.test_astra_directional import NIFTY, SENSEX
from tests.test_astra_shared_observer import database
from tests.test_option_engine_capture import isolated
from tests import test_astra_phase_j_signals as matrix


@pytest.fixture(params=[NIFTY, SENSEX], ids=["NIFTY", "SENSEX"])
def s(request):
    return request.param


def signal(s, name):
    token = s.study.segment + "|521"
    term = dict(
        instrument_key=token,
        contract_key=token + "|" + s.day,
        strike=25000,
        symbol=s.symbol,
        side="CE",
        expiry=s.day,
        tick_paise=5,
        lot_size=10,
    )
    book = dict(terms=[term], expiry=s.day, symbol=s.symbol, session=s.day, known_ms=s.at(540))
    row = dict(
        term,
        id=s.key + ":" + name,
        strategy=name,
        mode="strict",
        kind="signal",
        decision_ms=s.at(845) + 20000,
        premium=100,
        stop=None if name == "S5" else 80,
        details=dict(premium_basis="Best ask" if name in ("S3", "S4") else "Closed option candle"),
    )
    row["plan"] = price_plan(s, row, book["terms"], book["known_ms"])
    return row, book


def source(s, minute, *signals):
    result = dict(
        minute=minute,
        decision_ms=s.at(minute) + 20000,
        expiry=s.day,
        signals=[dict(signal_id=e["id"], contract_key=e["contract_key"]) for e in signals],
    )
    return dict(result=result, evidence="test", checksum=digest([result, "test"]))


def quote(s, e, minute, bid):
    at = s.at(minute) + GRACE_MS
    return dict(
        instrument_key=e["instrument_key"],
        expiry_date=s.day,
        contract_key=e["contract_key"],
        source="upstox_ws_v3",
        ts=at - 150,
        received_ts=at - 100,
        ingest_ts=at,
        initial_snapshot=False,
        best_bid_price=bid,
        best_ask_price=bid + 1,
        best_bid_quantity=50,
        best_ask_quantity=50,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,bids,kinds,levels",
    [
        ("S1", [125, 101, 99], ["target", "trail", "stop"], [124, 100.1, 100.1]),
        ("S2", [130, 100], ["target", "trail", "stop"], [130, 100, 100]),
        ("S3", [200, 260, 205], ["target", "trail", "trail", "stop"], [200, 100, 208, 208]),
        ("S4", [300, 620, 440], ["target", "target", "trail", "stop"], [300, 600, 465, 465]),
        ("S5", [140, 190, 150, 250], ["trail", "trail", "stop"], [100, 152, 152]),
        ("S6", [120, 75], ["stop"], [80]),
    ],
)
async def test_postcommit_marks_restart_prefix_and_stop(database, s, name, bids, kinds, levels):
    e, book = signal(s, name)
    original = deepcopy(e)
    raw = dict(steps=[])
    prefixes = []
    for offset, bid in enumerate([None, *bids]):
        minute = 845 + offset
        step = source(s, minute, *([e] if not offset else []))
        raw["steps"].append(step)
        if bid:
            await database.ticks.insert_one(quote(s, e, minute, bid))
        when = step["result"]["decision_ms"] + 57
        assert await watch.record(database, s, step, book, {}, lambda: when, local=False)
        assert not await watch.record(database, s, step, book, {}, lambda: when, local=False)
        prefixes.append((when, await watch.load(database, s, [e], (raw, None), when)))
    marks = prefixes[-1][1][e["id"]]["events"]
    assert [m["kind"] for m in marks] == kinds
    assert [m["price"] for m in marks] == levels
    assert len({m["id"] for m in marks}) == len(marks)
    for (at, before), (later, after) in zip(prefixes, prefixes[1:]):
        assert before == await watch.load(database, s, [e], (raw, None), at)
        assert before == await watch.load(database, s, [e], (raw, None), later - 1)
        assert after == await watch.load(database, s, [e], (raw, None), later)
    assert e == original and prefixes[-1][1][e["id"]]["status"] == "STOP_TOUCHED"
    await database[SHARED_JOURNAL].update_one({"_id": watch.key(s, False)}, {"$set": {"rows.1.bids": {}}})
    assert (await watch.load(database, s, [e], (raw, None), when))[e["id"]]["status"] == "UNAVAILABLE"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault", ["stale", "later", "wrong", "crossed", "empty", "other", "gap", "no_master"]
)
async def test_bad_or_missing_bid_cannot_raise_a_trail(database, s, fault):
    e, book = signal(s, "S5")
    first = source(s, 845, e)
    assert await watch.record(database, s, first, book, {}, lambda: s.at(845) + 21000, local=False)
    m = 847 if fault == "gap" else 846
    q = quote(s, e, m, 195)
    if fault == "stale":
        q["received_ts"] -= 3000
        q["ts"] -= 3000
    if fault == "later":
        q["ingest_ts"] += 1
    if fault == "wrong":
        q["expiry_date"] = "2027-01-01"
    if fault == "crossed":
        q["best_ask_price"] = 160
    if fault == "empty":
        q["best_bid_quantity"] = 0
    if fault == "other":
        q["contract_key"] += "x"
    if fault == "no_master":
        book = None
    if fault != "gap":
        await database.ticks.insert_one(q)
    step = source(s, m)
    assert await watch.record(database, s, step, book, {}, lambda: s.at(m) + 21000, local=False)
    raw = dict(steps=[first, step])
    result = (await watch.load(database, s, [e], (raw, None), s.at(850)))[e["id"]]
    assert result["gaps"] == (2 if fault == "gap" else 1)
    assert result["status"] == "BID_GAP" and not result["events"]
    with pytest.raises(MissingEvidence):
        doc = await database[SHARED_JOURNAL].find_one({"_id": watch.key(s, False)})
        watch.project(s, raw, doc, [e], s.at(850), local=True)


@pytest.mark.asyncio
async def test_failure_and_default_off_leave_original_intact(database, monkeypatch, s):
    for flag in (SHARED_FLAG, "ALPHAFORGE_ASTRA_LIVE_VIEW"):
        monkeypatch.setenv(flag, "1")
    flag = "ALPHAFORGE_ASTRA_CHART_WATCH"
    monkeypatch.delenv(flag, raising=False)
    monkeypatch.delenv("ALPHAFORGE_ASTRA_SHADOW", raising=False)
    task = AsyncMock(side_effect=RuntimeError("optional extension unavailable"))
    monkeypatch.setattr(watch, "record", task)
    assert await observer.observe_once(database, s, None, lambda: s.at(590) + 20000)
    assert not task.called
    monkeypatch.setenv(flag, "1")
    assert await observer.observe_once(database, s, None, lambda: s.at(591) + 20000)
    assert task.await_count == 1
    raw = await database[SHARED_JOURNAL].find_one({"_id": observer.identity(s)})
    assert report(s, raw, s.at(592), verify=True)["status"] == "OBSERVED"
    assert len(raw["steps"]) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault", [None, "disconnect", "reconnect", "overflow", "after", "wrong", "crossed", "snapshot", "silent"]
)
async def test_passive_window_reads_lease_only_quotes_without_changing_consumers(database, s, fault):
    stream = UpstoxMarketStreamManager()
    state = dict(mode="full", connected=True, reconnect_count=0, session_id="test")
    stream.status = lambda: dict(state)
    original = stream.subscribe()
    e, book = signal(s, "S5")
    a, b = source(s, 845, e), source(s, 846)
    window = watch.LiveBids(stream)
    assert await watch.record(database, s, a, book, {}, lambda: s.at(845) + 20000, local=False, window=window)
    at = s.at(846) + GRACE_MS
    now = [at - 5500]
    token = e["instrument_key"]
    level = dict(bidP=190, askP=191, bidQ=50, askQ=50)
    market_ff = dict(ltpc=dict(ltp=210, ltt=at - 500), marketLevel=dict(bidAskQuote=[level]))
    (tick,) = normalize_feed_response(
        dict(currentTs=at - 100, feeds={token: dict(fullFeed=dict(marketFF=market_ff))})
    )
    tick.update(stream_connection="one", initial_snapshot=False, ingest_ts=at)
    assert "contract_key" not in tick and not stream._persistent_ticks([tick])

    async def publish(seconds):
        now[0] += round(1000 * seconds)
        if now[0] < at:
            return
        if fault == "disconnect":
            state["connected"] = False
        if fault == "reconnect":
            state["reconnect_count"] += 1
        if fault == "after":
            tick["ingest_ts"] += 1
        if fault == "wrong":
            tick["expiry_date"] = "2027-01-05"
        if fault == "snapshot":
            tick["initial_snapshot"] = True
        if fault == "crossed":
            tick["best_ask_price"] = 188
        if fault == "overflow":
            for q in stream._tick_subscribers - {original}:
                q.dropped_count += 1
        if fault != "silent":
            stream._broadcast([tick])

    await window.sample(s, book, 846, lambda: now[0], publish)
    assert stream._tick_subscribers == {original} and original.qsize() == int(fault != "silent")
    assert not stream._quote_leases and not stream._required_keys and not stream._chart_leases
    stream.unsubscribe(original)
    # Neither an old, persisted version nor an update after the cutoff is a substitute.
    if fault:
        await database.ticks.insert_one(quote(s, e, 846, 220))
    stream._broadcast([dict(tick, best_bid_price=240, ingest_ts=at + 5)])
    assert await watch.record(database, s, b, book, {}, lambda: at + 10000, local=False, window=window)
    result = await watch.load(database, s, [e], (dict(steps=[a, b]), None), at + 10000)
    row = result[e["id"]]
    if fault:
        assert row["status"] == "BID_GAP" and not row["events"]
    else:
        assert row["samples"] == 1 and row["events"][0]["price"] == 152
        assert row["events"][0]["bid"] == 190 and row["events"][0]["received_ms"] == at


@pytest.mark.asyncio
async def test_cancelled_window_does_not_leave_a_consumer(s):
    stream = UpstoxMarketStreamManager()
    stream.status = lambda: dict(mode="full", connected=True)
    window = watch.LiveBids(stream)
    e, book = signal(s, "S5")
    window.register(s, s.day, [e["contract_key"]])
    now = s.at(846) + GRACE_MS - 2400
    task = asyncio.create_task(window.sample(s, book, 846, lambda: now))
    await asyncio.sleep(0)
    assert len(stream._tick_subscribers) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not stream._tick_subscribers and not window.ticks


@pytest.mark.asyncio
@pytest.mark.parametrize("minute", [600, 840])
async def test_late_optional_window_cannot_delay_observer(monkeypatch, s, minute):
    e, book = signal(s, "S5")
    now = [s.at(minute - 1) + observer._wake(minute - 1)]
    decisions, cancelled = [], []

    async def observe(db, session, master, *, window):
        assert master == book and session == s
        decisions.append(now[0])
        window.register(s, s.day, [e["contract_key"]])

    async def delayed(self, session, master, next_minute, clock):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(next_minute)

    async def wake(target, *_):
        await asyncio.sleep(0)
        now[0] = target

    monkeypatch.setattr(observer, "shared_enabled", lambda: len(decisions) < 2)
    monkeypatch.setattr(observer, "chart_watch_enabled", lambda: True)
    monkeypatch.setattr(observer, "now_ms", lambda: now[0])
    monkeypatch.setattr(observer, "session_book", AsyncMock(return_value=book))
    monkeypatch.setattr(observer, "observe_once", observe)
    monkeypatch.setattr(observer, "_until", wake)
    monkeypatch.setattr(watch.LiveBids, "sample", delayed)
    await observer._watch(None, s.symbol, object())
    assert decisions == [s.at(m) + observer._wake(m) for m in (minute - 1, minute)]
    assert cancelled == [minute, minute + 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("passive", [False, True])
async def test_chart_to_journal_identity_in_real_observer(
    database, monkeypatch, isolated, tmp_path, s, passive
):
    for flag in ("ALPHAFORGE_ASTRA_LIVE_VIEW", "ALPHAFORGE_ASTRA_CHART_WATCH"):
        monkeypatch.setenv(flag, "1")
    await matrix.test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, "S1", "CE")
    table = database[SHARED_JOURNAL]
    raw = await table.find_one({"_id": observer.identity(s)})
    first = raw["steps"][-1]["result"]
    start = first["decision_ms"]
    initial = await live_view.load(database, s, start)
    (event,) = [e for e in initial["events"] if e["kind"] == "signal"]
    ident = event["id"]
    assert initial["chart_updates"][ident]["status"] == "AWAITING_BID"
    book = await database[market.BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    minute = first["minute"] + 1
    at = s.at(minute) + observer._wake(minute)
    target = event["plan"]["targets"][0]["price"]
    window = None
    tick = quote(s, event, minute, target)
    if passive:
        stream = UpstoxMarketStreamManager()
        stream.status = lambda: dict(mode="full", connected=True)
        window = watch.LiveBids(stream)
        window.register(s, book["expiry"], [event["contract_key"]])
        now = [tick["ingest_ts"] - 2300]

        async def publish(seconds):
            now[0] += round(seconds * 1000)
            stream._broadcast([dict(tick, stream_connection="one")])

        await window.sample(s, book, minute, lambda: now[0], publish)
    else:
        await database.ticks.insert_one(tick)
    assert await observer.observe_once(database, s, book, lambda: at, window=window)
    # Read again after the temporary daily master has gone away.
    await database[market.BOOKS].delete_one({"_id": book["_id"]})
    assert (await live_view.load(database, s, at - 1))["chart_updates"] == initial["chart_updates"]
    later = await live_view.load(database, s, at)
    assert later["events"] == initial["events"]
    marks = later["chart_updates"][ident]["events"]
    assert [(m["kind"], m["decision_ms"]) for m in marks] == [("target", at), ("trail", at)]
    assert marks[0]["price"] == target
    assert all(m["id"].startswith(ident + ":watch:") for m in marks)
    saved = await table.find_one({"_id": observer.identity(s)})
    assert report(s, saved, at, verify=True)["signals"] == first["signals"]
