"""Offline market boundary -> observation tests. Only the disposable Mongo fixture is used."""

import asyncio
from datetime import timezone
from unittest.mock import AsyncMock

import pytest

from app import upstox_client
from app.option_engine import expiry_data, market_inputs as inputs, observer, quote_window
from app.option_engine.budget import BUDGET
from app.option_engine.config import (
    CAPTURES,
    CAPTURE_FLAG,
    FLAG,
    GRACE_MS,
    MINUTE,
    OPEN,
    REFERENCE,
    REPAIR_FLAG,
    SHARED_FLAG,
    Session,
)
from app.option_engine.market import BOOKS, MarketCut, discard_after
from app.option_engine.strategies.directional import strike_grid
from app.option_engine.strategies.expiry import FILTER, START
from app.option_engine.terms import MissingEvidence
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_directional_data import _cut
from tests.test_astra_expiry import expiry_frames
from tests.test_astra_expiry_data import _cut as expiry_cut
from tests.test_astra_shared_observer import database


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.now += round(seconds * 1000)


@pytest.fixture
def active(monkeypatch):
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_MARKET_INPUTS", "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_BOOKS", "1")
    monkeypatch.delenv(FLAG, raising=False)
    monkeypatch.setattr(upstox_client, "_limited_until", 0)
    monkeypatch.setattr(upstox_client, "_authenticated_get", AsyncMock(side_effect=AssertionError))


async def _book(db, s, expiry, m=OPEN + 1):
    frame = scenario("S1", s, expiry)[-1][1]
    terms = [dict(t, strike_paise=t["strike"] * 100) for t in frame["terms"]]
    book = dict(
        symbol=s.symbol,
        session=s.day,
        expiry=expiry,
        known_ms=s.at(OPEN),
        terms=terms,
        future=frame["future"],
    )
    await db[BOOKS].insert_one(dict(book, _id=f"market-v1:{s.symbol}:{s.day}"))
    await db.ticks.insert_one(
        dict(
            instrument_key=s.index_key,
            source="upstox_ws_v3",
            last_price=frame["prior_close"] / 100,
            ts=s.at(m) - 300,
            ingest_ts=s.at(m) - 200,
            open=frame["prior_close"] / 100,
            close_price=frame["prior_close"] / 100,
        )
    )
    return book, frame


def _payload(keys, end, price=10):
    row = dict(ts=end - MINUTE, open=price, close=price, low=price, high=price, volume=100)
    return {
        "data": {str(i): dict(instrument_token=k, prev_ohlc=dict(row)) for i, k in enumerate(reversed(keys))}
    }


async def _run(db, s, m, reader, clock):
    return await inputs.capture_once(db, s.day, m, reader=reader, clock=clock, sleep=clock.sleep)


