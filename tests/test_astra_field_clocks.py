"""Offline provider drop -> stamped BSON cache -> market adapters -> strategy evaluators."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from bson import BSON
from pymongo.errors import DuplicateKeyError

from app.option_engine import directional_data, expiry_data, field_clocks as feed
from app.option_engine.config import GRACE_MS, MINUTE, SHARED_FLAG
from app.option_engine.market import BOOKS, discard_after
from app.option_engine.strategies import directional, expiry
from app.option_engine.terms import MissingEvidence
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_directional_data import _cut as directional_cut
from tests.test_astra_expiry import expiry_frames
from tests.test_astra_expiry_data import _cut as expiry_cut


class Database(SimpleNamespace):
    def __getitem__(self, name):
        assert name == BOOKS
        return self

    async def insert_one(self, doc):
        if doc["_id"] in self.rows:
            raise DuplicateKeyError("sealed")
        self.rows[doc["_id"]] = BSON(BSON.encode(doc)).decode()

    async def find_one(self, query):
        self.reads += 1
        return self.rows.get(query["_id"])


def _connect(cut):
    s = cut.s
    master = dict(symbol=s.symbol, session=s.day, expiry=cut.expiry, terms=cut.terms, known_ms=cut.master_ms)
    rows = {f"market-v1:{s.symbol}:{s.day}": master}
    cut.db = Database(**vars(cut.db), rows=rows, reads=0)
    return cut


@pytest.fixture
def drop(monkeypatch, tmp_path):
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv(feed.SOURCE, "fixture")
    monkeypatch.setenv(feed.DIRECTORY, str(tmp_path))
    monkeypatch.setattr(feed, "_sealed", {})

    async def send(cut, packet, receipt=None):
        path = tmp_path / (cut.s.symbol + ".json")
        path.write_text(json.dumps(packet), encoding="utf8")
        monkeypatch.setattr(feed, "_now", lambda: packet["end_ms"] + 250 if receipt is None else receipt)
        return await feed.poll(cut.db, cut.s)

    return send


def _packet(cut, frame, slot="current"):
    end = cut.end - (15 * MINUTE if slot == "prior" else 0)
    legs = []
    for term in frame["terms"]:
        key = term["contract_key"]
        leg = dict(contract_key=key, side=term["side"])
        if "books" in frame:
            if key not in frame["books"]:
                continue
            leg.update(strike_paise=term["strike_paise"], oi=frame["books"][key]["oi"], oi_updated_ms=end)
        else:
            leg.update(strike_paise=term["strike"] * 100, delta_bps=term["delta_bps"], delta_ms=end)
            if "oi" in frame:
                leg.update(oi=frame["oi"][slot][key]["value"], oi_updated_ms=end - 500)
        legs.append(leg)
    return dict(
        schema=feed.SCHEMA,
        source="fixture",
        symbol=cut.s.symbol,
        session=cut.s.day,
        expiry=cut.expiry,
        end_ms=end,
        legs=legs,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("name", ["S1", "S2"])
@pytest.mark.parametrize("side", ["CE", "PE"])
async def test_supplemental_clocks_generate_directional_candidates_without_chain(drop, s, name, side):
    state = {}
    for minute, frame in scenario(name, s, side=side):
        cut = _connect(directional_cut(s, minute, frame))
        cut.chain.side_effect = MissingEvidence("NO_DATED_CHAIN")
        cut.db.chain_snapshots.find_one.return_value = None
        if name == "S2":
            assert await drop(cut, _packet(cut, frame, "prior")) == "FIELDS_RECORDED"
        assert await drop(cut, _packet(cut, frame)) == "FIELDS_RECORDED"
        result = (await directional_data.frames(cut, {name: state}))[name]
        assert isinstance(result, dict), result
        if name == "S2":
            for slot, offset in (("current", 0), ("prior", 15 * MINUTE)):
                assert all(
                    r["source"] == "fixture" and r["received_ms"] == cut.end - offset + 250
                    for r in result["oi"][slot].values()
                )
        else:
            assert all(t["delta_source"] == "fixture" for t in result["terms"])
        state = directional.evaluate(name, s, minute, cut.expiry, result, state)
    assert state["candidate"]["side"] == side


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("conflict", [False, True])
async def test_s4_separate_oi_receipt_and_no_refresh_of_book(drop, s, side, conflict):
    state = {}
    tape = expiry_frames(s, "S4", side)
    for minute, frame in tape.items():
        final = minute == max(tape)
        cut = _connect(expiry_cut(s, minute, frame, timed_oi=conflict and final))
        if minute > expiry.START:
            packet = _packet(cut, frame)
            if conflict and final:
                for row in packet["legs"]:
                    row["oi"] += 1
            assert await drop(cut, packet) == "FIELDS_RECORDED"
        result = (await expiry_data.frames(cut, {"S4": state}))["S4"]
        if minute > expiry.START and not (conflict and final):
            for term in state["pair"].values():
                book = result["books"][term["contract_key"]]
                assert book["oi_source"] == "fixture"
                assert (book["oi_ms"], book["oi_received_ms"]) == (cut.end, cut.end + 250)
                assert (book["quote_ms"], book["received_ms"]) == (cut.now - 100, cut.now)
        state = expiry.evaluate("S4", s, minute, cut.expiry, result, state)
    if conflict:
        assert state["reason"] == "UNVERIFIED_OI" and "candidate" not in state
    else:
        assert state["candidate"]["side"] == side


def _fixture():
    minute, frame = scenario("S2")[-1]
    cut = _connect(directional_cut(NIFTY, minute, frame))
    return cut, _packet(cut, frame)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    [
        "day",
        "expiry",
        "symbol",
        "source",
        "caller_clock",
        "duplicate",
        "token",
        "side",
        "strike",
        "stale",
        "future",
        "missing_clock",
        "delta_sign",
        "delta_precision",
        "oi_bool",
        "prior_master",
    ],
)
async def test_unproven_fields_never_enter_session_cache(drop, fault):
    cut, packet = _fixture()
    leg = packet["legs"][0]
    if fault == "duplicate":
        packet["legs"][1] = leg
    elif fault == "prior_master":
        next(iter(cut.db.rows.values()))["known_ms"] = cut.end + 1
    elif fault in ("day", "expiry", "symbol", "source", "caller_clock"):
        packet.update(
            {
                "day": {"session": "2026-12-21"},
                "expiry": {"expiry": "2026-12-29"},
                "symbol": {"symbol": "SENSEX"},
                "source": {"source": "other"},
                "caller_clock": {"received_ms": cut.end},
            }[fault]
        )
    else:
        leg.update(
            {
                "token": {"contract_key": "NSE_FO|101|2026-12-29"},
                "side": {"side": "PE"},
                "strike": {"strike_paise": 1},
                "stale": {"oi_updated_ms": cut.end - 4 * MINUTE - 1},
                "future": {"delta_ms": cut.end + 1},
                "missing_clock": {"oi_updated_ms": None},
                "delta_sign": {"delta_bps": -5000},
                "delta_precision": {"delta_bps": 5500.1},
                "oi_bool": {"oi": True},
            }[fault]
        )
    assert await drop(cut, packet) != "FIELDS_RECORDED"
    assert len(cut.db.rows) == 1


@pytest.mark.asyncio
async def test_cut_time_restart_ttl_and_single_shared_read(drop, monkeypatch):
    cut, packet = _fixture()
    monkeypatch.delenv(SHARED_FLAG)
    assert await drop(cut, packet) == "FIELD_FEED_DISABLED"
    assert cut.db.reads == 0
    monkeypatch.setenv(SHARED_FLAG, "1")
    assert await drop(cut, packet, cut.end - 1) == "OFF_CUT"
    assert await drop(cut, packet, cut.now + 1) == "OFF_CUT"
    assert await drop(cut, packet, cut.now) == "FIELDS_RECORDED"
    doc = cut.db.rows[feed._key(cut.s, cut.end)]
    assert doc["received_ms"] == cut.now
    assert doc["astra_discard_after"] == discard_after(cut.s, cut.expiry).replace(tzinfo=None)
    assert await drop(cut, packet, cut.now) == "ALREADY_RECORDED"
    assert cut.db.reads == 1
    feed._sealed.clear()
    assert await drop(cut, packet, cut.now) == "ALREADY_RECORDED"
    packet["legs"][0]["oi"] += 1
    with pytest.raises(MissingEvidence, match="FIELD_CUT_SEALED"):
        await feed.record(cut.db, cut.s, packet)
    assert doc["packet"] != packet
    before = cut.db.reads
    fields = await asyncio.gather(*(feed.read(cut, cut.end) for _ in range(2)))
    assert fields[0] == fields[1] and fields[0][1] and cut.db.reads == before + 1


@pytest.mark.asyncio
async def test_file_drop_rejects_oversize_and_duplicate_keys(drop, tmp_path, monkeypatch):
    cut, packet = _fixture()
    monkeypatch.setattr(feed, "_now", lambda: cut.end)
    path = tmp_path / "NIFTY.json"
    assert await feed.poll(cut.db, cut.s) == "NO_FIELD_FILE"
    path.write_bytes(b" " * (feed.MAX_BYTES + 1))
    assert await feed.poll(cut.db, cut.s) == "INVALID_FIELD_FILE"
    path.write_text('{"source":"spoof",' + json.dumps(packet)[1:], encoding="utf8")
    assert await feed.poll(cut.db, cut.s) == "DUPLICATE_FIELD_KEY"
    assert cut.db.reads == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("field,blocked", [("oi", "S2"), ("delta_bps", "S1")])
async def test_two_timed_values_in_conflict_block_only_their_own_arm(drop, field, blocked):
    cut, packet = _fixture()
    packet["legs"][0][field] += 1
    assert await drop(cut, packet) == "FIELDS_RECORDED"
    result = await directional_data.frames(cut, {})
    assert result[blocked].startswith("CONFLICTING_TIMED_")
    assert isinstance(result["S1" if blocked == "S2" else "S2"], dict)


@pytest.mark.asyncio
async def test_late_prior_cannot_be_replaced_by_another_source_or_a_later_cut(drop):
    cut, packet = _fixture()
    cut.chain.side_effect = MissingEvidence("NO_DATED_CHAIN")
    assert await drop(cut, packet) == "FIELDS_RECORDED"
    assert (await directional_data.frames(cut, {}))["S2"] == "OI_SOURCE_MISMATCH"
    prior = _packet(cut, scenario("S2")[-1][1], "prior")
    assert await drop(cut, prior) == "FIELDS_RECORDED"
    cut.db.rows[feed._key(cut.s, prior["end_ms"])]["received_ms"] = prior["end_ms"] + GRACE_MS + 1
    cut.db.chain_snapshots.find_one.return_value = None
    cut.cache.clear()
    assert (await directional_data.frames(cut, {}))["S2"] == "MISSING_PRIOR_OI"


@pytest.mark.asyncio
async def test_missing_native_clocks_use_complete_external_values_not_rest_payloads(drop):
    cut, packet = _fixture()
    prior = _packet(cut, scenario("S2")[-1][1], "prior")
    assert await drop(cut, prior) == "FIELDS_RECORDED"
    assert await drop(cut, packet) == "FIELDS_RECORDED"
    for doc in (cut.chain.return_value, cut.db.chain_snapshots.find_one.return_value):
        for pair in doc["strikes"]:
            for side in ("ce", "pe"):
                pair[side].update(oi=1, delta=0, delta_ms=None, oi_updated_ms=None)
    result = await directional_data.frames(cut, {})
    key = packet["legs"][0]["contract_key"]
    assert result["S1"]["terms"][0]["delta_bps"] == packet["legs"][0]["delta_bps"]
    assert result["S2"]["oi"]["current"][key]["value"] == packet["legs"][0]["oi"]
    assert result["S2"]["oi"]["prior"][key]["value"] == prior["legs"][0]["oi"]


@pytest.mark.asyncio
@pytest.mark.parametrize("damage,reason", [("stale", "STALE_BOOK"), ("skew", "OI_CLOCK_SKEW")])
async def test_timed_oi_cannot_repair_stale_prices_or_cross_leg_skew(drop, damage, reason):
    s = NIFTY
    tape = expiry_frames(s, "S4")
    start = expiry.START
    first = (await expiry_data.frames(_connect(expiry_cut(s, start, tape[start])), {}))["S4"]
    state = expiry.evaluate("S4", s, start, s.day, first, {})
    term = state["pair"]["CE"]
    cut = _connect(expiry_cut(s, start + 1, tape[start + 1], timed_oi=False))
    packet = _packet(cut, tape[start + 1])
    if damage == "stale":
        tick = next(t for t in cut.db.ticks.rows if t["instrument_key"] == term["instrument_key"])
        tick.update(ts=cut.now - 1100, received_ts=cut.now - 1001)
    else:
        leg = next(t for t in packet["legs"] if t["contract_key"] == term["contract_key"])
        leg["oi_updated_ms"] -= 1001
    assert await drop(cut, packet) == "FIELDS_RECORDED"
    frame = (await expiry_data.frames(cut, {"S4": state}))["S4"]
    assert expiry.evaluate("S4", s, cut.minute, s.day, frame, state)["reason"] == reason
