"""Offline forward book and causal paper fill tests."""
import asyncio
from datetime import datetime
from types import SimpleNamespace

from app.chart_data import IST
from app.premium_forward import Forward, apply_frames, candidate, chop_test, decision_coverage, quote_health, quote_step
from scripts.research.premium_forward_audit import check_fill
from scripts.research.premium_sideways import outside_opening_range

START = int(datetime(2026, 12, 7, 9, 15, tzinfo=IST).timestamp())
DECISION = (START + 170*60)*1000
ENTRY = DECISION + 60000
CONTRACT = dict(kind="option", instrument_key="NSE_FO|42", underlying_key="NSE_INDEX|Nifty 50",
                option_type="CE", expiry="2026-12-08", strike=25000, lot_size=65)


def pending():
    p = dict(contract=CONTRACT, decision_ms=DECISION, entry=105, stop=90, target2=130)
    return candidate("2026-12-07", "NIFTY", "flow", p, DECISION+28000, START)


def quote(t, bid=100, ask=101):
    return dict(received_ms=t, quote_ms=t-2, bid=bid, ask=ask, bid_qty=65, ask_qty=65)


def test_first_stream_ask_wins_even_when_cheaper_quote_follows():
    row = dict(pending(), last_ms=ENTRY+3000, limit=122.2)
    first = dict(quote(ENTRY+3850, 123, 123.4), quote_ms=ENTRY+331)
    second = dict(quote(ENTRY+3987, 121, 121.05), quote_ms=ENTRY+431)
    assert quote_step(row, second, ENTRY+4100)["state"] == "open"
    change = apply_frames(row, [first, second], ENTRY+4100)
    assert change["state"] == "missed" and change["ended_ms"] == first["received_ms"]
    for reason in ("stream_overflow", "recording_gap", "ambiguous_receipt"):
        assert apply_frames(row, [first, second], ENTRY+4100, loss_reason=reason)["reason"] == reason
    assert apply_frames(row, [], ENTRY+8001)["reason"] == "quote_gap"


def test_stream_handles_invalidated_wait_and_same_batch_exit():
    row = dict(pending(), last_ms=ENTRY-200)
    wait = dict(quote(ENTRY+5, 89, 90), quote_ms=ENTRY-5)
    enter, stop = quote(ENTRY+30), quote(ENTRY+70, 89, 90)
    assert apply_frames(row, [wait, enter], ENTRY+100)["reason"] == "invalidated"
    change = apply_frames(row, [enter, stop, quote(ENTRY+90)], ENTRY+100)
    assert change["state"] == "closed" and change["buy"] == 101 and change["sell"] == 89
    assert change["bought_ms"] == ENTRY+30 and change["ended_ms"] == ENTRY+70


def test_active_feeds_share_first_eligible_frame_and_release(monkeypatch):
    key = CONTRACT["instrument_key"]
    rows = [dict(pending(), last_ms=ENTRY+3000, limit=572.5, stop=516.25, target2=685, _id=a)
            for a in ("flow", "flow_chop")]
    writes, changes = [], {}

    class Manager:
        def subscribe(self, *, max_queue, instrument_keys):
            assert instrument_keys == [key]
            self.q = asyncio.Queue(maxsize=max_queue)
            self.q.dropped_count = 0
            for frame, receipt, ask in [(430, 4074, 570.5), (531, 4087, 570.85), (1529, 5050, 571.6)]:
                self.q.put_nowait(dict(instrument_key=key, received_ts=ENTRY+frame, ingest_ts=ENTRY+receipt,
                                      best_bid_price=569, best_ask_price=ask, best_bid_quantity=100, best_ask_quantity=100))
            return self.q
        def unsubscribe(self, q):
            assert q is self.q and q.empty()
            self.q = None
        async def acquire_quote_batch(self, keys):
            return "active"

    async def read(length):
        return rows
    async def store(w, ordered):
        writes.extend(w)
    async def update(where, action):
        changes[where["_id"]] = action["$set"]
    manager = Manager()
    db = SimpleNamespace(premium_forward_trades=SimpleNamespace(
        find=lambda _: SimpleNamespace(to_list=read), update_one=update),
        premium_forward_quotes=SimpleNamespace(bulk_write=store))
    lab = Forward(db, manager)
    monkeypatch.setattr("app.premium_forward.time.time", lambda: (ENTRY+5100)/1000)
    assert asyncio.run(lab.monitor("2026-12-07")) == (1, 1)
    assert len(writes) == 3 and len(changes) == 2
    for change in changes.values():
        assert change["state"] == "open" and change["buy"] == 570.5
        assert change["bought_ms"] == ENTRY+4074 and change["last_ms"] == ENTRY+5050
    lab.sync_feeds(set())
    assert not lab.active_feeds and manager.q is None


