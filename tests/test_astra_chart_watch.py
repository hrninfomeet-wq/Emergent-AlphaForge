"""Phase T. Compact, isolated chart measurements tied to committed journal IDs."""

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from app.option_engine import chart_watch as watch, live_view, market, observer
from app.option_engine.chart_levels import price_plan
from app.option_engine.config import SHARED_FLAG, SHARED_JOURNAL, GRACE_MS
from app.option_engine.observation_store import digest, report
from app.option_engine.terms import MissingEvidence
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
async def test_chart_to_journal_identity_in_real_observer(database, monkeypatch, isolated, tmp_path, s):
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
    await database.ticks.insert_one(quote(s, event, minute, target))
    assert await observer.observe_once(database, s, book, lambda: at)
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
