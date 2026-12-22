"""Research profile tests for SENSEX, independent of a running database."""
import json
from math import sin
from pathlib import Path

import pytest

from app.backtest import run_backtest
from app.chart_analysis import _frame, analysis_catalog, analyze_closed_bars, research_strategies
from app.chart_sensex_fibonacci import ID, PARAMS, PROFILE
from app.chart_strategy_ledger import StrategyLedger, session_times
from app.indicators import precompute_all_indicators
from app.regime import classify_regime_series
from app.strategies.plugins.fibonacci_pullback import FibonacciPullback

SENSEX = {"instrument_key": "BSE_INDEX|SENSEX", "kind": "index"}
START, END, _ = session_times("2026-12-18")
DOCS = Path(__file__).parents[1] / "docs/signal-lab"


def bars():
    def price(x):
        return 83000 + 130*sin(x/11) + 25*sin(x/2) + x*.3
    rows = []
    for start in (session_times("2026-12-17")[0], START):
        for i in range(375):
            o, c = price(len(rows)-1), price(len(rows))
            rows.append(dict(time=start+i*60, open=o, close=c, low=min(o,c)-2, high=max(o,c)+2, volume=None))
    return rows


def selected(rows, since=START):
    return research_strategies(rows, SENSEX, [ID], since)[0]


def test_catalog_isolation_and_expiry_evidence():
    for inst, tf, allowed in [
        (SENSEX, "1m", True), (SENSEX, "5m", True), (SENSEX, "15m", False),
        (dict(SENSEX, kind="option"), "1m", False),
        (dict(SENSEX, instrument_key="NSE_INDEX|Nifty 50"), "1m", False),
    ]:
        catalog = {s["id"]: s for s in analysis_catalog(inst, tf)["strategies"]}
        assert catalog[ID]["available"] == allowed
        assert bool(catalog[ID]["reason"]) != allowed
        assert "preset" not in catalog["fibonacci_pullback"]
        if allowed:
            assert [s["id"] for s in catalog.values() if s.get("preset") and s["available"]] == [ID]
    report = json.loads((DOCS / "sensex-results.json").read_text(encoding="utf8"))
    fib = report["fibonacci_pullback"]
    assert len(report) == 6 and fib["name"] == PROFILE["name"] and PARAMS == fib["params"]
    assert PARAMS != FibonacciPullback().default_params()
    assert max(report, key=lambda k: report[k]["selection"]["all"]["worst"]) == "fibonacci_pullback"
    for field in ("net", "stress"):
        assert f"{abs(fib['selection']['all'][field]):,.2f}" in PROFILE["follow_up"]
    assert [s["dte"] for s in PROFILE["expiry"]] == [0, 1, 2]
    for s in PROFILE["expiry"]:
        dte = str(s["dte"])
        ranked = {}
        for key, data in report.items():
            stats = data["selection"][dte]
            if stats["complete"] >= max(30, .95 * stats["attempts"]):
                ranked[key] = min(stats[k] for k in ("net", "stress", "delayed", "ex_best"))
        leader = max(ranked, key=ranked.get)
        assert s["strategy"].lower().replace("-", " ").replace(" ", "_") == leader
        for period, prefix in (("selection", ""), ("december", "later_")):
            stats = report[leader][period][dte]
            assert (s[prefix+"trades"], s[prefix+"dates"], s[prefix+"net"]) == (
                stats["closed"], stats["dates"], stats["net"])


def test_chart_matches_saved_backtest_and_ignores_future_bars():
    rows = bars()
    df = precompute_all_indicators(_frame(rows), PARAMS)
    df["regime"] = classify_regime_series(df)
    result = run_backtest(df, FibonacciPullback(), PARAMS, instrument="SENSEX",
                          trade_window_start="09:25", trade_window_end="14:45",
                          pretrade_filters={"min_confidence_score": 60,
                                            "allowed_regimes": ["TREND", "TREND_EXPANDING", "MIXED"]})
    trades = [t for t in result["trades"] if t["entry_ts"] >= START*1000]
    markers = selected(rows)["signals"]
    assert {m["direction"] for m in markers} == {"CE", "PE"}
    assert [(m["time"], m["direction"], m["entry"]) for m in markers] == [
        (t["entry_ts"]//1000, t["direction"], t["entry_price"]) for t in trades]
    assert all(y["time"]-x["time"] >= 26*60 for x,y in zip(markers, markers[1:]))
    assert analyze_closed_bars(rows, SENSEX, "1m", ID)["strategy"]["signals"] == markers
    first = markers[0]
    assert selected([bar for bar in rows if bar["time"] <= first["time"]])["signals"] == [first]
    assert selected(rows, first["time"]+60)["signals"] == markers[1:]
    assert not selected(rows[:375]+rows[376:])["signals"]
    assert not selected(rows[375:])["signals"]
    early = session_times("2026-11-08")[0]
    shortened = [dict(b, time=early+i*60) for i,b in enumerate(rows[:70])]
    assert selected(shortened,early)["status"] == "unavailable"


@pytest.mark.asyncio
async def test_close_and_replay_on_both_chart_timeframes(monkeypatch):
    rows = bars()
    class DB:
        chart_strategy_signals = None
    ledger = StrategyLedger(DB(), clock=lambda: END)
    async def stored(*_):
        return rows
    monkeypatch.setattr(ledger, "_bars", stored)
    signal = selected(rows)["signals"][0]
    cutoff = signal["time"]+60
    assert cutoff % 300 == 0
    before, _ = await ledger.replay(SENSEX, "1m", [ID], cutoff-60, None)
    assert not before[0]["signals"]
    one = await ledger.replay(SENSEX, "1m", [ID], cutoff, None)
    assert one == await ledger.replay(SENSEX, "5m", [ID], cutoff, None)
    record, = one[1]["records"]
    assert record["strategy_id"] == ID and record["origin"] == "replay"
    assert record["decision_time"] == cutoff and record["status"] == "active"
