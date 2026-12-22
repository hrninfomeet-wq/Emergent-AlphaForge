import json
import math
from datetime import datetime, timedelta, timezone

import pytest
import pandas as pd

from app.features.structures import compute_displacement, compute_swing_levels
from app.indicators import atr, detect_swing_points
from app.shadow_setups import MINUTE, developing_pattern, evaluate_setups, pattern_reference


OPEN = int(datetime(2026, 11, 19, 9, 15, tzinfo=timezone(timedelta(hours=5, minutes=30))).timestamp() * 1000)


def candle(i, o, h, l, c):
    return dict(ts=OPEN + i * MINUTE, open=o, high=h, low=l, close=c)


def flat(n):
    return [candle(i, 100, 110, 90, 100) for i in range(n)]


def mirror(bars):
    return [dict(ts=b["ts"], open=50_000-b["open"], high=50_000-b["low"],
                 low=50_000-b["high"], close=50_000-b["close"]) for b in bars]


def trend():
    bars = [candle(i, p, p + 1, p - .2, p + .5) for i in range(147) for p in [24_000 + i * 2]]
    p = bars[-1]
    bars.append(candle(147, p["close"], p["high"], p["low"] - 2, p["low"] - 1))
    bars.append(candle(148, p["low"], p["high"] - .1, p["low"] - .5, p["high"] - .1))
    bars.append(candle(149, p["high"] - .1, p["high"] + 3, p["low"], p["high"] + 2))
    return bars


def marks(response):
    return {m["setup"]: m for m in response["candidates"]}


def breadth(end, side="CE", share=.8, coverage=1):
    up = share if side == "CE" else 1 - share
    return dict(end_ms=OPEN + end * MINUTE, up=up, down=1-up, coverage=coverage, reason=None)


@pytest.mark.parametrize("symbol,side", [("NIFTY", "CE"), ("SENSEX", "PE")])
def test_matched_resumption_fires_on_first_later_cross_once(symbol, side):
    bars = trend() if side == "CE" else mirror(trend())
    history = {row["end_ms"]: row for row in [breadth(145, side), breadth(150, side, .51)]}
    assert not marks(evaluate_setups(symbol, bars[:-1], history))
    result = evaluate_setups(symbol, bars, history, slot_median_bps=8.1)
    signals = marks(result)
    assert {"breadth_resumption", "price_only_resumption"} == set(signals)
    action, control = signals["breadth_resumption"], signals["price_only_resumption"]
    assert result["regime"] in {"TREND", "TREND_EXPANDING"}
    assert action["side"] == control["side"] == side
    assert (action["kind"], control["kind"]) == ("candidate", "research")
    assert action["entry_spot"] == control["entry_spot"] == bars[-1]["close"]
    assert action["target_spot"] == control["target_spot"]
    assert action["invalid_spot"] == control["invalid_spot"]
    assert action["features"]["trend_end_ms"] == OPEN + 145 * MINUTE
    assert result["features"]["context_end_ms"] == OPEN + 150 * MINUTE
    assert result["features"]["slot_range_ratio"] == pytest.approx(result["features"]["range_5m_bps"] / 8.1)
    assert evaluate_setups(symbol, bars, history, slot_median_bps=8.1) == result
    json.dumps(result, allow_nan=False)
    p = bars[-1]["close"]
    assert not marks(evaluate_setups(symbol, bars + [candle(150, p, p + 1, p - 1, p)], history))


@pytest.mark.parametrize("arm,trigger,expected", [
    (None, breadth(150), "breadth_missing"),
    (breadth(145), None, "breadth_missing"),
    (breadth(145, coverage=.94), breadth(150), "breadth_coverage_below_95pct"),
    (breadth(145, share=.65), breadth(150), "breadth_below_two_thirds"),
    (breadth(145), breadth(150, share=.50), "breadth_majority_lost"),
    (breadth(145), dict(breadth(150), reason="late_member"), "late_member"),
    (breadth(145), dict(breadth(150), down=1.1), "breadth_invalid"),
])
def test_price_only_keeps_specific_breadth_failure(arm, trigger, expected):
    history = {r["end_ms"]: r for r in [arm, trigger, breadth(155)] if r}
    signals = marks(evaluate_setups("NIFTY", trend(), history))
    assert set(signals) == {"price_only_resumption"}
    assert signals["price_only_resumption"]["features"]["breadth_reason"] == expected


def test_present_only_snapshot_cannot_validate_an_earlier_arm():
    bars = trend()
    for untrusted in [breadth(150), dict(up=.80, down=.2, coverage=1)]:
        signals = marks(evaluate_setups("NIFTY", bars, untrusted))
        assert signals["price_only_resumption"]["features"]["breadth_reason"] == "breadth_missing"
        assert "breadth_resumption" not in signals
    earlier = evaluate_setups("NIFTY", bars[:-1], {breadth(150)["end_ms"]: breadth(150)})
    assert earlier["features"]["context_end_ms"] == OPEN + 145 * MINUTE
    assert earlier["features"]["breadth_reason"] == "breadth_missing"


