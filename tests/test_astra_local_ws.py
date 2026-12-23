"""Local time research. No provider, account, external network or production database."""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import Response

from app.option_engine import local_fields, local_ws, market, market_inputs, observer
from app.option_engine.config import MINUTE, OPEN, SHARED_FLAG, SHARED_JOURNAL, local_enabled
from app.option_engine.strategies.directional import _change
from app.option_engine.strategies.expiry import evaluate
from app.option_engine.terms import MissingEvidence
from app.routers import astra_lab
from tests.test_astra_directional import NIFTY as S
from tests.test_astra_expiry import expiry_frames
from tests.test_astra_shared_observer import database

T = S.at(615)
FLAG = "ALPHAFORGE_ASTRA_LOCAL_WS"


def book(count=2, known=None):
    terms = []
    for i in range(count):
        key = S.study.segment + "|" + str(i + 1000)
        terms.append(
            dict(
                instrument_key=key,
                contract_key=key + "|" + S.day,
                symbol=S.symbol,
                strike_paise=2500000 + 5000 * (i // 2),
                side="PE" if i % 2 else "CE",
                expiry=S.day,
            )
        )
    return dict(
        terms=terms, symbol=S.symbol, session=S.day, known_ms=known or S.at(OPEN), expiry=S.day, future=None
    )


KEY, SECOND = [t["contract_key"] for t in book()["terms"]]


def tick(at, key=KEY, **changes):
    return dict(
        dict(
            instrument_key=key.rsplit("|", 1)[0],
            source="upstox_ws_v3",
            mode="full",
            stream_connection="first",
            stream_connected_ms=S.at(OPEN),
            initial_snapshot=False,
            ingest_ts=at,
            received_ts=at - 20,
            ts=S.at(OPEN),
            open_interest=100.0,
            option_greeks={"delta": 0.505},
        ),
        **changes,
    )


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv(FLAG, "1")


def ready():
    tracker = local_ws.Tracker(S, book())
    for when in [T - 500, T - 400]:
        tracker.push(tick(when))
    return tracker


def test_seen_unchanged_change_independent_missing_duplicate_and_age():
    tracker = ready()
    tracker.push(tick(T - 300, open_interest=104))
    tracker.push(tick(T - 200, open_interest=104, option_greeks={"delta": 0.50501}))
    tracker.push(tick(T - 100, open_interest=104, option_greeks={"delta": 0.50501}))
    result = tracker.snapshot(T)
    oi, delta = result["oi"][KEY], result["delta"][KEY]
    assert oi["seen_ms"] == delta["seen_ms"] == T - 100
    assert oi["changed_ms"] == T - 300 and delta["changed_ms"] == T - 200
    assert oi["timestamp_source"] == local_fields.MODE and "updated_ms" not in oi
    assert result["summary"]["listed"] == 2 and result["summary"]["oi_changed"] == 1
    tracker.push(tick(T - 100, open_interest=104, option_greeks={"delta": 0.50501}))
    assert result == tracker.snapshot(T)
    assert not tracker.snapshot(T + MINUTE)["delta"]
    assert tracker.snapshot(T + MINUTE)["oi"]
    assert not tracker.snapshot(T + 4 * MINUTE)["oi"]
    tracker.push(tick(T, option_greeks=None))
    assert not tracker.snapshot(T)["delta"] and tracker.snapshot(T)["oi"][KEY]["changed_ms"] == T
    tracker.push(tick(T + 1, open_interest=None))
    assert not tracker.snapshot(T + 1)["oi"] and not tracker.snapshot(T + 1)["delta"]
    tracker.push(tick(T + 2))
    assert tracker.snapshot(T + 2)["delta"][KEY]["changed_ms"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"expiry_date": "2027-01-01"},
        {"contract_key": SECOND},
        {"inferred_clock": True},
        {"initial_snapshot": True},
        {"source": "warehouse"},
        {"mode": "ltpc"},
        {"stream_connection": None},
        {"stream_connected_ms": T + 1},
        {"received_ts": T + 1},
        {"received_ts": T - 5001},
        {"received_ts": T - 450},
        {"ingest_ts": T - 501},
        {"open_interest": True, "option_greeks": {"delta": float("nan")}},
        {"open_interest": 0, "option_greeks": {"delta": -1.01}},
        {"open_interest": 0.01, "option_greeks": {"delta": True}},
    ],
)
def test_bad_frame_never_inherits_prior_field(bad):
    tracker = ready()
    tracker.push(tick(T, **bad))
    result = tracker.snapshot(T)
    assert not result["delta"] and not result["oi"]


