"""Causality, execution and contract-isolation checks for the premium chart."""
import asyncio
from datetime import datetime

import pytest
from fastapi import HTTPException

from app.chart_data import IST
from app.chart_premium_signals import premium_frame
from app.premium_chart import evaluate, plan, tick, walk
from app.routers import charts

START = int(datetime(2026, 12, 4, 9, 15, tzinfo=IST).timestamp())
CALL = dict(instrument_key="NSE_FO|42", kind="option", expiry="2026-12-08", strike=25650.,
            option_type="CE", underlying_key="NSE_INDEX|Nifty 50", lot_size=65)
INDEX = dict(instrument_key=CALL["underlying_key"], kind="index")


def bar(i, price):
    return dict(time=START + 60*i, open=price, low=price-1, high=price+1, close=price, volume=1000)


def tapes(sign=1):
    # Stable morning, sustained move into noon, then the option fails to extend.
    return ([bar(i, 100) for i in range(346)],
            [bar(i, 25000 + sign * (max(i-139, 0) + (i%2)*.1)) for i in range(346)])


def run(option, index, n, side="CE"):
    return evaluate(option, index, START, n, "NIFTY", side, 65, "test")


@pytest.mark.parametrize("sign,side", [(1, "CE"), (-1, "PE")])
def test_no_future_bars_and_mirrored_index(sign, side):
    bars, index = tapes(sign)
    assert run(bars, index, 169, side) == ("waiting", None)
    state, pending = run(bars, index, 170, side)
    assert state == "pending" and pending["decision_ms"] == (START+170*60)*1000
    assert pending["entry_ms"] == (START+169*60)*1000
    assert pending["samples"] >= 12 and 1.5 <= pending["threshold"] <= 2
    assert run(bars, index, 171, side)[0] == "pending"
    assert run(bars, index, 172, side)[0] == "open"
    bars[172]["high"] = 120
    assert run(bars, index, 172, side)[0] == "open"
    state, closed = run(bars, index, 173, side)
    assert state == "closed" and closed["exit_reason"] == "Target 2" and closed["target1_hit"]
    assert closed["id"] == pending["id"] and closed["net"] > 0
    assert run(bars, index, 170, side)[1] == pending
    assert run(bars, index, 170, "PE" if sign == 1 else "CE") == ("waiting", None)


def test_first_missed_limit_is_terminal_and_no_day_leakage():
    b, s = tapes()
    b[171] = bar(171, 105)
    assert run(b, s, 346) == ("missed", None)
    assert run([], [], 170) == ("gap", None)
    assert run(b[1:], s, 170) == ("gap", None)
    assert run(b, s[:169], 170) == ("gap", None)
    assert run(b[:169] + [b[168]], s, 170) == ("gap", None)
    with pytest.raises(ValueError):
        evaluate(b, s, START, 170, "OTHER", "CE", 10, "test")


@pytest.mark.parametrize("value", [0, None, float("inf"), float("nan"), True])
def test_missing_volume_never_becomes_executable(value):
    b, s = tapes()
    b[169]["volume"] = value
    assert run(b, s, 170) == ("gap", None)
    b, s = tapes()
    b[175]["volume"] = value
    assert run(b, s, 176)[0] == "unresolved"
    assert run(b, s, 175)[0] == "open"


def test_intrabar_priority_gap_and_session_exit():
    b, s = tapes()
    b[171].update(high=130, low=65)
    lost = run(b, s, 172)[1]
    assert lost["exit_reason"] == "Stop" and lost["exit"] == lost["stop"] and not lost["target1_hit"]
    b, s = tapes()
    b[172] = bar(172, 80)
    gap = run(b, s, 173)[1]
    assert gap["exit_reason"] == "Stop gap" and gap["exit"] < gap["stop"]
    b, s = tapes()
    b[170]["low"] = 70
    assert run(b, s, 171) == ("missed", None)
    b, s = tapes()
    p = plan(b, 314, 2., 65)
    assert walk(p, b[:345], 314, 90, "NIFTY", 65)["status"] == "open"
    square = walk(p, b, 314, 90, "NIFTY", 65)
    assert square["exit_ms"] == (START+345*60)*1000 and square["exit_reason"] == "Time exit"
    assert tick(100.011) == 100 and tick(100.011, True) == 100.05
    assert plan(b, 169, 15., 65) is None


class History:
    def __init__(self):
        self.b, self.s = tapes()
        self.call = CALL.copy()
        self.calls = []
        self.now = START+400*60
        self.index = INDEX.copy()

    async def history(self, key, tf, limit, before):
        self.calls.append((key, tf, before))
        option = key == CALL["instrument_key"]
        return dict(instrument=self.call if option else self.index, timeframe=tf,
                    requested_at_ms=self.now*1000, bars=self.b if option else self.s)


def frame(h, n, tf="1m"):
    return asyncio.run(premium_frame(h, CALL, tf, (START+n*60)*1000, clock=lambda: h.now))


def test_service_rewind_clock_and_matching_views():
    h = History()
    assert frame(h, 169)["signals"] == [] and not h.calls
    h.b[175]["high"] = 130
    assert frame(h, 180, "5m")["signals"] == frame(h, 180)["signals"]
    assert frame(h, 180)["signals"][0]["status"] == "closed"
    assert frame(h, 175)["signals"][0]["status"] == "open"
    assert frame(h, 170)["signals"][0]["status"] == "pending"
    assert all(tf == "1m" and before is not None for _, tf, before in h.calls)
    with pytest.raises(ValueError):
        frame(h, 401)
    h.now = START+170*60+10
    live = asyncio.run(premium_frame(h, CALL, "5m", clock=lambda: h.now))
    assert live["signals"][0]["status"] == "pending" and h.calls[-1][-1] is None
    h.b.pop(1)
    assert frame(h, 170)["status"] == "unavailable"


@pytest.mark.parametrize("field,value", [("expiry", "2026-12-15"), ("strike", 25700),
                                         ("option_type", "PE"), ("instrument_key", "NSE_FO|2"),
                                         ("lot_size", 75), ("underlying_key", "BSE_INDEX|SENSEX")])
def test_reused_token_or_changed_history_rejected(field, value):
    h = History()
    h.call[field] = value
    with pytest.raises(ValueError, match="identity"):
        frame(h, 175)
    h = History()
    h.index["instrument_key"] = "BSE_INDEX|SENSEX"
    with pytest.raises(ValueError, match="identity"):
        frame(h, 175)


def test_route_requires_matching_full_contract_before_history(monkeypatch):
    async def resolve(key):
        return CALL
    monkeypatch.setattr(charts, "_instrument", resolve)
    with pytest.raises(HTTPException) as error:
        asyncio.run(charts.premium_signals(CALL["instrument_key"], CALL["expiry"], 25650, "PE", "1m", None))
    assert error.value.status_code == 409
