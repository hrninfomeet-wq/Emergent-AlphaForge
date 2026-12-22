"""Offline flow study checks. No broker requests or Mongo writes."""
import asyncio
from copy import deepcopy
from datetime import datetime
from functools import partial
from types import SimpleNamespace

import pytest

from app import chart_premium_flow as adapter
from app.chart_data import ChartDataService, IST
from app.premium_chain import ChainBook
from app.premium_flow import evaluate_flow, structure, VERSION
from app.premium_chart import plan
from app.routers import charts

DAY = "2026-12-07"
START = int(datetime(2026, 12, 7, 9, 15, tzinfo=IST).timestamp())
INDEX = dict(kind="index", instrument_key="NSE_INDEX|Nifty 50")
CALL = dict(kind="option", instrument_key="NSE_FO|123", underlying_key=INDEX["instrument_key"],
            expiry="2026-12-08", strike=25000, option_type="CE", lot_size=65)
STAMP = (START + 170 * 60) * 1000


def snapshots():
    out = []
    for n in range(3):
        ts = STAMP - (3-n) * 60000
        leg = dict(instrument_key=CALL["instrument_key"], iv=17, gamma=[.001, .0011, .0014][n],
                   theta=-10, delta=.52, ltp=100 + 3*n, oi=10000 - 50*n,
                   bid_price=99 + 3*n, ask_price=99.1 + 3*n, volume=3500, bid_qty=100, ask_qty=130)
        out.append(dict(ts=ts, captured_at_ms=ts+15000, received_at_ms=ts+16500, spot=25000+n,
                        instrument="NIFTY", underlying_key=CALL["underlying_key"], session_date=DAY,
                        expiry_date=CALL["expiry"], requested_expiry_date=CALL["expiry"],
                        strikes=[dict(strike=25000, ce=leg, pe=dict(oi=3000, prev_oi=1000))]))
    return out


def bar(i, price):
    return dict(time=START + 60*i, open=price, high=price+1, low=price-1, close=price, volume=2000)


def tapes():
    # A trend with a one-minute pullback. Stalled premium on the extension.
    return ([bar(i, 100 + min(24, max(0, i-139))) for i in range(346)],
            [bar(i, 25000 + max(0, i-139) + .1*(i%2)) for i in range(346)])


def sideways_then_trend():
    bars, spot = tapes()
    # The 30-minute move qualifies, but the last 20 minutes alternate around
    # a midpoint until direction resumes after the first decision at 12:05.
    for i in range(140, len(spot)):
        if i <= 149:
            move = 2 * (i-139)
        elif i <= 169:
            move = 20 + (i-149) % 2
        else:
            move = 20 + 2 * (i-169)
        spot[i] = bar(i, 25000 + move)
    return bars, spot


def test_strict_filter_uses_each_decision_prefix_and_allows_a_later_setup():
    bars, spot = sideways_then_trend()
    def run(count, strict):
        return evaluate_flow(bars, spot, START, count, "NIFTY", "CE", 65, "key",
                             expiry=CALL["expiry"], strike=25000, strict_chop=strict)
    assert run(170, False)[1]["decision_ms"] == STAMP
    assert run(170, True) == run(175, True) == ("filtered", None)
    assert run(180, True)[1]["decision_ms"] == STAMP + 10 * 60_000
    assert run(240, True)[1]["decision_ms"] == STAMP + 10 * 60_000
    assert run(240, False)[1]["decision_ms"] == STAMP


@pytest.mark.parametrize("instrument", [INDEX, CALL])
def test_strict_replay_rejects_before_markers_and_series(monkeypatch, instrument):
    bars, spot = sideways_then_trend()
    async def read(*args):
        return spot, ChainBook(snapshots(), "NIFTY", DAY), [], None
    async def archived(*args):
        return CALL, bars
    monkeypatch.setattr(adapter, "saved_option", archived)
    def query(strict):
        return asyncio.run(adapter.flow_frame(None, instrument, "5m", STAMP, clock=lambda: STAMP/1000,
                                              db=object(), source=SimpleNamespace(read=read), strict_chop=strict))
    standard = query(False)
    assert standard["signals"][0]["decision_ms"] == STAMP
    assert bool(standard.get("replay_series")) == (instrument == INDEX)
    filtered = query(True)
    assert filtered["strict_chop"] is True and filtered["status"] == "waiting"
    assert not filtered["signals"] and not filtered.get("replay_series")
    assert "sideways filter" in filtered["reason"]
    assert query(False) == standard


