from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import s5_capture as s5

DAY = "2026-12-22"
EXPIRY = "2026-12-29"
KEY = "NSE_FO|1234"
OTHER = "NSE_FO|1235"


def term(key=KEY, side="CE", strike=26000, expiry=EXPIRY, **changes):
    d = dict(instrument_key=key, side=side, strike=strike, expiry_date=expiry,
             lot_size=65, weekly=True, first_seen_at=datetime(2026, 12, 20, tzinfo=timezone.utc))
    d.update(changes)
    return d


def normalized_chain(expiry=EXPIRY):
    return dict(underlying_key=s5.INSTRUMENT_KEYS["NIFTY"], expiry_date=expiry,
                session_date=DAY, strikes=[
                    dict(strike=26000, ce=dict(instrument_key=KEY, ltp=60),
                         pe=dict(instrument_key=OTHER, ltp=69))])


def provider_chain():
    return {"data": [{"underlying_key": s5.INSTRUMENT_KEYS["NIFTY"], "expiry": EXPIRY,
                      "strike_price": 26000, "underlying_spot_price": 26001,
                      "call_options": {"instrument_key": KEY, "market_data": {"ltp": 60}},
                      "put_options": {"instrument_key": OTHER, "market_data": {"ltp": 69}}}]}


def option_payload(t, keys):
    return {"data": {str(i): {"instrument_token": key,
                             "prev_ohlc": dict(ts=t, open=59, close=63, high=64, low=58, volume=13)}
                     for i, key in enumerate(keys)}}


def test_default_off(monkeypatch):
    monkeypatch.delenv(s5.FLAG, raising=False)
    assert not s5.enabled()
    monkeypatch.setenv(s5.FLAG, "1")
    assert not s5.enabled()
    assert not hasattr(s5.Capture, "run")


def test_expiry_is_listed_as_of_not_day_of_week():
    cutoff = s5.at(DAY, s5.PREP_MINUTE)
    x, rows = s5.listed_terms([term(expiry=DAY), term(expiry="2026-12-23", weekly=False),
                              term(expiry="2026-12-24", first_seen_at=cutoff + 1), term()], DAY, cutoff)
    assert x == EXPIRY
    assert [z["instrument_key"] for z in rows] == [KEY]


def test_frozen_universe_requires_exact_identity():
    out, counts, missing = s5.capture_universe(normalized_chain(), [term(), term(OTHER, "PE", 26050)], EXPIRY, DAY)
    assert len(out) == 1
    assert out[0]["contract_id"] == s5.contract_identity_key(KEY, EXPIRY)
    assert counts == {"CE": 1, "PE": 1} and missing == {"CE": 0, "PE": 1}
    assert not s5.capture_universe(normalized_chain(DAY), [term()], EXPIRY, DAY)[0]
    assert not s5.capture_universe(normalized_chain(), [term(), term()], EXPIRY, DAY)[0]


def test_cap_is_bounded_and_count_available_for_audit(monkeypatch):
    monkeypatch.setattr(s5, "MAX_PER_SIDE", 1)
    chain = normalized_chain()
    chain["strikes"].append(dict(strike=26100, ce=dict(instrument_key="NSE_FO|9876", ltp=62)))
    out, counts, missing = s5.capture_universe(chain, [term(), term("NSE_FO|9876", strike=26100)], EXPIRY, DAY)
    assert counts["CE"] == 2 and missing["CE"] == 0
    assert [c["strike"] for c in out] == [26100]


def test_quote_sample_rejects_stale_and_crossed_books():
    slot = s5.at(DAY, s5.OPEN_MINUTE)
    valid = dict(instrument_key=KEY, received_ts=slot, ingest_ts=slot + 5, last_price=51,
                 best_bid_price=50, best_ask_price=52, best_bid_quantity=65, best_ask_quantity=65)
    assert s5.book_sample(valid, KEY, slot, slot + 10)["ask"] == 52
    assert s5.book_sample({**valid, "best_bid_price": 53}, KEY, slot, slot + 10)["reason"] == "missing_or_crossed_book"
    assert s5.book_sample(valid, KEY, slot + 10_000, slot + 10_001)["reason"] == "missing_or_stale_quote_clock"
    assert s5.book_sample({**valid, "initial_snapshot": True}, KEY, slot, slot + 10)["reason"] == "no_observed_quote"


class FakeClock:
    def __init__(self, current):
        self.current = current

    def __call__(self):
        return self.current

    async def sleep(self, seconds):
        self.current += round(seconds * 1000)


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *args):
        return self

    def limit(self, *args):
        return self

    async def to_list(self, length):
        return self.rows[:length]