@pytest.mark.parametrize("side", ["CE", "PE"])
def test_sweep_requires_a_separate_retest_of_the_frozen_reference(side):
    bars = flat(29) + [candle(29, 100, 106, 87, 96), candle(30, 94, 99, 91, 96)]
    if side == "PE":
        bars = mirror(bars)
    assert not marks(evaluate_setups("NIFTY", bars[:-1], None))
    signal = marks(evaluate_setups("NIFTY", bars, None))["sweep_retest"]
    assert (signal["side"], signal["kind"]) == (side, "research")
    assert signal["features"]["level"] == (90 if side == "CE" else 49_910)
    assert signal["features"]["tolerance"] == 2
    assert signal["features"]["arm_ms"] == OPEN + 30 * MINUTE
    assert "sweep_retest" not in marks(evaluate_setups("NIFTY", bars + [dict(bars[-1], ts=OPEN+31*MINUTE)], None))


def test_dual_sweep_and_cancelled_arm_do_not_fire():
    dual = flat(29) + [candle(29, 100, 113, 87, 98), candle(30, 94, 99, 91, 96)]
    assert "sweep_retest" not in marks(evaluate_setups("SENSEX", dual, None))
    broken = flat(29) + [candle(29, 100, 106, 87, 96), candle(30, 94, 99, 84, 88), candle(31, 92, 99, 91, 95)]
    assert "sweep_retest" not in marks(evaluate_setups("SENSEX", broken, None))


def test_opening_range_breakout_needs_5m_close_and_later_hold():
    bars = flat(15) + [candle(i, 105, 116, 102, 114) for i in range(15, 20)]
    assert not marks(evaluate_setups("NIFTY", bars[:-1], None))
    assert not marks(evaluate_setups("NIFTY", bars, None))
    bars.append(candle(20, 114, 116, 109, 112))
    s = marks(evaluate_setups("NIFTY", bars, None))["opening_range_hold"]
    assert s["side"] == "CE" and s["features"]["level"] == 110
    assert s["invalid_spot"] < s["entry_spot"] < s["target_spot"]
    assert s["features"]["arm_ms"] == OPEN + 20 * MINUTE
    bars[20] = candle(20, 114, 116, 100, 108)
    bars.append(candle(21, 108, 116, 109 - 1, 112))
    assert not marks(evaluate_setups("NIFTY", bars, None))


def test_reject_missing_minutes_duplicate_gaps_auction_and_invalid_ohlc():
    bars = flat(31)
    for bad, reason in [(bars[:3] + bars[4:], "missing_or_duplicate_spot_minute"),
                        (bars[1:], "missing_session_open"),
                        (bars + bars[-1:], "missing_or_duplicate_spot_minute"),
                        ([dict(bars[0], ts=OPEN + 1)], "invalid_spot_timestamp"),
                        ([dict(bars[0], high=float("nan"))], "invalid_spot_ohlc"),
                        (flat(361), "closing_auction"), ([], "missing_spot_minutes")]:
        result = evaluate_setups("NIFTY", bad, None)
        assert not result["candidates"] and result["reason"] == reason
    assert evaluate_setups("BANKNIFTY", bars, None)["status"] == "unavailable"


def test_range_benchmark_reuses_plugin_stretch_rsi_and_directional_rejection():
    bars = []
    for i in range(190):
        # Alternating five-minute extremes keep ADX low, high+low span
        # stationary and CHOP high. Each minute ends near flat.
        center = 80_000 + math.sin(i * 2 * math.pi / 20) * 3
        bars.append(candle(i, center, center + 2, center - 2, center + .2))
    p = bars[-1]["close"]
    for i in range(190, 194):
        bars.append(candle(i, p, p + 22, p - 1, p + 20))
        p += 20
    # On the final bar a long upper wick supplies the required PE rejection.
    bars[-1] = candle(193, p - 1, p + 45, p - 4, p - 2)
    result = evaluate_setups("SENSEX", bars, None)
    s = marks(result)["sensex_mean_reversion"]
    assert result["regime"] in {"CHOP", "VOLATILE_CHOP"}
    assert s["side"] == "PE" and s["kind"] == "research"
    assert s["target_spot"] < s["entry_spot"] < s["invalid_spot"]
    assert s["features"]["session_mean_typical_price"] == pytest.approx(
        sum((b["high"] + b["low"] + b["close"]) / 3 for b in bars) / len(bars))
    assert "sensex_mean_reversion" not in marks(evaluate_setups("NIFTY", bars, None))
    bars[-1] = candle(193, p - 1, p + 1, p - 4, p - 2)
    assert "sensex_mean_reversion" not in marks(evaluate_setups("SENSEX", bars, None))


