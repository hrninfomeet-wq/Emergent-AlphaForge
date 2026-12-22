"""Causal two-clock price-only pullback research shared by Lab and forward paper."""

from datetime import date, datetime, timedelta
from math import isfinite
from statistics import mean

from app.mtf_regime import WINDOW, path_efficiency
from app.option_flow import IST
from app.session_spec import SPOT, session_spec

MINUTE = 60_000
SETUP_VERSION = "mtf-resumption-v1"
SETUPS = ("mtf_resumption_1m", "mtf_resumption_5m")
EXIT_POLICY = "mtf_resumption_session"
ENTRY_CUTOFF = 14 * 60 + 50


def study_expiry(symbol, day):
    """One-session, operator-requested SENSEX paper expiry study."""
    return day if (symbol, day) == ("SENSEX", "2026-12-03") else None


def target_expiry(symbol, day, candidate):
    if (candidate.get("setup") in SETUPS and candidate.get("kind") == "experiment"
            and candidate.get("research_only") is True):
        return study_expiry(symbol, day)
    return None


def _stamp(row):
    return row["ts"] if "ts" in row else row["bar_ms"]


def session_bounds(day):
    spec = session_spec(day, SPOT)
    midnight = int(datetime.fromisoformat(day).replace(tzinfo=IST).timestamp() * 1000)
    start = midnight + spec.open_min * MINUTE
    end = midnight + (spec.cas_start_min if spec.has_cas else spec.close_min) * MINUTE
    return midnight, start, min(end, midnight + spec.close_min * MINUTE), spec


def prior_session_dates(day):
    cursor = date.fromisoformat(day)
    dates = []
    while len(dates) < 2:
        cursor -= timedelta(days=1)
        if session_spec(cursor.isoformat(), SPOT).expected_candles:
            dates.append(cursor.isoformat())
    return tuple(reversed(dates))


def _ohlc(rows):
    return {
        "open": rows[0]["open"],
        "high": max(r["high"] for r in rows),
        "low": min(r["low"] for r in rows),
        "close": rows[-1]["close"],
        "end_ms": _stamp(rows[-1]) + MINUTE,
    }


def _prefix_length(rows, start):
    for i, row in enumerate(rows):
        prices = [row.get(k) for k in ("low", "open", "close", "high")]
        if _stamp(row) != start + i * MINUTE or not all(
            isinstance(p, (float, int)) and not isinstance(p, bool) and isfinite(p) for p in prices
        ):
            return i
        low, opening, close, high = prices
        if not 0 < low <= min(opening, close) <= max(opening, close) <= high:
            return i
    return len(rows)


def prior_daily_context(day, prior_sessions):
    """Use only the two immediately preceding dated, complete spot sessions."""
    required = prior_session_dates(day)
    by_day = {datetime.fromtimestamp(_stamp(rows[0]) / 1000, IST).date().isoformat(): rows
              for rows in prior_sessions if rows}
    daily = []
    for day in required:
        _, start, end, _ = session_bounds(day)
        rows = [r for r in by_day.get(day, ()) if start <= _stamp(r) < end]
        if len(rows) != (end - start) // MINUTE or not rows or _prefix_length(rows, start) != len(rows):
            return None
        daily.append(_ohlc(rows))
    return daily


