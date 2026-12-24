"""Stateless evidence shared by the ASTRA master view and strategy studies.

Only completed one-minute spot candles are inputs. Strategies own their own
eligibility policy. This module never reads orders, options, or past results.
"""
from app.session_spec import session_spec

from .config import GRACE_MS, MINUTE, OPEN, REFERENCE
from .terms import stamp

VERSION = "astra-spot-regime-v1"
BLOCK = 5
WINDOW = 3 * BLOCK


def _closed(s, bars, end, clock):
    """Index valid receipts by end time. A duplicate invalidates that bucket."""
    opening = s.at(OPEN)
    by_end = {}
    for bar in bars or ():
        if not isinstance(bar, dict):
            continue
        t = stamp(bar.get("end_ms"))
        if not opening < t <= end or (end - t) % MINUTE:
            continue
        if t in by_end:
            by_end[t] = None
            continue
        o, h, low, c = prices = tuple(stamp(bar.get(k)) for k in ("open", "high", "low", "close"))
        received = stamp(bar.get("received_ms"))
        valid = (bar.get("key") == s.index_key and bar.get("final") is True
                 and t <= received <= min(clock, t + GRACE_MS)
                 and 0 < low <= min(o, c) <= max(o, c) <= h)
        by_end[t] = (prices, received, bar) if valid else None
    return by_end


def _span(rows):
    return max(b[1] for b in rows) - min(b[2] for b in rows)


def _shape(window):
    blocks = [window[i:i+BLOCK] for i in range(0, WINDOW, BLOCK)]
    a, b, current = spans = [_span(block) for block in blocks]
    activity = ("EXPANDING" if current > max(a, b) else
                "CONTRACTING" if current < min(a, b) else "BALANCED")
    reference = window[:-BLOCK]
    high = max(p[1] for p in reference)
    low = min(p[2] for p in reference)
    closes = [p[3] for p in blocks[-1]]
    zones = ["UP" if c > high else "DOWN" if c < low else None for c in closes]
    outside = set(zones) - {None}
    direction = None
    if len(outside) > 1:
        structure = "TWO_SIDED_BREAK"
    elif zones[-1]:
        direction = zones[-1]
        structure = "HELD_BREAK" if zones[-2] == direction else "INITIAL_BREAK"
    elif outside:
        structure = "FAILED_BREAK"
        direction, = outside  # Direction of the failed excursion, not a reversal signal.
    else:
        structure = "INSIDE_RANGE"
    return dict(structure=structure, break_direction=direction, activity=activity,
                spans_paise=spans, reference_high_paise=high, reference_low_paise=low)


def _context(s, minute, clock, by_end):
    end = s.at(minute)
    first = end - WINDOW * MINUTE
    base = dict(version=VERSION, observation_only=True, symbol=s.symbol, session=s.day,
                start_ms=first, end_ms=end, as_of_ms=clock)

    def unknown(reason):
        return dict(base, structure="UNKNOWN", activity="UNKNOWN", break_direction=None, reason=reason)

    spec = session_spec(s.day)
    if not s.regular or not spec.contains(minute - 1) or spec.in_cas(minute - 1):
        return unknown("OUTSIDE_SESSION")
    if not end <= clock < end + MINUTE:
        return unknown("WRONG_DECISION_MINUTE")
    if minute < OPEN + WINDOW:
        return unknown("WARMUP")
    rows, seen = [], []
    for i in range(1, WINDOW + 1):
        t = first + i * MINUTE
        if t not in by_end:
            return unknown("MISSING_MINUTE")
        if by_end[t] is None:
            return unknown("INVALID_OR_DUPLICATE_MINUTE")
        prices, received, bar = by_end[t]
        if (bar.get("symbol", s.symbol) != s.symbol or bar.get("session", s.day) != s.day
                or any(not isinstance(bar[k], int) or isinstance(bar[k], bool) or bar[k] >= 10**12
                       for k in ("open", "high", "low", "close"))):
            return unknown("INVALID_SPOT_INPUT")
        rows.append(prices)
        seen.append(received)
    return dict(base, **_shape(rows), received_ms=max(seen), reason="COMPLETE")


def classify(s, bars, minute, clock):
    """Calculate one as-of context. Never forward-fill it into another decision."""
    clock = stamp(clock)
    return _context(s, minute, clock, _closed(s, bars, s.at(minute), clock))


def master_view(s, bars, minute, clock):
    """Keep the existing trend score for priority. The new context has no vote."""
    end = s.at(minute)
    clock = stamp(clock)
    observed = _closed(s, bars, end, clock)
    result = dict(state="UNKNOWN", market=_context(s, minute, clock, observed))
    by_end = {t: item[0] for t, item in observed.items() if item}
    opening = [by_end.get(s.at(m)) for m in range(OPEN + 1, REFERENCE + 1)]
    if all(opening):
        result.update(opening_high_paise=max(b[1] for b in opening), opening_low_paise=min(b[2] for b in opening))
    window = [by_end.get(end - i * MINUTE) for i in reversed(range(WINDOW))]
    if not all(window):
        return result
    first, mid, last = window[0][0], window[-6][3], window[-1][3]
    moves = [abs(b[3] / a[3] - 1) for a, b in zip(window, window[1:])]
    state = "TREND_UP" if first < mid < last else "TREND_DOWN" if first > mid > last else "RANGE"
    result.update(state=state, end_ms=end, range_bps=round(10_000 * _span(window) / first, 2),
                  mean_move_bps=round(10_000 * sum(moves) / len(moves), 2),
                  change_bps=round(10_000 * (last - first) / first, 2))
    if all(opening):
        result["opening_range"] = ("ABOVE" if last > result["opening_high_paise"] else
                                   "BELOW" if last < result["opening_low_paise"] else "INSIDE")
    return result
