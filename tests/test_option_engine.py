"""Offline S5 fixtures. No server startup, database connection, provider or orders."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from bson import BSON
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pymongo.errors import DuplicateKeyError, OperationFailure

from app.instruments import contract_identity_key
from app.option_engine.config import (CAPTURE_FLAG, COLLECTION, END, FIRST_SIGNAL, FLAG, GRACE_MS, MINUTE,
                                      READ_FLAG, REFERENCE, Session)
from app.option_engine.coordinator import due, observe_once, run
from app.option_engine.journal import append
from app.option_engine.replay import snapshot
from app.option_engine.strategies.s5 import advance
from app.option_engine.terms import MissingEvidence
from app.routers import option_engine as routes
from .test_option_engine_terms import market

NIFTY = Session("NIFTY", "2026-12-22")
SENSEX = Session("SENSEX", "2026-12-24")


def bson_copy(data):
    return BSON.encode(data).decode()


class Journal:
    """BSON round trip and single-document CAS. Reject any unexpected mutation."""

    def __init__(self):
        self.doc = None

    async def find_one(self, query, *projection):
        if self.doc and self.doc["_id"] == query["_id"]:
            return bson_copy(self.doc)

    async def insert_one(self, doc):
        if self.doc:
            raise DuplicateKeyError("key")
        self.doc = bson_copy(doc)

    async def update_one(self, query, update):
        if query != {"_id": self.doc["_id"], "state.last": self.doc["state"]["last"],
                     "state.done": self.doc["state"]["done"]}:
            return SimpleNamespace(modified_count=0)
        assert set(update) == {"$push", "$set"} and list(update["$set"]) == ["state"]
        self.doc["steps"].append(bson_copy(update["$push"]["steps"]))
        self.doc["state"] = bson_copy(update["$set"]["state"])
        return SimpleNamespace(modified_count=1)


class Tape:
    def __init__(self, s=NIFTY):
        self.s = s
        self.journal = Journal()
        self.chain, self.terms = market(s)
        self.previous = 20000
        self.open = 20000
        self.base = s.study.midpoint / 100
        self.chain_snapshots = AsyncMock()
        self.chain_snapshots.find_one.return_value = bson_copy(self.chain)
        self.option_contracts = MagicMock()
        self.option_contracts.find.return_value.to_list = AsyncMock(return_value=self.terms)
        self.ticks, self.astra_s5_capture = AsyncMock(), AsyncMock()
        self.astra_s5_capture.find_one.return_value = None
        self.candles_1m, self.options_1m = AsyncMock(), MagicMock()
        self.options_1m.find.return_value.to_list = AsyncMock()

    def __getitem__(self, collection):
        assert collection == COLLECTION
        return self.journal

    def load(self, minute, ce=None, pe=None):
        s = self.s
        end = s.at(minute)
        self.now = end + GRACE_MS
        self.ticks.find_one.return_value = bson_copy(dict(instrument_key=s.index_key, ts=s.at(555),
            ingest_ts=s.at(555)+5, open=self.open, close_price=self.previous, source="upstox_ws_v3"))
        self.candles_1m.find_one.return_value = bson_copy(dict(instrument=s.symbol, ts=end-MINUTE,
            close=25105 if s == NIFTY else 82450, bar_status="final", bar_revision=1,
            bar_source="upstox_ws_v3", available_ms=end+1000))
        rows = []
        for term in self.terms:
            price = ce if term["side"] == "CE" else pe
            price = self.base if price is None else price
            key = term["instrument_key"]
            rows.append(bson_copy(dict(**term, contract_key=contract_identity_key(key, term["expiry_date"]),
                ts=end-MINUTE, bar_end_ts=end, last_retrieved_at=datetime.fromtimestamp(
                    (end+9900)/1000, timezone.utc), open=price, high=price, low=price, close=price,
                source_endpoint="intraday", volume=40)))
        self.options_1m.find.return_value.to_list.return_value = rows
        return rows

    async def record(self, minute, ce=None, pe=None):
        self.load(minute, ce, pe)
        return await observe_once(self, self.s, lambda: self.now)

    def read(self, cutoff=None, replay=True):
        return snapshot(self.s, self.journal.doc, cutoff or self.s.at(1440), enabled=True, replay=replay)

    @property
    def signals(self):
        return [r for r in self.read()["events"] if r["kind"] == "signal"]


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.delenv(CAPTURE_FLAG, raising=False)
    monkeypatch.delenv(READ_FLAG, raising=False)


@pytest.mark.asyncio
async def test_no_implicit_start_or_data_reads(monkeypatch):
    monkeypatch.delenv(FLAG)
    monkeypatch.setenv("ALPHAFORGE_S5_CAPTURE", "1")
    await run(None)
    assert not await observe_once(None, NIFTY, lambda: NIFTY.at(REFERENCE)+GRACE_MS)
    assert due(NIFTY, NIFTY.at(REFERENCE)+GRACE_MS-1) is None
    holiday = Session("NIFTY", "2026-12-27")
    assert due(holiday, holiday.at(600)) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX, Session("NIFTY","2026-12-29"), Session("SENSEX","2026-12-31")])
async def test_exact_expiry_complete_path_and_every_replay_cut(s):
    db = Tape(s)
    for term in db.terms:
        term["weekly"] = False
    db.astra_s5_capture.find_one.return_value = dict(
        _id="other", session=s.day, kind="universe", symbol=s.symbol,
        expiry="2027-01-05", recorded_ms=s.at(558))
    cuts = []
    for minute in range(REFERENCE, FIRST_SIGNAL+3):
        limit = db.base * 1.5
        price = db.base if minute == REFERENCE else limit if minute >= FIRST_SIGNAL else limit-0.05
        assert await db.record(minute, price,
                               limit if minute == FIRST_SIGNAL+2 else None)
        cuts.append((db.now, db.read()))
        assert not await db.record(minute, 999, 999)
    opened = cuts[0][1]["events"]
    assert [r["kind"] for r in opened] == ["opening", "opening"]
    assert opened[0]["evidence"]["recorder"]["status"] == (
        "NOT_DTE0" if s.symbol == "NIFTY" else "NOT_APPLICABLE")
    assert len(db.signals) == 2
    for index, row in enumerate(db.signals):
        assert row["side"] == ("CE","PE")[index]
        assert row["expiry"] == s.day and row["dte"] == 0
        assert row["decision_ms"] == s.at(FIRST_SIGNAL+index*2)+GRACE_MS
        assert row["base"] == db.base and row["trigger"] == row["premium"] == limit
        assert row["bar_ms"] == row["decision_ms"]-MINUTE-GRACE_MS
        assert row["evidence"]["opening_id"] == opened[index]["id"]
        assert row["evidence"]["option"]["received_ms"] <= row["decision_ms"]
    assert not await db.record(FIRST_SIGNAL+3)
    assert db.journal.doc["state"]["done"]
    for i, (clock, expected) in enumerate(cuts):
        assert expected["verified"] and db.read(clock) == expected
        assert db.read(clock-1)["events"] == (cuts[i-1][1]["events"] if i else [])
        assert db.read(clock, replay=False)["events"] == expected["events"]
    assert not db.read(s.at(556))["verified"]


@pytest.mark.asyncio
async def test_separate_strikes_ties_and_exact_fractional_threshold():
    db = Tape()
    pair = {"strike": 25050}
    for item in list(db.terms):
        key = item["instrument_key"].replace("90", "80")
        db.terms.append({**item, "instrument_key": key, "strike": pair["strike"]})
        pair[item["side"].lower()] = dict(instrument_key=key, ltp=62.5)
    db.chain["strikes"].append(pair)
    db.chain["strike_count"] += 1
    db.chain_snapshots.find_one.return_value = bson_copy(db.chain)
    rows = db.load(REFERENCE, 62.55, 62.50)
    # CE ties choose the lower strike. PE has a unique winner at the upper strike.
    rows[-1].update(high=64, close=64)
    await observe_once(db, db.s, lambda: db.now)
    openings = db.read()["events"]
    assert [(r["side"], r["strike"]) for r in openings] == [("CE", 25050), ("PE", 25100)]
    assert openings[0]["trigger"] == 93.825
    db.terms[:] = [db.terms[2], db.terms[1]]
    for minute in range(REFERENCE+1, FIRST_SIGNAL+1):
        await db.record(minute, 93.80)
    assert not db.signals
    await db.record(FIRST_SIGNAL+1, 93.85)
    assert db.signals[0]["instrument_key"] == openings[0]["instrument_key"]
    assert db.signals[0]["strike"] == 25050


@pytest.mark.asyncio
async def test_later_chain_cannot_displace_a_known_same_day_series_even_with_same_tokens():
    db = Tape(Session("NIFTY", "2026-12-21"))
    db.chain_snapshots.find_one.return_value.update(
        expiry_date=NIFTY.day, requested_expiry_date=NIFTY.day)
    assert await db.record(REFERENCE)
    assert db.read()["events"][0]["reason"] == "NOT_CURRENT_EXPIRY"
    assert not db.signals
    assert db.option_contracts.find.called
    assert not db.options_1m.find.called
    assert not await db.record(FIRST_SIGNAL, 100)


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol,day,expiry,dte", [
    ("NIFTY", "2026-12-21", "2026-12-22", 1),
    ("SENSEX", "2026-12-22", "2026-12-24", 2),
    ("NIFTY", "2026-12-28", "2026-12-29", 1),
    ("SENSEX", "2026-12-30", "2026-12-31", 1),
    ("NIFTY", "2026-12-18", "2026-12-22", 2),
])
async def test_current_expiry_remains_pinned_through_replay_and_master_roll(symbol, day, expiry, dte):
    db = Tape(Session(symbol, day))
    for row in db.terms:
        row.update(expiry_date=expiry, weekly=False)
    db.chain_snapshots.find_one.return_value.update(expiry_date=expiry, requested_expiry_date=expiry)
    db.option_contracts.find.return_value.to_list.return_value = [
        *db.terms, *[{**r, "expiry_date":"2027-01-07", "weekly":True} for r in db.terms]]
    await db.record(REFERENCE)
    assert db.read(db.now-1)["expiry"] is None
    assert (db.read()["expiry"], db.read()["dte"]) == (expiry, dte)
    db.chain_snapshots.find_one.return_value = None
    db.option_contracts.find.return_value.to_list.return_value = []
    for minute in range(REFERENCE+1, FIRST_SIGNAL+1):
        await db.record(minute, db.base * 1.5 if minute == FIRST_SIGNAL else None)
    assert len(db.signals) == 1 and db.read()["verified"]
    assert db.signals[0]["expiry"] == expiry and db.signals[0]["dte"] == dte
    assert db.signals[0]["evidence"]["contract_key"].endswith("|" + expiry)
    db.chain_snapshots.find_one.assert_awaited_once()


@pytest.mark.asyncio
async def test_early_breach_needs_an_observed_reset_and_fresh_cross_only_once():
    db = Tape()
    await db.record(REFERENCE)
    for minute in range(REFERENCE+1, FIRST_SIGNAL+1):
        await db.record(minute, ce=100)
    assert db.signals == []
    assert [e["reason"] for e in db.read()["events"] if e["kind"] == "skip"] == ["ENTRY_WINDOW"]
    for i, price in enumerate([93.70, 93.75, 80, 100], FIRST_SIGNAL+1):
        await db.record(i, ce=price)
    assert [row["decision_ms"] for row in db.signals] == [db.s.at(FIRST_SIGNAL+2)+GRACE_MS]


@pytest.mark.asyncio
@pytest.mark.parametrize("opening,skip", [(20150,False),(20150.05,True),(19850,False),(19849.95,True)])
async def test_absolute_gap_boundary(opening, skip):
    db = Tape()
    db.open = opening
    await db.record(REFERENCE)
    assert db.journal.doc["state"]["done"] == skip
    if skip:
        assert db.read()["events"][0]["reason"] == "OPENING_GAP_OVER_75_BPS"
        assert not await db.record(REFERENCE+1)


@pytest.mark.asyncio
@pytest.mark.parametrize("fault,reason", [
    ("late", "OPTION_NOT_AVAILABLE"), ("other", "OPTION_IDENTITY_MISMATCH"),
    ("no_pe", "INCOMPLETE_OPTION_MINUTE"), ("missing_spot", "SPOT_NOT_AVAILABLE"),
    ("other_master", "NOT_CURRENT_EXPIRY"), ("no_chain", "DISCOVERY_MISSING"),
    ("chain_roll", "NOT_CURRENT_EXPIRY"), ("no_open", "OPEN_OR_PRIOR_CLOSE_MISSING"),
    ("band", "NO_PE_IN_REFERENCE_BAND"), ("malformed", "MALFORMED_MARKET_DATA"),
])
async def test_no_fallback_on_invalid_opening(fault, reason):
    db = Tape()
    rows = db.load(REFERENCE)
    if fault == "late": rows[0]["last_retrieved_at"] = db.now + 1
    if fault == "other": rows[0]["expiry_date"] = "2027-01-05"
    if fault == "no_pe": rows.pop()
    if fault == "missing_spot": db.candles_1m.find_one.return_value = None
    if fault == "other_master":
        for row in db.terms:
            row["expiry_date"] = "2027-01-05"
    if fault == "no_chain": db.chain_snapshots.find_one.return_value = None
    if fault == "chain_roll": db.chain_snapshots.find_one.return_value["expiry_date"] = "2027-01-05"
    if fault == "no_open": db.ticks.find_one.return_value = None
    if fault == "band": rows[1].update(low=30, close=30)
    if fault == "malformed": db.chain_snapshots.find_one.return_value["strikes"] = [42]
    assert await observe_once(db, db.s, lambda: db.now)
    assert [r["reason"] for r in db.read()["events"]] == [reason]
    if fault == "no_pe":
        evidence = db.read()["events"][0]["evidence"]
        missing = evidence["universe"]["contracts"][1]["contract_key"]
        assert evidence["coverage"]["options"] == {
            "expected": 2, "valid": 1, "issues": {missing: "INCOMPLETE_OPTION_MINUTE"}}
        assert len(evidence["reference_bars"]) == 1
    if fault == "no_chain":
        assert db.read()["events"][0]["evidence"]["coverage"] == {
            "spot":"UNKNOWN", "options":"UNKNOWN", "opening":"UNKNOWN", "discovery":reason}
    assert db.journal.doc["state"]["done"] and not await db.record(REFERENCE+1)


@pytest.mark.asyncio
async def test_restart_gaps_are_explicit_and_do_not_rearm_an_unseen_cross():
    db = Tape()
    await db.record(REFERENCE)
    await db.record(FIRST_SIGNAL, 100)
    gap = db.read()["events"][-1]
    assert gap["reason"] == "MISSING_INTERVAL"
    assert gap["evidence"]["missing_from_ms"] == db.s.at(REFERENCE+1)
    assert gap["evidence"]["missing_through_ms"] == db.s.at(FIRST_SIGNAL-1)
    rows = db.load(FIRST_SIGNAL+1)
    rows.pop()
    await observe_once(db, db.s, lambda: db.now)
    assert db.read()["events"][-1]["reason"] == "INCOMPLETE_OPTION_MINUTE"
    await db.record(FIRST_SIGNAL+2, 100)
    assert not db.signals
    await db.record(FIRST_SIGNAL+3, 92)
    await db.record(FIRST_SIGNAL+4, 100)
    assert len(db.signals) == 1


@pytest.mark.asyncio
async def test_duplicate_owners_and_storage_failure_no_phantom_signal():
    db = Tape()
    db.load(REFERENCE)
    outcomes = await asyncio.gather(*(observe_once(db, db.s, lambda: db.now) for _ in range(2)))
    assert sorted(outcomes) == [False,True]
    old = deepcopy(db.journal.doc["state"])
    await db.record(REFERENCE+1)
    packet = db.journal.doc["steps"][-1]["packet"]
    assert not await append(db, db.s, old, packet)
    assert len(db.journal.doc["steps"]) == 2
    for minute in range(REFERENCE+2, FIRST_SIGNAL):
        await db.record(minute)
    write = db.journal.update_one
    db.journal.update_one = AsyncMock(side_effect=OperationFailure("offline"))
    with pytest.raises(OperationFailure):
        await db.record(FIRST_SIGNAL, 100)
    assert not db.signals
    db.journal.update_one = write
    await db.record(FIRST_SIGNAL+1, 100)
    assert not db.signals and db.read()["events"][-1]["reason"] == "MISSING_INTERVAL"


@pytest.mark.asyncio
async def test_no_retroactive_start_or_slow_decision():
    db = Tape()
    await db.record(REFERENCE+1)
    assert db.read()["events"][0]["reason"] == "MISSED_OPENING"
    db = Tape()
    for minute in range(REFERENCE, FIRST_SIGNAL):
        await db.record(minute)
    db.load(FIRST_SIGNAL, 100)
    clock = iter([db.now, db.s.at(FIRST_SIGNAL+1)])
    await observe_once(db, db.s, lambda: next(clock))
    assert not db.signals and db.read()["events"][-1]["reason"] == "DECISION_TOO_LATE"
    with pytest.raises(MissingEvidence, match="UNSEALED"):
        advance(db.s, None, dict(minute=REFERENCE, decision_ms=db.s.at(REFERENCE)))


@pytest.mark.asyncio
@pytest.mark.parametrize("minute", [END, 15*60, 15*60+30])
async def test_end_is_exclusive_even_with_high_premium(minute):
    db = Tape()
    await db.record(REFERENCE)
    await db.record(END-2)
    await db.record(END-1, 100)
    assert len(db.signals) == 1
    db.load(minute, pe=100)
    await observe_once(db, db.s, lambda: db.s.at(minute))
    assert len(db.signals) == 1
    assert db.read()["events"][-1]["reason"] == "OBSERVATION_WINDOW_CLOSED"
    assert db.journal.doc["state"]["done"]


@pytest.mark.asyncio
async def test_one_full_untriggered_session_bounded_and_replay_detects_drift():
    db = Tape()
    for minute in range(REFERENCE, END+1):
        assert await db.record(minute)
    assert len(db.journal.doc["steps"]) == END - REFERENCE + 1
    assert len(BSON.encode(db.journal.doc)) < 1_000_000
    assert not db.signals
    db.journal.doc["steps"][-1]["events"][0]["reason"] = "revised"
    assert db.read(db.s.at(END)-1)["verified"]
    with pytest.raises(MissingEvidence, match="REPLAY_DIVERGED"):
        db.read()


@pytest.mark.asyncio
async def test_a_broken_optional_recorder_cannot_block_or_source_s5():
    db = Tape()
    db.astra_s5_capture.find_one.side_effect = OperationFailure("unavailable")
    await db.record(REFERENCE)
    first = db.read()["events"][0]
    assert first["evidence"]["recorder"]["status"] == "READ_UNAVAILABLE"
    assert first["kind"] == "opening"
    assert [c[0] for c in db.astra_s5_capture.mock_calls] == ["find_one"]


@pytest.mark.asyncio
async def test_concurrent_legs_remain_independent_observations():
    db = Tape(SENSEX)
    for minute in range(REFERENCE, FIRST_SIGNAL):
        await db.record(minute)
    await db.record(FIRST_SIGNAL, 263, 263)
    assert {e["side"] for e in db.signals} == {"CE","PE"}
    assert len({e["id"] for e in db.signals}) == 2
    assert db.journal.doc["state"]["done"]
    db.astra_s5_capture.find_one.assert_not_called()


@pytest.mark.asyncio
async def test_router_off_by_default_cursor_replay_and_no_order_route(monkeypatch):
    api = FastAPI()
    api.include_router(routes.api, prefix="/api")
    db = Tape()
    for minute in range(REFERENCE, FIRST_SIGNAL+1):
        await db.record(minute, 100 if minute == FIRST_SIGNAL else None)
    monkeypatch.delenv(FLAG)
    factory = MagicMock(return_value=db)
    monkeypatch.setattr(routes, "get_db", factory)
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp((db.now+1000)/1000, tz)
    monkeypatch.setattr(routes, "datetime", Frozen)
    params = dict(symbol=db.s.symbol, session=db.s.day)
    url = "/api/option-engine/"
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://offline") as client:
        result = await client.get(url+"snapshot", params=params)
        assert not result.json()["enabled"] and not result.json()["events"]
        factory.assert_not_called()
        monkeypatch.setenv(READ_FLAG, "1")
        snap = (await client.get(url+"snapshot", params=params)).json()
        assert snap["events"] == db.read()["events"]
        assert result.headers["cache-control"] == "no-store"
        assert (await client.post(url+"snapshot", params=params)).status_code == 405
        assert all(route.methods == {"GET"} for route in routes.api.routes)
        for invalid in (dict(symbol="BANKNIFTY"), dict(session="2026-02-31"), dict(as_of_ms=1)):
            assert (await client.get(url+"snapshot", params={**params, **invalid})).status_code == 422
        before = (await client.get(url+"replay", params={**params,"as_of_ms":db.now-1})).json()
        assert before["verified"] and len(before["events"]) == 2
        exact = (await client.get(url+"replay", params={**params,"as_of_ms":db.now})).json()
        assert exact["verified"] and exact["events"] == snap["events"]
        db.journal.doc["steps"][-1]["events"][-1]["premium"] = 999
        assert (await client.get(url+"replay", params=params)).status_code == 409
        assert (await client.get(url+"snapshot", params=params)).status_code == 409
        assert (await client.get(url+"replay", params={**params,"as_of_ms":db.now-1})).json() == before