def evaluate_resumptions(symbol, rows, prior_sessions):
    """Replay a chronological closed one-minute prefix with no external state."""
    def waiting(reason):
        return {"status": "waiting", "reason": reason, "candidates": []}

    if symbol not in {"NIFTY", "SENSEX"} or not rows:
        return waiting("Waiting for a supported index and completed spot minutes.")
    day = datetime.fromtimestamp(_stamp(rows[0]) / 1000, IST).date().isoformat()
    midnight, start, end, spec = session_bounds(day)
    if spec.open_min >= ENTRY_CUTOFF or not spec.expected_candles:
        return waiting("Resumption observation requires an eligible spot session.")
    prefix_length = min(_prefix_length(rows, start), spec.expected_candles)
    issue = "The finalized session prefix ends before a missing or invalid minute." if prefix_length < len(rows) else None
    rows = rows[:prefix_length]
    daily = prior_daily_context(day, prior_sessions)
    if daily is None:
        return waiting("Waiting for two complete prior spot sessions.")
    if len(rows) < 60:
        return waiting(issue or "Waiting for the first completed session-aligned hour.")
    prior, latest = daily
    direction = (latest["close"] > prior["close"]) - (latest["close"] < prior["close"])
    cutoff = min(midnight + ENTRY_CUTOFF * MINUTE, end)
    candidates = []
    last_signal = _stamp(rows[-1]) + MINUTE
    five, hour, arm = [], None, None
    for i, bar in enumerate(rows, 1):
        signal = _stamp(bar) + MINUTE
        if signal >= cutoff:
            break
        if i % 60 == 0:
            hour = _ohlc(rows[i - 60:i])
        completed_five = i % 5 == 0
        if completed_five:
            five.append(_ohlc(rows[i - 5:i]))
        if not direction or hour is None:
            continue
        if arm is not None:
            breached = bar["low"] <= arm["invalid"] if direction > 0 else bar["high"] >= arm["invalid"]
            if breached or signal > arm["arm_ms"] + 15 * MINUTE:
                arm = None
                continue
            clocks = (("1m", SETUPS[0], bar), ("5m", SETUPS[1], five[-1] if completed_five else None))
            for timeframe, setup, trigger_bar in clocks:
                if trigger_bar is None or timeframe in arm["fired"]:
                    continue
                entry = trigger_bar["close"]
                if direction * (entry - arm["trigger"]) <= 0:
                    continue
                arm["fired"].add(timeframe)
                target = entry + 1.5 * (entry - arm["invalid"])
                if target > 0:
                    candidates.append({
                        "setup": setup, "setup_version": SETUP_VERSION, "kind": "experiment",
                        "research_only": True, "trigger_timeframe": timeframe, "signal_ms": signal,
                        "arm_ms": arm["arm_ms"], "side": "CE" if direction > 0 else "PE",
                        "entry_spot": entry, "invalid_spot": arm["invalid"], "target_spot": target,
                        "trigger_level": arm["trigger"], "exit_policy": EXIT_POLICY,
                        "features": {**arm["features"], "path_efficiency_15m": path_efficiency(
                            [row["close"] for row in rows[max(0, i - WINDOW - 1):i]]
                        )},
                    })
            continue
        if not completed_five or len(five) < 4 or direction * (hour["close"] - hour["open"]) <= 0:
            continue
        a, b, trend, pullback = five[-4:]
        if not (direction * (b["close"] - a["close"]) > 0
                and direction * (trend["close"] - b["close"]) > 0
                and direction * (pullback["close"] - trend["close"]) < 0):
            continue
        invalid = pullback["low"] if direction > 0 else pullback["high"]
        swing = min(b["low"], trend["low"]) if direction > 0 else max(b["high"], trend["high"])
        if direction * (invalid - swing) <= 0:
            continue
        edge = max(trend["high"], pullback["high"]) if direction > 0 else min(trend["low"], pullback["low"])
        clearance = .1 * mean(r["high"] - r["low"] for r in (a, b, trend))
        arm = {
            "arm_ms": signal, "invalid": invalid, "trigger": edge + direction * clearance, "fired": set(),
            "features": {"prior_daily_close_ms": latest["end_ms"], "prior_daily_close": latest["close"],
                         "previous_daily_close": prior["close"], "hour_close_ms": hour["end_ms"],
                         "hour_open": hour["open"], "hour_close": hour["close"],
                         "pullback_high": pullback["high"], "pullback_low": pullback["low"],
                         "clearance_points": clearance},
        }
    triggered = [c["trigger_timeframe"] for c in candidates if c["signal_ms"] == last_signal]
    if issue:
        reason = issue
    elif last_signal >= cutoff:
        reason = "The paper entry window is closed."
    elif triggered:
        reason = f"Research trigger at the {' and '.join(triggered)} candle close."
    elif arm is not None and len(arm["fired"]) < len(SETUPS):
        pending = [timeframe for timeframe in ("1m", "5m") if timeframe not in arm["fired"]]
        reason = f"Waiting for the {' or '.join(pending)} close beyond the frozen trigger."
    elif not direction:
        reason = "The two completed prior sessions have equal spot closes."
    elif direction * (hour["close"] - hour["open"]) <= 0:
        reason = "Waiting for a completed session-aligned hour in the prior daily direction."
    else:
        reason = "Waiting for a qualifying completed 5m pullback."
    return {"status": "partial" if issue else "observed", "reason": reason, "candidates": candidates}
