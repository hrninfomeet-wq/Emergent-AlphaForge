"""No new event, no replacement contract and no post-decision observation."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from app.option_engine import flow_shadow as flow, latency
from app.option_engine.config import Session
from app.option_engine.market import BOOKS
from app.option_engine.terms import MissingEvidence
from app.upstox_stream import UpstoxMarketStreamManager
from scripts.astra_master_check import shadow_summary
from tests.test_astra_shared_observer import database


def data(name="NIFTY", side="PE", kind="signal"):
    s = Session(name, "2026-12-28")
    t = s.at(651)+10_000
    strike, expiry = (25300, "2026-12-29") if name == "NIFTY" else (82700, "2026-12-31")
    tokens = [s.study.segment+"|102", s.study.segment+"|105"]
    legs = [dict(instrument_key=token, side=leg, expiry=expiry, symbol=name, lot_size=30,
                 strike=strike, strike_paise=strike*100, contract_key=token+"|"+expiry)
            for token, leg in zip(tokens, (side, "PE" if side == "CE" else "CE"))]
    master = dict(_id=f"market-v1:{name}:{s.day}", symbol=name, session=s.day, expiry=expiry,
                  terms=legs, known_ms=s.at(540))
    event = dict(id=f"signal-{name}-{side}", session=s.day, symbol=name, kind=kind, decision_ms=t,
                 strategy="S5", side=side, strike=strike, expiry=expiry, instrument_key=tokens[0],
                 evidence={"contract_key": legs[0]["contract_key"]})
    chain, ticks = [], []
    sign = 1 if side == "CE" else -1
    for i in range(3):
        at = t-140_000+i*60_000
        leg = dict(instrument_key=tokens[0], delta=sign*(.4 if i == 1 else .6), ltp=100+i*3)
        chain.append(dict(ts=at//60000*60000, source=flow.CHAIN_SOURCE, instrument=name,
                          session_date=s.day, requested_expiry_date=expiry, expiry_date=expiry,
                          underlying_key=s.index_key, captured_at_ms=at, received_at_ms=at+500,
                          spot=strike+100+sign*i*5, strikes=[{"strike": strike, side.lower(): leg}]))
    for j, key in enumerate([s.index_key, *tokens]):
        for i in range(31):
            at = t-30200+i*1000
            price = 110+(i*.2 if j == 1 else -i*.2)
            ticks.append(dict(instrument_key=key, received_ts=at-50, ingest_ts=at, ts=at-100,
                              stored_at=datetime.fromtimestamp(at/1000, timezone.utc),
                              mode="full", initial_snapshot=False, stream_connection="abc",
                              stream_connected_ms=t-80_000, source="upstox_ws_v3", last_price=price,
                              best_bid_price=price, best_ask_price=price+.5, best_bid_quantity=30,
                              best_ask_quantity=31, market_depth=[{"bid_quantity": 50, "ask_quantity": 30}]*4))
    return s, t, master, event, chain, ticks


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["NIFTY", "SENSEX"])
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("kind", ["signal", "watch", "opening", "early", "armed", "shadow", "invalidated"])
async def test_passive_after_persist_and_restart(database, name, side, kind, monkeypatch):
    s, t, master, e, chain, ticks = data(name, side, kind)
    original = deepcopy(e)
    owner = latency.Recorder()
    monkeypatch.setattr(latency, "_active", owner)
    monkeypatch.setattr(latency, "now_ms", lambda: t+100)
    if kind == "shadow":
        e.update(strategy="S3", mode="shadow", contract_key=e["evidence"]["contract_key"])
    if kind in ("signal", "opening"):
        latency.commit(s, "s5", 651, t, [e])
        assert e == original
    else:
        latency.produced(e)
    assert not await database.list_collection_names()
    await owner.flush(database[latency.COLLECTION])
    await database[BOOKS].insert_one(master)
    stream = UpstoxMarketStreamManager()
    tape = flow.Tape(stream.subscribe())
    stream._broadcast(sorted(ticks, key=lambda r: r["ingest_ts"]))
    await database.chain_snapshots.insert_many(chain)
    await flow.observe(database, t+500, {}, tape)
    assert not await database[flow.COLLECTION].count_documents({})
    monkeypatch.setattr(latency, "now_ms", lambda: t+3000)
    await flow.observe(database, t+3000, {}, tape)
    rows = await database[flow.COLLECTION].find({}).to_list(length=2)
    if kind == "invalidated":
        assert not rows
        return
    assert len(rows) == 1
    row = rows[0]
    p, b = row["premium"], row["book"]
    assert p["state"] == b["state"] == "OBSERVED", row
    assert row["observation_only"] and row["contract"]["side"] == side
    assert row["kind"] == ("setup" if kind == "opening" else kind)
    assert row["expires_at"].date().isoformat() == "2027-01-04"
    assert p["implied_change"] == 2 and p["excess"] == 1 and p["outpaced"]
    assert b["bid_lot"] and b["ask_lot"] and b["opposite_fading"] and b["bid_holding"]
    assert b["depth"] == .25 and b["pressure"] == 1 and b["opposing_pressure"] == -1
    events = await database[latency.COLLECTION].find(flow.candidates(s.day)).to_list(length=2)
    summary = shadow_summary(events, rows, t+4000)
    assert summary["book"] == {"OBSERVED": 1} and len(summary["signals"]) == (kind == "signal")
    # A restart cannot rewrite already sealed observations after underlying rows disappear.
    tape = flow.Tape(tape.queue)
    await flow.observe(database, t+4000, {}, tape)
    assert row == await database[flow.COLLECTION].find_one({})
    assert not await database.astra_strategy_observations.count_documents({})
    assert not await database.option_engine_observations.count_documents({})


@pytest.mark.parametrize("bad", ["late", "wrong_expiry", "wrong_strike", "duplicate", "token",
                                 "wrong_sign", "wrong_clock", "stale"])
def test_premium_cannot_use_ineligible_snapshot(bad):
    s, t, _, e, rows, _ = data()
    row = rows[-1]
    prior = rows[-2]["strikes"][0]["pe"]
    if bad == "late":
        row["received_at_ms"] = t+1
    elif bad == "wrong_expiry":
        row["expiry_date"] = "2027-01-05"
    elif bad == "wrong_strike":
        row["strikes"][0]["strike"] += 50
    elif bad == "duplicate":
        row["strikes"] *= 2
    elif bad == "token":
        prior["instrument_key"] += "1"
    elif bad == "wrong_sign":
        prior["delta"] = .4
    elif bad == "wrong_clock":
        prior["delta_ms"] = t+5000
    elif bad == "stale":
        t += 71_000
    with pytest.raises(MissingEvidence):
        flow.premium(s, e, t, rows)


@pytest.mark.parametrize("bad", ["gap", "skew", "reconnect", "snapshot", "inferred",
                                 "incomplete", "crossed", "later", "postdated"])
def test_no_book_inference_across_missing_or_contaminated_frames(bad):
    s, t, m, e, _, ticks = data()
    if bad == "gap":
        del ticks[42:48]
    elif bad == "skew":
        del ticks[-2:]
    elif bad == "reconnect":
        ticks[43]["stream_connection"] = "different"
    elif bad == "snapshot":
        ticks[4]["initial_snapshot"] = True
    elif bad == "inferred":
        ticks[60]["inferred_clock"] = True
    elif bad == "incomplete":
        ticks[73]["incomplete_depth"] = True
    elif bad == "crossed":
        ticks[-1]["best_bid_price"] = 300
    elif bad == "later":
        for tick in ticks[-3:]:
            tick["ingest_ts"] = t+1
    elif bad == "postdated":
        ticks[-1]["stored_at"] = t+1
    with pytest.raises(MissingEvidence):
        flow.liquidity(s, e["instrument_key"], m["terms"][1]["instrument_key"], 30, t, ticks)


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol", ["NIFTY", "SENSEX"])
async def test_full_universe_preserves_complete_book_without_changing_metrics(monkeypatch, symbol):
    s, t, master, e, _, ticks = data(symbol)
    opposite = master["terms"][1]["instrument_key"]
    monkeypatch.setattr(latency, "now_ms", lambda: t+3000)
    stream = UpstoxMarketStreamManager()
    tape = flow.Tape(stream.subscribe(max_queue=4096))
    # More than 16,384 unrelated updates arrive during this 30s decision window.
    for i in range(31):
        at = t-30200+i*1000
        batch = [dict(ticks[31+i], instrument_key=f"NSE_FO|{1000+j}") for j in range(942)]
        stream._broadcast(batch + [ticks[i], ticks[31+i], ticks[62+i]])
        # Leave one whole packet pending to exercise catch-up across batches.
        while i < 30 and not tape.queue.empty():
            tape.drain(at)
    expected = flow.liquidity(s, e["instrument_key"], opposite, 30, t, ticks)
    assert await tape.sample(s, e, opposite, 30, t) == expected
    assert len(tape.frames) == sum(map(len, tape.by_key.values())) == 945*31
    tape.drain(t+75_001)
    assert not tape.frames and not tape.by_key


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["overflow", "gap", "late", "unknown_storage_clock", "incomplete"])
async def test_compaction_keeps_capacity_and_evidence_guards(monkeypatch, fault):
    s, t, master, e, _, ticks = data()
    monkeypatch.setattr(latency, "now_ms", lambda: t+3000)
    if fault == "overflow":
        monkeypatch.setattr(flow, "_MAX_FRAMES", 80)
    elif fault == "gap":
        del ticks[42:48]
    elif fault == "late":
        ticks[45]["stored_at"] = t+1
    elif fault == "unknown_storage_clock":
        ticks[45]["stored_at"] = None
    else:
        ticks[45]["incomplete_depth"] = True
    stream = UpstoxMarketStreamManager()
    tape = flow.Tape(stream.subscribe())
    stream._broadcast(sorted(ticks, key=lambda x: x["ingest_ts"]))
    reason = "BUFFER_INTERRUPTED" if fault == "overflow" else "OPTION_WINDOW_GAP"
    with pytest.raises(MissingEvidence, match=reason):
        await tape.sample(s, e, master["terms"][1]["instrument_key"], 30, t)
    assert len(tape.frames) == sum(map(len, tape.by_key.values())) <= flow._MAX_FRAMES


@pytest.mark.asyncio
async def test_no_pressure_when_feed_drops_frames(monkeypatch):
    s, t, master, e, _, ticks = data()
    monkeypatch.setattr(latency, "now_ms", lambda: t+3000)
    stream = UpstoxMarketStreamManager()
    tape = flow.Tape(stream.subscribe(max_queue=16))
    stream._broadcast(ticks)
    with pytest.raises(MissingEvidence, match="BUFFER_INTERRUPTED"):
        await tape.sample(s, e, master["terms"][1]["instrument_key"], 30, t)


@pytest.mark.asyncio
async def test_shadow_worker_is_local_cancel_safe_and_writes_no_trading_state(database, monkeypatch):
    monkeypatch.setattr(flow, "tick_watch_enabled", lambda: True)
    stream = UpstoxMarketStreamManager()
    stream.acquire_quote_batch = AsyncMock(side_effect=AssertionError)
    task = asyncio.create_task(flow.run(database, stream))
    try:
        for _ in range(80):
            info = await database[flow.COLLECTION].index_information()
            if "expires_at_1" in info:
                break
            await asyncio.sleep(.05)
        assert info["expires_at_1"]["expireAfterSeconds"] == 0
        assert len(stream._tick_subscribers) == 1
        stream.acquire_quote_batch.assert_not_called()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not stream._tick_subscribers


def test_summary_requires_actual_samples():
    event = dict(kind="signal", event_id="123", available_ms=1000)
    assert shadow_summary([], [], 1000)["state"] == "NO_CANDIDATES"
    assert shadow_summary([event], [], 2000)["state"] == "PENDING"
    result = shadow_summary([event], [], 60_000)
    assert result["state"] == "NO_SAMPLES" and result["missing_ids"] == ["123"]


@pytest.mark.asyncio
async def test_confirmations_have_priority_and_next_batch_makes_progress(database, monkeypatch):
    s, t, _, _, _, _ = data()
    base = dict(session=s.day, stage="producer", symbol=s.symbol, available_ms=t-3000)
    events = [dict(base, event_id=str(i), _id=f"event:{i}", kind="signal" if i==256 else "watch")
              for i in range(257)]
    await database[latency.COLLECTION].insert_many(events)
    measured = []

    async def measure(db, event, tape):
        measured.append(event["event_id"])
        return {"_id": event["event_id"]}

    monkeypatch.setattr(flow, "measure", measure)
    seen = {}
    for i in range(5):
        await flow.observe(database, t+i*4000, seen, None)
    assert measured[0] == "256" and len(set(measured)) == len(measured) == 257


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", ["master", "late_master", "mismatch", "partial", "no_chain", "no_book", "no_depth"])
async def test_partial_checks_never_turn_into_approval(database, monkeypatch, issue):
    s, t, master, event, chain, ticks = data()
    if issue == "late_master":
        master["known_ms"] = t+1
    if issue == "mismatch":
        event["instrument_key"] += "7"
    if issue == "partial":
        master["terms"].pop()
    if issue != "master":
        await database[BOOKS].insert_one(master)
    if issue != "no_chain":
        await database.chain_snapshots.insert_many(chain)
    if issue == "no_depth":
        for tick in ticks:
            tick.pop("market_depth")
    owner = latency.Recorder()
    owner.event(event, t+100)
    await owner.flush(database[latency.COLLECTION])
    stream = UpstoxMarketStreamManager()
    tape = flow.Tape(stream.subscribe())
    if issue != "no_book":
        stream._broadcast(sorted(ticks, key=lambda r: r["ingest_ts"]))
    monkeypatch.setattr(latency, "now_ms", lambda: t+3000)
    await flow.observe(database, t+3000, {}, tape)
    e = await database[latency.COLLECTION].find_one({})
    r = await database[flow.COLLECTION].find_one({})
    assert r and "vote" not in r and r["observation_only"]
    summary = shadow_summary([e], [r], t+4000)
    assert summary["state"] == "PARTIAL"
    assert (r["book"]["state"] == "OBSERVED") == (issue in ("no_chain", "no_depth"))
    assert (r["premium"]["state"] == "OBSERVED") == (issue in ("no_book", "no_depth"))
    assert summary["missing_depth"] == int(issue == "no_depth")