@pytest.mark.asyncio
async def test_both_indices_one_request_expiry_retention_and_restart(database, active, monkeypatch):
    db, s = database, NIFTY
    other = Session("SENSEX", s.day)
    m = REFERENCE
    clock = Clock(s.at(m))
    for name in (FLAG, CAPTURE_FLAG, REPAIR_FLAG):
        monkeypatch.setenv(name, "1")
    await db[CAPTURES].insert_many([{"_id": f"{index.key}:{m}", "sealed": True} for index in (s, other)])
    book, _ = await _book(db, s, s.day, m)
    dated, _ = await _book(db, other, SENSEX.day, m)
    cycle = [dated["terms"][0]["contract_key"]]
    await db.astra_directional_manifest.insert_one(
        dict(
            _id=f"{other.symbol}:{s.day}",
            schema="astra-manifest-v1",
            known_ms=s.at(OPEN),
            symbol=other.symbol,
            session=s.day,
            expiry=SENSEX.day,
            cycle=dict(keys=cycle),
        )
    )
    reader = AsyncMock()
    reader.previous.side_effect = lambda keys: _payload(keys, s.at(m))
    left, right = await asyncio.gather(*(_run(db, s, m, reader, clock) for _ in range(2)))
    assert (left or right) == {"NIFTY": (12, 0), "SENSEX": (12, 0)}
    assert not left or not right
    assert not await _run(db, s, m, reader, clock)
    reader.previous.assert_awaited_once()
    calls = reader.previous.await_args.args[0]
    assert len(set(calls)) == 24 and {s.index_key, other.index_key} <= set(calls)
    assert (await db[CAPTURES].find_one({"_id": BUDGET}))["next_ms"] == s.at(m) + 4000
    for session, series in ((s, book), (other, dated)):
        doc = await db[BOOKS].find_one({"_id": inputs._key(session, m)})
        assert doc["expiry"] == series["expiry"]
        assert doc["astra_discard_after"].replace(tzinfo=timezone.utc) == discard_after(
            session, series["expiry"]
        )
        cut = MarketCut(db, session, m, series)
        keys = [t["contract_key"] for t in series["terms"]]
        assert set(await cut.option_bars(keys, m - 1)) == set(keys)
        assert not await cut.option_bars(keys)  # No repair of the missing first four minutes.
    doc = await db[BOOKS].find_one({"_id": inputs._key(other, m, True)})
    assert list(doc["bars"]) == cycle
    assert doc["astra_discard_after"].replace(tzinfo=timezone.utc) == discard_after(SENSEX, SENSEX.day)
    assert not await db[BOOKS].find_one({"_id": inputs._key(s, m, True)})
    # A day later, S2 can reuse only the retained exact token, side, strike and expiry.
    tomorrow = Session(other.symbol, "2026-12-23")
    next_book = dict(dated, session=tomorrow.day, known_ms=tomorrow.at(OPEN))
    cut = MarketCut(db, tomorrow, OPEN + 1, next_book)
    assert set(await inputs.prefixes(cut, cycle, m - 1, previous=other, close=m)) == set(cycle)
    cut.cache.clear()
    cut.terms[0]["strike"] += 100
    assert not await inputs.prefixes(cut, cycle, m - 1, previous=other, close=m)


@pytest.mark.asyncio
async def test_interrupted_opening_has_priority_over_support_request(database, active, monkeypatch):
    s, db = NIFTY, database
    await _book(db, s, s.day, REFERENCE)
    for flag in (FLAG, CAPTURE_FLAG, REPAIR_FLAG):
        monkeypatch.setenv(flag, "1")
    await db[CAPTURES].insert_one({"_id": f"{s.key}:{REFERENCE}", "sealed": False})
    reader = AsyncMock()
    with pytest.raises(MissingEvidence, match="S5_CAPTURE_PENDING"):
        await _run(db, s, REFERENCE, reader, Clock(s.at(REFERENCE)))
    reader.previous.assert_not_called()
    assert await db[CAPTURES].find_one({"_id": BUDGET}) is None


