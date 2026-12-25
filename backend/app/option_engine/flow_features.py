"""Pure feed and book checks shared by ASTRA and the two independent studies."""
from math import isfinite

from app.instruments import INSTRUMENT_KEYS

MAX_GAP = 5000
MAX_AGE = 2500


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v)


def usable_chain(s, symbol, day):
    expiry = s.get("expiry_date")
    return (s.get("instrument") == symbol and s.get("underlying_key") == INSTRUMENT_KEYS[symbol]
            and s.get("session_date") == day and isinstance(expiry, str) and expiry >= day
            and expiry == s.get("requested_expiry_date")
            and all(number(s.get(k)) and s[k] > 0 for k in ("ts", "captured_at_ms", "received_at_ms", "spot"))
            and s["ts"] <= s["captured_at_ms"] < s["ts"] + 60_000
            and 0 <= s["received_at_ms"] - s["captured_at_ms"] <= 10_000)


def positive(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x) and x > 0


def book(r):
    bid, ask, bq, aq = (r.get("best_"+name) for name in
                        ("bid_price", "ask_price", "bid_quantity", "ask_quantity"))
    if not all(positive(a) for a in (bid, ask, bq, aq)) or bid >= ask:
        return None
    return bid, ask, bq, aq


def frame(r, now):
    at, seen = r.get("received_ts"), r.get("ingest_ts")
    return (r.get("source") == "upstox_ws_v3" and not r.get("initial_snapshot")
            and bool(r.get("stream_connection")) and isinstance(at, int) and isinstance(seen, int)
            and 0 < at <= seen <= now and seen-at <= MAX_AGE)


def window(rows, key, cutoff, connection=None, *, spot=False):
    """Trailing 30 s and the last frame at or before its left boundary."""
    start = cutoff-30_000
    frames = sorted((r for r in rows if r.get("instrument_key") == key and
                     isinstance(r.get("ingest_ts"), int) and start-MAX_GAP <= r["ingest_ts"] <= cutoff),
                    key=lambda r: r["ingest_ts"])
    before = [i for i, r in enumerate(frames) if r["ingest_ts"] <= start]
    if not before or not frame(frames[-1], cutoff) or cutoff-frames[-1]["received_ts"] > MAX_AGE:
        return []
    frames = frames[before[-1]:]
    connection = connection or frames[-1].get("stream_connection")
    prev = None
    for r in frames:
        if (not frame(r, cutoff) or r["stream_connection"] != connection
                or not (positive(r.get("last_price")) if spot else book(r))):
            return []
        if prev and (r["received_ts"] <= prev["received_ts"]
                     or not 0 < r["ingest_ts"]-prev["ingest_ts"] <= MAX_GAP
                     or r["received_ts"]-prev["received_ts"] > MAX_GAP):
            return []
        prev = r
    return frames if len(frames) >= 12 else []


def asof(rows, stamp):
    return next(r for r in reversed(rows) if r["ingest_ts"] <= stamp)


def imbalance(rows):
    """Signed best-queue changes, normalized by contributing quantities.
    A higher bid adds demand. A higher ask removes supply. No trade-side inference.
    """
    signed, volume = 0., 0.
    for prev, curr in zip(rows, rows[1:]):
        b, a, q, u = book(prev)
        nb, na, nq, nu = book(curr)
        plus = (nq if nb >= b else 0) + (u if na >= a else 0)
        minus = (q if nb <= b else 0) + (nu if na <= a else 0)
        signed += plus-minus
        volume += plus+minus
    return signed/volume if volume else 0.


def depth(r):
    levels = (r.get("market_depth") or [])[:5]
    if len(levels) < 3 or any(not positive(q.get(k)) for q in levels for k in ("bid_quantity","ask_quantity")):
        return None
    b = sum(level["bid_quantity"]/(j+1) for j, level in enumerate(levels))
    a = sum(level["ask_quantity"]/(j+1) for j, level in enumerate(levels))
    return (b-a)/(b+a)
