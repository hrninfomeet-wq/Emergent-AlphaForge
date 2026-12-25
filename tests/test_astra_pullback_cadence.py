"""Only the study clock may change across the two S3 schedules."""

import pytest

from app.option_engine.config import GRACE_MS, Session
from app.option_engine.strategies import s3_compression as base, s3_pullback as rule
from app.option_engine.terms import MissingEvidence
from tests.test_astra_s3_pullback import contracts, window
from tools import astra_pullback_cadence as ab


@pytest.mark.parametrize("s,up", [(Session("NIFTY", "2026-12-29"), True),
                                 (Session("SENSEX", "2026-12-31"), False)])
@pytest.mark.parametrize("m", [660, 661, 662, 663, 664, 809, 810])
def test_rolling_keeps_the_ordered_windows_and_paired_legs(s, up, m):
    clock = s.at(m)+GRACE_MS
    side = "CE" if up else "PE"
    rows = window(s, m, up)
    setup = ab.pattern(s, m, rows, clock)
    assert setup["side"] == side and setup["trend"]["as_of_ms"] == s.at(m-10)+GRACE_MS
    pair, bars = contracts(s, m, side)
    terms = list(pair.values())
    assert ab.pin(s,m,rows[9],terms,s.at(m-15)) == pair
    if m % 5 == 0:
        assert setup == rule.pattern(s,m,rows,clock)
        assert pair == base.pin(s,m,rows[9],terms,s.at(m-15))
    else:
        with pytest.raises(MissingEvidence):
            rule.pattern(s,m,rows,clock)
    paths = {k:{m-15+i:tuple(r[f] for f in ("open","high","low","close","volume"))
                for i,r in enumerate(series)} for k,series in bars.items()}
    expected = rule.confirm(s,m,setup,pair,bars)
    assert ab.confirm(s,m,setup,pair,paths) == expected
    for path in paths.values():
        path[m] = None  # even a partial read of the forming minute would fail
    assert ab.confirm(s,m,setup,pair,paths) == expected
    del paths[pair[side]["contract_key"]][m-1]
    with pytest.raises(MissingEvidence):
        ab.confirm(s,m,setup,pair,paths)
    with pytest.raises(MissingEvidence):
        ab.pin(s,m,rows[9],terms,s.at(m-15)+1)
    rows[5]["received_ms"] += GRACE_MS+1
    with pytest.raises(MissingEvidence):
        ab.pattern(s,m,rows,clock)


def test_unpriced_earlier_decisions_consume_the_slot(monkeypatch):
    s = Session("NIFTY", "2026-12-29")
    candles, paths, terms = {}, {}, []
    for m, up in ((661,True), (690,False)):
        candles.update(enumerate(window(s,m,up),m-24))
        pair, bars = contracts(s,m,"CE" if up else "PE")
        terms = list(pair.values())
        for k, rows in bars.items():
            paths.setdefault(k, {}).update({m-15+i:tuple(r[f] for f in ("open","high","low","close","volume"))
                                           for i,r in enumerate(rows)})

    def score(_db, _s, m, _spot, pair, candidate, _paths, _width):
        return dict(state="ENTRY_UNPRICED", delayed={"state":"WAIT_GAP"}, minute=m, side=candidate["side"],
                    contract_key=candidate["contract_key"])

    monkeypatch.setattr(ab.study,"price_event",score)
    day = ab.replay(None, None, s, candles, terms, paths)
    assert day["arms"]["1m"]["event"]["minute"] == 661
    assert day["arms"]["5m"]["event"]["minute"] == 690
    assert ab.timing([day])["counts"]["changed_side"] == 1
    assert ab.matched([day], True)["sessions"] == 0


def test_same_anchored_opportunity_can_precede_the_full_confirmation(monkeypatch):
    s, end = Session("NIFTY", "2026-12-29"), 665
    candles = dict(enumerate(window(s,end),end-24))
    candles[661].update(open=10500,high=10600,low=10400,close=10500)
    pair, _ = contracts(s,end,"CE")
    paths = {}
    for side, term in pair.items():
        key = term["contract_key"]
        final = 1200 if side == "CE" else 800
        paths[key] = {i:(1000,1200,800,final if i in (660,664) else 1000,65) for i in range(646,665)}

    def score(_db, _s, m, spot, _pair, candidate, _paths, width):
        assert m in (661,665) and min(spot) == 641 and max(spot) == m
        assert len(spot) == width == m-640
        return dict(state="ENTRY_UNPRICED", delayed={"state":"WAIT_GAP"}, minute=m,
                    side=candidate["side"], contract_key=candidate["contract_key"])

    monkeypatch.setattr(ab.study, "price_event", score)
    day = ab.replay(None, None, s, candles, list(pair.values()), paths, anchored=True)
    assert day["arms"]["1m"]["event"]["minute"] == 661
    assert day["arms"]["5m"]["event"]["minute"] == 665
    assert ab.timing([day])["within_minutes"] == {4: 1}