@pytest.mark.asyncio
async def test_current_catalogue_to_s1_without_any_warehouse_candles(database, active):
    db, s = database, NIFTY
    book, frame = await _book(db, s, s.day)
    tape = dict(scenario("S1", s))
    tokens = {t["instrument_key"]: t["contract_key"] for t in book["terms"]}
    tokens.update(
        {s.index_key: s.index_key, book["future"]["instrument_key"]: book["future"]["contract_key"]}
    )
    await db.chain_snapshots.insert_many([_cut(s, m, f).chain.return_value for m, f in tape.items()])
    for minute in range(OPEN + 1, max(tape) + 1):
        if minute > OPEN + 1:
            await db.ticks.insert_one(
                dict(
                    instrument_key=s.index_key,
                    source="upstox_ws_v3",
                    last_price=frame["prior_close"] / 100,
                    ts=s.at(minute) - 300,
                    ingest_ts=s.at(minute) - 200,
                )
            )
        reader = AsyncMock()
        raw = _payload(tokens, s.at(minute))
        for q in raw["data"].values():
            row = frame["bars"][tokens[q["instrument_token"]]][minute - OPEN - 1]
            q["prev_ohlc"].update(
                {k: row[k] / 100 for k in ("open", "high", "low", "close")}, volume=row.get("volume")
            )
        reader.previous.return_value = raw
        assert await _run(db, s, minute, reader, Clock(s.at(minute))) == {s.symbol: (12, 0)}
        if minute >= min(tape):
            assert await observer.observe_once(db, s, book, lambda: s.at(minute) + observer._wake(minute))
    from app.option_engine.observation_store import report
    from app.option_engine.config import SHARED_JOURNAL

    doc = await db[SHARED_JOURNAL].find_one({"_id": observer.identity(s)})
    assert await db.options_1m.count_documents({}) == await db.candles_1m.count_documents({}) == 0
    result = report(s, doc, s.at(600), verify=True)
    assert [(r["strategy"], r["side"]) for r in result["signals"]] == [("S1", "CE")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "problem", ["off", "backpressure", "late", "limited", "wrong", "zero", "duplicate", "partial"]
)
async def test_one_attempt_no_synthetic_repairs(database, active, monkeypatch, problem):
    db, s, m = database, SENSEX, OPEN + 1
    end = s.at(m)
    book, _ = await _book(db, s, s.day)
    clock = Clock(end)
    reader = AsyncMock()
    if problem == "off":
        monkeypatch.delenv("ALPHAFORGE_ASTRA_MARKET_INPUTS")
    elif problem == "backpressure":
        monkeypatch.setattr(upstox_client, "market_read_pressure", lambda: (1, 0))

    def response(keys):
        if problem == "late":
            clock.now = end + GRACE_MS + 1
        if problem == "limited":
            raise upstox_client.MarketRateLimit(80)
        raw = _payload(keys, end)
        q = next(
            q for q in raw["data"].values() if q["instrument_token"] == book["terms"][0]["instrument_key"]
        )
        if problem == "wrong":
            q["prev_ohlc"]["ts"] -= MINUTE
        if problem == "zero":
            q["prev_ohlc"]["volume"] = 0
        if problem == "duplicate":
            raw["data"]["another"] = q
        if problem == "partial":
            q.pop("prev_ohlc")
            q.update(last_price=11, live_ohlc=dict(ts=end, volume=10))
        return raw

    reader.previous.side_effect = response
    if problem in ("late", "limited", "backpressure"):
        with pytest.raises(
            MissingEvidence,
            match={"late": "LATE_OHLC", "limited": "RATE_LIMITED", "backpressure": "MARKET_BUSY"}[problem],
        ):
            await _run(db, s, m, reader, clock)
        if problem == "limited":
            lease = await db[CAPTURES].find_one({"_id": BUDGET})
            assert lease["limited"] and lease["next_ms"] > s.at(m + 1)
    else:
        result = await _run(db, s, m, reader, clock)
        assert result == ({} if problem == "off" else {s.symbol: (11, 1)})
    assert reader.previous.await_count == int(problem not in ("off", "backpressure"))
    cut = MarketCut(db, s, m, book)
    assert not await cut.option_bars([book["terms"][0]["contract_key"]])


def test_irregular_far_wings_do_not_erase_a_gap_or_remove_any_oi_rank():
    # The sparse wings are outside the regular ATM grid. They still rank for S2.
    strikes = [15000, 16000, 16500, 18000, 19000, 19500, *range(20000, 28701, 50), 29000, 30000, 31500, 33000]
    assert len(strikes) == 185 and strike_grid(strikes) == (50, 20000, 28700)
    strikes.remove(24550)
    with pytest.raises(MissingEvidence, match="INCOMPLETE_LADDER"):
        strike_grid(strikes)
    assert strike_grid(list(range(70000, 89100, 100))) == (100, 70000, 89000)


