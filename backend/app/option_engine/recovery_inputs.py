"""Receipt-preserving warm history for later local research cuts. Never a live candle source."""

from __future__ import annotations

from .config import MINUTE, OPEN, local_enabled, market_inputs, tick_watch_enabled
from .terms import require, stamp

SOURCE = "upstox-intraday-v1"


def enabled():
    return tick_watch_enabled() and local_enabled() and market_inputs()


def eligible(cut):
    return getattr(cut, "local", None) is not None and enabled()


def summary(s, master, bars, end):
    """Pure replay check. Every downloaded minute must predate the live decision boundary."""
    count, latest = 0, 0
    for key, series in bars.items():
        for row in series:
            if "history_request_ms" not in row:
                continue
            requested, received = stamp(row["history_request_ms"]), stamp(row["received_ms"])
            require(
                row["key"] == key and master <= requested and stamp(row["end_ms"]) <= requested
                <= received < end,
                "INVALID_RECOVERY_CLOCK",
            )
            count += 1
            latest = max(latest, received)
    late = master > s.at(OPEN)
    if count or late:
        return dict(source=SOURCE, received_ms=latest or master, minutes=count, late_master=late)


def cache_key(cut, key):
    return f"{SOURCE}:{cut.s.symbol}:{cut.s.day}:{cut.expiry}:{key}"


def _valid(cut, key, row):
    end = stamp(row.get("end_ms"))
    requested = stamp(row.get("history_request_ms"))
    received = stamp(row.get("received_ms"))
    return (
        row.get("final") is True and row.get("key") == key
        and cut.s.at(OPEN) < end <= requested <= received < cut.s.at(1440)
        and end % MINUTE == 0 and cut.master_ms <= requested
        and all(type(row.get(k)) is int and 0 < row[k] < 10**12 for k in ("open", "high", "low", "close"))
        and row["low"] <= min(row["open"], row["close"]) <= max(row["open"], row["close"]) <= row["high"]
        and (key == cut.s.index_key or type(row.get("volume")) is int and (
            0 < row["volume"] < 10**12 or row["volume"] == 0 and row["low"] == row["high"]
            and key == (cut.context.get("future") or {}).get("contract_key")))
    )


async def load(cut, keys, *, planning=False):
    """Read only this symbol, expiry and master. Timely captured minutes always win."""
    from .market import BOOKS
    from .market_inputs import prefixes

    ids = {cache_key(cut, key): key for key in keys}
    docs = await cut.db[BOOKS].find({"_id": {"$in": list(ids)}}).to_list(length=len(ids))
    if not planning:
        # Ordinary O2 cuts do not need another read of a full minute tape.
        keys = [ids[doc["_id"]] for doc in docs]
        if not keys:
            return {}, {}
    live = await prefixes(cut, keys, sparse=True)
    rows = {k: {bar["end_ms"]: bar for bar in live[k]} for k in keys}
    versions = {}
    for doc in docs:
        key = ids[doc["_id"]]
        require(
            (doc["source"], doc["symbol"], doc["session"], doc["expiry"], doc["master_ms"], doc["key"])
            == (SOURCE, cut.s.symbol, cut.s.day, cut.expiry, cut.master_ms, key)
            and isinstance(doc["rows"], list) and 0 < len(doc["rows"]) <= 375
            and len({r["end_ms"] for r in doc["rows"]}) == len(doc["rows"]),
            "INVALID_RECOVERY_SCOPE",
        )
        versions[key] = doc["version"]
        for row in doc["rows"]:
            require(_valid(cut, key, row), "INVALID_RECOVERY_BAR")
            if row["received_ms"] < cut.end:
                rows[key].setdefault(row["end_ms"], row)
    return rows, versions


async def warm(cut, keys):
    """Fill only incomplete prefixes, never the current signal bar or a past as-of view."""
    if not keys or not eligible(cut):
        return {}
    rows, _ = await load(cut, keys)
    return {
        k: [series[end] for end in sorted(series)]
        for k, series in rows.items()
        if len(series) == cut.minute - OPEN and cut.end in series
    }
