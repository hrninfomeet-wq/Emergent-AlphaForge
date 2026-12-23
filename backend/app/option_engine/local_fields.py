"""Pure admission rules for observation-time research only. No provider clock inference."""

from __future__ import annotations

from math import isfinite

from .config import MINUTE, OPEN
from .terms import require, stamp

MODE = "local_ws_v1"
VERSION = "astra-local-ws-v1"
NAMES = ("S1", "S2", "S4")
AGE = {"oi": 4 * MINUTE, "delta": MINUTE}
MAX_LAG = 5000
GRACE = "local_grace_v1"
AGE_MARGIN_MS = 5000
LAG_MARGIN_MS = 2000
BOOK_MARGIN_MS = 1000


def limits(policy=None):
    """Saved policy only. A replay must never consult the current environment."""
    require(policy in (None, GRACE), "UNKNOWN_LOCAL_TIMING")
    if policy == GRACE:
        return {k: v + AGE_MARGIN_MS for k, v in AGE.items()}, MAX_LAG + LAG_MARGIN_MS
    return AGE, MAX_LAG


def numeric(field, value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or (isinstance(value, float) and not isfinite(value))
    ):
        return None
    if field == "oi":
        return int(value) if 0 < value < 2**53 and value == int(value) else None
    return value if -1 <= value <= 1 else None


def checked(s, key, field, row, end):
    """Require two distinct, fresh publications on one uninterrupted connection."""
    require(
        isinstance(row, dict)
        and row.get("timestamp_source") == MODE
        and row.get("field") == field
        and row.get("contract_key") == key
        and numeric(field, row.get("value")) is not None,
        "LOCAL_FIELD_MISSING",
    )
    start, first, seen, frame = (
        stamp(row.get(k)) for k in ("stream_connected_ms", "first_ms", "seen_ms", "frame_ms")
    )
    change = row.get("changed_ms")
    ages, lag = limits(row.get("timing_policy"))
    require(
        row.get("feed_continuous") is True
        and isinstance(row.get("connection"), str)
        and row["connection"]
        and 0 < start <= first < seen
        and first >= s.at(OPEN)
        and end - ages[field] <= seen <= end
        and seen - lag <= frame <= seen
        and (change is None or first < stamp(change) <= seen),
        "LOCAL_FIELD_STALE",
    )
    return row


def same_stream(left, right):
    require(
        left["connection"] == right["connection"]
        and left["stream_connected_ms"] == right["stream_connected_ms"],
        "LOCAL_FEED_GAP",
    )
