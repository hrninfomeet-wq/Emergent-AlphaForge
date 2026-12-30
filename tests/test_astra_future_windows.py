"""Explicit zero volume cannot be imputed and cannot poison later five-minute decisions."""
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from app.option_engine import future_windows as fw, market_inputs
from app.option_engine.config import OPEN, GRACE_MS, MINUTE
from app.option_engine.directional_data import _support_bars
from app.option_engine.market import MarketCut, BOOKS
from app.option_engine.strategies.directional import _bars
from app.option_engine.terms import MissingEvidence
from tests.test_astra_market_inputs import NIFTY, SENSEX, Clock, _book, _payload, active, database

S = SENSEX
FUTURE = dict(instrument_key="BSE_FO|99", contract_key="BSE_FO|99|2026-12-31", expiry="2026-12-31")


def payload(s, m, volumes):
    from app.option_engine.config import IST
    from datetime import datetime
    candles = []
    for i, vol in enumerate(volumes):
        start = datetime.fromtimestamp(s.at(m - 5 + i)/1000, IST).isoformat()
        candles.append([start, 300, 300, 300, 300, vol, 400])
    return {"status": "success", "data": {"candles": list(reversed(candles))}}


def bucket(m, volumes):
    return fw._bucket(S, m, FUTURE, payload(S, m, volumes), S.at(m)+1000, S.at(m)+2500)


def test_zero_weight_stops_only_the_quiet_cut():
    first = bucket(560, [10, 0, 20, 0, 5])
    quiet = bucket(565, [0] * 5)
    last = bucket(570, [7, 20, 5, 0, 0])
    def read(rows, minute, local=True):
        return _bars(S, rows, FUTURE["contract_key"], minute, S.at(minute)+GRACE_MS, local_future=local)
    assert read(first, 560)[0]["volume"] == 35
    with pytest.raises(MissingEvidence, match="NO_CURRENT_FUTURE_TRADES"):
        read(first + quiet, 565)
    bars = read(first + quiet + last, 570)
    assert [b["volume"] for b in bars] == [35, 0, 32]
    assert bars[-1]["vwap"] == 30000 and bars[-1]["weight"] == 67
    with pytest.raises(MissingEvidence):
        read(first, 560, False)
    bad = deepcopy(first)
    bad[1].update(open=31000, high=31000, low=31000, close=31000)
    with pytest.raises(MissingEvidence, match="UNVERIFIED_QUIET_MINUTE"):
        read(bad, 560)


