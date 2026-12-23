"""Hypothetical long-premium lifecycles on synthetic receipts only."""

import pytest

from app.option_engine.config import Session
from app.option_engine.policy import settings
from app.option_engine.sample import sample
from app.option_engine.simulation import Portfolio


@pytest.fixture(params=["NIFTY", "SENSEX"])
def s(request):
    return Session(request.param, sample()["session"])


def book(at, bid=9995, qty=100, **patch):
    return dict(dict(quote_ms=at, received_ms=at, bid_paise=bid, ask_paise=bid + 5,
                     bid_qty=qty, ask_qty=qty), **patch)


def start(s, strategy="S1", depth=100, filled=True):
    # Exercise the portfolio independently of the setup's market regime.
    cfg = settings(dict(enabled=[strategy], capital=5_000_000, slippage_ticks=1))
    port = Portfolio(cfg)
    now = s.at(842 if strategy in ("S3", "S4") else 600)
    regime = dict(vix=1500, flags=[])
    term = sample()["masters"][s.symbol]["terms"][int(s.symbol == "SENSEX")]
    if strategy in ("S3", "S4"):
        term.update(expiry=s.day, contract_key=term["instrument_key"] + "|" + s.day, dte=0)
    leg = dict(term, reason="SYNTHETIC", strategy=strategy, structure=0, conviction_bps=10_000, regime=regime)
    port.admit(s, now, leg, book(now, qty=depth), regime, 25000, [])
    assert port.rows[-1]["kind"] == "signal"
    if filled:
        assert port.update(s, now + 250, {leg["contract_key"]: book(now + 250, qty=depth)})
        assert leg["entry"] == 10005 and port.rows[-1]["kind"] == "fill"
    return port, leg, now


def push(port, leg, at, bid, **patch):
    return port.update(leg["session"], at, {leg["contract_key"]: book(at, bid, **patch)})


def test_new_stop_after_partial_already_crossed_needs_next_bid(s):
    port, leg, t = start(s)
    push(port, leg, t + 500, 13000)
    assert port.rows[-1]["reason"] == "TARGET_PENDING"
    push(port, leg, t + 750, 9995)
    assert [r["reason"] for r in port.rows[-2:]] == ["TARGET", "STOP_PENDING"]
    assert leg["qty"] == 50 and leg["stop"] == 10015
    push(port, leg, t + 999, 9990)
    assert s.symbol in port.legs
    push(port, leg, t + 1000, 9985)
    assert port.rows[-1]["reason"] == "STOP" and port.rows[-1]["premium"] == 99.8
    assert {r["signal_id"] for r in port.rows} == {port.rows[0]["id"]}
    assert port.cooldown[s.symbol] == t + 1000 + port.cfg["cooldown_min"] * 60_000


def test_stale_bid_cannot_trigger_new_price_stop(s):
    port, leg, t = start(s, "S2")
    port.protect(leg, t + 2251, {"trail_paise": 10010})
    assert leg["stop"] == 10010 and "intent" not in leg
    push(port, leg, t + 2600, 9980)
    assert port.rows[-1]["reason"] == "STOP_PENDING"
    assert port.rows[-1]["bid"] == 99.8 and port.rows[-1]["quote_ms"] == t + 2600


def test_impossible_lot_fraction_is_not_an_exit_in_progress(s):
    port, leg, t = start(s, depth=10)
    push(port, leg, t + 500, 13000)
    assert "intent" not in leg and port.rows[-1]["reason"] == "WHOLE_LOT_ONLY"
    push(port, leg, t + 750, 13000)
    assert sum(row["reason"] == "WHOLE_LOT_ONLY" for row in port.rows) == 1
    push(port, leg, t + 1000, 8100)
    assert port.rows[-1]["reason"] == "STOP_PENDING"


