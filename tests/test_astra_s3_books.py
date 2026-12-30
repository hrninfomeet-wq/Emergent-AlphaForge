"""Passive S3 book seals. No sockets, real subscriptions or database."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import DuplicateKeyError

from app.option_engine import s3_books as books
from app.option_engine.config import GRACE_MS, MINUTE, SHARED_FLAG, Session
from app.option_engine.market import discard_after
from app.option_engine.terms import MissingEvidence

FLAGS = (SHARED_FLAG, "ALPHAFORGE_ASTRA_LOCAL_WS", "ALPHAFORGE_ASTRA_BOOKS",
         "ALPHAFORGE_ASTRA_MARKET_INPUTS", books.FLAG)
NIFTY = Session("NIFTY", "2026-12-22")
SENSEX = Session("SENSEX", "2026-12-24")


class Fixtures:
    def __init__(self, s, minute):
        self.s, self.minute, self.now = s, minute, s.at(minute)
        self.cutoff = self.now + GRACE_MS
        self.rows, self.documents = [], {}
        self.dropped = self.reconnect = 0
        self.watched = None
        terms = []
        for i in range(10):
            token = f"{s.study.segment}|{100+i}"
            terms.append(dict(instrument_key=token, contract_key=token+"|"+s.day, strike_paise=9800+100*(i//2),
                              tick_paise=5, lot_size=10, side="CE" if i%2==0 else "PE", expiry=s.day))
        self.master = dict(symbol=s.symbol, session=s.day, expiry=s.day, terms=terms, known_ms=s.at(555))
        self.documents[f"market-v1:{s.symbol}:{s.day}"] = self.master
        self.keys = [t["instrument_key"] for t in terms]
        self.candles_1m = SimpleNamespace(find_one=AsyncMock(side_effect=self.anchor))
        self.cut = SimpleNamespace(s=s, expiry=s.day, master_ms=s.at(555), db=self)

    def __getitem__(self, name):
        assert name == books.BOOKS
        return self

    async def find_one(self, query):
        return self.documents.get(query["_id"])

    async def insert_one(self, row):
        if row["_id"] in self.documents:
            raise DuplicateKeyError("duplicate")
        self.documents[row["_id"]] = row

    def anchor(self, query):
        end = query["ts"] + MINUTE
        old = dict(open=100, high=101, low=99, close=100, available_ms=end+100, bar_status="final")
        return {**query, **old, "available_ms":end+11000, "close":101, "bar_history":[old]}

    def quote(self, i, **fields):
        return dict(dict(instrument_key=self.keys[i], stream_connection="socket", source="upstox_ws_v3",
                         initial_snapshot=False, ts=self.cutoff-300, received_ts=self.cutoff-200,
                         ingest_ts=self.cutoff-100, best_bid_price=10, best_ask_price=10.05,
                         best_bid_quantity=10, best_ask_quantity=20), **fields)

    def status(self):
        return dict(session_id="session", reconnect_count=self.reconnect if self.watched else 0,
                    connected=True, mode="full", instrument_keys=self.keys)

    def subscribe(self, *, max_queue, instrument_keys):
        self.watched = instrument_keys
        self.queue = asyncio.Queue(max_queue)
        self.queue.dropped_count = self.dropped
        for row in self.rows:
            self.queue.put_nowait(row)
        return self.queue

    def unsubscribe(self, q):
        assert q is self.queue
        self.queue = None

    async def sleep(self, seconds):
        self.now += round(seconds * 1000)

    async def capture(self):
        return await books.capture(self, self, self.s, self.minute, lambda:self.now, self.sleep)


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    for flag in FLAGS:
        monkeypatch.setenv(flag,"1")
    monkeypatch.setattr(books.expiry_data,"_ticks",AsyncMock(return_value={}))


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("capacity", [6, 18])
async def test_interim_atm_uses_spare_slots_without_evicting_existing_pins(monkeypatch, s, capacity):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_S3_PULLBACK", "1")
    monkeypatch.setattr(books, "MAX_KEYS", capacity)
    env = Fixtures(s, 661)

    def moved(query):
        row = env.anchor(query)
        if query["ts"] == s.at(649):  # 11:05 pin is the original 10:50 close.
            row["bar_history"][0].update(high=102, close=102)
        return row

    env.candles_1m.find_one.side_effect = moved
    assert await env.capture()
    assert env.watched == set(env.keys[2:10 if capacity == 18 else 8])


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY,SENSEX])
@pytest.mark.parametrize("minute", [660,670,810,821])
async def test_passive_original_anchor_and_followup_seals(s,minute):
    env = Fixtures(s,minute)
    env.rows = [env.quote(4),env.quote(5)]
    assert await env.capture() and env.queue is None
    assert env.watched == set(env.keys[2:8])  # original close, not the revised one
    doc = env.documents[books._key(s,env.cutoff)]
    assert doc["astra_discard_after"] == discard_after(s,s.day)
    env.now, env.rows = s.at(minute), []
    assert not await env.capture()  # restart cannot overwrite
    seen = await books.ticks(env.cut,{env.keys[0],env.keys[4],env.keys[5]},env.cutoff)
    books.expiry_data._ticks.assert_awaited_once_with(env.cut,{env.keys[0]},env.cutoff)
    assert set(seen) == set(env.keys[4:6])
    assert all(r["contract_key"] == k+"|"+s.day for k,r in seen.items())
    env.cut.master_ms += 1
    with pytest.raises(MissingEvidence,match="INVALID_S3_BOOK"):
        await books.ticks(env.cut,{env.keys[4]},env.cutoff)


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", ["drop","reconnect","mixed","initial","late","expiry","tie","clock"])
async def test_reject_bad_frame_without_secondary_rescue(issue):
    env = Fixtures(SENSEX,660)
    row = env.quote(4)
    env.rows = [row]
    if issue == "drop":
        env.dropped = 1
    elif issue == "reconnect":
        env.reconnect = 1
    elif issue == "mixed":
        env.rows.append(env.quote(5,stream_connection="other"))
    elif issue == "initial":
        row["initial_snapshot"] = True
    elif issue == "late":
        row["ingest_ts"] = env.cutoff+1
    elif issue == "expiry":
        row["expiry_date"] = "2026-12-31"
    elif issue == "tie":
        env.rows.append(dict(row))
    elif issue == "clock":
        row["ts"] = row["received_ts"] + 1
    assert await env.capture()
    assert await books.ticks(env.cut,{env.keys[4]},env.cutoff) == {}
    books.expiry_data._ticks.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("flag",FLAGS)
async def test_explicit_flags(monkeypatch,flag):
    monkeypatch.delenv(flag)
    env = Fixtures(NIFTY,660)
    assert not await env.capture() and env.watched is None
    await books.run(env,env)


@pytest.mark.asyncio
async def test_wrong_expiry_late_wake_and_s4_window_never_subscribe():
    for m in (659,822,840):
        assert not await Fixtures(NIFTY,m).capture()
    env = Fixtures(NIFTY,660)
    env.now += 5100
    assert not await env.capture()
    env.now -= 5100
    env.master["expiry"] = "2026-12-29"
    assert not await env.capture() and env.watched is None
    await books.ticks(env.cut,{env.keys[0]},env.cutoff)
    books.expiry_data._ticks.assert_awaited_once_with(env.cut,{env.keys[0]},env.cutoff)


@pytest.mark.asyncio
async def test_scheduler_uses_both_indices_without_competing_with_the_main_observer(monkeypatch):
    env = Fixtures(NIFTY,659)
    calls = []

    async def observe(db, stream, s, minute):
        calls.append((s.symbol, minute))
        if s.symbol == "NIFTY":
            raise TimeoutError  # A failed capture must not stop either task.
        if minute == 661:
            monkeypatch.delenv(books.FLAG)

    monkeypatch.setattr(books, "now_ms", lambda: env.now)
    monkeypatch.setattr(books.asyncio, "sleep", env.sleep)
    monkeypatch.setattr(books, "capture", observe)
    await asyncio.wait_for(books.run(env,env),2)
    assert sorted(calls) == [("NIFTY",660),("NIFTY",661),("SENSEX",660),("SENSEX",661)]
