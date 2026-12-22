"""Pure closed-minute rules for forward shadow research on index spot prices.

Inputs are a session prefix with exchange bucket-start timestamps (UTC ms).
Five-minute features and breadth use exclusive bucket END timestamps. No clock,
database, option contract or trading adapter is consulted here.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from numbers import Integral, Real

import pandas as pd

from app.context_signals import reversal_candle
from app.features.registry import materialize_features
from app.indicators import adx, atr, choppiness_index, detect_swing_points, rsi, session_vwap, true_range
from app.regime import classify_regime_series
from app.session_spec import LEGACY_SESSION_CANDLES, session_spec
from app.strategies.plugins.sensex_vwap_mean_reversion import SensexVWAPMeanReversion

MINUTE = 60_000
IST = timezone(timedelta(hours=5, minutes=30))
TREND = {"TREND", "TREND_EXPANDING"}
RESUMPTION_CLEARANCE_ATR = {"TREND": .05, "TREND_EXPANDING": .10}
RANGE = {"CHOP", "VOLATILE_CHOP"}
VWAP = SensexVWAPMeanReversion()


def _finite(x):
    return isinstance(x, Real) and not isinstance(x, bool) and isfinite(x)


def _input_issue(bars):
    if not bars:
        return "missing_spot_minutes"
    if len(bars) > LEGACY_SESSION_CANDLES:
        return "invalid_session_prefix"
    for i, bar in enumerate(bars):
        if not isinstance(bar, Mapping):
            return "invalid_spot_bar"
        ts = bar.get("ts")
        if isinstance(ts, bool) or not isinstance(ts, Integral) or not 0 < ts < 32_503_680_000_000 or ts % MINUTE:
            return "invalid_spot_timestamp"
        if i and ts != bars[i - 1]["ts"] + MINUTE:
            return "missing_or_duplicate_spot_minute"
        o, h, l, c = (bar.get(k) for k in ("open", "high", "low", "close"))
        if not all(_finite(v) and v > 0 for v in (o, h, l, c)) or h < max(o, c) or l > min(o, c):
            return "invalid_spot_ohlc"
    first = datetime.fromtimestamp(bars[0]["ts"] / 1000, IST)
    spec = session_spec(first.date().isoformat(), "spot")
    if spec.expected_candles != LEGACY_SESSION_CANDLES:
        return "outside_regular_session"
    if first.hour * 60 + first.minute != spec.open_min:
        return "missing_session_open"
    last_minute = spec.open_min + len(bars) - 1
    if spec.in_cas(last_minute):
        return "closing_auction"
    if not spec.contains(last_minute):
        return "outside_regular_session"
    return None


def _five_minute_context(bars):
    candles = []
    for end in range(5, len(bars) + 1, 5):
        block = bars[end - 5:end]
        candles.append(dict(end_ms=block[-1]["ts"] + MINUTE, open=block[0]["open"],
                            high=max(b["high"] for b in block), low=min(b["low"] for b in block),
                            close=block[-1]["close"]))
    frame = detect_swing_points(pd.DataFrame(candles))
    frame["atr"] = atr(frame)
    frame["atr_avg"] = frame.atr.rolling(100, min_periods=20).mean()
    frame["adx"] = adx(frame)
    frame["chop"] = choppiness_index(frame)
    frame["regime"] = classify_regime_series(frame)
    # The current confirmed trailing extreme is usable for a SUBSEQUENT
    # pullback. BOS and premium/discount compare to the shifted prior level.
    frame["confirmed_low"] = frame.low.where(frame.is_swing_low).ffill()
    frame["confirmed_high"] = frame.high.where(frame.is_swing_high).ffill()
    frame = materialize_features(frame, {}, ["premium_discount", "choch", "fvg_zones", "order_block"], {})
    return frame.to_dict("records")


class FiveMinuteCache:
    """Reuse the closed five-minute feature frame across intervening minute decisions."""

    def __init__(self):
        self._key = None
        self._context = None

    def get(self, bars):
        end = len(bars) // 5 * 5
        # Check values as well as bucket times. A backfill can correct a minute
        # within the same closed five and the caller may reuse its row objects.
        key = tuple((b["ts"], b["open"], b["high"], b["low"], b["close"]) for b in bars[:end])
        if key != self._key:
            self._context = _five_minute_context(bars[:end])
            self._key = key
        return self._context


def _snapshot(breadth, end_ms):
    if not isinstance(breadth, Mapping):
        return None
    if "coverage" in breadth or "end_ms" in breadth or "through_ms" in breadth:
        row = breadth if any(k in breadth for k in ("end_ms", "through_ms")) else None
    else:
        row = breadth.get(end_ms)
    if isinstance(row, Mapping) and row.get("end_ms", end_ms) == end_ms and row.get("through_ms", end_ms) == end_ms:
        return row
    return None


def _breadth_check(row, side, *, arm):
    if not row:
        return "breadth_missing"
    if row.get("reason"):
        return str(row["reason"])
    coverage, up, down = (row.get(k) for k in ("coverage", "up", "down"))
    if not all(_finite(x) and 0 <= x <= 1 for x in (coverage, up, down)) or up + down > 1 + 1e-10:
        return "breadth_invalid"
    if coverage < .95:
        return "breadth_coverage_below_95pct"
    share = up if side == "CE" else down
    if arm and share < 2 / 3:
        return "breadth_below_two_thirds"
    if not arm and share <= .5:
        return "breadth_majority_lost"
    return None


def _candidate(setup, side, kind, entry, invalid, reasons, *, target=None, **features):
    direction = 1 if side == "CE" else -1
    risk = direction * (entry - invalid)
    target = entry + direction * 1.5 * risk if target is None else target
    if risk <= 0 or target <= 0 or direction * (target - entry) <= 0:
        return None
    return dict(setup=setup, side=side, kind=kind, entry_spot=entry, invalid_spot=invalid,
                target_spot=target, reasons=reasons, features=features)


@dataclass
class _Pullback:
    index: int
    side: str
    high: float
    low: float
    swing: float
    trend_end_ms: int
    arm_regime: str
    arm_atr: float
    trigger_level: float
    breadth_reason: str | None


def _resumption(bars, context, breadth):
    pending = None
    for i in range(15, len(bars)):
        bar = bars[i]
        # The trend must exist BEFORE the pullback candle. While an arm is
        # pending, use all five-minute closes known at this decision edge.
        k = i // 5 - 1
        known = context[(i + 1) // 5 - 1]
        if pending:
            ce = pending.side == "CE"
            breached = bar["low"] < pending.swing if ce else bar["high"] > pending.swing
            if breached or known["regime"] not in TREND:
                pending = None
                continue
            if pending.breadth_reason is None:
                pending.breadth_reason = _breadth_check(_snapshot(breadth, known["end_ms"]), pending.side, arm=False)
            crossed = bar["close"] > pending.trigger_level if ce else bar["close"] < pending.trigger_level
            if crossed:
                if i == len(bars) - 1:
                    stop = pending.low if ce else pending.high
                    details = dict(arm_ms=bars[pending.index]["ts"] + MINUTE, trend_end_ms=pending.trend_end_ms,
                                   swing=pending.swing, pullback_high=pending.high, pullback_low=pending.low,
                                   arm_regime=pending.arm_regime, arm_atr_5m=pending.arm_atr,
                                   clearance_atr=RESUMPTION_CLEARANCE_ATR[pending.arm_regime],
                                   trigger_level=pending.trigger_level)
                    reasons = ["two_directional_5m_closes", "trend_regime", "pullback_cleared_frozen_atr_buffer"]
                    control = _candidate("price_only_resumption", pending.side, "research", bar["close"],
                                         stop, reasons, breadth_reason=pending.breadth_reason or "confirmed", **details)
                    out = [control]
                    if pending.breadth_reason is None:
                        out.append(_candidate("breadth_resumption", pending.side, "candidate", bar["close"], stop,
                                              reasons + ["breadth_confirmed"], **details))
                    return [c for c in out if c]
                pending = None
            elif i - pending.index >= 3:
                pending = None
            continue
        a, b, trend = context[k - 2:k + 1]
        if trend["regime"] not in TREND or known["regime"] not in TREND:
            continue
        prior = bars[i - 1]
        if a["close"] < b["close"] < trend["close"] and bar["close"] < prior["low"]:
            side, swing = "CE", trend["confirmed_low"]
            if bar["low"] < swing:
                continue
        elif a["close"] > b["close"] > trend["close"] and bar["close"] > prior["high"]:
            side, swing = "PE", trend["confirmed_high"]
            if bar["high"] > swing:
                continue
        else:
            continue
        issue = _breadth_check(_snapshot(breadth, trend["end_ms"]), side, arm=True)
        if not issue and trend["end_ms"] != known["end_ms"]:
            issue = _breadth_check(_snapshot(breadth, known["end_ms"]), side, arm=False)
        clearance = RESUMPTION_CLEARANCE_ATR[trend["regime"]] * trend["atr"]
        trigger = bar["high"] + clearance if side == "CE" else bar["low"] - clearance
        pending = _Pullback(i, side, bar["high"], bar["low"], swing, trend["end_ms"],
                            trend["regime"], trend["atr"], trigger, issue)
    return []


@dataclass(frozen=True)
class _Retest:
    index: int
    side: str
    level: float
    tolerance: float
    invalid: float


def _benchmark(bars, context, *, opening):
    # Replay through the first trigger so restarting halfway through the day
    # cannot admit a second observation for this session's benchmark.
    setup = "opening_range_hold" if opening else "sweep_retest"
    start, end, ttl = (15, 224, 5) if opening else (29, 284, 3)
    if not start < len(bars) <= end:
        return None
    pending = None
    if opening:
        hi, lo = max(b["high"] for b in bars[:15]), min(b["low"] for b in bars[:15])
        tolerance = .1 * (hi - lo)
        if tolerance <= 0:
            return None
    for i in range(start, len(bars)):
        bar = bars[i]
        if pending:
            ce = pending.side == "CE"
            wick = bar["low"] if ce else bar["high"]
            delta = (bar["close"] - pending.level) * (1 if ce else -1)
            if abs(wick - pending.level) <= pending.tolerance and delta > 0:
                if i != len(bars) - 1:
                    return None
                invalid = min(pending.invalid, wick) if ce else max(pending.invalid, wick)
                return _candidate(setup, pending.side, "research", bar["close"], invalid,
                                  [setup, "distinct_later_retest"], arm_ms=bars[pending.index]["ts"] + MINUTE,
                                  level=pending.level, tolerance=pending.tolerance)
            if delta < 0 or i - pending.index >= ttl:
                pending = None
            if pending or not opening:
                continue
        if opening:
            if i % 5 != 4:
                continue
            if bar["close"] > hi:
                pending = _Retest(i, "CE", hi, tolerance, hi - tolerance)
            elif bar["close"] < lo:
                pending = _Retest(i, "PE", lo, tolerance, lo + tolerance)
        else:
            ref = context[i // 5 - 1]
            hi, lo = ref["high"], ref["low"]
            tolerance = .1 * (hi - lo)
            if tolerance <= 0 or not lo < bar["close"] < hi:
                continue
            swept_low = lo - bar["low"] >= tolerance
            swept_high = bar["high"] - hi >= tolerance
            if swept_low != swept_high:
                side = "CE" if swept_low else "PE"
                pending = _Retest(i, side, lo if swept_low else hi, tolerance,
                                  bar["low"] if swept_low else bar["high"])
    return None


def _sensex_benchmark(bars, regime, rejection):
    if regime not in RANGE or not rejection:
        return None
    frame = pd.DataFrame(bars, columns=["open", "high", "low", "close"])
    frame["volume"] = 0.0
    frame["vwap"] = session_vwap(frame)
    frame["atr"] = atr(frame)
    frame["rsi"] = rsi(frame.close)
    params = VWAP.default_params()
    i = len(frame) - 1
    sig = VWAP.evaluate(frame.iloc[i], frame.iloc[i - 1], params, {"i": i, **VWAP.session_precompute(frame, params)})
    side = "CE" if rejection == "BULLISH" else "PE"
    if sig.direction != side or sig.blockers:
        return None
    entry = bars[-1]["close"]
    direction = 1 if side == "CE" else -1
    return _candidate("sensex_mean_reversion", side, "research", entry, entry - direction * sig.spot_stop_pts,
                      ["range_regime", "directional_rejection", "session_mean_typical_price", *sig.reasons],
                      target=entry + direction * sig.spot_target_pts, session_mean_typical_price=float(frame.vwap.iloc[i]))


def evaluate_setups(symbol, bars, breadth, *, slot_median_bps=None, context_cache=None):
    """Evaluate exactly the final bar of a complete regular-session prefix.

    Pass historical breadth as {exclusive_5m_end_ms: {coverage, up, down,
    reason}} (fractions), or one such row with an explicit end_ms. A missing
    prior snapshot rejects breadth confirmation and preserves the price control.
    slot_median_bps must be known before the session for the latest closed slot.
    """
    out = dict(status="waiting", reason=None, regime="UNKNOWN", features={}, candidates=[])
    if symbol not in {"SENSEX", "NIFTY"}:
        return dict(out, status="unavailable", reason="unsupported_index")
    issue = _input_issue(bars)
    if issue or len(bars) < 5:
        return dict(out, reason=issue or "waiting_for_completed_5m")
    context = context_cache.get(bars) if context_cache is not None else _five_minute_context(bars)
    last = context[-1]
    regime = last["regime"]
    rejection = reversal_candle(bars[-1])
    rng_bps = 10_000 * (last["high"] - last["low"]) / last["open"]
    features = dict(context_end_ms=last["end_ms"], range_5m_bps=rng_bps)
    for field in ("atr", "adx", "chop", "last_swing_high_level", "last_swing_low_level", "premium_discount_pct",
                  "displacement", "bos_up", "bos_down", "choch_up", "choch_down", "fvg_state", "fvg_dir",
                  "ob_active", "ob_dir", "range_state"):
        value = last[field]
        if isinstance(value, (str, bool)) or _finite(value):
            features[f"{field}_5m"] = value
    for active, prefix in ((last["fvg_state"] == "active", "fvg"), (last["ob_active"], "ob")):
        if active:
            for edge in ("top", "bottom"):
                features[f"{prefix}_{edge}_5m"] = last[f"{prefix}_{edge}"]
    if rejection:
        features["rejection_1m"] = rejection
    if _finite(slot_median_bps) and slot_median_bps > 0:
        features["slot_range_ratio"] = rng_bps / slot_median_bps
    else:
        features["slot_profile_reason"] = "missing_prior_slot_median"
    snap = _snapshot(breadth, last["end_ms"])
    for field in ("coverage", "up", "down"):
        if snap and _finite(snap.get(field)) and 0 <= snap[field] <= 1:
            features[f"breadth_{field}"] = snap[field]
    features["breadth_reason"] = (snap.get("reason") or "observed") if snap else "breadth_missing"
    signals = _resumption(bars, context, breadth)
    for opening in (False, True):
        mark = _benchmark(bars, context, opening=opening)
        if mark:
            signals.append(mark)
    if symbol == "SENSEX":
        mark = _sensex_benchmark(bars, regime, rejection)
        if mark:
            signals.append(mark)
    return dict(status="ready" if regime != "UNKNOWN" or signals else "waiting",
                reason="regime_warmup" if regime == "UNKNOWN" else None,
                regime=regime, features=features, candidates=signals)


def pattern_reference(bars, evaluation):
    """Freeze one reference per finalized minute for the next forming candle."""
    if _input_issue(bars):
        return {}
    last = bars[-1]
    next_ms = last["ts"] + MINUTE
    next_dt = datetime.fromtimestamp(next_ms / 1000, IST)
    clock_minute = 60 * next_dt.hour + next_dt.minute
    spec = session_spec(next_dt.date().isoformat(), "spot")
    if not spec.contains(clock_minute) or spec.in_cas(clock_minute):
        return {}
    frame = detect_swing_points(pd.DataFrame(bars, columns=["open", "high", "low", "close"]))
    ref = dict(bar_ms=next_ms, prior_close=last["close"],
               swing_high=float(frame.high[frame.is_swing_high].iloc[-1]),
               swing_low=float(frame.low[frame.is_swing_low].iloc[-1]))
    if len(bars) >= 13:
        # One more forming minute supplies observation 14. Carry Wilder's
        # unrounded EWM state even when the prior display ATR was warming up.
        ref["prior_atr_state"] = float(true_range(frame).ewm(alpha=1/14, adjust=False).mean().iloc[-1])
    if len(bars) >= 32:  # same lookback and warm-up as the chart sweep plugin
        ref["sweep_low"] = float(frame.low.tail(30).min())
        ref["sweep_high"] = float(frame.high.tail(30).max())
    features = evaluation.get("features", {}) if isinstance(evaluation, Mapping) else {}
    expected_5m_end = bars[0]["ts"] + len(bars) // 5 * 5 * MINUTE
    if features.get("context_end_ms") == expected_5m_end:
        ref["context_end_ms"] = expected_5m_end
        ref["regime_5m"] = evaluation["regime"]
    return ref


def developing_pattern(forming, reference, now_ms):
    """Replace provisional pattern state on each observation. Never emit an entry.

    The caller supplies a complete-so-far current minute OHLC and freezes its
    reference once per preceding close. The current high/low may extend while
    the last price can reverse, retracting the provisional condition.
    """
    ts = forming.get("ts") if isinstance(forming, Mapping) else None
    out = dict(status="unavailable", reason=None, bar_ms=int(ts) if isinstance(ts, Integral) else None,
               as_of_ms=now_ms, patterns=[], features={})
    if not reference or not isinstance(ts, Integral) or isinstance(ts, bool) or reference.get("bar_ms") != ts:
        return dict(out, reason="missing_matching_closed_reference")
    if not isinstance(now_ms, Integral) or isinstance(now_ms, bool) or not ts <= now_ms < ts + MINUTE:
        return dict(out, reason="outside_forming_minute")
    o, h, l, c = (forming.get(key) for key in ("open", "high", "low", "close"))
    if not all(_finite(v) and v > 0 for v in (o, h, l, c)) or h < max(o, c) or l > min(o, c):
        return dict(out, reason="invalid_forming_ohlc")
    patterns = out["patterns"]
    features = {k: reference[k] for k in ("context_end_ms", "regime_5m") if k in reference}

    def add(kind, side, label, level=None):
        mark = dict(pattern=kind, side=side, label=f"Developing {label}")
        if level is not None:
            mark["level"] = level
        patterns.append(mark)

    above, below = c > reference["swing_high"], c < reference["swing_low"]
    if above and below:
        features["ambiguous_swing_levels"] = True
    elif above:
        add("bos", "CE", "bullish structure break", reference["swing_high"])
    elif below:
        add("bos", "PE", "bearish structure break", reference["swing_low"])
    rejection = reversal_candle(forming)
    if rejection:
        add("rejection", "CE" if rejection == "BULLISH" else "PE", rejection.lower() + " rejection")
    if "prior_atr_state" in reference:
        tr = max(h-l, abs(h-reference["prior_close"]), abs(l-reference["prior_close"]))
        atr_now = (13 * reference["prior_atr_state"] + tr) / 14
        features["developing_atr_1m"] = atr_now
        body = abs(c-o)
        if h > l and body >= 1.5 * atr_now and body >= .5 * (h-l):
            add("displacement", "CE" if c > o else "PE", "bullish displacement" if c > o else "bearish displacement")
        if "sweep_high" in reference:
            lo, hi = reference["sweep_low"], reference["sweep_high"]
            swept_low = l < lo < c and c-l > .5 * atr_now
            swept_high = c < hi < h and h-c > .5 * atr_now
            if swept_low and swept_high:
                features["dual_sweep"] = True
            elif swept_low:
                add("sweep", "CE", "low sweep and reclaim", lo)
            elif swept_high:
                add("sweep", "PE", "high sweep and rejection", hi)
    return dict(out, status="developing", features=features)
