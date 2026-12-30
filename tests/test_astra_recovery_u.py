"""Offline restart drills. Neither a database connection nor a broker session is opened."""

from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import DuplicateKeyError

from app import upstox_client
from app.option_engine import (
    directional_data, expiry_data, live_view, local_fields, market_inputs, observation_store, observer,
    recovery, recovery_inputs as history,
)
from app.option_engine.budget import BUDGET
from app.option_engine.config import CAPTURES, IST, MINUTE, OPEN, SHARED_FLAG
from app.option_engine.market import BOOKS, MarketCut
from app.option_engine.strategies import directional, expiry
from app.option_engine.terms import MissingEvidence
from tests.test_astra_directional import NIFTY, SENSEX, _frame, _paint
from tests.test_astra_directional_data import _collection
from tests.test_astra_expiry import expiry_frames
from tests.test_astra_expiry_data import _cut as expiry_cut


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.now += round(1000 * seconds)


class Table:
    """Model the unique IDs, lease and compare-and-append used by these workers."""

    def __init__(self):
        self.docs = {}

    async def insert_one(self, doc):
        if doc["_id"] in self.docs:
            raise DuplicateKeyError("existing claim")
        self.docs[doc["_id"]] = deepcopy(doc)

    async def find_one(self, query, *_):
        return self.docs.get(query["_id"])

    def find(self, query, *_):
        ids = query["_id"]
        if "$in" in ids:
            docs = [self.docs[key] for key in ids["$in"] if key in self.docs]
        else:
            docs = [self.docs[key] for key in sorted(self.docs) if ids["$gte"] <= key <= ids["$lte"]]
        return _collection(docs).find(query)

    async def update_one(self, query, change, upsert=False):
        key = query["_id"]
        if key == BUDGET:
            row = self.docs.setdefault(key, {})
            if upsert and row.get("next_ms", 0) > query["next_ms"]["$lte"]:
                raise DuplicateKeyError("lease held")
            if not upsert:
                assert row["owner"] == query["owner"]
            row.update(change["$set"])
            return
        assert upsert and key.startswith(history.SOURCE)
        doc = self.docs.setdefault(key, dict(change["$setOnInsert"], _id=key, version=0, rows=[]))
        if doc["version"] != query["version"]:
            raise DuplicateKeyError("newer prefix")
        doc["version"] += change["$inc"]["version"]
        doc["rows"].extend(deepcopy(change["$push"]["rows"]["$each"]))


class Database(dict):
    def __init__(self):
        super().__init__({BOOKS: Table(), CAPTURES: Table()})
        self.candles_1m = _collection([])
        self.options_1m = _collection([])
        self.ticks = SimpleNamespace(find_one=AsyncMock(return_value=None))
        self.astra_directional_manifest = SimpleNamespace(find_one=AsyncMock(return_value=None))


@pytest.fixture
def active(monkeypatch):
    for flag in (SHARED_FLAG, "ALPHAFORGE_ASTRA_LIVE_VIEW", "ALPHAFORGE_ASTRA_CHART_WATCH",
                 "ALPHAFORGE_ASTRA_TICK_WATCH", "ALPHAFORGE_ASTRA_LOCAL_WS", "ALPHAFORGE_ASTRA_MARKET_INPUTS"):
        monkeypatch.setenv(flag, "1")
    monkeypatch.delenv("ALPHAFORGE_ASTRA_PREOPEN_STUDY", raising=False)
    monkeypatch.setattr(recovery.daily_sources, "connection", AsyncMock(return_value="SESSION_PRESENT"))
    monkeypatch.setattr(upstox_client, "market_read_pressure", lambda: (False, False))
    monkeypatch.setattr(upstox_client, "_authenticated_get", AsyncMock(side_effect=AssertionError))


def _prices(bar):
    return {k: bar[k] / 100 for k in ("open", "high", "low", "close")}


