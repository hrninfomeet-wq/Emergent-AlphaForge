"""Offline S3 comparison invariants. No trading connections."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.option_engine.config import GRACE_MS, Session
from app.option_engine.strategies.s3_reversals import FAILED, SWEEP
from app.option_engine.terms import MissingEvidence
from scripts import astra_s3_reversals as study

S = Session("NIFTY", "2026-12-22")
M = 660


def arm(net=None, gap=False):
    return dict(event=None if net is None else dict(state="PRICED", net=net),
                gaps={"MISSING_BARS": 1} if gap else {})


def test_same_week_is_one_block_and_unknown_sessions_are_never_zero():
    days, baseline = [], {}
    for date, sym, left, right, ref in (
        ("2026-12-22", "NIFTY", arm(500), arm(200), arm()),
        ("2026-12-24", "SENSEX", arm(), arm(-100), arm(300)),
        ("2026-12-29", "NIFTY", arm(700, True), arm(), arm(900)),
        ("2026-12-31", "SENSEX", arm(), arm(), arm(None, True)),
    ):
        days.append(dict(day=date, symbol=sym, arms={FAILED:left, SWEEP:right}))
        baseline[date, sym] = dict(event=ref["event"], counts=ref["gaps"])
    assert study.comparable(dict(event={"state":"PATH_GAP"}, gaps={})) is None
    assert study.comparison([], FAILED, baseline) == {"sessions":0}
    assert study.comparison(days, FAILED, baseline, draws=100) == dict(
        sessions=2, weeks=1, trades=1, baseline_trades=1, net=500, baseline_net=300,
        difference=200, vs_cash=[250,250], vs_compression=[100,100])
    result = study.comparison(days, SWEEP, baseline, draws=100)
    assert result["sessions"] == 3 and result["weeks"] == 2
    assert result == study.comparison(days[::-1], SWEEP, baseline, draws=100)
    assert study.common_panel(days, baseline) == dict(sessions=2, results={
        FAILED:dict(trades=1, net=500), SWEEP:dict(trades=2, net=100),
        "compression":dict(trades=1, net=300)})


def test_original_receipts_include_strike_anchor_and_exclude_late_revisions():
    spot = {m: (10000,10100,9900,10000) for m in range(M-15,M+1)}
    rows = [dict(instrument=S.symbol, ts=S.at(i-1), bar_status="final", open=100, high=101,
                 low=99, close=100, available_ms=S.at(i)+GRACE_MS) for i in spot]
    db = SimpleNamespace(candles_1m=SimpleNamespace(find=lambda query: rows))
    assert study.timed_match(db, S, M, spot) == "INDEX_VERIFIED"
    rows[0]["available_ms"] += 1
    assert study.timed_match(db, S, M, spot) == "MISSING_CLOCK"
    original = dict(rows[0], available_ms=S.at(M-15))
    rows[0].update(close=101, bar_history=[original])
    assert study.timed_match(db, S, M, spot) == "INDEX_VERIFIED"
    original["close"] = 99
    assert study.timed_match(db, S, M, spot) == "DIFFERENT_VERSION"
    original["available_ms"] -= 1
    assert study.timed_match(db, S, M, spot) == "MISSING_CLOCK"


def test_warehouse_needs_distinct_receipts_and_uses_latest_retrieval():
    keys = ["CE","PE"]
    rows = [dict(contract_key=k, ts=S.at(i), last_retrieved_at=S.at(i+1)+GRACE_MS)
            for i in range(M-15,M) for k in keys]
    db = SimpleNamespace(options_1m=SimpleNamespace(find=lambda *args: rows))
    assert study.warehouse_clocks(db, S, M, keys) == 30
    rows[0]["first_ingested_at"] = rows[0]["last_retrieved_at"]
    rows[0]["last_retrieved_at"] += 1
    rows.append(rows[-1])
    assert study.warehouse_clocks(db, S, M, keys) == 29


@pytest.mark.parametrize("initial,expected,gap", [
    (None,M,False), ("NO_OPPOSITE_WEAKNESS",M+5,False), ("MISSING_BARS",M+5,True)])
def test_no_second_try_for_an_unpriced_setup(monkeypatch, initial, expected, gap):
    spot = {i:(10000,10100,9900,10000) for i in range(M-15,M+23)}
    monkeypatch.setattr(study, "CUTS", [M, M+5, M+10])
    monkeypatch.setattr(study.market, "rows", lambda *args: spot)
    monkeypatch.setattr(study.market, "ladder", lambda *args: {})
    monkeypatch.setattr(study.rule, "pattern", lambda *args: dict(side="PE",family=FAILED))
    attempts = []

    def select(db, root, s, m, setup, anchor, terms, paths, model):
        assert model is study.rule
        attempts.append(m)
        assert anchor["end_ms"] == s.at(m-15)
        if initial and m == M:
            raise MissingEvidence(initial)
        return {}, setup

    monkeypatch.setattr(study, "first_candidate", select)
    monkeypatch.setattr(study, "price_event", lambda db,s,m,*args: dict(
        day=s.day, symbol=s.symbol, minute=m, contract_key="PE|test", state="ENTRY_UNPRICED",
        books={}, index_versions="MISSING_CLOCK", warehouse_timely=0))
    d = study.replay(None, Path("."), S)
    row = d["arms"][FAILED]
    assert attempts == ([M,M+5] if initial else [M])
    assert row["event"]["minute"] == expected and bool(row["gaps"]) == gap
    assert study.comparable(row) is None and study.comparable(d["arms"][SWEEP]) == 0
    report = study.score_rows([d], FAILED)
    assert report["signals"] == 1 and report["priced"] == 0
    assert report["spot_all"]["observed"] == 3 and report["spot_first"]["observed"] == 1
