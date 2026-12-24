"""Frozen breakout, held level, strict continuation and premium checks."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.option_engine.config import GRACE_MS, Session
from app.option_engine.strategies import s3_pullback as rule
from app.option_engine.terms import MissingEvidence
from scripts import astra_s3_pullback as runner
from scripts import astra_s3_reversals as study
from scripts.astra_s3_morning import bar

S = Session("NIFTY", "2026-12-22")
M = 660


def window(s=S, m=M, up=True):
    route = [10000]*13 + [10400,10400] + [10300,10200,10100,10200,10200] + [10200]*4 + [10500]
    rows = []
    for i, close in enumerate(route):
        p = close if up else 20000-close
        rows.append(bar(s, m-24+i, s.index_key, (p,p+100,p-100,p)))
    return rows


def decide(rows, s=S, m=M):
    return rule.pattern(s, m, rows, s.at(m)+GRACE_MS)


def contracts(s, m, side):
    pair, paths = {}, {}
    for i, leg in enumerate(("CE","PE")):
        token = f"{s.study.segment}|{i+1}"
        key = token+"|"+s.day
        pair[leg] = dict(side=leg, instrument_key=token, contract_key=key, strike_paise=10000,
                         lot_size=65, tick_paise=5)
        end = 1200 if leg == side else 800
        paths[key] = [bar(s, j, key, (1000,1200,800,end if j==m else 1000,65))
                      for j in range(m-14,m+1)]
    return pair, paths


@pytest.mark.parametrize("s", [S, Session("SENSEX","2026-12-24")])
@pytest.mark.parametrize("m", [660,810])
@pytest.mark.parametrize("up", [True,False])
def test_held_break_at_its_own_clock_and_exact_pair(s, m, up):
    setup = decide(window(s, m, up), s, m)
    assert setup["side"] == ("CE" if up else "PE")
    assert setup["level_paise"] == (10100 if up else 9900)
    assert setup["pullback_edge_paise"] == (10400 if up else 9600)
    assert setup["trend"]["structure"] == "HELD_BREAK"
    assert setup["trend"]["as_of_ms"] == s.at(m-10)+GRACE_MS
    assert setup["context"]["end_ms"] == s.at(m)
    assert setup["context"]["structure"] != "HELD_BREAK"  # No second shape filter
    pair, paths = contracts(s, m, setup["side"])
    entry = rule.confirm(s, m, setup, pair, paths)
    assert entry["contract_key"] == pair[setup["side"]]["contract_key"]
    assert entry["floor_paise"] == 960


@pytest.mark.parametrize("i,value", [
    (13,10000),  # Only one close over the level
    (12,9800),   # Two-sided break
    (16,10000),  # Failed level during pullback
    (21,10000),  # Failed level during resumption
    (19,10400),  # No retreat
    (24,10400),  # Touching the pullback high
    (24,10300),  # Insufficient resumption
])
@pytest.mark.parametrize("up", [True,False])
def test_no_late_rescue(i, value, up):
    rows = window(up=up)
    p = value if up else 20000-value
    rows[i].update(open=p, high=p, low=p, close=p)
    assert decide(rows) is None


def test_missing_late_wrong_session_and_future_bars():
    rows = window()
    for broken in (rows[1:], rows+[rows[-1]], [rows[1]]+rows[1:]):
        with pytest.raises(MissingEvidence):
            decide(broken)
    for idx in (0,14,15,24):
        rows = window()
        rows[idx]["received_ms"] += GRACE_MS+1
        with pytest.raises(MissingEvidence, match="INVALID_RECEIPT"):
            decide(rows)
    rows = window()
    rows[-1]["session"] = "2026-12-21"
    with pytest.raises(MissingEvidence, match="INVALID_SPOT_INPUT"):
        decide(rows)
    with pytest.raises(MissingEvidence, match="INVALID_PULLBACK_CUT"):
        rule.pattern(S,M,window(),S.at(M)+GRACE_MS+1)


@pytest.mark.parametrize("change,reason", [
    ("late","INVALID_RECEIPT"), ("missing","MISSING_BARS"), ("flat","NO_OPPOSITE_WEAKNESS"),
    ("weak","NO_PREMIUM_STRENGTH"), ("other","INVALID_PAIR"), ("clock","WRONG_SETUP")])
def test_both_legs_required(change, reason):
    setup = decide(window())
    pair, paths = contracts(S,M,"CE")
    ce, pe = [paths[pair[k]["contract_key"]] for k in ("CE","PE")]
    if change == "late":
        pe[0]["received_ms"] += GRACE_MS+1
    if change == "missing":
        ce.pop(0)
    if change == "flat":
        pe[-1]["close"] = pe[9]["close"]
    if change == "weak":
        ce[-1]["close"] = ce[-5]["open"]
    if change == "other":
        pair["PE"]["strike_paise"] += 5000
    if change == "clock":
        setup["trend"]["as_of_ms"] += 1
    with pytest.raises(MissingEvidence, match=reason):
        rule.confirm(S,M,setup,pair,paths)


def test_recording_must_cover_the_early_regime_too():
    prices = {i: (10000,10100,9900,10000) for i in range(M-24,M+1)}
    rows = [dict(instrument=S.symbol, ts=S.at(i-1), bar_status="final", open=100, high=101,
                 low=99, close=100, available_ms=S.at(i)+GRACE_MS) for i in prices]
    db = SimpleNamespace(candles_1m=SimpleNamespace(find=lambda q: rows))
    assert study.timed_match(db,S,M,prices,25) == "INDEX_VERIFIED"
    rows[0]["close"] = 99
    assert study.timed_match(db,S,M,prices,25) == "DIFFERENT_VERSION"
    rows[0]["available_ms"] += 1
    assert study.timed_match(db,S,M,prices,25) == "MISSING_CLOCK"


def test_pullback_replay_isolated_from_later_prices(monkeypatch):
    spot = {M-24+i: tuple(r[k] for k in ("open","high","low","close"))
            for i,r in enumerate(window())}
    monkeypatch.setattr(study, "CUTS", [M])
    monkeypatch.setattr(study.market, "rows", lambda *args: spot)
    monkeypatch.setattr(study.market, "ladder", lambda *args: {})
    pair, paths = contracts(S,M,"CE")
    monkeypatch.setattr(study.base, "pin", lambda *args: pair)
    def series(db, root, meta, s):
        bars = paths[meta["contract_key"]]
        result = {M-15+i:tuple(r[k] for k in ("open","high","low","close","volume"))
                  for i,r in enumerate(bars)}
        result[M] = (0,0,0,0,0)  # Post-decision sentinel must not reach confirmation
        return result
    monkeypatch.setattr(study.price, "series", series)
    def unpriced(db,s,m,prices,terms,candidate,options,width):
        assert candidate["side"] == "CE" and width == 25
        return dict(state="ENTRY_UNPRICED")
    monkeypatch.setattr(study,"price_event",unpriced)
    d = study.replay(None,Path("."),S,rule)
    arm = d["arms"][rule.FAMILY]
    assert arm["counts"] == {"SETUP":1} and study.comparable(arm) is None
    spot.pop(M-24)
    d = study.replay(None,Path("."),S,rule)
    assert d["arms"][rule.FAMILY]["gaps"] == {"SPOT_MISSING_BARS":1}


def test_frozen_source_guard(monkeypatch):
    monkeypatch.setattr(runner,"REGIME_SHA256","changed")
    with pytest.raises(MissingEvidence, match="REGIME_DRIFT"):
        runner.main()
