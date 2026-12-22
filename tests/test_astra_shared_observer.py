"""Phase I: offline event clock, restart and read-only integration tests."""

import asyncio
import gzip
from copy import deepcopy
from datetime import datetime, timezone
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from bson import BSON
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.option_engine import market, observer, maintenance
from app.option_engine.config import (
    CAPTURES,
    COLLECTION,
    FLAG,
    FIRST_SIGNAL,
    OPEN,
    REFERENCE,
    SHARED_FLAG,
    SHARED_JOURNAL,
    Session,
)
from app.option_engine.coverage import load_coverage
from app.option_engine.observation_store import _transition, digest, report
from app.option_engine.policy import ARMS
from app.option_engine.replay import snapshot
from app.option_engine.terms import MissingEvidence, stamp
from app.routers import astra_lab as api
from app.chain_snapshot import normalize_chain_response
from app.upstox_stream import normalize_feed_response, persist_ticks
from tests import disposable_mongo_url
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_directional_data import _market_cut
from tests.test_astra_expiry import expiry_frames
from tests.test_astra_expiry_data import _cut as expiry_cut
from tests.test_option_engine_capture import isolated, provider


@pytest_asyncio.fixture
async def database():
    from motor.motor_asyncio import AsyncIOMotorClient

    client = AsyncIOMotorClient(disposable_mongo_url(), serverSelectionTimeoutMS=2000)
    name = "tmp_astra_i_" + uuid4().hex
    try:
        yield client[name]
    finally:
        await client.drop_database(name)
        client.close()


def _clock(s, minute):
    return s.at(minute) + observer._wake(minute)


