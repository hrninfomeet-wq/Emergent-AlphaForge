"""Regression checks for the warehouse option execution model."""

from datetime import date
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.mtf_replay import _metrics, _start, _walk
from app.routers.chart_option_signals import api
from app.shadow_journal import MINUTE, SQUARE


DAY = "2026-11-20"
MIDNIGHT = _start(date.fromisoformat(DAY))
DECISION = MIDNIGHT + 10 * 60 * MINUTE
CANDIDATE = {
    "signal_ms": DECISION, "side": "CE", "entry_spot": 25001,
    "invalid_spot": 24990, "target_spot": 25040,
}
CONTRACT = {
    "strike": 25000, "expiry": "2026-11-23", "lot_size": 65, "tick_size": 0.05,
    "instrument_key": "NSE_FO|12000", "contract_key": "NSE_FO|12000|2026-11-23",
    "side": "CE", "expiry_rollover": False,
}


def bar(opening, high, low, close, volume=100):
    return dict(open=opening, high=high, low=low, close=close, volume=volume)


def test_replay_stops_first_and_costs_one_exact_lot():
    options = {
        DECISION - MINUTE: bar(100, 107, 95, 105),
        DECISION: bar(105, 135, 90, 115),
    }
    spot = {DECISION: bar(25001, 25030, 24999, 25018)}
    trade = _walk("NIFTY", DAY, MIDNIGHT, CANDIDATE, CONTRACT, options, spot, 0)
    assert trade["status"] == "closed"
    assert trade["reason"] == "premium_stop"
    assert trade["entry_ts_ms"] == DECISION
    assert trade["exit_ts_ms"] == DECISION + MINUTE
    assert trade["exit_premium"] == 95
    assert trade["charges_inr"] > 0
    assert trade["net_pnl_inr"] == round((95 - trade["entry_premium"]) * 65 - trade["charges_inr"], 2)
    assert _metrics([trade])["max_drawdown_inr"] == abs(trade["net_pnl_inr"])


def test_replay_expires_above_open_limit_and_requires_tradeable_volume():
    options = {DECISION - MINUTE: bar(100, 107, 95, 105), DECISION: bar(110, 112, 94, 101)}
    spot = {DECISION: bar(25001, 25030, 24999, 25018)}
    no_fill = _walk("NIFTY", DAY, MIDNIGHT, CANDIDATE, CONTRACT, options, spot, 0)
    assert no_fill["reason"] == "entry_open_above_limit"
    options[DECISION]["volume"] = 0
    unavailable = _walk("NIFTY", DAY, MIDNIGHT, CANDIDATE, CONTRACT, options, spot, 0)
    assert unavailable["status"] == "unavailable"
    assert _metrics([no_fill, unavailable])["net_pnl_inr"] is None


def test_replay_cannot_use_later_data_to_fill_exit_after_a_gap():
    options = {
        DECISION - MINUTE: bar(100, 107, 95, 105),
        DECISION: bar(105, 106, 104, 105),
        DECISION + 2 * MINUTE: bar(150, 155, 149, 151),
    }
    spot = {DECISION: bar(25001, 25030, 24999, 25018)}
    trade = _walk("NIFTY", DAY, MIDNIGHT, CANDIDATE, CONTRACT, options, spot, 0)
    assert trade["status"] == "unresolved"
    assert trade["unresolved_ts_ms"] == DECISION + MINUTE
    assert _metrics([trade])["fills"] == 1
    assert _metrics([trade])["net_pnl_inr"] is None


def test_replay_latches_close_invalidation_and_uses_next_open():
    options = {
        DECISION - MINUTE: bar(100, 107, 95, 105),
        DECISION: bar(105, 106, 103, 106),
        DECISION + MINUTE: bar(102, 104, 100, 101),
    }
    spot = {
        DECISION: bar(25001, 25030, 24985, 24987),
        DECISION + MINUTE: bar(25018, 25030, 25010, 25021),
    }
    trade = _walk("NIFTY", DAY, MIDNIGHT, CANDIDATE, CONTRACT, options, spot, 0)
    assert trade["reason"] == "index_invalidation"
    assert trade["exit_ts_ms"] == DECISION + MINUTE
    assert trade["raw_exit_premium"] == 102


def test_replay_knows_opening_target_before_later_stop_touch():
    options = {
        DECISION - MINUTE: bar(100, 107, 95, 105),
        DECISION: bar(105, 106, 103, 106),
        DECISION + MINUTE: bar(140, 144, 90, 101),
    }
    spot = {stamp: bar(25001, 25030, 24999, 25018) for stamp in (DECISION, DECISION + MINUTE)}
    trade = _walk("NIFTY", DAY, MIDNIGHT, CANDIDATE, CONTRACT, options, spot, 0)
    assert trade["reason"] == "premium_target"
    assert trade["exit_ts_ms"] == DECISION + MINUTE
    assert trade["raw_exit_premium"] == 140


def test_replay_intrabar_target_precedes_new_index_close_invalidation():
    options = {
        DECISION - MINUTE: bar(100, 107, 95, 105),
        DECISION: bar(105, 140, 103, 106),
    }
    spot = {DECISION: bar(24985, 25030, 24984, 24987)}
    trade = _walk("NIFTY", DAY, MIDNIGHT, CANDIDATE, CONTRACT, options, spot, 0)
    assert trade["reason"] == "premium_target"
    assert trade["exit_ts_ms"] == DECISION + MINUTE


def test_replay_reserves_daily_risk_and_closes_at_square_minute_open():
    square = MIDNIGHT + SQUARE * MINUTE
    decision = square - 11 * MINUTE
    options = {stamp: bar(105, 106, 104, 105) for stamp in range(decision, square + MINUTE, MINUTE)}
    options[decision - MINUTE] = bar(100, 107, 95, 105)
    options[square] = bar(106, 155, 50, 104)
    spot = {stamp: bar(25001, 25030, 24999, 25018) for stamp in range(decision, square, MINUTE)}
    candidate = dict(CANDIDATE, signal_ms=decision)
    blocked = _walk("NIFTY", DAY, MIDNIGHT, candidate, CONTRACT, options, spot, -1950)
    assert blocked["reason"] == "daily_risk_limit"
    trade = _walk("NIFTY", DAY, MIDNIGHT, candidate, CONTRACT, options, spot, 0)
    assert trade["reason"] == "time_exit"
    assert trade["exit_ts_ms"] == square
    assert trade["raw_exit_premium"] == 106


def test_replay_route_rejects_invalid_bound_without_accessing_warehouse():
    app = FastAPI()
    app.include_router(api, prefix="/api/charts")
    with TestClient(app) as client:
        route = "/api/charts/option-signals/replay"
        assert client.get(route, params={"symbol": "NIFTY", "start": "2025-01-01", "end": "2025-02-01"}).status_code == 422
        assert client.get(route, params={"symbol": "BANKNIFTY", "start": DAY, "end": DAY}).status_code == 422
