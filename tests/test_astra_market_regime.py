"""Market evidence is a description, never a signal or a source of missing prices."""
from copy import deepcopy

from bson.int64 import Int64
import pytest

from app.option_engine import market_regime as regime
from app.option_engine.config import GRACE_MS, MINUTE, Session
from app.option_engine.strategies.s3_compression import regime_check
from app.option_engine.terms import MissingEvidence

S = Session("NIFTY", "2026-12-22")
M = 710
CUT = S.at(M) + GRACE_MS


def bars(closes=(100, 100, 100, 104, 105), s=S, m=M):
    # First two spans are 6 and 4. Initial boundaries 97 and 103.
    rows = []
    for i, c in enumerate([100]*10+list(closes)):
        end = s.at(m-14+i)
        margin = 3 if i < 5 else 2 if i < 10 else 1
        rows.append(dict(key=s.index_key, final=True, end_ms=end, received_ms=end+500,
                         open=100, high=max(100,c)+margin, low=min(100,c)-margin, close=c))
    return rows


@pytest.mark.parametrize("closes,kind,bias,activity", [
    ((100,100,100,104,105), "HELD_BREAK", "UP", "EXPANDING"),
    ((100,100,100,96,95), "HELD_BREAK", "DOWN", "EXPANDING"),
    ((100,100,100,103,104), "INITIAL_BREAK", "UP", "BALANCED"),
    ((100,100,100,97,95), "INITIAL_BREAK", "DOWN", "EXPANDING"),
    ((95,96,100,100,97), "FAILED_BREAK", "DOWN", "EXPANDING"),
    ((105,100,100,102,103), "FAILED_BREAK", "UP", "EXPANDING"),
    ((95,100,100,105,106), "TWO_SIDED_BREAK", None, "EXPANDING"),
    ((105,96,100,100,100), "TWO_SIDED_BREAK", None, "EXPANDING"),
    ((100,100,100,100,100), "INSIDE_RANGE", None, "CONTRACTING"),
    ((100,100,100,97,103), "INSIDE_RANGE", None, "EXPANDING"),
])
def test_closed_breaks(closes, kind, bias, activity):
    rows = bars(closes)
    before = deepcopy(rows)
    got = regime.classify(S, rows, M, CUT)
    assert (got["structure"], got["break_direction"], got["activity"]) == (kind, bias, activity)
    assert got["start_ms"] == S.at(M-15) and got["end_ms"] == S.at(M)
    assert got["received_ms"] == S.at(M)+500 and got["observation_only"]
    assert got == regime.master_view(S, rows, M, CUT)["market"]
    assert rows == before


def test_inputs_adapt_at_the_next_bar_and_rescale():
    rows = bars()
    other = Session("SENSEX", "2026-12-24")
    larger = bars(s=other)
    for row in larger:
        for k in ("open","high","low","close"):
            row[k] = Int64(row[k]*1000)
    scaled = regime.classify(other, larger, M, other.at(M)+GRACE_MS)
    assert (scaled["structure"], scaled["activity"]) == ("HELD_BREAK", "EXPANDING")
    assert scaled["spans_paise"] == [6000,4000,7000]
    rows.append(bars((100,)*5, m=M+1)[-1])
    assert regime.classify(S, rows, M+1, CUT+MINUTE)["structure"] == "FAILED_BREAK"
    assert regime.classify(S, rows, M, CUT)["structure"] == "HELD_BREAK"
    assert regime.classify(S, rows, M+2, CUT+2*MINUTE)["structure"] == "UNKNOWN"


@pytest.mark.parametrize("change", [
    {"final":False}, {"key":"other"}, {"session":"2026-12-23"}, {"symbol":"SENSEX"},
    {"open":True}, {"close":100.0}, {"high":99}, {"high":10**12}, {"low":0}, {"end_ms":CUT+1},
    {"received_ms":CUT+1}, {"received_ms":S.at(M)-1},
])
def test_bad_candle_veto(change):
    rows = bars()
    rows[-1].update(change)
    assert regime.classify(S, rows, M, CUT)["structure"] == "UNKNOWN"
    assert not regime_check(S, M, "CE", rows, CUT)["eligible"]


def test_knowledge_boundary_and_duplicates():
    rows = bars()
    rows[0]["received_ms"] = rows[0]["end_ms"]+GRACE_MS
    rows[-1]["received_ms"] = CUT
    valid = regime.classify(S, rows, M, CUT)
    assert valid["structure"] == "HELD_BREAK"
    assert valid == regime.classify(S, list(reversed(rows))+[bars(m=M+1)[-1]], M, CUT)
    assert regime.classify(S, rows, M, CUT-1)["structure"] == "UNKNOWN"
    assert regime.classify(S, rows+[rows[0]], M, CUT)["structure"] == "UNKNOWN"
    assert regime.classify(S, rows[1:], M, CUT)["structure"] == "UNKNOWN"
    rows[0]["received_ms"] += 1
    assert regime.classify(S, rows, M, CUT)["structure"] == "UNKNOWN"


def test_limits_and_causality():
    assert regime.classify(S, bars(), M, S.at(M+1))["reason"] == "WRONG_DECISION_MINUTE"
    assert regime.classify(S, bars(), M, S.at(M)-1)["reason"] == "WRONG_DECISION_MINUTE"
    assert regime.classify(S, [], 569, S.at(569))["reason"] == "WARMUP"
    assert regime.classify(S, bars(m=570), 570, S.at(570)+500)["reason"] == "COMPLETE"
    assert regime.classify(S, bars(m=941), 941, S.at(941)+500)["reason"] == "OUTSIDE_SESSION"
    closed = Session("NIFTY","2026-12-20")
    assert regime.classify(closed, bars(s=closed), M, closed.at(M)+500)["reason"] == "OUTSIDE_SESSION"


def test_s3_policy_is_separate_and_requires_both_criteria():
    assert regime_check(S, M, "CE", bars(), CUT)["eligible"]
    assert regime_check(S, M, "PE", bars(), CUT)["reason"] == "OPPOSING_BREAK"
    assert regime_check(S, M, "PE", bars((100,100,100,96,95)), CUT)["eligible"]
    no_range = bars((100,100,100,104,104))
    assert regime_check(S, M, "CE", no_range, CUT)["reason"] == "NO_RANGE_EXPANSION"
    assert regime_check(S, M, "CE", bars((100,100,100,103,105)), CUT)["reason"] == "INITIAL_BREAK"
    with pytest.raises(MissingEvidence, match="INVALID_REGIME_CUT"):
        regime_check(S, M, "CE", bars(), CUT+1)


def test_exclude_closing_auction_even_inside_nominal_session():
    s = Session("NIFTY", "2026-10-27")
    for m, reason in ((915, "COMPLETE"), (916, "OUTSIDE_SESSION"), (927, "OUTSIDE_SESSION")):
        assert regime.classify(s, bars(s=s, m=m), m, s.at(m)+500)["reason"] == reason