def test_actual_stream_fanout_fails_closed_on_overflow_or_failed_storage(monkeypatch):
    from app.upstox_stream import UpstoxMarketStreamManager
    key = CONTRACT["instrument_key"]
    row = dict(pending(), last_ms=ENTRY-50)
    frame = dict(instrument_key=key, received_ts=ENTRY+1, ingest_ts=ENTRY+10,
                 best_bid_price=99, best_ask_price=100, best_bid_quantity=65, best_ask_quantity=65)
    changes = []
    async def read(length):
        return [row]
    async def save(w, ordered):
        return None
    async def failed(w, ordered):
        raise RuntimeError("simulated write interruption")
    async def update(where, action):
        changes.append(action["$set"])
    manager = UpstoxMarketStreamManager()
    db = SimpleNamespace(premium_forward_trades=SimpleNamespace(
        find=lambda _: SimpleNamespace(to_list=read), update_one=update),
        premium_forward_quotes=SimpleNamespace(bulk_write=save))
    lab = Forward(db, manager)
    lab.keys = {key}
    monkeypatch.setattr("app.premium_forward.time.time", lambda: (ENTRY+500)/1000)
    async def replay():
        lab.sync_feeds({key})
        manager._broadcast([dict(frame, instrument_key="unrelated")])
        assert lab.active_feeds[key].empty()
        manager._broadcast([frame]*257)
        await lab.monitor("2026-12-07")
        assert changes.pop()["reason"] == "stream_overflow"
        lab.sync_feeds(set())
        lab.sync_feeds({key})
        manager._broadcast([frame, dict(frame, best_ask_price=106)])
        await lab.monitor("2026-12-07")
        assert changes.pop()["reason"] == "ambiguous_receipt"
        db.premium_forward_quotes.bulk_write = failed
        manager._broadcast([dict(frame, best_ask_price=106)])
        try:
            await lab.monitor("2026-12-07")
        except RuntimeError:
            pass
        else:
            raise AssertionError("A failed write must not advance the simulated trade")
        db.premium_forward_quotes.bulk_write = save
        manager._broadcast([dict(frame, ingest_ts=ENTRY+300)])
        await lab.monitor("2026-12-07")
        outcome = changes.pop()
        assert outcome["reason"] == "recording_gap" and "buy" not in outcome
        lab.sync_feeds(set())
        assert not manager._tick_subscribers
    asyncio.run(replay())


def test_three_independent_ids_and_gap_never_creates_a_fill():
    r = pending()
    assert quote_step(r, None, r["last_ms"]+5001)["state"] == "unknown"
    assert not quote_step(r, quote(r["last_ms"]), r["last_ms"]+1)
    ids = {candidate("2026-12-07", "NIFTY", a, r["plan"], DECISION+29000, START)["_id"]
           for a in ("flow", "flow_chop", "original")}
    assert len(ids) == 3


def test_executable_size_wait_stop_and_fees():
    r = dict(pending(), last_ms=ENTRY-1000)
    assert quote_step(r, quote(ENTRY+1), ENTRY+1) == {"last_ms": ENTRY+1}
    q = quote(ENTRY+5)
    assert quote_step(r, dict(q, ask_qty=64), ENTRY+5)["state"] == "unknown"
    assert quote_step(r, dict(q, ask=106), ENTRY+5)["state"] == "missed"
    assert quote_step(r, quote(ENTRY-100, 87, 88), ENTRY-100)["reason"] == "invalidated"
    r.update(quote_step(r, q, ENTRY+5))
    assert r["buy"] == 101
    exit_row = quote_step(r, quote(ENTRY+1500, 88, 89), ENTRY+1500)
    assert exit_row["sell"] == 88 and exit_row["net"] < (88-101)*65
    assert exit_row["reason"] == "stop"
    assert not quote_step(dict(r, **exit_row), q, ENTRY+2000)


