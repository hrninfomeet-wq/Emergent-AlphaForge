"""Dated local futures evidence. A flat broker minute is distinct from a missing minute."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from urllib.parse import quote

from pymongo.errors import DuplicateKeyError, PyMongoError

from .budget import admission
from .config import GRACE_MS, MINUTE, OPEN, local_enabled, market_inputs
from .daily_history import _ISO_MINUTE
from .market import BOOKS, _minute, discard_after
from .terms import MissingEvidence, require, stamp

SOURCE = "upstox-future-window-v1"
FLAG = "ALPHAFORGE_ASTRA_ADAPTIVE_INPUTS"
log = logging.getLogger(__name__)
FIELDS = ("open", "high", "low", "close", "volume")


def enabled():
    return market_inputs() and local_enabled() and os.getenv(FLAG) == "1"


def _id(s, minute):
    return f"{SOURCE}:{s.symbol}:{s.day}:{minute:04}"


def volume_revision(cut, prior, later, requested):
    """Allow a later volume print to coexist with a sealed local future minute.

    Callers retain the entire original row. Even adding metadata to it would
    change the immutable directional prefix and could invalidate a later cut.
    """
    future = (cut.context.get("future") or {}).get("contract_key")
    end = stamp(prior.get("end_ms"))
    return (
        bool(future) and cut.local is not None and enabled()
        and prior.get("key") == later.get("key") == future
        and prior.get("final") is True and later.get("final") is True
        and end == stamp(later.get("end_ms")) and cut.s.at(OPEN) < end <= cut.end
        and end <= stamp(prior.get("received_ms")) < requested <= stamp(later.get("received_ms"))
        and all(prior.get(k) == later[k] for k in FIELDS[:4])
        and all(type(r.get("volume")) is int and 0 < r["volume"] < 10**12 for r in (prior, later))
        and prior["volume"] != later["volume"]
    )


def _bucket(s, minute, future, data, requested, received, *, allow_partial=False):
    """Read only finished minutes. The local observer can defer coverage checks until merge."""
    end = s.at(minute)
    require(minute % 5 == 0 and minute >= OPEN + 5 and
            end <= requested <= received <= end + GRACE_MS, "LATE_FUTURE_WINDOW")
    key = future["contract_key"]
    require(data.get("status") == "success", "FUTURE_PROVIDER_UNAVAILABLE")
    payload = data["data"]
    for doc in (data, payload):
        for field, expected in (("instrument_key", future["instrument_key"]),
                                ("instrument_token", future["instrument_key"]),
                                ("contract_key", key), ("expiry", future["expiry"]),
                                ("expiry_date", future["expiry"]), ("underlying", s.symbol)):
            require(doc.get(field, expected) == expected, "WRONG_FUTURE_WINDOW")
    candles = payload.get("candles")
    require(isinstance(candles, list) and len(candles) <= minute - OPEN + 1, "INVALID_FUTURE_WINDOW")
    rows = {}
    for r in candles:
        require(isinstance(r, list) and len(r) == 7 and isinstance(r[0], str)
                and _ISO_MINUTE.fullmatch(r[0]), "INVALID_FUTURE_MINUTE")
        start = int(datetime.fromisoformat(r[0]).timestamp() * 1000)
        require(s.at(OPEN) <= start <= end, "WRONG_FUTURE_MINUTE")
        if start < end - 5 * MINUTE or start == end:
            continue
        require(start not in rows, "DUPLICATE_FUTURE_MINUTE")
        prices = dict(zip(FIELDS[:4], r[1:5]))
        bar = _minute(key, prices, start + MINUTE, received)
        vol = r[5]
        require(type(vol) in (int, float) and 0 <= vol < 10**12 and vol == int(vol)
                and (vol or bar["low"] == bar["high"]), "INVALID_FUTURE_VOLUME")
        rows[start] = dict(bar, volume=int(vol), source=SOURCE, window_ms=end, requested_ms=requested)
    require(len(rows) == 5 or (allow_partial and bool(rows)), "MISSING_FUTURE_MINUTE")
    return [rows[t] for t in sorted(rows)]


async def _intraday(token):
    from app.upstox_client import _authenticated_get, _base_url

    path = "/v3/historical-candle/intraday/" + quote(token, safe="") + "/minutes/1"
    return await _authenticated_get(_base_url().rstrip("/") + path, retry_429=False)


async def observe(db, item, minute, clock, sleep, reader=_intraday):
    """Called only by the winning minute owner after S5 and the primary minute read."""
    from .directional_data import front_future
    from .market_inputs import _key

    s = item["s"]
    end = s.at(minute)
    deadline = end + GRACE_MS
    if not (enabled() and minute % 5 == 0 and OPEN < minute <= 880
            and item.get("future_key") and end <= clock() < deadline - 750):
        return
    try:
        future = front_future(s, item["front_future"])
        key = future["contract_key"]
        require(key == item["future_key"] and item["tokens"].get(future["instrument_key"]) == key,
                "WRONG_FUTURE_WINDOW")
        # A complete primary window consumes no additional budget.
        ids = [_key(s, i) for i in range(minute - 4, minute + 1)]
        count = await db[BOOKS].count_documents({
            "_id": {"$in": ids}, "master_ms": item["master_ms"], "expiry": item["expiry"],
            "$or": [{f"bars.{key}.volume": {"$gt": 0}},
                    {"quiet_future.key": key, "quiet_future.volume": 0}],
        })
        if count == 5:
            return
        async with admission(db, deadline, clock, sleep, allowed=enabled) as (start, left):
            raw = await asyncio.wait_for(reader(future["instrument_key"]), min(left, 2.0))
            received = clock()
        rows = _bucket(s, minute, future, raw, start, received, allow_partial=True)
        present = {row["end_ms"] for row in rows}
        missing = [s.at(m) for m in range(minute-4, minute+1) if s.at(m) not in present]
        require(enabled(), "INPUTS_DISABLED")
        await db[BOOKS].insert_one(dict(
            _id=_id(s, minute), symbol=s.symbol, session=s.day, expiry=item["expiry"],
            minute=minute, master_ms=item["master_ms"], source=SOURCE, future_key=key,
            bars=rows, missing_ends=missing, astra_discard_after=discard_after(s, item["expiry"]),
        ))
        log.info("ASTRA %s %d future window rows=%d/5 traded=%d", s.symbol, minute,
                 len(rows), sum(row["volume"] > 0 for row in rows))
    except DuplicateKeyError:
        pass
    except Exception as exc:
        log.info("ASTRA %s %d future window unavailable (%s)", s.symbol, minute,
                 str(exc) if isinstance(exc, MissingEvidence) else type(exc).__name__)


async def supplement(cut, series, start):
    """Add missing rows for this local five-minute cut, without editing a primary receipt."""
    if not enabled() or getattr(cut, "local", None) is None or start != OPEN:
        return
    ctx = getattr(cut, "context", None) or {}
    key = (ctx.get("future") or {}).get("contract_key")
    if not key or key not in series or (len(series[key]) == cut.minute - start
            and not any("quiet_i1" in bar for bar in series[key])):
        return
    s = cut.s
    query = {"_id": {"$gte": _id(s, start + 5), "$lte": _id(s, cut.minute)},
             "symbol": s.symbol, "session": s.day, "expiry": cut.expiry,
             "master_ms": cut.master_ms, "source": SOURCE, "future_key": key}
    try:
        docs = await cut.db[BOOKS].find(query).to_list(length=(cut.minute-start)//5 + 1)
    except (PyMongoError, TimeoutError):
        return
    slots = {row["end_ms"]: row for row in series[key]}
    for doc in docs:
        m = doc.get("minute")
        require(type(m) is int and OPEN < m <= cut.minute and m % 5 == 0 and doc["_id"] == _id(s, m)
                and isinstance(doc.get("bars"), list) and 0 < len(doc["bars"]) <= 5, "INVALID_FUTURE_WINDOW")
        end = s.at(m)
        # Older documents were always complete. A subset is usable only if
        # independently sealed one-minute observations cover every omitted slot.
        missing = doc.get("missing_ends", [])
        expected = [s.at(i) for i in range(m-4, m+1)]
        require(isinstance(missing, list) and missing == [t for t in expected if t in missing]
                and len(missing) + len(doc["bars"]) == 5, "INVALID_FUTURE_WINDOW")
        for ts, row in zip((t for t in expected if t not in missing), doc["bars"], strict=True):
            require(isinstance(row, dict) and row.get("source") == SOURCE and row.get("key") == key and row.get("final") is True
                    and stamp(row.get("end_ms")) == ts and stamp(row.get("window_ms")) == end
                    and end <= stamp(row.get("requested_ms")) <= stamp(row.get("received_ms")) <= min(end+GRACE_MS, cut.now)
                    and all(type(row.get(k)) is int and 0 < row[k] < 10**12 for k in FIELDS[:4])
                    and row["low"] <= min(row["open"], row["close"]) <= max(row["open"],row["close"]) <= row["high"]
                    and type(row.get("volume")) is int and 0 <= row["volume"] < 10**12
                    and (row["volume"] or row["low"] == row["high"]), "INVALID_FUTURE_WINDOW")
        if any(t not in slots or not t <= stamp(slots[t].get("received_ms")) <= min(t+GRACE_MS, cut.now)
               for t in missing):
            continue
        for row in doc["bars"]:
            prior = slots.setdefault(stamp(row["end_ms"]), row)
            require(all(prior[k] == row[k] for k in FIELDS)
                    or volume_revision(cut, prior, row, stamp(row["requested_ms"])), "CONFLICTING_FUTURE_WINDOW")
    series[key] = [slots[t] for t in sorted(slots)]