def test_tie_snapshot_reconnect_and_stream_restart_rebaseline():
    tracker = ready()
    tracker.push(tick(T - 400, open_interest=90))
    assert not tracker.snapshot(T)["oi"]
    tracker = ready()
    newer = dict(stream_connection="second", stream_connected_ms=T - 300)
    tracker.push(tick(T - 210, SECOND, initial_snapshot=True, **newer))
    assert not tracker.snapshot(T)["oi"]
    tracker.push(tick(T - 200, open_interest=88, **newer))
    assert not tracker.snapshot(T)["oi"]
    tracker.push(tick(T - 100, open_interest=88, **newer))
    assert tracker.snapshot(T)["oi"][KEY]["changed_ms"] is None
    tracker.gap()
    tracker.push(tick(T, **newer))
    assert not tracker.snapshot(T)["summary"]["continuous"]
    tracker.push(tick(T + 10, **newer))
    assert tracker.snapshot(T + 10)["oi"][KEY]["first_ms"] == T
    assert not tracker.snapshot(T)["oi"]


def test_s2_cannot_bridge_a_gap_or_compare_observations_across_runs():
    tracker = ready()
    prior = tracker.snapshot(T)["oi"]
    end = T + 15 * MINUTE
    for at in (end - 50, end):
        tracker.push(tick(at, open_interest=90))
    current = tracker.snapshot(end)["oi"]
    cut = SimpleNamespace(local=True, end=end, s=S, frame={"oi": dict(current=current, prior=prior)})
    with pytest.raises(MissingEvidence, match="LOCAL_FEED_GAP"):
        _change(cut, KEY)
    current[KEY].update(first_ms=prior[KEY]["first_ms"], connection="second")
    with pytest.raises(MissingEvidence, match="LOCAL_FEED_GAP"):
        _change(cut, KEY)
    current[KEY].update(connection="first", seen_ms=end + 1)
    with pytest.raises(MissingEvidence, match="LOCAL_FIELD_STALE"):
        _change(cut, KEY)


@pytest.mark.asyncio
async def test_first_write_scope_time_flags_discard_and_no_strict_leak(database, monkeypatch):
    tracker = ready()
    monkeypatch.delenv(SHARED_FLAG, raising=False)
    monkeypatch.setenv(FLAG, "1")
    assert not local_enabled() and not await local_ws.seal(database, tracker, T, lambda: T)
    monkeypatch.setenv(SHARED_FLAG, "1")
    for at in (T - 1, T + 1001):
        assert not await local_ws.seal(database, tracker, T, lambda: at)
    assert await local_ws.seal(database, tracker, T, lambda: T + 1)
    assert not await local_ws.seal(database, ready(), T, lambda: T + 2)
    saved = await database[market.BOOKS].find_one({})
    assert saved[market.PRUNE_FIELD] and saved["oi"][KEY]["value"] == 100
    assert not await database.ticks.count_documents({})
    cut = market.MarketCut(database, S, 615, book())
    with pytest.raises(MissingEvidence, match="INVALID_LOCAL_RECEIPT"):
        await local_ws.read(cut, T)
    assert (await local_ws.read(cut, T + 2))["current"]["oi"] == saved["oi"]
    wrong = book()
    wrong["terms"][0]["expiry"] = "2027-01-01"
    with pytest.raises(MissingEvidence, match="INVALID_LOCAL_CONTRACT"):
        local_ws.Tracker(S, wrong)


@pytest.mark.asyncio
async def test_api_cursor_scope_and_corrupt_local_isolation(enabled, database, monkeypatch):
    clock = T + observer._wake(615)
    monkeypatch.setattr(astra_lab, "get_db", lambda: database)
    monkeypatch.setattr(
        astra_lab, "datetime", SimpleNamespace(now=lambda tz: datetime.fromtimestamp(clock / 1000, tz))
    )

    async def get(at=clock):
        return await astra_lab.observations(Response(), S.symbol, S.day, at)

    assert await local_ws.seal(database, ready(), T, lambda: T + 2)
    assert await observer.observe_once(database, S, book(), lambda: clock)
    strict = await get()
    local = strict.pop("local")
    assert set(local["strategies"]) == {"S1", "S2", "S4"}
    assert local["mode"] == local_fields.MODE and local["evidence"]["oi_seen"] == 1
    assert (await get(clock - 1))["local"]["status"] == "EMPTY"
    key = observer.identity(S, local=True)
    await database[SHARED_JOURNAL].update_one({"_id": key}, {"$set": {"steps.0.checksum": "broken"}})
    result = await get()
    assert result.pop("local")["status"] == "UNAVAILABLE" and result == strict
    monkeypatch.delenv(FLAG)
    assert await get() == strict


