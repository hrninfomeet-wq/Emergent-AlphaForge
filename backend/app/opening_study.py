"""Opening hypotheses shared by the offline replay and read-only Signal Lab.

Times are start-labelled IST epoch milliseconds. No price after 09:19 enters
the decision. The option outcome is evaluated separately, never by this rule.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from math import floor, isfinite

from app.dte import compute_dte
from app.instruments import UNDERLYING_META
from app.nse_calendar import is_trading_day
from app.session_spec import session_spec

VERSION = "opening-confirmation-1"
SYMBOLS = ("NIFTY", "SENSEX")
MINUTE = 60_000
MIN_GAP_BP = 30


def opening_ms(day):
    return int(datetime.fromisoformat(day + "T09:15:00+05:30").timestamp() * 1000)


def preceding_session(day):
    cursor = date.fromisoformat(day) - timedelta(days=1)
    while not is_trading_day(cursor.isoformat()):
        cursor -= timedelta(days=1)
    return cursor.isoformat()


def positive(value):
    return type(value) in (float, int) and isfinite(value) and value > 0


def valid_bar(bar, stamp):
    if not bar or bar.get("ts") != stamp or bar.get("repair_pending_ms"):
        return False
    if (bar.get("bar_status") not in (None, "final")
            or bar.get("bar_end_ms", stamp + MINUTE) != stamp + MINUTE):
        return False
    o, h, l, c = [bar.get(k) for k in ("open", "high", "low", "close")]
    return all(map(positive, (o, h, l, c))) and l <= min(o, c) <= max(o, c) <= h


def _complete(bars, start):
    return len(bars) == 5 and all(valid_bar(b, start + i * MINUTE) for i, b in enumerate(bars))


def decision(day, symbol, minutes, daily, expiry):
    """Use one native close and the two synchronized, completed opening prefixes."""
    if symbol not in SYMBOLS:
        raise ValueError("Unsupported index")
    peer = SYMBOLS[1 - SYMBOLS.index(symbol)]
    start = opening_ms(day)
    prior = preceding_session(day)
    result = dict(symbol=symbol, day=day, prior_day=prior, decision_ms=start + 5 * MINUTE,
                  side=None, gap_side=None, regime=None, expiry=expiry, dte=None)
    spec = session_spec(day)
    if spec.open_min != 555 or spec.expected_candles != 375:
        return dict(result, reason="outside_regular_session")
    if not expiry or expiry < day or not is_trading_day(expiry):
        return dict(result, reason="missing_expiry")
    result["dte"] = compute_dte(day, [expiry])
    prior_close = (daily.get(prior) or {}).get("close")
    if not positive(prior_close):
        return dict(result, reason="missing_daily_close")
    rows = minutes.get(symbol, [])[:5]
    if not _complete(rows, start):
        return dict(result, reason="missing_opening_minutes")
    other = minutes.get(peer, [])[:5]
    opened, last = rows[0]["open"], rows[4]["close"]
    high, low = max(r["high"] for r in rows[:3]), min(r["low"] for r in rows[:3])
    gap = 10000 * (opened - prior_close) / prior_close
    step = UNDERLYING_META[symbol]["strike_step"]
    result.update(prior_close=prior_close, open=opened, close=last, high=high, low=low,
                  gap_bp=round(gap, 4), strike=int(floor(last / step + .5) * step))
    if abs(gap) + 1e-9 < MIN_GAP_BP:
        return dict(result, reason="small_gap")
    result["gap_side"] = "CE" if gap > 0 else "PE"
    if low <= last <= high:
        return dict(result, reason="inside_range")
    if not _complete(other, start):
        return dict(result, reason="missing_peer_minutes")
    side = "CE" if last > high else "PE"
    peer_change = other[4]["close"] - other[0]["open"]
    result["peer_bp"] = round(10000 * peer_change / other[0]["open"], 4)
    if (1 if side == "CE" else -1) * peer_change <= 0:
        return dict(result, reason="peer_disagrees")
    return dict(result, reason="confirmed", side=side,
                regime="continuation" if side == result["gap_side"] else "rejection")
