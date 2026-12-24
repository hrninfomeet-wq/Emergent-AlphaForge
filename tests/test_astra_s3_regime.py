"""Separate simulated candles from recorded receipt versions and later observations."""
from copy import deepcopy
from pathlib import Path

import pytest

from app.option_engine.config import GRACE_MS, MINUTE, Session
from app.option_engine.terms import MissingEvidence
from scripts import astra_s3_regime as study

S = Session("NIFTY", "2026-12-22")
M = study.s3.FIRST


def prices():
    spot = {m: (10000, 10100, 9900, 10000) for m in range(M-14, M+13)}
    for i in [M-1, M]:
        spot[i] = (10000, 10500, 10000, 10400)
    spot[M+12] = (10100, 10500, 10000, 10400)
    return spot


def test_forward_labels_are_frozen_before_outcome_and_unknowns_are_not_losses():
    spot = prices()
    first = next(study.index_check(S, spot))
    assert first["selected"] and first["signed_bp"] == pytest.approx(100)
    del spot[M+12]
    second = next(study.index_check(S, spot))
    assert second == dict(first, signed_bp=None)
    del spot[M-5]
    third = next(study.index_check(S, spot))
    assert not third["selected"] and third["structure"] == "UNKNOWN"
    summary = study.spot_stats([first,second,third])
    assert summary["selected"] == 2 and summary["positive"] == summary["observed"] == 1


def test_point_in_time_spot_versions_use_original_clock():
    docs = []
    for m, p in prices().items():
        o,h,l,c = p
        docs.append(dict(instrument=S.symbol, ts=S.at(m)-MINUTE, open=o/100, high=h/100,
                         low=l/100, close=c/100, available_ms=S.at(m)+100, bar_status="final"))
    earlier = deepcopy(docs[0])
    docs[0].update(bar_history=[earlier], high=999, available_ms=S.at(M)+GRACE_MS+1)
    def classify():
        bars = study.recorded(S, docs, M)
        return study.s3.regime_check(S, M, "CE", bars, S.at(M)+GRACE_MS)
    assert classify()["eligible"]
    docs[0]["bar_history"] = []
    assert classify()["reason"] == "MISSING_MINUTE"
    docs[0] = earlier
    docs[0]["repair_pending_ms"] = docs[0]["available_ms"]+1
    assert not classify()["eligible"]
    docs[0].pop("repair_pending_ms")
    docs[0].pop("available_ms")
    assert not classify()["eligible"]


def test_missing_or_reordered_checkpoint_rejected_before_io():
    for days in [[], [dict(day=S.day, symbol=S.symbol)]*2,
                 [dict(day=S.day, symbol=S.symbol), dict(day="2026-12-01", symbol=S.symbol)]]:
        with pytest.raises(MissingEvidence, match="INVALID_CHRONOLOGY"):
            study.evaluate(None, None, days)


def test_stop_cost_and_delay_drift_fail_closed(monkeypatch):
    path = {i:(1000, 1005, 995, 1000, 100) for i in range(M-1,M+13)}
    monkeypatch.setattr(study.price, "series", lambda *args: path)
    e = dict(strategy="S3", minute=M, symbol=S.symbol, day=S.day, expiry=S.day,
             lot_size=65, tick_paise=5, premium_paise=1000, structural_stop_paise=800,
             decision_ms=S.at(M)+GRACE_MS)
    event = study.score(S, e, path)
    study.confirmed_prices(None, Path("."), S, event)
    for change in (dict(stop=0), dict(net_stress=1), dict(delayed={})):
        with pytest.raises(MissingEvidence, match="REPLAY_MISMATCH"):
            study.confirmed_prices(None, Path("."), S, dict(event, **change))


def test_fixed_clock_subsets_and_drawdown_include_the_first_loss():
    entries = [dict(day=d, symbol="NIFTY", side=side, net=pnl, net_stress=pnl-10, baseline=True,
                    filtered=ok, complete=True, books={}, delayed={"state":"WAIT_GAP"}, reason="TIME")
               for d,side,pnl,ok in [("2026-09-22","PE",-10,True), ("2026-10-06","CE",30,False),
                                     ("2026-10-13","PE",5,True), ("2026-11-03","PE",-8,True)]]
    samples = study.groups(entries)
    assert len(samples["later/no_october_puts"]) == 3 and len(samples["no_october"]) == 2
    assert study.stats(entries,"filtered")["drawdown"] == 13
    assert study.stats(entries,"baseline")["drawdown"] == 10
    assert study.stats(samples["no_october_puts"],"filtered")["net"] == -18