class Stream:
    def __init__(self, existing=0):
        self.leases = {}
        self.existing = {str(i) for i in range(existing)}
        self.peak = 0
        self.queue = None

    def status(self):
        return dict(
            connected=True, mode="full", instrument_keys=list(self.existing.union(*self.leases.values()))
        )

    async def acquire_quote_batch(self, keys):
        assert len(keys) <= 200
        lid = str(len(self.leases))
        self.leases[lid] = set(keys)
        self.peak = max(self.peak, len(self.leases))
        return lid

    async def release_quote_batch(self, lid):
        self.leases.pop(lid)

    def subscribe(self, max_queue, instrument_keys):
        self.queue = asyncio.Queue(max_queue)
        self.queue.dropped_count = 0
        return self.queue

    def unsubscribe(self, queue):
        assert queue is self.queue
        self.queue = None


@pytest.mark.asyncio
@pytest.mark.parametrize("existing,peak", [(5, 2), (1200, 0)])
async def test_lease_budget_and_cancel_cleanup(enabled, database, monkeypatch, existing, peak):
    stream = Stream(existing)
    tracker = local_ws.Tracker(S, book(202))
    monkeypatch.setattr(local_ws, "_wanted", AsyncMock(return_value=set(tracker.keys)))
    task = asyncio.create_task(local_ws.watch(database, stream, tracker, lambda: T - 200))
    try:
        for _ in range(24):
            if stream.queue is not None:
                break
            await asyncio.sleep(0)
        assert stream.queue is not None and stream.peak == peak
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not stream.leases and stream.queue is None


@pytest.mark.asyncio
async def test_partial_lease_failure_releases_only_owned_leases(enabled, database, monkeypatch):
    tracker = local_ws.Tracker(S, book(202))
    stream = Stream()
    monkeypatch.setattr(local_ws, "_wanted", AsyncMock(return_value=set(tracker.keys)))
    acquire = stream.acquire_quote_batch

    async def fail(keys):
        if stream.leases:
            raise TimeoutError()
        return await acquire(keys)

    stream.acquire_quote_batch = fail
    with pytest.raises(TimeoutError):
        await local_ws.watch(database, stream, tracker, lambda: T - 10)
    assert stream.peak == 1 and not stream.leases


@pytest.mark.asyncio
async def test_midday_tap_seals_without_later_frame_or_extra_subscriptions(enabled, database):
    stream = Stream()
    tracker = local_ws.Tracker(S, book(known=T - 500))
    tracker.times = [T]
    now = T - 300
    task = asyncio.create_task(local_ws.watch(database, stream, tracker, lambda: now))
    await asyncio.sleep(0)
    assert stream.queue and not stream.leases
    for at in (T - 200, T - 100, T + 1):
        stream.queue.put_nowait(tick(at, open_interest=123 if at > T else 100))
    now = T + 2
    await asyncio.wait_for(task, 2)
    saved = await database[market.BOOKS].find_one({})
    assert saved["oi"][KEY]["value"] == 100 and saved["oi"][KEY]["seen_ms"] == T - 100
    assert not stream.leases and stream.queue is None


@pytest.mark.asyncio
async def test_queue_overflow_is_a_gap_and_does_not_admit_queued_data(enabled, database):
    stream = Stream()
    tracker = local_ws.Tracker(S, book(known=T - 500))
    tracker.times = [T]
    tracker.push(tick(T - 400))
    tracker.push(tick(T - 350))
    now = T - 300
    task = asyncio.create_task(local_ws.watch(database, stream, tracker, lambda: now))
    await asyncio.sleep(0)
    stream.queue.dropped_count += 1
    for at in (T - 200, T - 100, T):
        stream.queue.put_nowait(tick(at))
    now = T + 2
    await asyncio.wait_for(task, 2)
    saved = await database[market.BOOKS].find_one({})
    assert not saved["oi"] and not saved["delta"] and not saved["summary"]["continuous"]
    assert not stream.leases and stream.queue is None


@pytest.mark.asyncio
async def test_additional_instruments_only_when_inputs_can_be_used(enabled, database):
    tracker = local_ws.Tracker(S, book(202))
    assert await local_ws._wanted(database, tracker, S.at(OPEN)) is None
    assert await local_ws._wanted(database, tracker, T) == set()
    await database.ticks.insert_one(
        dict(
            instrument_key=S.index_key, ts=T - 500, ingest_ts=T - 400, source="upstox_ws_v3", last_price=25000
        )
    )
    assert len(await local_ws._wanted(database, tracker, T)) == 82
    await database.astra_directional_manifest.insert_one(
        dict(
            _id=f"{S.symbol}:{S.day}",
            session=S.day,
            symbol=S.symbol,
            schema="astra-manifest-v1",
            expiry=S.day,
            known_ms=S.at(OPEN),
            cycle=dict(expiry=S.day),
        )
    )
    assert await local_ws._wanted(database, tracker, T) == set(tracker.keys)
    late = local_ws.Tracker(S, book(202, known=S.at(OPEN) + 1))
    assert await local_ws._wanted(database, late, T) == set()