def test_receipt_not_bucket_time_and_selection_is_timestamp_invariant():
    rows = snapshots()
    book = ChainBook(rows, "NIFTY", DAY)
    assert not book.ranked(rows[-1]["received_at_ms"] - 1, "CE")
    winner, = book.ranked(STAMP, "CE")
    assert winner["burst"] and winner["oi_change"] < 0 and winner["opposing_oi_build"]
    assert not book.ranked(STAMP + 60000, "CE")
    future = dict(rows[-1], ts=STAMP, captured_at_ms=STAMP+1, received_at_ms=STAMP+2, strikes=[])
    assert ChainBook(rows+[future], "NIFTY", DAY).ranked(STAMP, "CE") == [winner]
    assert not ChainBook(rows, "SENSEX", DAY).ranked(STAMP, "CE")


@pytest.mark.parametrize("field,value", [("delta", -.5), ("iv", 11), ("theta", -1000),
                                         ("gamma", float("nan")), ("oi", None), ("bid_qty", 0),
                                         ("ask_price", 150), ("instrument_key", "NSE_FO|456")])
def test_reject_bad_or_stale_legs(field, value):
    rows = snapshots()
    rows[-1]["strikes"][0]["ce"][field] = value
    assert not ChainBook(rows, "NIFTY", DAY).ranked(STAMP, "CE")


@pytest.mark.parametrize("field", ["received_at_ms", "captured_at_ms", "requested_expiry_date"])
def test_no_imputed_receipt(field):
    rows = snapshots()
    rows[-1].pop(field)
    assert not ChainBook(rows, "NIFTY", DAY).ranked(STAMP, "CE")


def test_symmetry_and_reclaim_uses_completed_prior_extremes():
    spot = [bar(i, 25000) for i in range(21)]
    spot[0]["low"] = 24995
    spot[19].update(low=24997)
    spot[20].update(open=25000, high=25006, close=25005)
    ctx = structure(spot, 20, "NIFTY", 1, (25050, 24998))
    assert ctx["sweep"] == "PDL" and ctx["breakout"]
    other = [dict(b, high=50000-b["low"], low=50000-b["high"],
                  close=50000-b["close"], open=50000-b["open"]) for b in spot]
    assert structure(other, 20, "NIFTY", -1, (25002, 24950))["sweep"] == "PDH"
    assert structure(spot, 20, "NIFTY", -1) is None


def test_prefix_and_missed_setup_is_retained():
    bars, spot = tapes()
    def call(count, flows=None):
        return evaluate_flow(bars, spot, START, count, "NIFTY", "CE", 65, "key",
                             expiry=CALL["expiry"], strike=25000, flows=flows)
    assert call(169) == ("waiting", None)
    state, pending = call(170)
    assert state == "pending" and pending["id"].startswith(VERSION)
    assert call(170, {}) == ("waiting", None)
    bars[171] = bar(171, 180)
    state, missed = call(172)
    assert state == "missed" and missed["id"] == pending["id"] and missed["exit"] is None
    assert call(170)[1] == pending
    bars[150]["volume"] = 0
    assert call(170) == ("gap", None)


def test_minute_cache_expires_at_close_even_when_response_completed_later():
    async def run():
        clock = [START + 59]
        data = ChartDataService(clock=lambda: clock[0])
        requests = []
        async def history(*_):
            requests.append(clock[0])
            return {"requested_at_ms": clock[0] * 1000}
        data._history = history
        for t in [59, 59.9, 60, 61]:
            clock[0] = START + t
            await data.history(INDEX["instrument_key"])
        assert requests == [START + 59, START + 60]
    asyncio.run(run())