@pytest.mark.parametrize("fault", ["late", "missing", "duplicate", "moved", "contract", "null", "wrong_day"])
def test_future_window_fails_closed(fault):
    m = OPEN + 5
    data = payload(S, m, [10, 0, 20, 0, 5])
    rows = data["data"]["candles"]
    if fault == "missing":
        rows.pop()
    elif fault == "duplicate":
        rows[1] = rows[0]
    elif fault == "moved":
        rows[1][2] = 310
    elif fault == "contract":
        data["data"]["instrument_token"] = "BSE_FO|1234"
    elif fault == "null":
        rows[1][5] = None
    elif fault == "wrong_day":
        rows[1][0] = "2020-01-01" + rows[1][0][10:]
    with pytest.raises(MissingEvidence):
        fw._bucket(S, m, FUTURE, data, S.at(m), S.at(m)+GRACE_MS+int(fault=="late"))


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_window_is_scoped_opt_in_and_never_fills_strict_or_replaces_live(database, active, monkeypatch, s):
    db, m = database, OPEN+5
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    book, _ = await _book(db, s, s.day)
    item = await market_inputs.plan(db, s, m)
    clock = Clock(s.at(m)+4000)
    key = item["future_key"]
    reader = AsyncMock(return_value=payload(s, m, [10, 0, 20, 0, 5]))
    await fw.observe(db, item, m, clock, clock.sleep, reader)
    reader.assert_not_called()
    monkeypatch.setenv(fw.FLAG, "1")
    await fw.observe(db, item, m, clock, clock.sleep, reader)
    reader.assert_awaited_once_with(book["future"]["instrument_key"])
    cut = MarketCut(db, s, m, book)
    assert not await _support_bars(cut, [key])
    cut.local = {}
    result = await _support_bars(cut, [key])
    assert [r["volume"] for r in result[key]] == [10, 0, 20, 0, 5]
    await db[BOOKS].delete_many({"source": fw.SOURCE})
    for i in range(1, 6):
        minute = OPEN+i
        inp = await market_inputs.plan(db, s, minute)
        quotes = _payload(inp["tokens"], s.at(minute))
        await market_inputs._save(db, inp, list(quotes["data"].values()), minute, s.at(minute), s.at(minute)+2)
    await fw.observe(db, item, m, clock, clock.sleep, reader)
    assert reader.await_count == 1
    cut.cache.clear()
    assert all(r["volume"] == 100 for r in (await _support_bars(cut, [key]))[key])


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("ws", [False, True])
async def test_volume_revision_preserves_receipt_and_later_vwap(database, active, monkeypatch, s, ws):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    monkeypatch.setenv(fw.FLAG, "1")
    db, m = database, OPEN + 5
    book, _ = await _book(db, s, s.day)
    item = await market_inputs.plan(db, s, m)
    key = item["future_key"]
    end = s.at(OPEN + 1)
    quotes = _payload(item["tokens"], end, 300)
    for q in quotes["data"].values():
        q["prev_ohlc"]["volume"] = 240
    if ws:
        bar = dict(key=key, end_ms=end, final=True, open=30000, high=30000, low=30000, close=30000,
                   volume=240, source=market_inputs.WS_SOURCE, frame_ms=end+800, received_ms=end+808)
        await db[BOOKS].insert_one(dict(_id=market_inputs._ws_key(s, OPEN+1), symbol=s.symbol,
            expiry=s.day, session=s.day, source=market_inputs.WS_SOURCE, master_ms=book["known_ms"],
            minute=OPEN+1, sealed_ms=end+9000, bars={key:bar}))
    else:
        await market_inputs._save(db, item, list(quotes["data"].values()), OPEN+1, end+3000, end+3080)
    cut = MarketCut(db, s, m, book)
    cut.local = {}
    original = deepcopy((await market_inputs.prefixes(cut, [key], sparse=True))[key])
    data = payload(s, m, [360, 540, 60, 100, 40])
    data["data"]["candles"][0][1:5] = [310]*4
    clock = Clock(s.at(m)+4000)
    await fw.observe(db, item, m, clock, clock.sleep, AsyncMock(return_value=data))
    assert key not in await _support_bars(MarketCut(db, s, m, book), [key])
    rows = (await _support_bars(cut, [key]))[key]
    assert rows[:1] == original and [r["volume"] for r in rows] == [240, 540, 60, 100, 40]
    agg = _bars(s, rows, key, m, cut.now, local_future=True)[0]
    assert agg["weight"] == 980
    assert agg["numerator"] == 3 * (940 * 30000 + 40 * 31000)
    # A new boundary must reuse exactly the previous rows, including their clocks.
    later = MarketCut(db, s, m+5, book)
    later.local = {}
    assert (await market_inputs.prefixes(later, [key], sparse=True))[key] == rows
    assert key not in await _support_bars(later, [key])
    for bad in ({"high": 30001}, {"volume": 0}):
        change = {"bars.0." + k: v for k, v in bad.items()}
        await db[BOOKS].update_one({"_id":fw._id(s, m)}, {"$set":change})
        with pytest.raises(MissingEvidence, match="CONFLICTING_FUTURE_WINDOW"):
            await _support_bars(cut, [key])
        await db[BOOKS].update_one({"_id":fw._id(s, m)}, {"$set":{"bars.0.high":30000, "bars.0.volume":360}})
    cut.now = clock() - 1
    with pytest.raises(MissingEvidence, match="INVALID_FUTURE_WINDOW"):
        await _support_bars(cut, [key])


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_delayed_history_tail_needs_the_exact_closed_live_minute(database, active, monkeypatch, s):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    monkeypatch.setenv(fw.FLAG, "1")
    db, m = database, OPEN + 5
    book, _ = await _book(db, s, s.day)
    item = await market_inputs.plan(db, s, m)
    key = item["future_key"]
    clock = Clock(s.at(m)+4000)
    # No history for the fifth minute. The provider also sends a forming sixth.
    data = payload(s, m, [10, 5, 20, 1, 80, 999])
    del data["data"]["candles"][1]
    await fw.observe(db, item, m, clock, clock.sleep, AsyncMock(return_value=data))
    partial = await db[BOOKS].find_one({"_id":fw._id(s, m)})
    assert partial["missing_ends"] == [s.at(m)]
    assert [r["volume"] for r in partial["bars"]] == [10, 5, 20, 1]
    cut = MarketCut(db, s, m, book)
    cut.local = {}
    # No submitted partial window can supply its own missing minute.
    assert (await market_inputs.prefixes(cut, [key], sparse=True))[key] == []
    quotes = _payload(item["tokens"], s.at(m), 300)
    await market_inputs._save(db, item, list(quotes["data"].values()), m, s.at(m)+2000, s.at(m)+2050)
    strict = MarketCut(db, s, m, book)
    assert key not in await _support_bars(strict, [key])
    cut.cache.clear()
    rows = (await _support_bars(cut, [key]))[key]
    assert [r["volume"] for r in rows] == [10, 5, 20, 1, 100]
    assert rows[-1]["received_ms"] == s.at(m)+2050
    assert _bars(s, rows, key, m, cut.now, local_future=True)[0]["volume"] == 136
    # Truncation, duplicate timestamps or altered coverage must fail visibly.
    await db[BOOKS].update_one({"_id":fw._id(s, m)}, {"$set":{"missing_ends":[s.at(m-1)]}})
    with pytest.raises(MissingEvidence, match="INVALID_FUTURE_WINDOW"):
        await _support_bars(cut, [key])