def _payload(series, minute):
    rows = []
    for bar in series[:minute - OPEN]:
        when = datetime.fromtimestamp((bar["end_ms"] - MINUTE) / 1000, IST)
        rows.append([when.isoformat(), *_prices(bar).values(), bar["volume"], 0])
    return dict(status="success", data=dict(candles=rows[::-1]))


class Tape:
    def __init__(self, s, monkeypatch, *, late=True):
        self.s, self.db = s, Database()
        self.clock = Clock(s.at(615) + 20_000)
        source = _frame("S1", s, s.day, "CE", 625)
        self.bars = source["bars"]
        self.future = source["future"]["contract_key"]
        terms = [dict({k: v for k, v in t.items() if not k.startswith("delta")}, strike_paise=100*t["strike"])
                 for t in source["terms"]]
        self.book = dict(symbol=s.symbol, session=s.day, expiry=s.day, terms=terms, future=source["future"],
                         known_ms=s.at(614 if late else OPEN), _id=f"market-v1:{s.symbol}:{s.day}")
        self.db[BOOKS].docs[self.book["_id"]] = self.book
        self.tokens = {t["instrument_key"]: t["contract_key"] for t in terms}
        self.tokens.update({s.index_key: s.index_key, source["future"]["instrument_key"]: self.future})
        monkeypatch.setattr(recovery, "anchor", AsyncMock(return_value=source["prior_close"]))
        for i, term in enumerate(terms[:2]):
            rows = self.bars[term["contract_key"]]
            _paint(rows, 615, (10600, 9900)[i])
            _paint(rows, 620, (11000, 9800)[i])
        _paint(self.bars[self.future], 620, source["prior_close"] + 300)
        self.reader = AsyncMock(side_effect=self.read)

    async def read(self, token):
        await self.clock.sleep(.1)
        return _payload(self.bars[self.tokens[token]], (self.clock() - self.s.at(0)) // MINUTE)

    async def recover(self, attempts=None):
        return await recovery.recover(self.db, self.s, attempts if attempts is not None else {},
                                      clock=self.clock, sleep=self.clock.sleep, reader=self.reader)

    async def live(self, start, stop):
        for minute in range(start, stop + 1):
            end = self.s.at(minute)
            quotes = []
            for token, key in self.tokens.items():
                bar = self.bars[key][minute - OPEN - 1]
                prev = dict(ts=end - MINUTE, volume=bar["volume"], **_prices(bar))
                quotes.append(dict(instrument_token=token, prev_ohlc=prev))
            item = dict(s=self.s, expiry=self.s.day, master_ms=self.book["known_ms"],
                        keep=set(), tokens=self.tokens)
            await market_inputs._save(self.db, item, quotes, minute, end + 3000, end + 3500)

    def cut(self, minute, *, local=True):
        cut = MarketCut(self.db, self.s, minute, self.book)
        if local:
            delta = {
                term["contract_key"]: dict(
                    contract_key=term["contract_key"], value=.55 if term["side"] == "CE" else -.55,
                    timestamp_source=local_fields.MODE, field="delta", feed_continuous=True,
                    connection="fresh", stream_connected_ms=cut.end - MINUTE, first_ms=cut.end - 300,
                    seen_ms=cut.end - 100, frame_ms=cut.end - 150, changed_ms=None,
                ) for term in self.book["terms"]
            }
            cut.local = dict(current=dict(delta=delta), prior={})
        return cut


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_cold_start_real_receipts_new_local_signal_and_offline_replay(active, monkeypatch, s):
    t = Tape(s, monkeypatch)
    assert await t.recover()
    assert t.reader.await_count == len(t.tokens) == 12
    assert t.db[CAPTURES].docs[BUDGET]["owner"] is None
    assert set(t.db) == {BOOKS, CAPTURES}
    assert not await t.recover()  # other process loses the same-minute claim
    assert t.reader.await_count == 12
    assert not await history.warm(t.cut(615), [s.index_key])  # download occurred after the cut
    await t.live(616, 620)
    cut = t.cut(620)
    frames = await directional_data.frames(cut, {})
    frame = frames["S1"]
    assert isinstance(frame, dict), frames
    assert frames["S2"] == "MISSING_PREOPEN_CONTEXT"
    assert frames["S6"] == "MISSING_DATED_BASKET"
    assert frame["recovery"] == dict(source=history.SOURCE, late_master=True, minutes=12 * (615 - OPEN),
                                     received_ms=t.clock())
    spot = frame["bars"][s.index_key]
    assert spot[0]["received_ms"] == s.at(615) + 20_100 and spot[0]["end_ms"] == s.at(OPEN + 1)
    assert spot[-1]["received_ms"] == s.at(620) + 3500 and "history_request_ms" not in spot[-1]
    strict = await directional_data.frames(t.cut(620, local=False), {})
    assert strict["S1"] == "UNPROVEN_MASTER"
    assert "candidate" not in directional.evaluate("S1", s, 620, s.day, frame, {})
    packet = dict(minute=620, expiry=s.day, decision_ms=s.at(620) + 21_000, mode=local_fields.MODE,
                  view_version=live_view.VERSION,
                  inputs=dict(S1=frame, S2=frames["S2"], S4="WINDOW_BLOCKED"))
    state, receipt = observer.reduce(s, {}, packet, local=True)
    assert receipt["signals"][0]["side"] == "CE", receipt
    assert receipt["signals"][0]["decision_ms"] == packet["decision_ms"]
    details = receipt["view_events"][0]["details"]
    assert details["recovered_history"] is True and details["recovery"] == frame["recovery"]
    key, blocks = observation_store._pack(packet)
    monkeypatch.delenv("ALPHAFORGE_ASTRA_TICK_WATCH")
    assert observer.reduce(s, {}, observation_store._unpack(key, blocks), local=True) == (state, receipt)
    assert not await history.warm(t.cut(620), [s.index_key])


@pytest.mark.asyncio
async def test_midday_restart_preserves_earlier_receipts_and_adds_only_missing_minutes(active, monkeypatch):
    t = Tape(NIFTY, monkeypatch, late=False)
    await t.live(OPEN + 1, 610)
    assert await t.recover()
    await t.live(616, 620)
    first = await t.cut(620).spot_bars()
    assert sum("history_request_ms" in r for r in first) == 5
    assert first[0]["received_ms"] == NIFTY.at(OPEN + 1) + 3500
    t.clock.now = NIFTY.at(620) + 20_000
    assert await t.recover() and t.reader.await_count == 12  # complete cached inputs
    t.clock.now = NIFTY.at(622) + 20_000
    assert await t.recover() and t.reader.await_count == 24
    await t.live(623, 625)
    second = await t.cut(625).spot_bars()
    assert first == second[:620-OPEN]
    assert sum("history_request_ms" in r for r in second) == 7
    assert await t.cut(620).spot_bars() == first
    with pytest.raises(MissingEvidence, match="INCOMPLETE_SPOT_PREFIX"):
        await t.cut(625, local=False).spot_bars()


@pytest.mark.asyncio
async def test_too_early_late_offline_or_cooldown_do_not_request_history(active, monkeypatch):
    t = Tape(SENSEX, monkeypatch)
    for offset in (SENSEX.at(558) + 20_000, SENSEX.at(615) + 100, SENSEX.at(615) + recovery.LAST_MS,
                   SENSEX.at(recovery.STOP) + 20_000):
        t.clock.now = offset
        await t.recover()
    assert not t.db[CAPTURES].docs
    t.clock.now = SENSEX.at(615) + 20_000
    recovery.daily_sources.connection.return_value = "AUTH_REQUIRED"
    assert not await t.recover()
    recovery.daily_sources.connection.return_value = "SESSION_PRESENT"
    monkeypatch.setattr(upstox_client, "market_read_pressure", lambda: (False, True))
    t.clock.now += MINUTE
    assert not await t.recover()
    t.reader.assert_not_awaited()


@pytest.mark.asyncio
async def test_healthy_restart_uses_saved_minutes_without_auth_or_get(active, monkeypatch):
    t = Tape(NIFTY, monkeypatch, late=False)
    await t.live(OPEN + 1, 615)
    assert await t.recover()
    recovery.daily_sources.connection.assert_not_awaited()
    t.reader.assert_not_awaited()
    frame = (await directional_data.frames(t.cut(615), {}))["S1"]
    assert "recovery" not in frame


@pytest.mark.parametrize("damage", ["wrong_day", "incomplete", "duplicate", "token", "expiry", "volume",
                                     "sub_minute", "revised", "future", "valid_current"])
def test_validate_only_final_same_session_contract_minutes(active, monkeypatch, damage):
    t = Tape(NIFTY, monkeypatch)
    cut = t.cut(615)
    term = t.book["terms"][0]
    key = term["contract_key"]
    identity = recovery._identity(term["instrument_key"], key, expiry=NIFTY.day)
    rows = t.bars[key]
    raw = _payload(rows, 615)
    candles = raw["data"]["candles"]
    if damage == "wrong_day":
        candles[0][0] = candles[0][0].replace(NIFTY.day, "2026-12-21")
    elif damage == "incomplete":
        candles.pop(0)
    elif damage == "duplicate":
        candles.append(candles[0])
    elif damage == "token":
        raw["data"]["instrument_key"] = NIFTY.index_key
    elif damage == "expiry":
        raw["expiry"] = SENSEX.day
    elif damage == "volume":
        candles[0][5] = 0
    elif damage == "sub_minute":
        candles[0][0] = candles[0][0].replace("+05:30", ".0000001+05:30")
    elif damage == "revised":
        candles[-1][5] += 1
    elif damage in ("future", "valid_current"):
        candles.insert(0, _payload(rows, 617 if damage == "future" else 616)["data"]["candles"][0])
    args = (cut, key, identity, raw, {rows[0]["end_ms"]: rows[0]}, t.clock(), t.clock() + 100)
    if damage == "valid_current":
        result = recovery._parse(*args)
        assert len(result) == 615 - OPEN - 1 and result[-1]["end_ms"] == cut.end
    else:
        with pytest.raises(MissingEvidence):
            recovery._parse(*args)


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
def test_local_recovery_keeps_original_future_volume_only(active, monkeypatch, s):
    monkeypatch.setenv(recovery.future_windows.FLAG, "1")
    t = Tape(s, monkeypatch, late=False)
    cut, key = t.cut(615), t.future
    rows = t.bars[key]
    original = dict(rows[0], volume=240)
    live = {original["end_ms"]: deepcopy(original)}
    raw = _payload(rows, 615)
    raw["data"]["candles"][-1][5] = 360
    args = (key, recovery._identity(t.book["future"]["instrument_key"], key), raw,
            live, t.clock(), t.clock() + 100)
    repaired = recovery._parse(cut, *args)
    assert len(repaired) == 615 - OPEN - 1
    assert not any(row["end_ms"] in live for row in repaired)
    assert live == {original["end_ms"]: original}
    assert all(row["received_ms"] > cut.end for row in repaired)
    with pytest.raises(MissingEvidence, match="CONFLICTING_RECOVERY_BAR"):
        recovery._parse(t.cut(615, local=False), *args)
    raw["data"]["candles"][-1][2] += 1
    with pytest.raises(MissingEvidence, match="CONFLICTING_RECOVERY_BAR"):
        recovery._parse(cut, *args)


@pytest.mark.asyncio
async def test_s4_requires_actual_filter_vix_and_timely_last_minutes(active):
    s = NIFTY
    tape = expiry_frames(s, "S4")
    cut = expiry_cut(s, expiry.START, tape[expiry.START])
    cut.local = {"expiry": {}}
    first = cut.spot_bars.return_value[0]
    first.update(history_request_ms=s.at(615) + 20_000, received_ms=s.at(615) + 20_100)
    frames = await expiry_data.frames(cut, {})
    frame = frames["S4"]
    assert frame["recovery"]["minutes"] == 1
    state = expiry.evaluate("S4", s, expiry.START, s.day, frame, {}, local=True)
    assert state["reason"] == "PAIR_PINNED"
    assert expiry.evaluate("S4", s, expiry.START, s.day, frame, {})["reason"] == "INVALID_RECOVERY_SCOPE"
    nxt = expiry_cut(s, expiry.START + 1, tape[expiry.START + 1])
    nxt.local = {"expiry": {}}
    after = (await expiry_data.frames(nxt, {"S4": state}))["S4"]
    assert after["recovery"] == frame["recovery"]
    cut.db.ticks.rows = [r for r in cut.db.ticks.rows if r["ingest_ts"] != s.at(expiry.FILTER)]
    assert (await expiry_data.frames(cut, {}))["S4"] == "STALE_VIX"
    first.update(history_request_ms=s.at(expiry.FILTER), received_ms=s.at(expiry.FILTER) + 1)
    assert (await expiry_data.frames(cut, {}))["S4"] == "INVALID_RECOVERY_CLOCK"
    assert (await expiry_data.frames(expiry_cut(s, expiry.START + 1, tape[expiry.START + 1]), {}))[
        "S4"] == "EXPIRY_SEQUENCE_GAP"


@pytest.mark.asyncio
async def test_enabled_recovery_uses_single_authenticated_intraday_get_and_shared_cooldown(active, monkeypatch):
    t = Tape(NIFTY, monkeypatch)
    monkeypatch.setattr(upstox_client, "_base_url", lambda: "https://market.invalid")
    transport = AsyncMock(side_effect=upstox_client.MarketRateLimit("78"))
    monkeypatch.setattr(upstox_client, "_authenticated_get", transport)
    assert not await recovery.recover(t.db, t.s, {}, clock=t.clock, sleep=t.clock.sleep)
    transport.assert_awaited_once_with(
        "https://market.invalid/v3/historical-candle/intraday/NSE_INDEX%7CNifty%2050/minutes/1",
        retry_429=False,
    )
    budget = t.db[CAPTURES].docs[BUDGET]
    assert budget["limited"] is True and budget["next_ms"] == t.clock() + 78_000
    t.clock.now += MINUTE
    assert not await t.recover()
    t.reader.assert_not_awaited()


@pytest.mark.asyncio
async def test_pinned_cash_members_recovered_without_choosing_a_late_basket(active, monkeypatch):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_PREOPEN_STUDY", "1")
    s = SENSEX
    t = Tape(s, monkeypatch, late=False)
    members = [f"NSE_EQ|INE12345678{i}" for i in range(5)]
    basket = dict(symbol=s.symbol, session=s.day, variant="daily_cash_v1", keys=members, known_ms=s.at(OPEN))
    t.db.astra_directional_manifest.find_one.return_value = {"basket": basket}
    for k in members:
        t.tokens[k] = k
        t.bars[k] = [dict(row, key=k) for row in t.bars[t.future]]
    assert await t.recover()
    assert t.reader.await_count == recovery.MAX_KEYS
    await t.live(616, 620)
    cut = t.cut(620)
    cut.context["basket"] = basket
    frames = await directional_data.frames(cut, {})
    assert set(members) <= frames["S6"]["bars"].keys()
    assert frames["S6"]["recovery"]["minutes"] == 17 * (615 - OPEN)
    assert frames["S1"]["recovery"]["minutes"] == 12 * (615 - OPEN)
    basket["known_ms"] += 1
    scope, _, _ = await recovery._scope(cut, t.book, t.clock())
    assert not set(members) & scope.keys()


@pytest.mark.asyncio
async def test_missing_live_delta_or_newest_bar_cannot_be_replaced_by_history(active, monkeypatch):
    t = Tape(NIFTY, monkeypatch)
    await t.recover()
    await t.live(616, 619)
    cut = t.cut(620)
    assert (await directional_data.frames(cut, {}))["S1"] == "MISSING_FUTURES_PREFIX"
    await t.live(620, 620)
    cut = t.cut(620)
    cut.local["current"].clear()
    assert (await directional_data.frames(cut, {}))["S1"] == "MISSING_LOCAL_DELTA"
    frame = (await directional_data.frames(t.cut(620), {}))["S1"]
    first = frame["bars"][NIFTY.index_key][0]
    first["received_ms"] = cut.end
    assert directional.evaluate("S1", NIFTY, 620, NIFTY.day, frame, {}, local=True)[
        "reason"] == "INVALID_RECOVERY_CLOCK"


@pytest.mark.asyncio
async def test_preopen_process_stays_idle_and_laptop_wake_recovers_once_per_index(active, monkeypatch):
    timeline = [NIFTY.at(OPEN) - 1000, NIFTY.at(OPEN) + 9000]
    timeline.extend(range(NIFTY.at(OPEN) + 19_000, NIFTY.at(561), 10_000))
    timeline.extend([NIFTY.at(615) + 21_000, NIFTY.at(615) + 31_000, NIFTY.at(615) + 41_000])
    index = 0

    async def advance(seconds):
        nonlocal index
        assert seconds == 10
        index += 1

    called = []

    async def attempt(db, session, attempts):
        called.append((session.symbol, timeline[index]))
        return True

    monkeypatch.setattr(recovery, "recover", attempt)
    monkeypatch.setattr(history, "enabled", lambda: index < len(timeline))
    monkeypatch.setattr(recovery, "now_ms", lambda: timeline[index])
    monkeypatch.setattr(recovery.asyncio, "sleep", advance)
    await recovery.run(Database())
    assert sorted(called) == [("NIFTY", NIFTY.at(615) + 21_000), ("SENSEX", NIFTY.at(615) + 21_000)]


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["healthy", "late_login", "missing_batches", "stale_feed", "offline"])
async def test_process_running_since_preopen_recovers_only_after_interruption(active, monkeypatch, fault):
    s, db = NIFTY, Database()
    clock = Clock(s.at(OPEN) - 10_000)
    for minute in range(OPEN + 1, 567):
        for symbol in ("NIFTY", "SENSEX"):
            if symbol == "NIFTY" and (
                fault == "late_login" and minute < 561 or fault == "missing_batches" and minute in (562, 563)
            ):
                continue
            key = market_inputs._key(type(s)(symbol, s.day), minute)
            await db[BOOKS].insert_one({"_id": key})

    def status():
        interrupted = s.at(562) <= clock() < s.at(564)
        return dict(connected=not (interrupted and fault == "offline"), mode="full",
                    last_tick_age_s=95 if interrupted and fault == "stale_feed" else .2)

    called = []

    async def attempt(db, session, attempts):
        called.append((session.symbol, (clock() - s.at(0)) // MINUTE))
        return True

    monkeypatch.setattr(recovery, "recover", attempt)
    monkeypatch.setattr(history, "enabled", lambda: clock() < s.at(567))
    monkeypatch.setattr(recovery, "now_ms", clock)
    monkeypatch.setattr(recovery.asyncio, "sleep", clock.sleep)
    await recovery.run(db, SimpleNamespace(status=status))
    if fault == "healthy":
        assert not called
    elif fault in ("offline", "stale_feed"):
        assert sorted(called) == [("NIFTY", 564), ("SENSEX", 564)]
    else:
        assert called == [("NIFTY", 561 if fault == "late_login" else 564)]
    recovery.daily_sources.connection.assert_not_awaited()
    upstox_client._authenticated_get.assert_not_awaited()
