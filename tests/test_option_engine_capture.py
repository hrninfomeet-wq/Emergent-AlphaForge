"""End-to-end, synthetic provider and BSON inputs only. Never start the application."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from pymongo.errors import DuplicateKeyError
from app.upstox_client import _authenticated_get as original_get

from app.option_engine.capture import PLAN, capture_once, receipt
from app.option_engine.budget import BUDGET
from app.option_engine.config import (CAPTURES, CAPTURE_FLAG, DISCOVERY, END, FIRST_SIGNAL,
                                      FLAG, GRACE_MS, LEGACY, MINUTE, REFERENCE, Session)
from app.option_engine.coordinator import observe_once
from app.option_engine.replay import snapshot
from app.option_engine.terms import MissingEvidence
from .test_option_engine import NIFTY, SENSEX, Tape, bson_copy


class Inputs:
    def __init__(self):
        self.docs = {}

    async def find_one(self, query):
        value = self.docs.get(query["_id"])
        return bson_copy(value) if value else None

    async def insert_one(self, doc):
        if doc["_id"] in self.docs:
            raise DuplicateKeyError("claimed")
        self.docs[doc["_id"]] = bson_copy(doc)

    async def update_one(self, query, update, *, upsert=False):
        if query["_id"] == BUDGET:
            held = self.docs.get(BUDGET)
            if upsert:
                if held and held["next_ms"] > query["next_ms"]["$lte"]:
                    raise DuplicateKeyError("held")
            elif not held or query["owner"] != held["owner"]:
                return SimpleNamespace(modified_count=0)
            self.docs[BUDGET] = {"_id": BUDGET, **bson_copy(update["$set"])}
            return SimpleNamespace(modified_count=1)
        doc = self.docs[query["_id"]]
        assert query["sealed"] is doc["sealed"] is False
        assert list(update) == ["$set"] and update["$set"]["sealed"] is True
        doc.update(bson_copy(update["$set"]))
        return SimpleNamespace(modified_count=1)


class Market(Tape):
    def __init__(self, s=NIFTY, expiry=None, pairs=12):
        super().__init__(s)
        self.inputs = Inputs()
        self.expiry = expiry or s.day
        self.chain_snapshots.find_one.return_value = None
        self.option_contracts.find_one = AsyncMock(return_value=None)
        self.now = s.at(DISCOVERY)
        self.fault = None
        self.calls, self.requested = [], []
        self.book, self.strip = [], []
        for i in range(pairs):
            pair = dict(underlying_key=s.index_key, expiry=self.expiry,
                        strike_price=(25000 if s.symbol == "NIFTY" else 82000) + i*100)
            for j, side in enumerate(("CE","PE")):
                key = f"{s.study.segment}|{2000+2*i+j}"
                self.book.append(dict(instrument_type=side, lot_size=20, strike_price=pair["strike_price"],
                                      expiry=self.expiry, underlying_key=s.index_key, instrument_key=key))
                pair["call_options" if not j else "put_options"] = {
                    "instrument_key":key, "market_data":{"ltp":self.base+i}}
            self.strip.append(pair)
        self.book += [{**row, "expiry":"2027-01-07", "instrument_key":row["instrument_key"]+"1"}
                      for row in self.book[:2]]

    def __getitem__(self, key):
        return self.inputs if key == CAPTURES else super().__getitem__(key)

    def clock(self):
        return self.now

    async def sleep(self, seconds):
        self.now += round(seconds*1000)

    async def get(self, url, **kwargs):
        assert kwargs == {"retry_429":False}
        address = urlsplit(url)
        query = parse_qs(address.query)
        self.calls.append(address.path)
        self.now += 100
        if address.path == "/v2/option/contract":
            assert query == {"instrument_key":[self.s.index_key]}
            return {"status":"success", "data":self.book}
        if address.path == "/v2/option/chain":
            assert query == {"instrument_key":[self.s.index_key], "expiry_date":[self.expiry]}
            return {"status":"success", "data":self.strip}
        assert address.path == "/v3/market-quote/ohlc" and query["interval"] == ["I1"]
        keys = query["instrument_key"][0].split(",")
        assert keys == sorted(set(keys))
        self.requested.append(keys)
        end = self.now // MINUTE * MINUTE
        price = self.base * (1.50 if end >= self.s.at(FIRST_SIGNAL) else 1)
        data = {}
        for i, key in enumerate(reversed(keys)):
            bar = dict(ts=end-MINUTE, open=price, high=price, low=price, close=price, volume=30)
            data[str(i)] = dict(instrument_token=key, prev_ohlc=bar, live_ohlc=dict(bar,close=999))
        if self.fault:
            self.fault(self, data)
        return {"status":"success", "data":data}

    async def collect(self, minute=None):
        if minute is not None:
            self.now = self.s.at(minute)+1000
        return await capture_once(self, self.s, clock=self.clock, sleep=self.sleep)

    async def decide(self, minute):
        self.load(minute, 999, 999)  # contradictory warehouse bars must never replace the batch
        return await observe_once(self, self.s, self.clock)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    from app import upstox_client
    monkeypatch.setattr(upstox_client,"_limited_until",0)
    monkeypatch.delenv("ALPHAFORGE_S5_CURRENT_INDEX", raising=False)
    monkeypatch.delenv("ALPHAFORGE_S5_OPEN_RETRY", raising=False)
    monkeypatch.setenv(FLAG,"1")
    monkeypatch.setenv(CAPTURE_FLAG,"1")
    monkeypatch.setattr(upstox_client,"get_token",AsyncMock(side_effect=AssertionError("no real token")))
    monkeypatch.setattr(upstox_client,"_authenticated_get",AsyncMock(side_effect=AssertionError("offline")))


def provider(monkeypatch, *args):
    db = Market(*args)
    monkeypatch.setattr("app.upstox_client._authenticated_get", db.get)
    return db


@pytest.mark.asyncio
@pytest.mark.parametrize("s,expiry,dte", [
    (NIFTY,None,0), (SENSEX,None,0), (Session("NIFTY","2026-12-21"),"2026-12-22",1),
    (Session("SENSEX","2026-12-22"),"2026-12-24",2)])
async def test_all_twenty_on_every_minute_current_only_and_replay(monkeypatch,s,expiry,dte):
    db = provider(monkeypatch,s,expiry)
    assert await db.collect()
    plan = (await receipt(db,s,PLAN))["universe"]
    assert plan["expiry"] == db.expiry and plan["dte"] == dte
    assert plan["candidates"] == {"CE":12,"PE":12}
    assert [t["side"] for t in plan["contracts"]].count("CE") == 10
    assert len(plan["contracts"]) == 20
    expected = sorted(t["instrument_key"] for t in plan["contracts"])
    for minute in range(REFERENCE,FIRST_SIGNAL+1):
        assert await db.collect(minute)
        assert db.requested[-1] == expected
        batch = await receipt(db, s, minute)
        assert len(batch["rows"]) == 20
        assert all(r["expiry_date"] == db.expiry and r["ts"] == s.at(minute-1)
                   and r["volume"] > 0 for r in batch["rows"])
        assert await db.decide(minute)
    assert len(db.requested) == FIRST_SIGNAL-REFERENCE+1
    assert not db.options_1m.find.called
    assert len(db.signals) == 2 and db.read()["verified"]
    assert all(e["expiry"] == db.expiry and e["dte"] == dte for e in db.signals)
    evidence = db.signals[0]["evidence"]
    assert evidence["capture"]["received"] == 20 and evidence["coverage"]["options"]["valid"] == 2
    assert db.signals[0]["premium"] == db.base*1.5
    before = db.read(s.at(FIRST_SIGNAL)+GRACE_MS-1)
    assert before["events"][-1]["kind"] != "signal"
    assert before["capture_summary"]["received"] == 100
    assert db.read()["capture_summary"] == dict(slots=6, complete=6, received=120, expected=120, size=20)
    assert await db.collect(FIRST_SIGNAL+1)  # full list continues after both observations
    assert db.requested[-1] == expected
    assert not await db.decide(FIRST_SIGNAL+1)
    assert not await db.collect(END)


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_complete_observation_window_with_twenty_contracts(monkeypatch, s):
    db = provider(monkeypatch, s)
    await db.collect()

    def quiet(db, data):
        for row in data.values():
            row["prev_ohlc"].update(open=db.base, high=db.base, low=db.base, close=db.base)

    db.fault = quiet
    for minute in range(REFERENCE, END):
        assert await db.collect(minute)
        assert await db.decide(minute)
    assert await db.decide(END)
    assert len(db.requested) == 280 and all(len(keys) == 20 for keys in db.requested)
    assert len({(r["contract_key"], r["ts"]) for doc in db.inputs.docs.values() if "rows" in doc
                for r in doc.get("rows", [])}) == 5600
    result = db.read()
    assert result["capture_summary"] == dict(size=20, slots=280, complete=280, expected=5600, received=5600)
    assert result["verified"] and not db.signals
    assert result["events"][-1]["reason"] == "OBSERVATION_WINDOW_CLOSED"


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_exact_six_retries_preserve_earliest_fourteen_and_gap_recovery(monkeypatch,s):
    from app.option_engine.coverage import summarize
    monkeypatch.setenv("ALPHAFORGE_S5_OPEN_RETRY","1")
    db = provider(monkeypatch,s)
    await db.collect()

    def delayed(db, data):
        if len(db.requested) < 3:
            for row in list(data.values())[:6]:
                row["prev_ohlc"]["ts"] -= MINUTE
    db.fault = delayed
    await db.collect(REFERENCE)
    assert list(map(len,db.requested)) == [20,6,6]
    assert db.requested[1] == db.requested[2]
    batch = await receipt(db,s,REFERENCE)
    assert sum(r["requested_ms"] == s.at(REFERENCE)+1000 for r in batch["rows"]) == 14
    assert await db.decide(REFERENCE)
    assert all(e["kind"] == "opening" for e in db.read()["events"])
    db.fault = lambda db,data: data.clear()
    await db.collect(REFERENCE+1)
    await db.decide(REFERENCE+1)
    assert len(db.requested) == 5
    before = s.at(REFERENCE+1)+GRACE_MS
    db.fault = None
    await db.collect(REFERENCE+2)
    await db.decide(REFERENCE+2)
    docs=list(db.inputs.docs.values())
    assert summarize(s,before,docs)["status"] == "GAP"
    res = summarize(s,db.now,docs)
    assert (res["status"],res["valid"],res["expected"],res["recovered"]) == ("RECOVERED",40,60,1)
    assert res["gaps"][0]["missing"] == 20
    assert sum(len(row["attempts"])==3 for row in res["opening"]) == 6
    assert all(row["contract_key"].endswith(s.day) for row in res["opening"])


@pytest.mark.asyncio
async def test_open_retry_no_trade_still_fails_closed(monkeypatch):
    monkeypatch.setenv("ALPHAFORGE_S5_OPEN_RETRY","1")
    db = provider(monkeypatch)
    await db.collect()
    db.fault = lambda db,data: data["0"]["prev_ohlc"].update(volume=0)
    await db.collect(REFERENCE)
    await db.decide(REFERENCE)
    assert list(map(len,db.requested)) == [20,1,1]
    assert db.read()["events"][0]["reason"] == "ZERO_VOLUME" and not db.signals


@pytest.mark.asyncio
async def test_existing_reader_keeps_priority_and_429_blocks_following_observer(monkeypatch):
    from app import shadow_market, upstox_client
    db = provider(monkeypatch)
    await db.collect()
    monkeypatch.setattr(shadow_market, "_broker_retry_after", 0)
    monkeypatch.setattr(upstox_client, "get_token", AsyncMock(return_value="offline"))
    response = MagicMock(status_code=429)
    response.raise_for_status.side_effect = RuntimeError("existing limit")

    async def occupied(*args, **kwargs):
        assert upstox_client.market_read_pressure()[0] == 1
        await db.collect(REFERENCE)
        return response

    client = MagicMock()
    client.return_value.__aenter__.return_value.get = occupied
    monkeypatch.setattr(shadow_market.httpx, "AsyncClient", client)
    with pytest.raises(RuntimeError, match="existing limit"):
        await shadow_market._market_get("/v3/market-quote/ohlc")
    assert upstox_client.market_read_pressure()[0] == 0
    assert set((await receipt(db,db.s,REFERENCE))["coverage"]["issues"].values()) == {"MARKET_BUSY"}
    await db.collect(REFERENCE+1)
    assert set((await receipt(db,db.s,REFERENCE+1))["coverage"]["issues"].values()) == {"RATE_LIMITED"}
    assert not db.requested


@pytest.mark.asyncio
async def test_tick_archive_cannot_certify_a_complete_traded_minute():
    """Same persisted identity can hide two different trade prices."""
    from app.upstox_stream import normalize_feed_response, persist_ticks
    key = "NSE_FO|2000"
    t = NIFTY.at(REFERENCE-1)+1500

    def frame(price, traded=True):
        trade = {"ltp":price, "ltq":10}
        if traded:
            trade["ltt"] = t
        return normalize_feed_response({"currentTs":t,"feeds":{key:{"ltpc":trade}}})[0]

    # Missing LTT is now detectable. Even real identical LTTs still collide.
    assert dict(frame(60), inferred_clock=True) == frame(60, False)
    assert "contract_key" not in frame(60) and "trade_id" not in frame(60)
    db = SimpleNamespace(ticks=SimpleNamespace(bulk_write=AsyncMock(return_value=SimpleNamespace())))
    result = await persist_ticks(db,[frame(80),frame(60)],"sample")
    a,b = result["operations"]
    assert a._filter == b._filter
    assert a._doc["$set"]["last_price"] != b._doc["$set"]["last_price"]


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [False, True])
async def test_index_in_same_batch_frozen_no_warehouse_fallback(monkeypatch, bad):
    monkeypatch.setenv("ALPHAFORGE_S5_CURRENT_INDEX","1")
    db = provider(monkeypatch)
    await db.collect()
    monkeypatch.delenv("ALPHAFORGE_S5_CURRENT_INDEX")
    def spot(db, data):
        row = next(r for r in data.values() if r["instrument_token"] == NIFTY.index_key)
        row["prev_ohlc"].update(open=25100,close=25105,low=25090,high=25110,volume=0)
        if bad:
            row["prev_ohlc"]["ts"] += MINUTE
    db.fault = spot
    await db.collect(REFERENCE)
    await db.decide(REFERENCE)
    assert len(db.requested[0]) == 21 and NIFTY.index_key in db.requested[0]
    assert db.read()["capture_summary"]["received"] == 20
    assert not db.candles_1m.find_one.called
    if bad:
        assert db.requested[-1] == [NIFTY.index_key]
        assert db.read()["events"][0]["reason"] == "SPOT_NOT_AVAILABLE"
    else:
        assert db.read()["events"][0]["spot"] == 25105
        assert len(db.requested) == 1
        await db.collect(REFERENCE+1)
        await db.decide(REFERENCE+1)
        assert NIFTY.index_key in db.requested[-1] and not db.candles_1m.find_one.called


@pytest.mark.asyncio
async def test_retry_only_missing_first_valid_receipt_wins(monkeypatch):
    db = provider(monkeypatch)
    await db.collect()
    def omit_one(db, data):
        if len(db.requested) == 1:
            data.pop("0")
    db.fault = omit_one
    assert await db.collect(REFERENCE)
    assert list(map(len, db.requested)) == [20,1]
    assert db.requested[1] == [db.requested[0][-1]]
    batch = await receipt(db,db.s,REFERENCE)
    assert batch["coverage"] == dict(requested=20,received=20,failed=0,issues={})
    assert sorted(set(r["requested_ms"] - db.s.at(REFERENCE) for r in batch["rows"])) == [1000,5000]
    assert await db.decide(REFERENCE)
    assert [e["kind"] for e in db.read()["events"]] == ["opening","opening"]


@pytest.mark.asyncio
@pytest.mark.parametrize("fault,reason", [
    ("absent","MISSING_TOKEN"), ("stale","WRONG_OPTION_MINUTE"), ("live","MISSING_PREVIOUS_BAR"),
    ("duplicate","DUPLICATE_TOKEN"), ("no_trade","ZERO_VOLUME"),
    ("invalid","INVALID_OPTION_OHLC"), ("volume","INVALID_OPTION_VOLUME"),
    ("wrong_venue","MISSING_TOKEN"), ("future","WRONG_OPTION_MINUTE")])
async def test_nineteen_of_twenty_abstains_with_exact_failure(monkeypatch,fault,reason):
    db = provider(monkeypatch)
    await db.collect()
    def break_one(db, data):
        item = data["0"]
        if fault=="absent": data.pop("0")
        if fault=="stale": item["prev_ohlc"]["ts"] -= MINUTE
        if fault=="future": item["prev_ohlc"]["ts"] += MINUTE
        if fault=="live": item.pop("prev_ohlc")
        if fault=="duplicate": data["extra"] = deepcopy(item)
        if fault=="wrong_venue": item["instrument_token"] = "BSE_FO|123"
        if fault=="no_trade": item["prev_ohlc"]["volume"] = 0
        if fault=="invalid": item["prev_ohlc"]["high"] = 1
        if fault=="volume": item["prev_ohlc"]["volume"] = None
    db.fault = break_one
    await db.collect(REFERENCE)
    await db.decide(REFERENCE)
    skip, = db.read()["events"]
    assert skip["kind"] == "skip" and skip["reason"] == reason
    cap = skip["evidence"]["capture"]
    assert cap["received"] == 19 and cap["failed"] == 1
    assert cap["fallback"] == "TICK_TAPE_UNPROVEN" and len(cap["attempts"]) == 2
    assert not db.ticks.find.called  # no synthetic trade tape from sampled frames
    assert db.read()["capture_summary"] == dict(slots=1, complete=0, received=19, expected=20, size=20)
    assert db.read()["expiry"] == db.s.day
    assert cap["issues"] == {db.requested[-1][0]+"|"+db.s.day:reason}
    assert not db.options_1m.find.called and not db.signals
    assert not await db.decide(FIRST_SIGNAL)


@pytest.mark.asyncio
async def test_unselected_gap_logged_without_blocking_pinned_pair(monkeypatch):
    db = provider(monkeypatch)
    await db.collect()
    for minute in range(REFERENCE,FIRST_SIGNAL):
        await db.collect(minute)
        await db.decide(minute)
    db.fault = lambda db, data: data.pop("0")
    await db.collect(FIRST_SIGNAL)
    await db.decide(FIRST_SIGNAL)
    assert len(db.signals) == 2
    assert db.signals[0]["evidence"]["capture"]["failed"] == 1
    assert db.read()["capture_summary"] == dict(slots=6, complete=5, received=119, expected=120, size=20)


@pytest.mark.asyncio
async def test_short_list_is_not_padded_from_a_later_series(monkeypatch):
    db = provider(monkeypatch, SENSEX, None, 4)
    await db.collect()
    await db.collect(REFERENCE)
    await db.decide(REFERENCE)
    assert len(db.requested[0]) == 8
    assert db.read()["capture_summary"]["size"] == 8
    assert db.read()["expiry"] == SENSEX.day


@pytest.mark.asyncio
async def test_active_alias_and_changed_inputs_cannot_generate_signals(monkeypatch):
    db = provider(monkeypatch)
    db.book[-1]["instrument_key"] = db.book[0]["instrument_key"]
    await db.collect()
    with pytest.raises(MissingEvidence, match="AMBIGUOUS_ACTIVE_TOKEN"):
        await receipt(db,db.s,PLAN)
    db = provider(monkeypatch)
    await db.collect()
    await db.collect(REFERENCE)
    await db.decide(REFERENCE)
    monkeypatch.delenv(CAPTURE_FLAG)
    await db.decide(REFERENCE+1)
    assert db.read()["events"][-1]["reason"] == "INPUT_MODE_CHANGED"
    assert not db.options_1m.find.called and not db.signals


@pytest.mark.asyncio
async def test_transport_disables_automatic_429_retry_only_for_capture(monkeypatch):
    from app import upstox_client
    from app.option_engine.capture import MarketData
    monkeypatch.setattr(upstox_client, "_authenticated_get", original_get)
    monkeypatch.setattr(upstox_client, "get_token", AsyncMock(return_value="synthetic"))
    client = MagicMock()
    get = AsyncMock(return_value=SimpleNamespace(status_code=429))
    client.return_value.__aenter__.return_value.get = get
    monkeypatch.setattr(upstox_client.httpx, "AsyncClient", client)
    monkeypatch.setattr(upstox_client.asyncio, "sleep", AsyncMock())
    with pytest.raises(RuntimeError, match="rate limit"):
        await MarketData().previous(["NSE_FO|2000"])
    assert get.await_count == 1
    get.reset_mock()
    with pytest.raises(RuntimeError, match="rate limit"):
        await upstox_client._authenticated_get("https://example.invalid")
    assert get.await_count == 1+len(upstox_client._RATE_LIMIT_RETRY_DELAYS_SEC)


@pytest.mark.asyncio
async def test_sealed_batch_requires_same_dated_identity_and_no_early_publication(monkeypatch):
    db = provider(monkeypatch)
    await db.collect()
    await db.collect(REFERENCE)
    assert not await observe_once(db,db.s,db.clock)
    db.inputs.docs[f"{db.s.key}:{REFERENCE}"]["rows"][0]["expiry_date"] = "2027-01-07"
    await db.decide(REFERENCE)
    assert db.read()["events"][0]["reason"] == "OPTION_IDENTITY_MISMATCH"


@pytest.mark.asyncio
async def test_late_return_no_promotion_or_retry(monkeypatch):
    db = provider(monkeypatch)
    await db.collect()
    def late(db, data):
        db.now += GRACE_MS
    db.fault = late
    await db.collect(REFERENCE)
    await db.decide(REFERENCE)
    assert db.read()["events"][0]["reason"] == "LATE_CAPTURE"
    assert set(db.inputs.docs[f"{db.s.key}:{REFERENCE}"]["coverage"]["issues"].values()) == {"LATE_OHLC"}
    assert len(db.requested)==1 and not db.signals


@pytest.mark.asyncio
async def test_provider_error_never_leaks_or_retries_a_denial(monkeypatch):
    db = provider(monkeypatch)
    await db.collect()
    def fail(db,data):
        raise RuntimeError("unsafe response body")
    db.fault = fail
    await db.collect(REFERENCE)
    await db.decide(REFERENCE)
    assert db.read()["events"][0]["reason"] == "OHLC_REQUEST_FAILED"
    assert len(db.requested) == 1 and "unsafe" not in str(db.inputs.docs)


@pytest.mark.asyncio
async def test_duplicate_worker_cannot_repeat_requests_or_reopen_a_pending_claim(monkeypatch):
    db = provider(monkeypatch)
    assert sorted(await asyncio.gather(db.collect(),db.collect())) == [False,True]
    db.now = db.s.at(REFERENCE)+1000
    assert sorted(await asyncio.gather(db.collect(),db.collect())) == [False,True]
    assert len(db.calls) == 3
    db.inputs.docs[f"{db.s.key}:{REFERENCE}"]["sealed"] = False
    assert not await db.collect(REFERENCE)
    await db.decide(REFERENCE)
    assert db.read()["events"][0]["reason"] == "CAPTURE_UNAVAILABLE"


@pytest.mark.asyncio
async def test_front_roll_rejected_even_when_the_full_provider_book_drops_today(monkeypatch):
    db = provider(monkeypatch,NIFTY,"2026-12-29")
    db.option_contracts.find_one.return_value = {"expiry_date":NIFTY.day}
    await db.collect()
    with pytest.raises(MissingEvidence, match="EARLIER_LISTING_PRESENT"):
        await receipt(db, db.s, PLAN)
    assert not db.requested and len(db.calls)==1


@pytest.mark.asyncio
async def test_dated_chain_reuse_and_wrong_direct_response(monkeypatch):
    db = provider(monkeypatch)
    pair = {"strike":25000,"ce":{"instrument_key":"NSE_FO|2000","ltp":63},
            "pe":{"instrument_key":"NSE_FO|2001","ltp":63}}
    db.chain_snapshots.find_one.return_value = dict(db.chain,strikes=[pair],
        captured_at_ms=db.now+45000, received_at_ms=db.now+46000)
    await db.collect()
    assert (await receipt(db,db.s,PLAN))["universe"]["origin"] == "chain_snapshots"
    assert len(db.calls) == 1
    db = provider(monkeypatch)
    db.strip[-1]["expiry"] = "2027-01-07"
    await db.collect()
    with pytest.raises(MissingEvidence,match="WRONG_CHAIN"):
        await receipt(db,db.s,PLAN)


@pytest.mark.asyncio
@pytest.mark.parametrize("valid", [False, True])
async def test_discovery_filters_competing_snapshots_before_sorting(monkeypatch, valid):
    db = provider(monkeypatch)
    good = dict(db.chain, captured_at_ms=db.now+45000, received_at_ms=db.now+46000,
                strikes=[dict(strike=25000, ce=dict(instrument_key="NSE_FO|2000",ltp=63),
                              pe=dict(instrument_key="NSE_FO|2001",ltp=63))])
    others = [
        dict(good, requested_expiry_date="2027-01-05", expiry_date="2027-01-05"),
        dict(good, requested_expiry_date="2027-01-05"),
        dict(good, expiry_date="2027-01-05"),
        dict(good, captured_at_ms=db.now+1000),  # transport took 45 seconds
        dict(good, received_at_ms=db.now+44000),  # impossible receipt
        dict(good, received_at_ms=db.now+54001),  # not yet visible
    ]

    async def select(query, *, sort):
        assert sort == [("received_at_ms", 1), ("_id", 1)]
        assert query["requested_expiry_date"] == query["expiry_date"] == db.expiry
        assert query["received_at_ms"]["$lte"] == db.clock()
        assert query["$expr"] == {"$and": [
            {"$gte": ["$received_at_ms", "$captured_at_ms"]},
            {"$lte": ["$received_at_ms", {"$add": ["$captured_at_ms", 10000]}]}]}
        for row in others + ([good] if valid else []):
            if (all(row[k] == v for k, v in query.items() if not isinstance(v, dict))
                    and query["captured_at_ms"]["$gte"] <= row["captured_at_ms"] <= row["received_at_ms"]
                    <= min(row["captured_at_ms"]+10000, query["received_at_ms"]["$lte"])):
                return row
    db.chain_snapshots.find_one.side_effect = select
    assert await db.collect()
    plan = (await receipt(db, db.s, PLAN))["universe"]
    assert plan["origin"] == ("chain_snapshots" if valid else "direct_chain")
    assert plan["expiry"] == db.expiry
    assert db.calls.count("/v2/option/chain") == int(not valid)


@pytest.mark.asyncio
async def test_opening_timeout_keeps_first_attempt_failure_by_dated_key(monkeypatch):
    db = provider(monkeypatch)
    await db.collect()
    def missing_then_timeout(db, data):
        if len(db.requested) == 1:
            data.pop("0")
        else:
            raise asyncio.TimeoutError
    db.fault = missing_then_timeout
    await db.collect(REFERENCE)
    batch = await receipt(db, db.s, REFERENCE)
    key = db.requested[-1][0] + "|" + db.s.day
    assert batch["attempts"][0]["issues"] == {key: "MISSING_TOKEN"}
    assert batch["coverage"]["issues"] == {key: "OHLC_TIMEOUT"}
    await db.decide(REFERENCE)
    assert db.read()["events"][0]["reason"] == "OHLC_TIMEOUT"
    assert not db.signals


@pytest.mark.asyncio
async def test_switches_windows_and_legacy_capture_are_independent(monkeypatch):
    for off in (FLAG,CAPTURE_FLAG):
        with monkeypatch.context() as m:
            m.delenv(off)
            m.setenv("ALPHAFORGE_S5_CAPTURE","1")
            assert not await capture_once(None,NIFTY,clock=lambda:NIFTY.at(DISCOVERY))
    for at in (NIFTY.at(DISCOVERY)-1,NIFTY.at(REFERENCE),NIFTY.at(REFERENCE)+GRACE_MS,NIFTY.at(END)):
        assert not await capture_once(None,NIFTY,clock=lambda:at)
    assert not await capture_once(None, Session(NIFTY.symbol,NIFTY.day,LEGACY), clock=lambda:NIFTY.at(DISCOVERY))


@pytest.mark.asyncio
async def test_legacy_dte0_receipt_still_replays(monkeypatch):
    monkeypatch.delenv(CAPTURE_FLAG)
    db = Tape()
    await db.record(REFERENCE)
    legacy = Session(NIFTY.symbol,NIFTY.day,LEGACY)
    doc = deepcopy(db.journal.doc)
    doc["_id"] = legacy.key
    packet = doc["steps"][0]["packet"]
    packet.pop("source")
    universe = packet["universe"]
    universe.pop("dte")
    universe.pop("expiry")
    for term in universe["contracts"]:
        term.pop("dte")
    for event in doc["steps"][0]["events"]:
        event["id"] = event["id"].replace(NIFTY.key,legacy.key)
        event["evidence"].pop("source")
        event["evidence"]["universe"] = universe
    doc["state"].pop("source")
    for pin in doc["state"]["pins"].values():
        pin.pop("dte")
        pin["opening_id"] = pin["opening_id"].replace(NIFTY.key,legacy.key)
    result = snapshot(legacy, doc, db.now, enabled=True, replay=True)
    assert result["verified"] and result["expiry"]==legacy.day and result["dte"]==0


@pytest.mark.asyncio
@pytest.mark.parametrize("partial", [True, False])
async def test_simultaneous_closes_share_one_lease_and_survive_slow_peer(monkeypatch, partial):
    # Same IST day, two independently pinned dates. A single simulated local clock.
    first = provider(monkeypatch)
    await first.collect()
    second = provider(monkeypatch, Session("SENSEX", first.s.day), "2026-12-24")
    await second.collect()
    second.inputs.docs.pop(BUDGET)
    first.inputs.docs.update(second.inputs.docs)
    second.inputs = first.inputs
    first.now = first.s.at(REFERENCE)+1000
    dispatch = []
    active = 0

    async def sleep(seconds):
        first.now += round(seconds*1000)
        await asyncio.sleep(0)

    class Reader:
        async def previous(self, keys):
            nonlocal active
            assert active == 0
            active += 1
            try:
                dispatch.append((keys[0], first.now))
                await sleep(.7)
                if partial and keys[0].startswith("NSE_FO"):
                    raise asyncio.TimeoutError()
                return {"data": {key: {"instrument_token": key, "prev_ohlc": {
                    "ts": NIFTY.at(REFERENCE-1), "open": 70, "high": 72,
                    "low": 70, "close": 71, "volume": 30}} for key in keys}}
            finally:
                active -= 1

    async def launch(db):
        return await capture_once(db, db.s, clock=first.clock, sleep=sleep, reader=Reader())

    assert all(await asyncio.gather(launch(first), launch(second)))
    assert all(b[1]-a[1] >= 1000 for a,b in zip(dispatch,dispatch[1:]))
    assert len(dispatch) == (3 if partial else 2)
    assert (await receipt(second,second.s,REFERENCE))["coverage"]["received"] == 20
    batch = await receipt(first,first.s,REFERENCE)
    assert batch["coverage"]["received"] == (0 if partial else 20)
    if partial:
        assert set(batch["coverage"]["issues"].values()) == {"OHLC_TIMEOUT"}
    assert not await launch(first) and not await launch(second)


@pytest.mark.asyncio
async def test_429_cooldown_is_durable_for_both_indices_and_honors_retry_after(monkeypatch):
    from app import upstox_client
    first = provider(monkeypatch)
    await first.collect()
    second = provider(monkeypatch, Session("SENSEX", NIFTY.day), "2026-12-24")
    await second.collect()
    second.inputs.docs.pop(BUDGET)
    first.inputs.docs.update(second.inputs.docs)
    second.inputs = first.inputs
    limited = AsyncMock(side_effect=upstox_client.MarketRateLimit("95"))
    monkeypatch.setattr(upstox_client, "_authenticated_get", limited)
    await first.collect(REFERENCE)
    # A new process has no memory of previous GETs, only the shared collection.
    monkeypatch.setattr(upstox_client, "_limited_until", 0)
    for step in (REFERENCE, REFERENCE+1):
        await second.collect(step)
        batch = await receipt(second,second.s,step)
        assert set(batch["coverage"]["issues"].values()) == {"RATE_LIMITED"}
    assert limited.await_count == 1
    monkeypatch.setattr(upstox_client, "_authenticated_get", second.get)
    await second.collect(REFERENCE+2)
    assert (await receipt(second,second.s,REFERENCE+2))["coverage"]["received"] == 20


@pytest.mark.asyncio
@pytest.mark.parametrize("pressure", ["busy", "lost_lease", "external_429"])
async def test_no_get_when_other_consumers_or_crash_block_the_window(monkeypatch, pressure):
    from app import upstox_client
    db = provider(monkeypatch)
    await db.collect()
    if pressure == "busy":
        monkeypatch.setattr(upstox_client,"_priority_gets",1)
        reason = "MARKET_BUSY"
    elif pressure == "external_429":
        monkeypatch.setattr(upstox_client,"_limited_until",upstox_client.time.monotonic()+10)
        reason = "RATE_LIMITED"
    else:
        db.inputs.docs[BUDGET].update(owner="lost",next_ms=NIFTY.at(REFERENCE)+11000)
        reason = "BUDGET_EXHAUSTED"
    assert await db.collect(REFERENCE)
    batch = await receipt(db, db.s, REFERENCE)
    assert set(batch["coverage"]["issues"].values()) == {reason} and not db.requested
    await db.decide(REFERENCE)
    assert not db.signals and db.read()["events"][0]["reason"] == reason
    monkeypatch.setattr(upstox_client,"_priority_gets",0)
    monkeypatch.setattr(upstox_client,"_limited_until",0)
    assert await db.collect(REFERENCE+1) and len(db.requested) == 1
