"""Causal time, input identity, sensitivity and one-lot accounting checks."""
from copy import deepcopy

import pytest

from app.option_engine.config import Session
from app.option_engine.terms import MissingEvidence
from scripts import astra_history_expiry as replay
from scripts import astra_history_price as price

S = Session("NIFTY", "2026-12-22")


def test_opening_boundaries():
    spot = {i: (10000, 10045, 9955, 10000) for i in range(556, 841)}
    spot[836] = (10000, 13000, 9000, 10000)
    vix = {835: (0, 0, 0, 1550), 840: (0, 0, 0, 1550)}
    opening = replay.opening(S, spot, vix)
    assert opening["minutes"] == 280 and opening["high_paise"] == 10045
    replay.engine._opening(S, "S3", opening, S.at(840))
    with pytest.raises(MissingEvidence, match="RANGE_VETO"):
        replay.engine._opening(S, "S3", dict(opening, high_paise=10046), S.at(840))
    del spot[556]
    with pytest.raises(MissingEvidence, match="SPOT_HISTORY_GAP"):
        replay.opening(S, spot, vix)


def test_dated_reused_token():
    assert replay.dated(S, "NSE_FO|1|22-12-2026") == "NSE_FO|1"
    for bad in ("NSE_FO|1|29-12-2026", "BSE_FO|1", "NSE_FO|2|22-12-2026|other"):
        with pytest.raises(MissingEvidence):
            replay.dated(S, bad)


def test_model_book_never_borrows_next_minute_or_invents_volume_or_oi():
    prices = {840: {"A": (2000, 2020, 1960, 2000, 0, 10), "B": (500, 500, 500, 500, 10, None)},
              841: {"A": (2010, 2020, 1960, 2010, 9, 11)}}
    terms = {k: dict(lot_size=65, tick_paise=5) for k in ("A", "B")}
    frame = replay.proxy_frame(S, 840, {840: (0,0,0,123)}, {840: (0,0,0,1500)}, {},
                               terms, prices, 1)
    assert set(frame["books"]) == {"B"}
    assert frame["books"]["B"]["oi"] is None
    assert frame["books"]["B"]["ask_paise"] == 505


def test_rescan_sensitivity_leaves_original_intact():
    from tests.test_astra_expiry import expiry_frames
    frames = expiry_frames(S)
    prior = {}
    for m in range(840, 850):
        prior = replay.engine.evaluate("S3", S, m, S.day, frames[m], prior)
    before = deepcopy(prior)
    frame = deepcopy(frames[850])
    # The research clock is set to the close for every bar.
    for q in frame["books"].values():
        q.update(quote_ms=S.at(850), received_ms=S.at(850))
    for b in frame["bars"].values():
        b["received_ms"] = S.at(850)
    frame.update(received_ms=S.at(850), spot_ms=S.at(850), vix_ms=S.at(850))
    test = replay.hold_original_pair(S, 850, frame, prior)
    actual = replay.engine.evaluate("S3", S, 850, S.day, frame, prior)
    assert actual == test and len(actual["history"]["CE"]["bars"]) == 10
    assert before == prior


def event():
    return dict(strategy="S4", tick_paise=5, lot_size=65, premium_paise=1000,
                decision_ms=S.at(841)+10000, structural_stop_paise=0)


def test_next_complete_open_and_stop_gap_fees():
    bars = {840: (900, 1100, 900, 1000, 100), 841: (500, 700, 200, 600, 100),
            842: (1000, 1200, 400, 700, 100), 843: (450, 700, 400, 600, 100)}
    out = price.outcome(event(), S, bars)
    assert (out["first"], out["entry"], out["last"], out["exit"]) == (842, 1005, 843, 445)
    assert out["net"] + out["fees"] == -560 * 65
    assert out["net_stress"] + out["fees_stress"] == -570 * 65
    assert out["fees"] > 0
    del bars[843]
    assert price.outcome(event(), S, bars)["state"] == "PATH_GAP"


def test_missing_outcome_is_not_a_zero_return():
    assert price.outcome(event(), S, {})["state"] == "REFERENCE_NOT_VERIFIED"
    r = price.summary([dict(state="ENTRY_UNPRICED")])
    assert not r["priced"] and r["signals"] == 1 and r["best"] is None


def test_budget_and_horizon():
    bars = {m: (1000, 1150, 850, 1000, 100) for m in range(840, 853)}
    assert price.outcome(event(), S, bars, 10)["last"] == 852
    assert price.outcome(dict(event(), lot_size=300), S, bars, 10)["state"] == "INVALID_STOP_OR_BUDGET"