def test_flat_and_whipsaw_blocked_on_closed_prefix():
    def gate(prices, side="CE"):
        return chop_test([dict(close=x) for x in prices], side)["allow"]
    assert gate(range(100, 121)) and gate(range(121, 100, -1), "PE")
    assert not gate([100]*21) and not gate([100, 101]*11)
    assert not gate(range(100, 120)) and not gate(range(121, 100, -1))


def test_quote_capture_is_dated_and_rejects_stale_ticks(monkeypatch):
    class Manager:
        async def acquire_quote_batch(self, keys):
            assert keys == [CONTRACT["instrument_key"]]
            return "test"
        def latest_tick_for(self, key):
            return dict(instrument_key=key, received_ts=DECISION-50, ingest_ts=DECISION,
                        best_bid_price=100, best_ask_price=101, best_bid_quantity=100, best_ask_quantity=100)
    calls = []
    async def save(writes, ordered):
        calls.extend(writes)
    async def empty(length):
        return []
    db = SimpleNamespace(premium_forward_trades=SimpleNamespace(
        find=lambda _: SimpleNamespace(to_list=empty)), premium_forward_quotes=SimpleNamespace(bulk_write=save))
    lab = Forward(db, Manager())
    lab.near["NIFTY"] = {CONTRACT["instrument_key"]: CONTRACT}
    monkeypatch.setattr("app.premium_forward.time.time", lambda: DECISION/1000)
    assert asyncio.run(lab.monitor("2026-12-07")) == (1, 1)
    assert len(calls) == 1 and CONTRACT["expiry"] in calls[0]._filter["_id"]
    monkeypatch.setattr("app.premium_forward.time.time", lambda: DECISION/1000+6)
    assert asyncio.run(lab.monitor("2026-12-07")) == (1, 0)
    assert len(calls) == 1


def test_restart_reuses_first_decision_even_after_candle_repair(monkeypatch):
    mins, trades = {}, {}
    class Minutes:
        async def find_one(self, index):
            return mins.get(index["_id"])

        async def find_one_and_update(self, index, update, **kwargs):
            return mins.setdefault(index["_id"], update["$setOnInsert"])

    class Trades:
        async def update_one(self, query, update, upsert):
            trades.setdefault(query["_id"], update["$setOnInsert"])

    db = SimpleNamespace(premium_forward_minutes=Minutes(), premium_forward_trades=Trades())
    lab = Forward(db, None)
    calls = []
    async def decide(day, symbol, start, count):
        calls.append(count)
        return dict(phase="decision", candidates=[pending()] if count == 170 else [])
    monkeypatch.setattr(lab, "decide", decide)
    async def read():
        for count in (169, 170, 169, 170):
            await lab.record("2026-12-07", "NIFTY", START, count)
    asyncio.run(read())
    assert calls == [169, 170] and len(mins) == 2 and len(trades) == 1


def test_comparator_keeps_first_observed_strike(monkeypatch):
    class Refs:
        row = None
        async def find_one(self, query):
            return self.row
        async def find_one_and_update(self, index, update, **kwargs):
            self.row = update["$setOnInsert"]
            return self.row
    async def expiry(*_):
        return "2026-12-08"
    monkeypatch.setattr("app.premium_forward._next_expiry", expiry)
    db = SimpleNamespace(premium_forward_refs=Refs())
    spot = [dict(time=START+i*60, open=25000, high=25200, low=24900, close=25012) for i in range(15)]
    def snapshot():
        return asyncio.run(Forward(db, None).baseline_reference("2026-12-07", "NIFTY", spot, START))
    assert snapshot()["strike"] == 25000
    spot[14]["close"] = 25101
    assert snapshot()["strike"] == 25000


def test_bad_clocks_and_insufficient_exit_depth_never_book_a_return():
    r = dict(pending(), last_ms=ENTRY-500)
    assert not quote_step(r, quote(ENTRY+1000), ENTRY+100)
    assert not quote_step(r, dict(quote(ENTRY+25), quote_ms=ENTRY+100), ENTRY+200)
    r.update(quote_step(r, quote(ENTRY+50), ENTRY+100))
    exit_quote = dict(quote(ENTRY+500, bid=88, ask=89), bid_qty=1)
    gap = quote_step(r, exit_quote, ENTRY+520)
    assert gap["state"] == "unknown" and "net" not in gap


