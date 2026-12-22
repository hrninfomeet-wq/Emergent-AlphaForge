"""The optimized NIFTY chart must mean the same entries as its saved configuration."""
import json
from pathlib import Path

import pytest

from app import chart_atr_sigma as sigma
from app.backtest import run_backtest
from app.chart_analysis import _frame, analysis_catalog, analyze_closed_bars, research_strategies
from app.chart_strategy_ledger import StrategyLedger, session_times, signal_doc
from app.indicators import precompute_all_indicators
from app.regime import classify_regime_series
from app.strategies.plugins.atr_sigma_router import ATRSigmaRouter

NIFTY = {"instrument_key": "NSE_INDEX|Nifty 50", "kind": "index"}
DAY = "2026-12-17"
START, END, _ = session_times(DAY)


def candles(day=DAY, step=1):
    start = session_times(day)[0]
    prior = session_times("2026-12-16")[0]
    rows = []
    for base in [prior, start]:
        for i in range(375):
            p = 25000 + step * len(rows)
            rows.append(dict(time=base+i*60, close=p, high=p+(.5 if step>0 else 4),
                             low=p-(4 if step>0 else .5), open=p-step, volume=None))
    return rows


def review(bars, since=START):
    return research_strategies(bars, NIFTY, [sigma.ID], since)[0]


def test_frozen_preset_and_instrument_scope():
    saved = json.loads((Path(__file__).parents[1] / "docs/signal-lab/chart-comparison.json").read_text(encoding="utf8"))
    source, = [r for r in saved if r["strategy"] == ATRSigmaRouter.id]
    assert source["params"] == sigma.PARAMS and source["name"] == sigma.PROFILE["name"]
    assert sigma.ID != ATRSigmaRouter.id
    assert ATRSigmaRouter().default_params()["entry_family"] == 0
    for instrument, timeframe, available in [
        (NIFTY, "1m", True), (NIFTY, "5m", True), (NIFTY, "15m", False),
        (dict(NIFTY, kind="option"), "1m", False),
        (dict(NIFTY, instrument_key="BSE_INDEX|SENSEX"), "1m", False),
    ]:
        entry, = [s for s in analysis_catalog(instrument, timeframe)["strategies"] if s["id"] == sigma.ID]
        assert entry["available"] is available
        assert bool(entry["reason"]) is not available
    assert review([])["status"] == "waiting"
    assert analyze_closed_bars(candles(), NIFTY, "5m", sigma.ID)["strategy"]["status"] == "unavailable"


@pytest.mark.parametrize("step,side", [(1, "CE"), (-1, "PE"), (4, "CE")])
def test_full_backtest_entries_stop_target_and_cooldown(step, side):
    bars = candles(step=step)
    params = sigma.PARAMS.copy()
    frame = precompute_all_indicators(_frame(bars), params)
    frame["regime"] = classify_regime_series(frame)
    trades = run_backtest(frame, ATRSigmaRouter(), params, instrument="NIFTY",
                          trade_window_start="09:25", trade_window_end="14:45",
                          pretrade_filters={"min_confidence_score": 60,
                                            "allowed_regimes": ["TREND", "TREND_EXPANDING", "MIXED"]})["trades"]
    entered = [r for r in trades if r["entry_ts"] >= START*1000]
    marks = review(bars)["signals"]
    assert len(entered) == len(marks) > 1
    assert marks[0]["time"] == START+10*60
    assert [m["time"] for m in marks] == [r["entry_ts"]//1000 for r in entered]
    assert all(b["time"]-a["time"] >= 33*60 for a, b in zip(marks,marks[1:]))
    if step == 4:
        assert marks[1]["time"] - marks[0]["time"] == 33*60
    for t,m in zip(entered, marks):
        assert m["direction"] == side == t["direction"]
        assert m["entry"] == t["entry_price"]
        assert (m["stop"] < m["entry"] < m["target"] if side=="CE" else m["target"] < m["entry"] < m["stop"])
        if t["exit_reason"] == "TARGET":
            assert t["exit_price"] == pytest.approx(m["target"])
        doc = signal_doc(NIFTY["instrument_key"], sigma.ID, m, END, DAY, END)
        assert doc["deadline"] == START + 331*60
    assert analyze_closed_bars(bars, NIFTY, "1m", sigma.ID)["strategy"]["signals"] == marks


def test_partial_sessions_excluded_and_prefix_stable():
    bars = candles()
    assert not review(bars[375:])["signals"]
    assert not review(bars[:375] + bars[376:])["signals"]
    assert not review(candles("2026-12-18"), session_times("2026-12-18")[0])["signals"]
    full = review(bars)["signals"]
    prefix = review(bars[:400])
    assert prefix["signals"] == full[:1]
    assert review(bars, START+15*60)["signals"] == full[1:]
    broken = review(bars[:400]+bars[401:])
    assert broken["status"] == "waiting" and broken["signals"] == full[:1]
    assert max(broken["_evaluated"]) == START+24*60


@pytest.mark.asyncio
async def test_one_and_five_minute_views_share_the_same_closed_minute(monkeypatch):
    async def stored(*_):
        return candles()
    class DB:
        chart_strategy_signals = None
    ledger = StrategyLedger(DB(), clock=lambda: END)
    monkeypatch.setattr(ledger, "_bars", stored)
    async def at(tf, minutes):
        return await ledger.replay(NIFTY, tf, [sigma.ID], START+minutes*60, None)
    prior, _ = await at("5m", 10)
    assert prior[0]["signals"] == []
    one = await at("1m", 11)
    assert one == await at("5m", 11)
    record, = one[1]["records"]
    assert record["decision_time"] == START+11*60
    assert record["origin"] == "replay" and record["status"] == "active"