@pytest.mark.parametrize("strategy,threshold,portion", [
    ("S1", 12165, 50), ("S2", 13005, 50), ("S3", 20010, 40), ("S4", 30015, 30),
])
def test_visible_target_matches_first_ticked_crossing(s, strategy, threshold, portion):
    port, leg, t = start(s, strategy)
    assert port.rows[-1]["target"] == threshold / 100
    push(port, leg, t + 500, threshold - 5)
    assert "intent" not in leg
    push(port, leg, t + 750, threshold)
    trigger = port.rows[-1]
    assert trigger["reason"] == "TARGET_PENDING" and trigger["qty"] == portion
    assert trigger["bid"] == threshold / 100 and trigger["quote_ms"] == t + 750
    push(port, leg, t + 1000, threshold + 5)
    sale = port.rows[-1]
    assert sale["kind"] == "partial" and sale["qty"] == portion
    assert sale["remaining_qty"] == 100 - portion
    if strategy == "S4":
        assert sale["target"] == 600.30
    else:
        assert not sale.get("target")


@pytest.mark.parametrize("name", ["S1", "S2", "S3", "S4", "S5", "S6"])
def test_no_fill_with_stale_wrong_or_thin_exit_and_time_exit_continues(s, name):
    port, leg, t = start(s, name)
    assert not push(port, leg, t + 3000, 9000, quote_ms=t + 999)
    assert not push(port, leg, t + 3500, 9000, expiry="2030-01-01")
    exit_at = s.at(918 if name in ("S3", "S4") else 910)
    port.cfg = settings({"enabled": []}, port.cfg)
    port.clock(exit_at)
    assert port.rows[-1]["reason"] == "TIME_EXIT_PENDING"
    push(port, leg, exit_at + 300, 9000, bid_qty=1)
    assert port.summary()["open"] == 1
    push(port, leg, exit_at + 400, 8995)
    assert port.summary()["closed"] == 1 and port.rows[-1]["reason"] == "TIME_EXIT"
    assert all(row["signal_id"] == leg["signal_id"] and row["contract_key"] == leg["contract_key"]
               for row in port.rows)


def test_price_stop_overrides_a_waiting_target(s):
    port, leg, t = start(s)
    push(port, leg, t + 500, 13000)
    push(port, leg, t + 800, 8000)
    assert port.rows[-1]["reason"] == "STOP_PENDING" and not leg["sold"]
    push(port, leg, t + 1050, 8000)
    assert port.rows[-1]["kind"] == "exit" and port.rows[-1]["qty"] == 100


def test_unfilled_timeout_and_gap_are_not_exits(s):
    port, leg, t = start(s, filled=False)
    port.clock(t + 3001)
    assert port.rows[-1]["reason"] == "QUOTE_TIMEOUT" and not port.legs
    assert port.rows[-1]["signal_id"] == leg["signal_id"] and not port.summary()["closed"]
    port, leg, t = start(s)
    port.gap(s, t + 400)
    assert port.rows[-1]["reason"] == "FEED_GAP_PENDING"
    assert "bid" not in port.rows[-1] and port.summary()["open"] == 1
    assert not push(port, leg, t + 800, 8000, quote_ms=t - 1300)
    assert port.summary()["open"] == 1
    push(port, leg, t + 850, 7995)
    assert port.rows[-1]["reason"] == "FEED_GAP" and port.summary()["closed"] == 1


def test_pending_fill_rechecks_other_index_mark(s):
    port, leg, t = start(s, "S1")
    other = Session("SENSEX" if s.symbol == "NIFTY" else "NIFTY", s.day)
    term = sample()["masters"][other.symbol]["terms"][0]
    candidate = dict(term, reason="SYNTHETIC", strategy="S1", structure=0, conviction_bps=10_000,
                     regime=leg["regime"])
    port.admit(other, t + 2100, candidate, book(t + 2100), leg["regime"], 25000, [])
    assert port.rows[-1]["kind"] == "signal"
    push(port, candidate, t + 2350, 9995)
    assert port.rows[-1]["kind"] == "unfilled" and port.rows[-1]["reason"] == "UNMARKED_RISK"
    assert list(port.legs) == [s.symbol]