@pytest.mark.asyncio
async def test_local_failure_does_not_erase_strict_receipts_or_duplicate_s5(enabled, database, monkeypatch):
    source = AsyncMock(return_value="AWAITING_S5")
    monkeypatch.setattr(observer, "_s5", source)
    monkeypatch.setattr(local_ws, "read", AsyncMock(side_effect=ValueError("corrupt sample")))
    assert await observer.observe_once(database, S, book(), lambda: T + observer._wake(615))
    source.assert_awaited_once()
    row = await database[SHARED_JOURNAL].find_one({"_id": observer.identity(S)})
    assert row["version"] == observer.VERSION and row["state"]["last"] == 615
    assert not await database[SHARED_JOURNAL].find_one({"_id": observer.identity(S, local=True)})


def test_bounded_prefix_validation_and_dated_scope():
    tracker = ready()
    obs = tracker.snapshot(T)["oi"][KEY]
    assert local_fields.checked(S, KEY, "oi", obs, T)["value"] == 100
    for mutation in (
        dict(contract_key=SECOND),
        dict(timestamp_source="exchange"),
        dict(field="delta"),
        dict(changed_ms=T + 1),
        dict(feed_continuous=False),
        dict(frame_ms=T + 1),
        dict(first_ms=obs["seen_ms"]),
    ):
        with pytest.raises(MissingEvidence):
            local_fields.checked(S, KEY, "oi", dict(obs, **mutation), T)
    wrong = book()
    wrong["terms"].append(wrong["terms"][0])
    with pytest.raises(MissingEvidence):
        local_ws.Tracker(S, wrong)


def test_expiry_never_joins_different_publications_with_equal_local_clock():
    frames = expiry_frames(S, "S4")
    prior = evaluate("S4", S, 840, S.day, frames[840], {}, local=True)
    frame = frames[841]
    at = frame["received_ms"]
    frame["local_oi"] = {
        key: dict(
            contract_key=key,
            value=quote["oi"],
            field="oi",
            feed_continuous=True,
            timestamp_source=local_fields.MODE,
            connection="first",
            stream_connected_ms=S.at(OPEN),
            first_ms=at - 500,
            seen_ms=at,
            frame_ms=quote["quote_ms"],
        )
        for key, quote in frame["books"].items()
    }
    assert evaluate("S4", S, 841, S.day, frame, prior, local=True)["reason"] == "LOW_ANCHOR_WARMUP"
    frame["local_oi"][prior["pair"]["CE"]["contract_key"]]["frame_ms"] += 1
    assert evaluate("S4", S, 841, S.day, frame, prior, local=True)["reason"] == "LOCAL_OI_BOOK_MISMATCH"


@pytest.mark.asyncio
async def test_s4_seal_race_cannot_move_the_cut(enabled, database, monkeypatch):
    cut = market.MarketCut(database, S, 841, book())
    now = cut.now + 250
    tracker = local_ws.Tracker(S, book())
    tracker.push(tick(cut.now - 100))
    tracker.push(tick(cut.now))

    async def arrive(delay):
        nonlocal now
        now += int(delay * 1000)
        assert await local_ws.seal(database, tracker, cut.now, lambda: cut.now + 300)

    monkeypatch.setattr(local_ws, "asyncio", SimpleNamespace(sleep=arrive))
    result = await local_ws.read(cut, now, clock=lambda: now)
    assert result["expiry"]["oi"][KEY]["seen_ms"] == cut.now and now == cut.now + 1050


@pytest.mark.asyncio
async def test_local_expiry_pin_survives_strict_gap_but_bad_pin_does_not_break_inputs(enabled, database):
    await database[market.BOOKS].insert_one(dict(book(), _id=f"market-v1:{S.symbol}:{S.day}"))
    key = observer.identity(S, local=True)
    pair = dict(CE=dict(contract_key=KEY), PE=dict(contract_key=SECOND))
    await database[SHARED_JOURNAL].insert_one(
        dict(_id=key, state=dict(last=840, expiry=S.day, states=dict(S4=dict(pair=pair))))
    )
    valid = await market_inputs.plan(database, S, 841)
    assert set(valid["tokens"].values()) == {S.index_key, KEY, SECOND}
    await database[SHARED_JOURNAL].update_one(
        {"_id": key}, {"$set": {"state.states.S4.pair.PE.contract_key": "wrong"}}
    )
    invalid = await market_inputs.plan(database, S, 841)
    assert invalid["tokens"] == {S.index_key: S.index_key}