def test_live_journal_pins_wait_and_fill_against_later_corrections(monkeypatch):
    bars, _ = tapes()
    pending = dict(plan(bars, 169, 2., 65), contract=CALL, horizon=12, id="fixed")
    doc = {"_id": "test", "row": pending, "plan": pending, "bars": [], "observed": 0}
    class Journal:
        async def update_one(self, query, update):
            assert doc["observed"] == query["observed"]
            doc.update(deepcopy(update["$set"]))
            return SimpleNamespace(matched_count=1)
    async def tape(*_):
        return CALL, bars[:count[0]]
    monkeypatch.setattr(adapter, "current_tape", tape)
    count = [172]
    def step(n):
        count[0] = n
        return asyncio.run(adapter.advance(SimpleNamespace(premium_flow_receipts=Journal()), None, doc,
                                           START, n, lambda: START + n*60))
    opened = step(172)
    assert opened["status"] == "open"
    bars[170]["low"] = 1
    bars[171]["open"] = 1000
    bars[172]["low"] = 1
    closed = step(173)
    assert closed["entry"] == opened["entry"] and closed["exit_reason"] == "Stop"
    bars[172]["low"] = 123
    assert step(174) == closed


def test_route_requires_complete_terms_and_weekend_does_not_fetch(monkeypatch):
    async def resolve(key):
        return INDEX
    monkeypatch.setattr(charts, "_instrument", resolve)
    now = int(datetime(2026, 12, 12, 12, 0, tzinfo=IST).timestamp()) * 1000
    frame = asyncio.run(adapter.flow_frame(None, INDEX, "1m", now, clock=lambda: now/1000))
    assert frame["status"] == "waiting" and not frame["signals"]
    with monkeypatch.context() as patch:
        patch.setattr(adapter, "flow_frame", partial(adapter.flow_frame, clock=lambda: now/1000))
        strict = asyncio.run(charts.premium_signals(INDEX["instrument_key"], None, None, None, "1m", now, "flow", True))
    assert strict["strict_chop"] is True and not strict["signals"]
    with pytest.raises(charts.HTTPException) as exc:
        asyncio.run(charts.premium_signals(CALL["instrument_key"], CALL["expiry"], 25000, "CE", "1m", None, "pullback", True))
    assert exc.value.status_code == 422
    with pytest.raises(charts.HTTPException) as exc:
        asyncio.run(charts.premium_signals(CALL["instrument_key"], CALL["expiry"], None, "CE", "1m", None, "flow"))
    assert exc.value.status_code == 422
    with pytest.raises(ValueError):
        asyncio.run(adapter.flow_frame(None, INDEX, "1m", now+1, clock=lambda: now/1000))


@pytest.fixture
def receipt_db():
    class Receipts:
        def __init__(self):
            self.data = {}
        def find(self, query):
            keys = query["_id"]["$in"]
            async def to_list(length):
                return [deepcopy(self.data[k]) for k in keys if k in self.data][:length]
            return SimpleNamespace(to_list=to_list)
        async def update_one(self, query, update, upsert=False):
            if upsert:
                self.data.setdefault(query["_id"], dict(_id=query["_id"], **deepcopy(update["$setOnInsert"])))
            else:
                self.data[query["_id"]].update(deepcopy(update["$set"]))
            return SimpleNamespace(matched_count=1)
    return SimpleNamespace(premium_flow_receipts=Receipts())