class Store:
    def __init__(self):
        self.docs = {}
        self.option_contracts = SimpleNamespace(find=lambda *args: Cursor([term(), term(OTHER, "PE")]))
        self.candles_1m = SimpleNamespace(find=lambda *args: Cursor([]))

    def __getitem__(self, key):
        assert key == s5.COLLECTION
        return self

    async def update_one(self, identity, update, *, upsert):
        assert upsert and set(update) == {"$setOnInsert"}
        key = identity["_id"]
        if key in self.docs:
            return SimpleNamespace(upserted_id=None)
        self.docs[key] = update["$setOnInsert"]
        return SimpleNamespace(upserted_id=key)


class Manager:
    def __init__(self, clock):
        self.clock, self.leases, self.released = clock, [], []

    async def acquire_quote_batch(self, keys):
        self.leases.append(set(keys))
        return "capture-lease"

    async def release_quote_batch(self, lease):
        self.released.append(lease)

    def latest_tick_for(self, key):
        return dict(instrument_key=key, received_ts=self.clock(), ingest_ts=self.clock(),
                    last_price=60, best_bid_price=59, best_ask_price=61, best_bid_quantity=65,
                    best_ask_quantity=65)


@pytest.mark.asyncio
async def test_entrypoint_records_only_capture_documents_and_releases_lease(monkeypatch):
    monkeypatch.setattr(s5, "END_MINUTE", s5.OPEN_MINUTE + 2)
    clock = FakeClock(s5.at(DAY, s5.PREP_MINUTE))
    db, manager = Store(), Manager(clock)
    async def chain(expiry):
        assert expiry == EXPIRY
        return provider_chain()

    async def ohlc(keys):
        return option_payload(s5.at(DAY, s5.OPEN_MINUTE) - s5.MINUTE, keys)

    cap = s5.Capture(db, manager, clock=clock, sleep=clock.sleep, fetch_chain=chain, fetch_ohlc=ohlc)
    await cap.record_session(DAY)
    opening = db.docs[cap.identity(DAY, "opening")]
    assert opening["option_bars_known_by_side"] == {"CE": 1, "PE": 1}
    assert opening["spot_bars_known"] == 0 and opening["quote_lease_ok"]
    sample = db.docs[cap.identity(DAY, f"sample:{s5.at(DAY, s5.OPEN_MINUTE)}")]
    assert len(sample["quotes"]) == 2 and sample["vix"]["last_price"] == 60
    assert db.docs[cap.identity(DAY, "end")]["sample_slots"] == 3
    assert manager.leases == [{KEY, OTHER}] and manager.released == ["capture-lease"]
    clock.current = s5.at(DAY, s5.PREP_MINUTE)
    await cap.record_session(DAY)
    assert len(manager.leases) == 1  # day claim prevents duplicate provider activity


@pytest.mark.asyncio
async def test_late_worker_never_queries_provider():
    clk = FakeClock(s5.at(DAY, s5.PREP_MINUTE) + 101_000)
    db = Store()
    async def pass_fail(*args):
        pytest.fail("late start must not trigger network requests")

    cap = s5.Capture(db, Manager(clk), clock=clk, sleep=clk.sleep,
                     fetch_chain=pass_fail, fetch_ohlc=pass_fail)
    await cap.record_session(DAY)
    assert db.docs[cap.identity(DAY, "end")]["outcome"] == "process_not_ready_before_opening_bar"


@pytest.mark.asyncio
async def test_opening_late_response_never_becomes_reference():
    opening = s5.at(DAY, s5.OPEN_MINUTE)
    clk = FakeClock(opening)
    async def late(keys):
        clk.current = opening + 10_001
        return option_payload(opening - s5.MINUTE, keys)

    cap = s5.Capture(Store(), Manager(clk), clock=clk, sleep=clk.sleep, fetch_ohlc=late)
    rows, errors = await cap.opening_bars(DAY, [{"instrument_key": KEY, "contract_id": "test"}])
    assert rows[0]["bar"] is None and errors == ["option_ohlc_arrived_late"]


@pytest.mark.asyncio
async def test_first_valid_opening_bar_not_overwritten_and_wrong_bucket_rejected():
    opening = s5.at(DAY, s5.OPEN_MINUTE)
    clk = FakeClock(opening)
    seen = []
    async def ohlc(keys):
        seen.append(set(keys))
        if len(seen) == 1:
            return { "data": {
                **option_payload(opening - s5.MINUTE, [KEY])["data"],
                "other": option_payload(opening, [OTHER])["data"]["0"]}}
        return option_payload(opening - s5.MINUTE, [OTHER])

    cap = s5.Capture(Store(), Manager(clk), clock=clk, sleep=clk.sleep, fetch_ohlc=ohlc)
    rows, errors = await cap.opening_bars(DAY, [
        {"instrument_key": KEY, "contract_id": "CE"},
        {"instrument_key": OTHER, "contract_id": "PE"}])
    assert seen == [{KEY, OTHER}, {OTHER}]
    assert not errors and rows[0]["bar"]["received_ms"] < rows[1]["bar"]["received_ms"]