def test_frame_clock_controls_wait_and_time_exit_when_receipt_clock_leads():
    row = dict(pending(), last_ms=ENTRY-1200, deadline_ms=ENTRY+12_000)
    def delayed(offset, bid=100):
        return dict(quote(ENTRY+offset, bid, bid+1), quote_ms=ENTRY+offset-3410)
    assert quote_step(row, delayed(2100, 88), ENTRY+2100)["reason"] == "invalidated"
    for offset in (200, 1250, 2400, 3300, 4300):
        row.update(quote_step(row, delayed(offset), ENTRY+offset+50))
    assert row["state"] == "open" and row["bought_ms"] == ENTRY+4300
    for offset in (8100, 12000, 15409):
        row.update(quote_step(row, delayed(offset), ENTRY+offset+50))
        assert row["state"] == "open"
    assert quote_step(row, delayed(15410), ENTRY+15410)["reason"] == "time"
    assert quote_step(dict(pending(), last_ms=ENTRY+1500), delayed(5100), ENTRY+5100)["reason"] == "entry_gap"


def test_coverage_distinguishes_missing_minutes_from_valid_abstention():
    first = (START+21*60)*1000
    leader = {"CE": {"burst": False}}
    rows = [dict(decision_ms=first+60000, error="missing_spot"),
            dict(decision_ms=first+120000, phase="decision", chain_ms=None),
            dict(decision_ms=first+180000, phase="decision", chain_ms=first+170000, leaders=leader)]
    assert decision_coverage("2026-12-07", [], first+59000)["due"] == 0
    result = decision_coverage("2026-12-07", rows, first+211000)
    assert result["due"] == 4 and result["absent"] == 1
    assert result["outcomes"] == dict(absent=1, missing_spot=1, no_fresh_chain=1, no_burst_outside_pullback=1)
    assert result["original_sides_due"] == 0
    slot = dict(decision_ms=DECISION, phase="decision", chain_ms=None,
                original=dict(CE=dict(signal=False), PE="missing_tape"))
    result = decision_coverage("2026-12-07", [slot], DECISION+31000)
    assert result["original_side_checks"] == dict(evaluated=1, missing_tape=1)
    assert decision_coverage("2026-12-12", [], DECISION+7*86400000)["due"] == 0
    assert quote_health([], ENTRY)["check_clock_or_feed"] is None
    assert quote_health([dict(quote_ms=ENTRY, received_ms=ENTRY+3410)], ENTRY+4000)["check_clock_or_feed"]


def test_fill_audit_catches_impossible_wait_price_depth_and_economics():
    row = pending()
    quotes = []
    for offset in range(-31000, 2000, 1000):
        stamp = ENTRY+offset+20
        q = dict(quote(stamp, 88, 89) if offset > 0 else quote(stamp), **CONTRACT, sampled_ms=stamp+10)
        quotes.append(q)
        row.update(quote_step(row, q, q["sampled_ms"]))
    assert row["state"] == "closed" and check_fill(row, quotes) == "verified"
    assert check_fill(dict(row, fees=0), quotes) == "cost_mismatch"
    assert check_fill(row, quotes[7:]) == "unverifiable_gap"
    assert check_fill(row, quotes[:-1]) == "missing_exit"
    assert check_fill(row, [dict(quotes[0], bid=88), *quotes[1:]]) == "crossed_in_wait"
    assert check_fill(row, quotes[:-1]+[dict(quotes[-1], bid_qty=1)]) == "exit_mismatch"
    assert check_fill(row, [dict(quotes[0], expiry="2026-12-15")]) == "identity_mismatch"


def test_range_hypothesis_requires_direction_and_the_latest_close_outside():
    opening = [dict(high=101, low=99, close=100)]*15
    def beyond(values, side):
        return outside_opening_range(opening+[dict(close=v) for v in values], side)
    assert beyond([102, 102, 100, 100, 102], "CE")
    assert not beyond([102, 102, 102, 102, 101], "CE")
    assert not beyond([102, 102, 102, 102, 102], "PE")
    assert beyond([100, 100, 98, 98, 98], "PE")
