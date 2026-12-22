"""Offline checks for the flat-gamma pressure research diagnostic."""
from copy import deepcopy
from datetime import date

import pytest

from app.premium_chain import ChainBook
from scripts.research.premium_pressure import pick_plans, pressure_evidence
from scripts.research.premium_sample import opening

DAY = "2026-12-07"
STAMP = opening(date.fromisoformat(DAY)) + 170 * 60_000


def snapshots(side):
    sign = 1 if side == "CE" else -1
    rows = []
    for i in range(3):
        ts = STAMP - (3 - i) * 60_000
        leg = dict(instrument_key="NSE_FO|123", iv=17, gamma=.001, theta=-10,
                   delta=sign * [.53, .54, .55][i], ltp=[95, 100, 103][i],
                   oi=10_000 - i * 100, volume=3_500 + i * 100, bid_price=100, ask_price=100.1,
                   bid_qty=100, ask_qty=100)
        rows.append(dict(ts=ts, captured_at_ms=ts + 15_000, received_at_ms=ts + 16_000,
                         instrument="NIFTY", underlying_key="NSE_INDEX|Nifty 50", session_date=DAY,
                         spot=25_000 + sign * i * 2, expiry_date="2026-12-08",
                         requested_expiry_date="2026-12-08",
                         strikes=[dict(strike=25_000, **{side.lower(): leg})]))
    return rows


def ranked(rows, side):
    book = ChainBook(rows, "NIFTY", DAY)
    return book, book.ranked(STAMP, side)[0]


@pytest.mark.parametrize("side", ["CE", "PE"])
def test_pressure_uses_directional_spot_gain_and_absolute_delta(side):
    rows = snapshots(side)
    book, leader = ranked(rows, side)
    evidence = pressure_evidence(book, STAMP, leader)
    assert leader["burst"] is False
    assert evidence["gamma"] == [.001, .001, .001]
    assert evidence["directional_spot_gain"] == 2
    assert evidence["premium_gain"] == 3
    assert evidence["minimum_premium_gain"] == 1.1
    assert evidence["receipt_ms"] == [r["received_at_ms"] for r in rows]
    assert pressure_evidence(book, evidence["receipt_ms"][-1] - 1, leader) is None


@pytest.mark.parametrize("location, field, value", [
    (0, "gamma", .0009),
    (2, "oi", 9_900),
    (2, "ltp", 101.1),
    (2, "volume", 3_600),
    (2, "delta", .54),
    (1, "volume", None),
])
def test_pressure_requires_every_conjunct_and_strict_gain(location, field, value):
    rows = snapshots("CE")
    rows[location]["strikes"][0]["ce"][field] = value
    book, leader = ranked(rows, "CE")
    assert pressure_evidence(book, STAMP, leader) is None


def test_pressure_rejects_direction_reversal_and_mismatched_receipts():
    rows = snapshots("PE")
    book, leader = ranked(rows, "PE")
    opposite = deepcopy(rows)
    opposite[-1]["spot"] = 25_005
    assert pressure_evidence(ChainBook(opposite, "NIFTY", DAY), STAMP, leader) is None
    different_contract = deepcopy(rows)
    different_contract[0]["strikes"][0]["pe"]["instrument_key"] = "NSE_FO|999"
    assert pressure_evidence(ChainBook(different_contract, "NIFTY", DAY), STAMP, leader) is None
    stale = STAMP + 50_000
    assert pressure_evidence(book, stale, leader) is None


def test_pressure_starts_from_zero_prior_volume_and_filters_exact_one_percent():
    rows = snapshots("CE")
    rows[1]["strikes"][0]["ce"]["volume"] = 0
    rows[-1]["spot"] = rows[1]["spot"] + .15
    rows[1]["strikes"][0]["ce"]["ltp"] = 10.02
    rows[-1]["strikes"][0]["ce"]["ltp"] = 10.1202
    book, leader = ranked(rows, "CE")
    assert pressure_evidence(book, STAMP, leader) is None
    rows[-1]["strikes"][0]["ce"]["ltp"] = 10.1203
    book, leader = ranked(rows, "CE")
    assert pressure_evidence(book, STAMP, leader)["previous"]["volume"] == 0


def test_first_attempt_retains_ties_and_does_not_retry_missed_limits():
    def plan(side, when, source, status="pending"):
        return dict(contract=dict(option_type=side), decision_ms=when, source=source, status=status)

    call = plan("CE", 10, "flow")
    put = plan("PE", 20, "flow")
    pressure_call = plan("CE", 10, "pressure")
    pressure_put = plan("PE", 5, "pressure", status="missed")
    assert pick_plans([call, put], [pressure_call, pressure_put]) == [pressure_put, call]
    assert pick_plans([call], [pressure_call]) == [call]