def _packet(s, minute, **inputs):
    return dict(
        minute=minute,
        expiry=s.day,
        decision_ms=_clock(s, minute),
        inputs={
            k: inputs.get(k, "AWAITING_5M" if k in ("S1", "S2", "S6") and minute % 5 else "MISSING_EVIDENCE")
            for k in ARMS
        },
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("name", ["S1", "S2", "S6", "S3", "S4"])
async def test_all_families_independent_of_s5_with_bson_restart_and_prefixes(s, name):
    tape = expiry_frames(s, name) if name in ("S3", "S4") else dict(scenario(name, s))
    doc = {"_id": observer.identity(s), "version": observer.VERSION, "steps": [], "blocks": {}, "state": {}}
    cuts = []
    for m in range(min(tape), max(tape) + 1):
        frames = {name: tape[m]} if m in tape else {}
        if name in ("S3", "S4"):
            frame = await observer.expiry_data.frames(
                expiry_cut(s, m, tape[m]), doc["state"].get("states", {})
            )
            frames = {name: frame[name]}
        packet = _packet(s, m, S5="MISSED_OPENING", **frames)
        state, step, blocks = _transition(s, doc["state"], packet)
        doc["steps"].append(step)
        doc["blocks"].update(blocks)
        doc["state"] = state
        doc["checkpoint"] = digest(state)
        doc = BSON.encode(doc).decode()
        cuts.append(report(s, doc, packet["decision_ms"]))
    assert cuts[-1]["strategies"][name].get("signal_id"), cuts[-1]["strategies"][name]
    assert cuts[-1]["signals"][-1]["strategy"] == name
    for result in cuts[:1] + cuts[-2:]:
        assert report(s, doc, result["through_ms"], verify=True) == result
    if len(cuts) > 1:
        assert not report(s, doc, cuts[-1]["through_ms"] - 1)["signals"]
    changed = deepcopy(doc)
    changed["steps"][-1]["result"]["signals"][0]["side"] = "other"
    with pytest.raises(MissingEvidence, match="RECEIPT_CHANGED"):
        report(s, changed, s.at(1440))


def test_skip_gap_clock_and_unknown_inputs_cannot_signal():
    s = NIFTY
    assert observer.due(s, _clock(s, REFERENCE) - 1) is None
    assert observer.due(s, _clock(s, REFERENCE)) == REFERENCE
    assert observer.due(s, _clock(s, 899)) == 899
    assert observer.due(s, _clock(s, 900)) is None
    assert observer.due(Session("NIFTY", "2026-12-27"), Session("NIFTY", "2026-12-27").at(600)) is None
    state, _ = observer.reduce(s, {}, _packet(s, 840, S3=expiry_frames(s)[840]))
    assert state["states"]["S3"]["reason"] == "PAIR_PINNED"
    next_state, row = observer.reduce(s, state, _packet(s, 842, S3=expiry_frames(s)[842]))
    assert row["gap"] and not row["signals"] and row["strategies"]["S3"]["reason"] == "EXPIRY_SEQUENCE_GAP"
    with pytest.raises(MissingEvidence, match="INVALID_OBSERVATION_CLOCK"):
        observer.reduce(s, next_state, _packet(s, 842))


def _blob(s, later_only=False):
    segment = s.study.segment
    rows = [
        "exchange,instrument_type,name,expiry,instrument_key,exchange_token,option_type,strike,tick_size,lot_size"
    ]
    for expiry in (["2026-12-31"] if later_only else [s.day, "2026-12-31"]):
        for side in ("CE", "PE"):
            n = len(rows)
            rows.append(f"{segment},OPTIDX,{s.symbol},{expiry},{segment}|{n},{n},{side},21000,0.05,20")
    rows.append(f"{segment},FUTIDX,{s.symbol},2026-12-31,{segment}|10,10,,,0.05,20")
    return gzip.compress("\n".join(rows).encode())


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_one_dated_public_master_across_restarts(monkeypatch, database, s):
    await maintenance.indexes(database)
    await maintenance.indexes(database)
    assert (await database[market.BOOKS].index_information())["astra_cache_expiry"]["expireAfterSeconds"] == 0
    assert not any("expireAfterSeconds" in i for i in (await database[CAPTURES].index_information()).values())
    now = s.at(OPEN - 10)
    published = datetime.fromtimestamp((now - 1000) / 1000, timezone.utc)
    download = AsyncMock(
        return_value=SimpleNamespace(content=_blob(s), headers={"last-modified": format_datetime(published)})
    )
    monkeypatch.setattr(market, "_public", download)
    book = await market.session_book(database, s, lambda: now)
    cached = await market.session_book(database, s, lambda: now + 100)
    assert cached == BSON.encode(book).decode() and cached["known_ms"] == now
    download.assert_awaited_once()
    assert len(book["terms"]) == 2 and book["expiry"] == s.day and book["terms"][0]["tick_paise"] == 5
    assert book["future"]["front"] and book["future"]["contract_key"].endswith("|2026-12-31")
    assert stamp(book[market.PRUNE_FIELD]) > s.at(930)


@pytest.mark.asyncio
async def test_rolled_or_stale_catalogue_rejected(monkeypatch, database):
    s = NIFTY
    now = s.at(OPEN - 1)
    response = SimpleNamespace(
        content=_blob(s, True),
        headers={
            "last-modified": format_datetime(datetime.fromtimestamp((now - 90000000) / 1000, timezone.utc))
        },
    )
    monkeypatch.setattr(market, "_public", AsyncMock(return_value=response))
    with pytest.raises(MissingEvidence, match="STALE_MASTER"):
        await market.session_book(database, s, lambda: now)
    response.headers["last-modified"] = format_datetime(datetime.fromtimestamp(now / 1000, timezone.utc))
    await database.option_contracts.insert_one({"underlying": s.symbol, "expiry_date": s.day})
    with pytest.raises(MissingEvidence, match="EARLIER_LISTING_PRESENT"):
        await market.session_book(database, s, lambda: now)
    assert not await database[market.BOOKS].count_documents({})


@pytest.mark.asyncio
async def test_cas_restart_conflicting_writers_and_read_api(monkeypatch, database):
    s, minute = NIFTY, 840
    clock = lambda: _clock(s, minute)
    monkeypatch.delenv(FLAG, raising=False)
    monkeypatch.delenv(SHARED_FLAG, raising=False)
    assert not await observer.observe_once(database, s, None, clock)
    monkeypatch.setenv(SHARED_FLAG, "1")
    first = await asyncio.gather(*(observer.observe_once(database, s, None, clock) for _ in range(2)))
    assert sorted(first) == [False, True]
    minute += 1
    assert await observer.observe_once(database, s, None, clock)
    assert not await observer.observe_once(database, s, None, clock)
    doc = await database[SHARED_JOURNAL].find_one({"_id": observer.identity(s)})
    assert len(doc["steps"]) == 2
    expected = report(s, doc, clock(), verify=True)
    assert set(expected["strategies"]) == set(ARMS) and not expected["signals"]
    app = FastAPI()
    app.include_router(api.api)
    monkeypatch.setattr(api, "get_db", lambda: database)
    monkeypatch.setattr(
        api, "datetime", SimpleNamespace(now=lambda tz: datetime.fromtimestamp(clock() / 1000, tz))
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://offline") as c:
        path = "/option-engine/lab/observations"
        params = dict(session=s.day, symbol=s.symbol)
        assert (await c.get(path, params=params)).json() == expected
        assert (await c.get(path, params=dict(params, as_of_ms=clock() - 1))).json() == report(
            s, doc, clock() - 1
        )
        assert (await c.post(path, params=params)).status_code == 405
        assert (await c.get(path, params=dict(params, session="bad"))).status_code == 422
    await database[SHARED_JOURNAL].update_one({"_id": doc["_id"]}, {"$set": {"state.last": 830}})
    with pytest.raises(MissingEvidence, match="CHECKPOINT_DIVERGED"):
        await observer.observe_once(database, s, None, clock)


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_current_opening_pin_cleanup_and_shared_signal_ids(monkeypatch, isolated, database, s):
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_S5_CURRENT_INDEX", "1" if s == SENSEX else "0")
    tape = provider(monkeypatch, s)
    assert await tape.collect()
    for minute in range(REFERENCE, FIRST_SIGNAL + 1):
        assert await tape.collect(minute)
        assert len(set(tape.requested[-1]) - {s.index_key}) == (20 if minute == REFERENCE else 2)
        assert await tape.decide(minute)
    assert not await tape.collect(FIRST_SIGNAL + 1)
    old = tape.read()
    assert old["verified"] and len(tape.signals) == 2
    assert old["capture_summary"]["expected"] == 20 + 2 * (FIRST_SIGNAL - REFERENCE)
    await database[CAPTURES].insert_many(list(tape.inputs.docs.values()))
    # A writer delayed in its eight-second budget cannot lose a signal at +15.
    assert not await observer.observe_once(database, s, None, lambda: s.at(FIRST_SIGNAL) + 15000)
    await database[COLLECTION].insert_one(tape.journal.doc)
    clock = lambda: _clock(s, FIRST_SIGNAL)
    assert await observer.observe_once(database, s, None, clock)
    combined = report(s, await database[SHARED_JOURNAL].find_one({}), clock(), verify=True)
    assert {r["signal_id"] for r in combined["signals"]} == {e["id"] for e in tape.signals}
    assert combined["arbitration"] == "SIDE_CONFLICT"
    before = await load_coverage(database, s, s.at(1100))
    assert before["expected"] == before["valid"] == 30 and len(before["opening"]) == 20
    assert before["slots"] == 6 and before["status"] == "COMPLETE"
    due = stamp(market.discard_after(s, s.day))
    assert not await maintenance.compact(database, due - 1)
    assert await maintenance.compact(database, due) == 5
    assert not await maintenance.compact(database, due + 1)
    assert await load_coverage(database, s, s.at(1100)) == before
    assert await database[CAPTURES].count_documents({"rows": {"$exists": True}}) == 1
    retained = await database[COLLECTION].find_one({})
    assert snapshot(s, retained, s.at(1440) - 1, enabled=True, replay=True) == old
    assert await database[CAPTURES].find_one({"_id": "astra:market-gets"})


@pytest.mark.asyncio
async def test_full_strip_and_lost_opening(monkeypatch, isolated):
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_S5_FULL_STRIP", "1")
    db = provider(monkeypatch, SENSEX)
    assert await db.collect() and await db.collect(REFERENCE) and await db.decide(REFERENCE)
    assert await db.collect(REFERENCE + 1) and len(db.requested[-1]) == 20
    assert not any("compact_after" in r for r in db.inputs.docs.values())
    monkeypatch.delenv("ALPHAFORGE_S5_FULL_STRIP")
    db = provider(monkeypatch, NIFTY)
    assert await db.collect()
    db.fault = lambda _, data: data.pop(next(iter(data)))
    assert await db.collect(REFERENCE) and await db.decide(REFERENCE)
    assert not await db.collect(REFERENCE + 1)
    assert not db.signals


@pytest.mark.asyncio
async def test_compaction_rotates_past_unverified_or_changed_copies(monkeypatch, isolated, database):
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_S5_CURRENT_INDEX", "1")
    s = NIFTY
    tape = provider(monkeypatch, s)
    assert await tape.collect()
    for m in range(REFERENCE, FIRST_SIGNAL + 1):
        assert await tape.collect(m) and await tape.decide(m)
    current = tape.inputs.docs
    current[f"{s.key}:561"]["index"]["close"] += 1
    current[f"{s.key}:562"]["rows"][0]["requested_ms"] -= 1
    del current[f"{s.key}:563"]["attempts"]
    current[f"{s.key}:564"]["attempts"].append({"error": "OHLC_TIMEOUT"})
    await database[CAPTURES].insert_many(list(current.values()))
    await database[COLLECTION].insert_one(tape.journal.doc)
    due = stamp(market.discard_after(s, s.day))
    page = {}
    assert not await maintenance.compact(database, due, 4, page)
    assert await maintenance.compact(database, due, 4, page) == 1
    assert not page
    assert await database[CAPTURES].count_documents({"rows": {"$exists": True}}) == 5
    assert (await database[CAPTURES].find_one({"compact": "journal-pair-v1"}))["slot"] == 565


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["S1", "S2", "S6"])
async def test_database_inputs_through_scheduler_without_s5(monkeypatch, name):
    monkeypatch.delenv(FLAG, raising=False)
    s, state = NIFTY, {}
    tape = dict(scenario(name, s))
    for m in range(min(tape), max(tape) + 1):
        if m in tape:
            cut = _market_cut(s, m, tape[m])
            cut.db.astra_directional_manifest = SimpleNamespace(find_one=AsyncMock(return_value=cut.context))
            book = dict(
                symbol=s.symbol,
                session=s.day,
                known_ms=cut.master_ms,
                expiry=s.day,
                terms=cut.terms,
                future=cut.context["future"],
            )
        front, inputs = await observer.collect(cut.db, s, m, state, book, _clock(s, m))
        assert front == s.day and inputs["S5"] == "S5_OBSERVER_DISABLED"
        state, decision = observer.reduce(s, state, _packet(s, m, **inputs))
    assert any(o["strategy"] == name for o in decision["signals"]), decision


@pytest.mark.asyncio
async def test_expiry_observation_keeps_running_with_failed_directional_reads(monkeypatch):
    s = NIFTY
    monkeypatch.setenv(FLAG, "1")
    book = dict(symbol=s.symbol, session=s.day, known_ms=s.at(OPEN), expiry=s.day, terms=[], future=None)
    db = SimpleNamespace(astra_directional_manifest=SimpleNamespace(find_one=AsyncMock(return_value=None)))
    monkeypatch.setattr(observer.directional_data, "frames", AsyncMock(side_effect=RuntimeError()))
    tape, state = expiry_frames(s), {}
    assemble = observer.expiry_data.frames
    for minute, frame in tape.items():
        current = await assemble(expiry_cut(s, minute, frame), state.get("states", {}))
        monkeypatch.setattr(
            observer.expiry_data, "frames", AsyncMock(return_value={"S3": current["S3"], "S4": "NO_BOOK"})
        )
        front, inputs = await observer.collect(db, s, minute, state, book, _clock(s, minute))
        assert front == s.day and inputs["S5"] == "OBSERVATION_WINDOW_CLOSED"
        state, decision = observer.reduce(s, state, _packet(s, minute, **inputs))
    assert decision["signals"][0]["strategy"] == "S3"
    assert decision["strategies"]["S4"]["reason"] == "NO_BOOK"


def test_chain_only_preserves_real_field_clocks():
    s = SENSEX
    leg = {"instrument_key": "BSE_FO|5", "market_data": {"oi": 100}, "option_greeks": {"delta": 0.5}}
    data = {"data": [{"strike_price": 82000, "call_options": leg}]}

    def read():
        return normalize_chain_response(
            data, instrument=s.symbol, session_date=s.day, captured_ts_ms=s.at(600)
        )["strikes"][0]["ce"]

    assert "oi_updated_ms" not in read() and "delta_ms" not in read()
    leg["market_data"]["oi_updated_ms"] = s.at(599)
    leg["option_greeks"]["delta_ms"] = s.at(600) - 5
    assert read()["oi_updated_ms"] == s.at(599) and read()["delta_ms"] == s.at(600) - 5


@pytest.mark.asyncio
async def test_depth_and_oi_clock_cannot_leak_across_same_trade_upserts(database, monkeypatch):
    monkeypatch.setenv(SHARED_FLAG, "1")
    s = NIFTY
    key, now = "NSE_FO|2", s.at(845)
    feed = {
        "ltpc": {"ltp": 20, "ltt": now - 20},
        "marketLevel": {"bidAskQuote": [dict(bidP=19.9, askP=20.0, bidQ=100, askQ=100)]},
        "oi": 100,
        "oi_ms": now - 20,
    }

    def decode(t):
        return normalize_feed_response({"currentTs": t, "feeds": {key: {"fullFeed": {"marketFF": feed}}}})[0]

    assert decode(None)["inferred_clock"]
    await persist_ticks(database, [decode(now)], "fixture")
    assert (await database.ticks.find_one({}))["oi_ms"] == now - 20
    del feed["marketLevel"], feed["oi_ms"]
    await persist_ticks(database, [decode(now + 1)], "fixture")
    row = await database.ticks.find_one({})
    assert row["incomplete_depth"] and "oi_ms" not in row
    assert not observer.expiry_data._books(
        [dict(instrument_key=key, contract_key=key + "|" + s.day, expiry=s.day)], {key: row}
    )


def test_older_valid_close_cannot_confirm_with_stale_expiry_evidence():
    state = {}
    for minute, frame in expiry_frames(NIFTY).items():
        state, result = observer.reduce(NIFTY, state, _packet(NIFTY, minute, S3=frame))
    assert result["strategies"]["S3"]["reason"] == "STALE_EXPIRY_EVIDENCE"
    assert not result["signals"]


def test_idle_session_has_bounded_storage_and_replays_without_market_cache():
    s = SENSEX
    doc = dict(_id=observer.identity(s), version=observer.VERSION, steps=[], blocks={}, state={})
    for minute in range(REFERENCE, observer.STOP):
        packet = _packet(s, minute)
        state, step, blocks = _transition(s, doc["state"], packet)
        doc["steps"].append(step)
        doc["blocks"].update(blocks)
        doc.update(state=state, checkpoint=digest(state))
    assert len(doc["steps"]) == 340 and len(BSON.encode(doc)) < 600_000
    result = report(s, BSON.encode(doc).decode(), s.at(1440), verify=True)
    assert result["through_ms"] == _clock(s, 899) and not result["signals"]


@pytest.mark.asyncio
async def test_cross_source_expiry_conflict_produces_no_offers(monkeypatch):
    s = NIFTY
    wrong = {"expiry": "2026-12-29", "signals": []}
    monkeypatch.setattr(observer, "_s5", AsyncMock(return_value=wrong))
    front, inputs = await observer.collect(None, s, 585, {"expiry": s.day}, {"expiry": s.day}, _clock(s, 585))
    assert front == s.day and set(inputs.values()) == {"CURRENT_EXPIRY_CONFLICT"}
    assert not observer.reduce(s, {}, _packet(s, 585, **inputs))[1]["signals"]