def test_developing_patterns_match_chart_formula_and_retract_before_close():
    bars = [candle(i, 100, 101, 99, 100) for i in range(35)]
    evaluation = evaluate_setups("NIFTY", bars, {})
    ref = pattern_reference(bars, evaluation)
    current = candle(35, 100, 106, 99.5, 105.9)
    ts = current["ts"]
    first = developing_pattern(current, ref, ts+250)
    assert first["status"] == "developing" and first["bar_ms"] == ts
    assert first["features"]["context_end_ms"] == ts
    assert {(p["pattern"], p["side"]) for p in first["patterns"]} == {("bos", "CE"), ("displacement", "CE")}
    # Validate the provisional scalar calculation independently against the
    # full chart-indicator frame, treating this observation as its last row.
    comparison = detect_swing_points(pd.DataFrame(bars+[current]))
    comparison["atr"] = atr(comparison)
    for key, values in compute_swing_levels(comparison, {}).items():
        comparison[key] = values
    structure = compute_displacement(comparison, {})
    assert structure["displacement"].iloc[-1] and structure["bos_up"].iloc[-1]
    assert first["features"]["developing_atr_1m"] == pytest.approx(comparison.atr.iloc[-1])
    changed = dict(current, close=100.0)
    second = developing_pattern(changed, ref, ts+2_000)
    assert {(p["pattern"], p["side"]) for p in second["patterns"]} == {("sweep", "PE"), ("rejection", "PE")}
    assert all(p["label"].startswith("Developing ") for p in second["patterns"])
    dual = developing_pattern(dict(changed, low=94), ref, ts+3_000)
    assert dual["features"]["dual_sweep"] and not dual["patterns"]
    assert developing_pattern(changed, ref, ts+60_000)["patterns"] == []
    assert first == developing_pattern(current, ref, ts+250)


def test_developing_gate_rejects_auction_stale_reference_and_broken_ohlc():
    bars = flat(30)
    ref = pattern_reference(bars, {})
    current = candle(30, 100, 102, 98, 101)
    ts = current["ts"]
    assert pattern_reference(flat(360), {}) == {}
    assert pattern_reference(bars[:5]+bars[6:], {}) == {}
    assert developing_pattern(current, ref, ts-1)["status"] == "unavailable"
    assert developing_pattern(dict(current, ts=ts+MINUTE), ref, ts+MINUTE)["reason"] == "missing_matching_closed_reference"
    assert developing_pattern(dict(current, high=95), ref, ts)["reason"] == "invalid_forming_ohlc"
    assert "sweep_high" not in ref
    assert "prior_atr_state" not in pattern_reference(flat(12), {})
    assert "prior_atr_state" in pattern_reference(flat(13), {})


def test_clearance_is_shared_with_control_and_frozen_before_pullback():
    rows = trend()
    hist = {r["end_ms"]: r for r in [breadth(145), breadth(150)]}
    # Merely poking through the frozen high no longer triggers either arm.
    high = rows[147]["high"]
    rows[-1] = dict(rows[-1], close=high+.01)
    assert not marks(evaluate_setups("NIFTY", rows, hist))
    rows[-1] = dict(rows[-1], close=high+1)
    signals = marks(evaluate_setups("NIFTY", rows, hist))
    a, b = (signals[s]["features"] for s in ("breadth_resumption", "price_only_resumption"))
    assert a["clearance_atr"] == b["clearance_atr"] == .05
    assert a["trigger_level"] == b["trigger_level"] == pytest.approx(high+.05*a["arm_atr_5m"])
    # A new 5m bar is finalized on this trigger. Its much larger range cannot
    # revise the previous arm's frozen ATR or its clearance.
    rows[-1] = dict(rows[-1], high=high + 120)
    wide = marks(evaluate_setups("NIFTY", rows, hist))
    assert wide["breadth_resumption"]["features"]["trigger_level"] == a["trigger_level"]


def test_expanding_trend_uses_its_own_frozen_clearance():
    bars = []
    p = 24_000
    for i in range(202):
        step = 1 if i < 170 else 4
        bars.append(candle(i, p, p+step+.1, p-.2, p+step))
        p += step
    prev = bars[-1]
    bars.append(candle(202, p, p+.2, prev["low"]-2, prev["low"]-1))
    bars.append(candle(203, prev["low"]-1, p+5, prev["low"]-1, p+4))
    snap = breadth(200)
    s = marks(evaluate_setups("NIFTY", bars, snap))["breadth_resumption"]
    f = s["features"]
    assert f["arm_regime"] == "TREND_EXPANDING"
    assert f["clearance_atr"] == .10
    assert f["trigger_level"] == pytest.approx(bars[202]["high"] + .10*f["arm_atr_5m"])
