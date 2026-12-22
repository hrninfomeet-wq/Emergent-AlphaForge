"""Regression tests for matched one-lot Premium Signals research."""
import gzip
import json
import sys
from types import SimpleNamespace

import pytest

from scripts.research import premium_compare as compare


def trade(day, when, net):
    return dict(day=day, symbol="NIFTY", status="closed", exit_ms=when, net=net, fees=.01)


def test_realized_cash_is_order_invariant_and_counts_idle_sessions():
    rows = [trade("2026-01-02", 2, -15), trade("2026-01-02", 2, 10),
            trade("2026-01-02", 1, -2), trade("2026-01-02", 3, 0),
            dict(day="2026-01-05", status="no_setup")]
    summary = compare.summarize(rows)
    assert summary == compare.summarize(rows[::-1])
    assert (summary["sessions"], summary["active_days"], summary["trades_per_day"]) == (2, 1, 2)
    assert (summary["net"], summary["drawdown"], summary["expectancy"]) == (-7, 7, -1.75)
    assert (summary["avg_win"], summary["avg_loss"], summary["win_pct"]) == (10, -8.5, 25)
    assert summary["profit_factor"] == round(10 / 17, 4)
    assert compare.summarize([])["trades_per_day"] is None
    gap = compare.summarize([dict(day="2026-01-05", status="unresolved")])
    assert gap["trades_per_day"] == 0 and gap["profit_factor"] is None and gap["expectancy"] is None


def test_regime_expiry_priority_gap_and_exact_half():
    record = dict(date="2026-01-02", expiry="2026-01-06",
                  spot=[dict(time=i * 60, open=10, high=13, low=9, close=12) for i in range(346)])
    assert compare.regime(record, 0) == "trending"
    record["spot"][-1]["close"] = 11
    assert compare.regime(record, 0) == "choppy"
    record["spot"].pop()
    assert compare.regime(record, 0) == "unknown"
    record["expiry"] = record["date"]
    assert compare.regime(record, 0) == "expiry"


@pytest.mark.parametrize("day,fees", [("2026-03-31", 10.06), ("2026-04-01", 12.81)])
def test_cash_check_independent_of_strategy(day, fees):
    row = dict(day=day, contract="example", symbol="NIFTY", entry=100, exit=110, lot=50,
               fees=fees, net=round(500 - fees, 2))
    compare.cash_check(row)
    with pytest.raises(ValueError, match="Cash mismatch"):
        compare.cash_check(dict(row, net=500))


def test_matched_inputs_and_frozen_months(tmp_path, monkeypatch):
    calls = []

    def fake(*args, **kwargs):
        calls.append((args, kwargs))
        return "no_setup", None

    monkeypatch.setattr(compare.baseline, "evaluate", fake)
    monkeypatch.setitem(sys.modules, "app.premium_flow", SimpleNamespace(evaluate_flow=fake))
    source = tmp_path / "mini.gz"
    with gzip.open(source, "wt") as f:
        for period, day in [("development", "2026-03-31"), ("validation", "2026-04-01"),
                            ("test", "2026-08-03")]:
            r = dict(date=day, expiry=day, period=period, spot=[], bars=[], vix=[], symbol="SENSEX",
                     strike=81200, side="PE", lot=20, contract="test")
            f.write(json.dumps(r) + "\n")
    development = list(compare.replay(source, compare.PROFILES, False))
    assert len(development) == 4 and all(r["period"] == "development" for r in development)
    calls.clear()
    rows = list(compare.replay(source, ("strict",), True))
    assert len(calls) == len(rows) == 12
    for (base, bk), (flow, fk) in zip(calls[::2], calls[1::2]):
        assert base == flow and bk["spread"] == fk["spread"]
        assert fk["previous"] is None and fk["profile"] == "strict"
    result = compare.report(rows)
    assert set(result) == {"baseline_40bp", "strict_40bp", "baseline_80bp", "strict_80bp"}
    for sections in result.values():
        assert sections["oos"]["all"]["sessions"] == 2
        assert sections["2026-04"]["SENSEX_expiry"]["sessions"] == 1
        assert sections["2026-08"]["SENSEX"]["trades_per_day"] == 0

def test_previous_levels_require_full_immediately_preceding_session(tmp_path, monkeypatch):
    from datetime import date

    previous = []

    def fake(*args, **kwargs):
        if "previous" in kwargs:
            previous.append(kwargs["previous"])
        return "no_setup", None

    monkeypatch.setattr(compare.baseline, "evaluate", fake)
    monkeypatch.setitem(sys.modules, "app.premium_flow", SimpleNamespace(evaluate_flow=fake))
    source = tmp_path / "previous.gz"
    with gzip.open(source, "wt") as f:
        for day, count in [("2026-01-02", 375), ("2026-01-05", 346), ("2026-01-06", 346)]:
            start = compare.opening(date.fromisoformat(day)) // 1000
            spot = [dict(time=start + i * 60, open=10, high=15, low=3, close=11) for i in range(count)]
            r = dict(date=day, expiry=day, period="development", spot=spot, bars=[], vix=[], symbol="NIFTY",
                     strike=25000, side="CE", lot=65, contract="example")
            f.write(json.dumps(r) + "\n")
    list(compare.replay(source, ("guarded",), False))
    assert previous == [None, (15, 3), None]


def test_verifier_rejects_unmatched_rows_and_wrong_drawdown(monkeypatch):
    from scripts.research import verify_premium_compare as verifier

    monkeypatch.setattr(verifier, "check", lambda db, row: None)
    row = dict(trade("2026-04-01", 10, -4.25), side="CE", strike=25000,
               expiry="2026-04-07", lot=65, contract="test", regime="trending",
               spread=.004, period="validation", model="baseline")
    other = dict(row, model="guarded")
    results = compare.report([row, other])
    assert verifier.verify(None, [row, other], results) == {"baseline_40bp": 1, "guarded_40bp": 1}
    with pytest.raises(AssertionError):
        verifier.verify(None, [row, dict(other, strike=25050)], results)
    results["guarded_40bp"]["2026-04"]["NIFTY_trending"]["drawdown"] = 0
    with pytest.raises(AssertionError):
        verifier.verify(None, [row, other], results)