@pytest.mark.parametrize("damage", ["price", "zero", "quiet", "earlier", "wrong_key", "wrong_time", "forming",
                                    "same_time", "late_primary", "no_local", "flag_off", "negative", "bool"])
def test_overlap_exception_does_not_admit_unproven_bars(active, monkeypatch, damage):
    from types import SimpleNamespace
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    monkeypatch.setenv(fw.FLAG, "1")
    cut = SimpleNamespace(s=S, end=S.at(560), local={}, context={"future": FUTURE})
    bar = bucket(560, [360, 1, 1, 1, 1])[0]
    requested = bar["requested_ms"]
    original = dict(bar, received_ms=bar["end_ms"]+1200, volume=240)
    assert fw.volume_revision(cut, original, bar, requested)
    if damage == "price":
        bar["high"] += 1
    elif damage == "zero":
        bar["volume"] = 0
    elif damage == "quiet":
        original["volume"] = 0
    elif damage == "earlier":
        requested = original["received_ms"] - 1
    elif damage == "wrong_key":
        bar["key"] += "1"
    elif damage == "wrong_time":
        bar["end_ms"] += MINUTE
    elif damage == "forming":
        original["final"] = False
    elif damage == "same_time":
        requested = original["received_ms"]
    elif damage == "late_primary":
        original["received_ms"] = bar["received_ms"] + 1
    elif damage == "no_local":
        cut.local = None
    elif damage == "flag_off":
        monkeypatch.delenv(fw.FLAG)
    elif damage == "negative":
        bar["volume"] = -1
    elif damage == "bool":
        original["volume"] = True
    assert not fw.volume_revision(cut, original, bar, requested)
