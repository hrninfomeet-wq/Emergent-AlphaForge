"""Regression checks for executable paper prices, origin timestamps and learning."""

from datetime import date, datetime, timedelta

import numpy as np
import pytest

from app.option_flow import IST
from app.shadow_evidence import FEATURES, SETUP, VERSION, build_evidence, opportunity
from app.shadow_feedback import apply_feedback, feedback_profile, review
from app.session_spec import SPOT, session_spec
from app.shadow_journal import make_plan, next_state, observing_session

T = int(datetime(2026, 11, 19, 11, 0, tzinfo=IST).timestamp() * 1000)
D = "2026-11-19"


def quote(t=T, bid=100, ask=100.1, **overrides):
    return {
        **dict(
            instrument_key="NSE_FO|123",
            expiry="2026-11-24",
            side="CE",
            strike=25000,
            lot_size=60,
            tick_size=0.05,
            previous_low=98,
            bid=bid,
            ask=ask,
            bid_qty=60,
            ask_qty=60,
            quote_ms=t,
            received_ms=t,
        ),
        **overrides,
    }


def pending():
    fields, why = make_plan({"side": "CE"}, quote(), T, D, "NIFTY")
    assert why is None
    return {
        **fields,
        "decision_ms": T,
        "square_ms": T + 600000,
        "status": "pending",
        "symbol": "NIFTY",
        "side": "CE",
        "invalid_spot": 25000,
        "probability": {"eligible": True},
    }


def test_distinct_quote_fill_then_latched_exit_net_fees_and_false_positive():
    row = pending()
    assert next_state(row, quote(), T + 1) is None
    assert next_state(row, quote(T + 1000, expiry="2027-11-24"), T + 1000) is None
    assert next_state(row, quote(T + 1000, ask_qty=30), T + 1000) is None
    assert next_state(row, quote(T + 1000, ask=100.2), T + 1000) is None
    filled = next_state(row, quote(T + 1000), T + 1000)
    assert filled["fill_price"] == 100.1 and filled["target"] == pytest.approx(103.25)
    assert filled["fill_quote"]["quote_ms"] == T + 1000
    row.update(filled)
    trigger = next_state(row, quote(T + 3000, 97.5, 97.6, bid_qty=30), T + 3000)
    assert trigger["exit_trigger"] == "Premium stop" and "exit_price" not in trigger
    row.update(trigger)
    exited = next_state(row, quote(T + 4000, 97.9, 98), T + 4000)
    assert exited["exit_price"] == 97.9 and exited["exit_reason"] == "Premium stop"
    assert exited["exit_quote"]["bid"] == 97.9
    assert exited["net_rupees"] < -132 and exited["charges"] > 0
    note = review(row, exited)
    assert note["outcome"] == "loss" and note["false_positive"] is True


def test_unfilled_and_interrupted_trades_do_not_receive_profit_labels():
    row = pending()
    expired = next_state(row, quote(T + 60000), T + 60000)
    assert expired["status"] == "expired" and review(row, expired)["false_positive"] is None
    assert next_state(row, {}, T + 3000, 24999)["status"] == "expired"
    row.update(next_state(row, quote(T + 1000), T + 1000))
    assert next_state(row, {}, T + 4000, 24999) == {"exit_trigger": "Index invalidation"}
    gap = next_state(row, quote(T + 35000), T + 35000)
    assert gap["status"] == "unresolved" and review(row, gap)["outcome"] == "unknown"


def test_provider_time_after_decision_and_square_off_monitoring():
    row = pending()
    row["entry_quote"]["quote_ms"] = T - 200
    assert next_state(row, quote(T, received_ms=T + 100), T + 100) is None
    session = session_spec(D, SPOT)
    assert observing_session(session, 15 * 60)
    assert not observing_session(session, 15 * 60 + 15)
    assert not observing_session(session_spec("2026-11-21", SPOT), 10 * 60)


@pytest.mark.parametrize(
    "bad",
    [
        {"tick_size": None},
        {"bid_qty": 5},
        {"quote_ms": T - 10000},
        {"previous_low": 101},
        {"side": "PE"},
        {"expiry": D},
        {"lot_size": 1.5},
        {"ask": 105},
        {"expiry": "bad"},
    ],
)
def test_invalid_tradability_inputs_fail_closed(bad):
    plan, reason = make_plan({"side": "CE"}, quote(**bad), T, D, "NIFTY")
    assert not plan and reason


def test_feedback_freezes_older_settled_cohorts_and_keeps_shadow_outcomes():
    day = date(2026, 8, 1)

    def record(i, pnl, side):
        return dict(
            policy_version=VERSION,
            session=str(day + timedelta(days=i)),
            setup=SETUP,
            status="closed",
            side=side,
            regime="TREND",
            net_rupees=pnl,
            exit_reason="Premium stop",
        )

    rows = [record(i, -100, "CE") for i in range(30)] + [record(i, 100, "PE") for i in range(30)]
    asof = str(day + timedelta(days=40))
    profile = feedback_profile(rows + [record(40, 1e6, "CE"), {**rows[0], "status": "unresolved"}], asof)
    assert profile["losses"] == 30 and profile["samples"] == 60 and len(profile["filters"]) == 1
    plan = {**rows[0], "session": asof}
    p = {"eligible": True, "profit_if_filled": 0.75}
    assert apply_feedback(p, plan, profile)["feedback_filtered"]
    assert apply_feedback(p, {**plan, "side": "PE"}, profile) is p
    assert not feedback_profile(rows[:10], asof)["filters"]
    recovery = [record(i, 90, "CE") for i in range(41, 83)]
    assert not feedback_profile(rows + recovery, str(day + timedelta(days=84)))["filters"]


def test_chronological_model_can_release_and_abstains_outside_evidence():
    rng = np.random.default_rng(34)
    day = date(2025, 1, 1)
    days = [str(day + timedelta(days=i)) for i in range(170)]
    rows = []
    for d in days:
        for _ in range(36):
            v = float(rng.uniform())
            features = {k: v for k in FEATURES}
            features["dte"] = 1
            closed = rng.uniform() < 0.5 + 0.45 * v
            win = rng.uniform() < 0.10 + 0.84 * v
            row = dict(
                symbol="NIFTY",
                setup=SETUP,
                status="closed" if closed else "expired",
                session=d,
                policy_version=VERSION,
                features=features,
            )
            if closed:
                net = 160 if win else -80
                row.update(net_rupees=net, stress_net=net - 8)
            rows.extend([row, {**row, "setup": "price_only_resumption", "net_rupees": -15 if closed else 0}])
    asof = str(day + timedelta(days=len(days)))
    assert not build_evidence(rows, days[:60], asof)["eligible"]
    model = build_evidence(rows, days, asof)
    assert model["eligible"] and model["bands"]
    estimates = []
    for v in np.linspace(0.01, 0.99, 40):
        row = {
            **rows[0],
            "session": asof,
            "contract": {"expiry": str(date.fromisoformat(asof) + timedelta(days=1))},
            "features": {**{k: float(v) for k in FEATURES}, "dte": 1},
        }
        estimates.append(opportunity(model, row))
    assert any(r["eligible"] and 0 < r["profit_if_filled"] < 1 and 0 < r["fill_rate"] < 1 for r in estimates)
    row["features"]["spread_fraction"] = 99
    assert not opportunity(model, row)["eligible"]