@pytest.mark.asyncio
async def test_complete_wing_oi_still_matters_for_the_nifty_shortlist():
    from app.option_engine.directional_data import frames
    from app.option_engine.strategies.directional import evaluate

    s = NIFTY
    m, f = scenario("S2", s)[-1]
    cut = _cut(s, m, f)
    center = cut.terms[0]["strike"]
    for i, offset in enumerate((-3, 3, -12, -8, 8, 12)):
        strike = center + offset * f["strike_step"]
        quoted = {"strike": strike}
        for j, side in enumerate(("CE", "PE")):
            token = f"NSE_FO|{800+i*2+j}"
            key = token + "|" + s.day
            cut.terms.append(dict(cut.terms[j], instrument_key=token, contract_key=key, strike=strike))
            quoted[side.lower()] = dict(
                instrument_key=token, oi_updated_ms=cut.end, oi=5000 if abs(offset) > 3 else 10
            )
        chain = cut.chain.return_value
        chain["strikes"].append(quoted)
        chain["strike_count"] += 1
    frame = (await frames(cut, {}))["S2"]
    assert len(frame["terms"]) == 22
    state = evaluate("S2", s, m, s.day, frame, {})
    assert state["reason"] == "OUTSIDE_TOP_THREE" and "candidate" not in state
    del frame["oi"]["current"][cut.terms[-2]["contract_key"]]
    assert evaluate("S2", s, m, s.day, frame, {})["reason"] == "OI_MISSING"


class Viewer:
    def __init__(self, ticks):
        self.ticks = ticks
        self.acquire_quote_batch = AsyncMock(return_value="temporary")
        self.release_quote_batch = AsyncMock()
        self.queue = None
        self.status = lambda: dict(connected=True, mode="full", instrument_keys=[])

    def subscribe(self, *, max_queue, instrument_keys):
        self.queue = asyncio.Queue(maxsize=max_queue)
        self.queue.dropped_count = 0
        self.keys = instrument_keys
        return self.queue

    def unsubscribe(self, queue):
        assert queue is self.queue
        self.queue = None


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_expiry_viewer_feeds_s3_without_permanent_subscription(database, active, s):
    db = database
    fixture = expiry_frames(s, "S3", "CE")[START]
    cut = expiry_cut(s, START, fixture)
    book = dict(
        symbol=s.symbol, session=s.day, expiry=s.day, known_ms=cut.master_ms, terms=cut.terms, future=None
    )
    now = s.at(FILTER - 1)
    await db.ticks.insert_one(
        dict(
            source="upstox_ws_v3",
            instrument_key=s.index_key,
            last_price=fixture["spot_paise"] / 100,
            ts=now - 200,
            ingest_ts=now - 100,
        )
    )
    stream = Viewer(cut.db.ticks.rows)
    clock = Clock(now)

    async def sleep(seconds):
        await clock.sleep(seconds)
        if stream.queue is not None:
            for tick in stream.ticks:
                if tick["instrument_key"] in stream.keys and tick["ingest_ts"] == clock():
                    stream.queue.put_nowait(tick)
        elif clock() > cut.now:
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await quote_window.window(db, s, book, stream, clock, sleep)
    assert stream.queue is None
    stream.release_quote_batch.assert_awaited_once_with("temporary")
    real = MarketCut(db, s, START, book)
    real.spot_bars = cut.spot_bars
    frame = (await expiry_data.frames(real, {}))["S3"]
    assert isinstance(frame, dict) and frame["books"] and frame["opening"]["vix_bps"] == 1500
    assert await db.ticks.count_documents({}) == 1
    from app.option_engine.strategies.expiry import evaluate

    assert evaluate("S3", s, START, s.day, frame, {})["reason"] == "PAIR_PINNED"


@pytest.mark.asyncio
async def test_viewer_reserves_headroom_never_owns_feed(database, active):
    s = NIFTY
    clock = Clock(s.at(FILTER - 1))
    book, _ = await _book(database, s, s.day, FILTER - 1)
    stream = Viewer([])
    stream.status = lambda: dict(connected=True, mode="full", instrument_keys=list(range(1400)))
    with pytest.raises(MissingEvidence, match="INSUFFICIENT_FEED_HEADROOM"):
        await quote_window.window(database, s, book, stream, clock)
    stream.acquire_quote_batch.assert_not_called()
    stream.status = lambda: dict(connected=False, mode="full")
    with pytest.raises(MissingEvidence, match="NO_CONNECTED_FULL_FEED"):
        await quote_window.window(database, s, book, stream, clock)
    stream.acquire_quote_batch.assert_not_called()
