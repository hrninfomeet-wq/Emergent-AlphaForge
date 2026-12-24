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
