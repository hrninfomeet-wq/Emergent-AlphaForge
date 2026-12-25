"""Anchored prefixes never consume future spot or premium bars."""

import pytest

from app.option_engine.config import GRACE_MS, Session
from app.option_engine.strategies import s3_compression as base, s3_early as early, s3_pullback as fixed
from app.option_engine.terms import MissingEvidence
from tests.test_astra_s3_pullback import contracts, window


@pytest.mark.parametrize("s,up", [(Session("NIFTY","2026-12-29"),True),
                                 (Session("SENSEX","2026-12-31"),False)])
@pytest.mark.parametrize("m", [660,661,662,663,664,665,806,810])
def test_same_anchors_and_no_future_on_either_side(s, up, m):
    end = early.aligned(m)
    width = 5-(end-m)
    assert 1 <= width <= 5 and end % 5 == 0
    full = window(s,end,up)
    rows = full[:20+width]
    last = rows[-1]
    rows[-1] = dict(full[-1], end_ms=last["end_ms"], received_ms=last["received_ms"])
    clock = s.at(m)+GRACE_MS
    setup = early.pattern(s,m,rows,clock)
    side = "CE" if up else "PE"
    assert setup["side"] == side and setup["resumption_minutes"] == width
    assert setup["trend"]["end_ms"] == s.at(end-10)
    assert setup["context"]["end_ms"] == s.at(m)
    pair, series = contracts(s,m,side)
    assert pair == base.pin(s,end,rows[9],list(pair.values()),s.at(end-15))
    candidate = early.confirm(s,m,setup,pair,series)
    assert candidate["floor_paise"] == 960 and candidate["contract_key"] == pair[side]["contract_key"]
    if m == end:
        control = fixed.confirm(s,m,fixed.pattern(s,m,rows,clock),pair,series)
        assert all(candidate[k] == v for k,v in control.items() if k not in ("version","family"))
    else:
        with pytest.raises(MissingEvidence):
            early.pattern(s,m,full,clock)
        assert early.pattern(s,m,full[:20+width],clock) is None
    with pytest.raises(MissingEvidence):
        early.pattern(s,m,rows,clock-1)
    with pytest.raises(MissingEvidence):
        early.confirm(s,m,dict(setup,aligned_minute=end+5),pair,series)
    other = series[pair["PE" if up else "CE"]["contract_key"]]
    other[-1-width]["close"] = 800
    with pytest.raises(MissingEvidence,match="NO_OPPOSITE_WEAKNESS"):
        early.confirm(s,m,setup,pair,series)
    other[-1-width]["close"] = 1000
    chosen = series[candidate["contract_key"]]
    chosen[-width]["open"] = 1200
    with pytest.raises(MissingEvidence,match="NO_PREMIUM_STRENGTH"):
        early.confirm(s,m,setup,pair,series)
    chosen[-width]["open"] = 1000
    chosen[0]["volume"] = 0
    with pytest.raises(MissingEvidence,match="INVALID_TRADED_BAR"):
        early.confirm(s,m,setup,pair,series)


def test_prefix_vwap_uses_only_the_completed_resumption_bars():
    s,m = Session("NIFTY","2026-12-29"),662
    rows = window(s,665)[:22]
    rows[-1].update(open=10500,high=10600,low=10400,close=10500)
    setup = early.pattern(s,m,rows,s.at(m)+GRACE_MS)
    pair, series = contracts(s,m,"CE")
    premium = series[pair["CE"]["contract_key"]]
    premium[-3].update(high=2500,volume=1000000)
    assert early.confirm(s,m,setup,pair,series)["floor_paise"] == 960
    premium[-2].update(high=2500,volume=1000000)
    with pytest.raises(MissingEvidence, match="NO_PREMIUM_STRENGTH"):
        early.confirm(s,m,setup,pair,series)
