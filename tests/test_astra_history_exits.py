"""Position management in a whole-lot candle study."""
from unittest.mock import Mock

import pytest

from app.option_engine.terms import MissingEvidence
from scripts.astra_history_exits import Management
from scripts.astra_history_price import outcome
from tests.test_astra_directional import NIFTY as S, _held, _paint


def fixture(arm="S1", when=715):
    e = dict(strategy=arm, tick_paise=5, lot_size=65, structural_stop_paise=0,
             premium_paise=11000, decision_ms=S.at(when)+10000)
    bars = {m:(11000,11100,10900,11000,10) for m in range(when-1,when+20)}
    return e, bars


def test_no_silent_fallback_or_sale_at_the_cut():
    e, bars = fixture()
    with pytest.raises(MissingEvidence, match="MISSING_EXIT_CONTEXT"):
        outcome(e,S,bars)
    m = Mock()
    m.check.return_value = "STRADDLE_BELOW_VWAP"
    bars[721] = (10200, 10900, 10000, 10800, 1)
    r = outcome(e,S,bars,manager=m)
    assert (r["last"], r["exit"], r["reason"]) == (721,10195,"STRADDLE_BELOW_VWAP")
    m.check.assert_called_once_with(720,716,11005,r["stop"])
    assert r["net"] == (10195-11005)*65-r["fees"]


def test_resting_stop_already_sold_before_cut_and_gap_is_not_a_pass():
    e, bars = fixture("S2")
    m = Mock()
    m.check.side_effect = MissingEvidence("OI_EXIT_UNAVAILABLE")
    assert outcome(e,S,bars,manager=m)["state"] == "EXIT_INPUT_GAP"
    bars[719] = (11000,11100,5000,11000,2)
    r = outcome(e,S,bars,manager=m)
    assert (r["last"], r["reason"], r["exit_checks"]) == (720,"STOP",0)


def test_flat_future_preserves_protection_and_resumes_checks():
    e, bars = fixture()
    m = Mock()
    m.check.side_effect = [MissingEvidence("NO_CURRENT_FUTURE_TRADES"), "STRADDLE_BELOW_VWAP"]
    r = outcome(e,S,bars,manager=m)
    assert r["quiet_future_cuts"] == [720] and r["last"] == 726
    m.check.side_effect = [MissingEvidence("NO_CURRENT_FUTURE_TRADES")]
    bars[720] = (11000,11100,5000,11000,2)
    assert outcome(e,S,bars,manager=m)["reason"] == "STOP"


def context(arm, minute):
    old, frame = _held(arm, minute)
    mg = object.__new__(Management)
    mg.s, mg.arm, mg.expiry, mg.thesis = S, arm, S.day, old["thesis"]
    mg.common, mg.bars, mg.chain = frame, frame["bars"], {}
    return mg


def test_real_pair_and_strict_s1_age_boundary():
    mg = context("S1",595)
    assert mg.check(595,589,11000,10000) == "STRADDLE_BELOW_VWAP"
    assert mg.check(595,590,11000,10000) is None


def test_s6_no_phantom_partial_and_strict_wick_buffer():
    mg = context("S6",605)
    _paint(mg.bars[mg.common["future"]["contract_key"]],600,2499700)
    _paint(mg.bars[S.index_key],605,mg.thesis["wick"]-500)
    assert mg.check(605,596,11000,10000) is None
    _paint(mg.bars[S.index_key],605,mg.thesis["wick"]-501)
    assert mg.check(605,596,11000,10000) == "TRAP_WICK_BREACHED"


def test_real_s2_uses_same_leg_15_minutes_back_and_does_not_bridge_missing_oi():
    from scripts.astra_history_directional import snapshots
    mg = context("S2",665)
    key = mg.thesis["contract_key"]
    token = key.rsplit("|",1)[0]
    mg.strike = 2500000
    def rows(last):
        return [dict(ts=S.at(m-1), captured_at_ms=S.at(m)-2000, received_at_ms=S.at(m)-1000,
                     strikes=[dict(strike=25000, ce=dict(instrument_key=token, oi=last if m==665 else 1000))])
                for m in range(645,666,5)]
    for oi, expected in ((1049,None), (1050,"OI_REVERSAL")):
        mg.chain = snapshots(S, S.day, rows(oi))
        assert mg.check(665,661,11000,10000) == expected
    del mg.chain[650]
    with pytest.raises(MissingEvidence, match="OI_EXIT_UNAVAILABLE"):
        mg.check(665,661,11000,10000)