@pytest.mark.parametrize("strict", [False, True])
def test_index_alert_survives_opening_option_after_decision(monkeypatch, receipt_db, strict):
    bars, spot = tapes()
    class Source:
        async def read(self, *args):
            return spot[:170], ChainBook(snapshots(), "NIFTY", DAY), [], None
    async def current(service, key, start, count, clock, quote):
        return CALL, bars[:count]
    monkeypatch.setattr(adapter, "current_tape", current)
    db = receipt_db
    def query(instrument, seconds, enabled):
        return asyncio.run(adapter.flow_frame(None, instrument, "1m", clock=lambda: STAMP / 1000 + seconds,
                                              db=db, source=Source(), strict_chop=enabled))
    first, = query(INDEX, 3, strict)["signals"]
    assert first["status"] == "pending" and first["observed_ms"] == STAMP + 3000
    assert first["selection"]["received_ms"] <= first["decision_ms"]
    bars[169]["high"] = 1000
    bars[169]["close"] = 1000
    shared, = query(CALL, 125, not strict)["signals"]
    assert shared["status"] == "open" and shared["id"] == first["id"] and shared["limit"] == first["entry"]
    assert len(db.premium_flow_receipts.data) == 1
    other = dict(CALL, expiry="2026-12-15")
    assert not query(other, 126, strict)["signals"]


def test_live_switch_never_leaks_rejected_plan_or_overwrites_standard(monkeypatch, receipt_db):
    bars, spot = sideways_then_trend()
    async def read(db, service, symbol, day, start, count, live, clock):
        rows = snapshots()
        for row in rows:
            for name in ("ts", "captured_at_ms", "received_at_ms"):
                row[name] += (count-170) * 60_000
        return spot[:count], ChainBook(rows, symbol, day), [], None
    async def current(service, key, start, count, clock, quote):
        return CALL, bars[:count]
    monkeypatch.setattr(adapter, "current_tape", current)
    def query(count, strict, instrument=INDEX):
        return asyncio.run(adapter.flow_frame(None, instrument, "1m", clock=lambda: START + count*60 + 2,
                                              db=receipt_db, source=SimpleNamespace(read=read), strict_chop=strict))
    first, = query(170, False)["signals"]
    assert not query(170, True)["signals"]
    assert not query(170, True, CALL)["signals"]
    later, = query(180, True)["signals"]
    assert later["decision_ms"] == STAMP + 600_000
    assert query(180, False)["signals"][0]["id"] == first["id"] != later["id"]
    assert query(180, True, CALL)["signals"][0]["id"] == later["id"]
    assert len(receipt_db.premium_flow_receipts.data) == 2


def test_morning_reason_tracks_the_viewed_contract_only(receipt_db):
    _, spot = tapes()
    rows = snapshots()
    for row in rows:
        for name in ("ts", "captured_at_ms", "received_at_ms"):
            row[name] -= 120 * 60_000
        row["strikes"][0]["ce"]["gamma"] = .001

    async def read(*args):
        return spot[:50], ChainBook(rows, "NIFTY", DAY), [], None

    def query(subject):
        return asyncio.run(adapter.flow_frame(None, subject, "1m", clock=lambda: START+50*60+30,
                                              db=receipt_db, source=SimpleNamespace(read=read)))
    for subject in (INDEX, CALL):
        output = query(subject)
        assert not output["signals"] and "12:05 IST" in output["reason"]
        assert not output["leaders"]["CE"]["burst"]
    other = query(dict(CALL, strike=25050, instrument_key="NSE_FO|456"))
    assert not other["leaders"] and "This contract" in other["reason"]


def test_late_response_cannot_backdate_an_alert(monkeypatch):
    times = iter([STAMP / 1000 + 2, STAMP / 1000 + 60])
    async def no_rows(length):
        return []
    async def read(*args):
        return [], SimpleNamespace(rows=[]), [], None
    async def search(*args, **kwargs):
        return [dict(status="pending", decision_ms=STAMP, contract=CALL)], {}, False, {}, False
    monkeypatch.setattr(adapter, "find_plans", search)
    db = SimpleNamespace(premium_flow_receipts=SimpleNamespace(find=lambda q: SimpleNamespace(to_list=no_rows)))
    result = asyncio.run(adapter.flow_frame(None, INDEX, "1m", clock=lambda: next(times), db=db,
                                            source=SimpleNamespace(read=read)))
    assert result["signals"] == []
