"""Optional local feed for independently timestamped contract OI and delta.

The trusted producer replaces one JSON file per index atomically at each close.
Only this process stamps arrival. Never infer a field update from quote clocks.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
import time
from copy import deepcopy
from pathlib import Path

from pymongo.errors import DuplicateKeyError, PyMongoError

from .config import GRACE_MS, MINUTE, shared_enabled
from .market import BOOKS, MAX_TERMS, discard_after
from .policy import WINDOWS
from .terms import MissingEvidence, paise, require, stamp

SCHEMA = "astra-fields-v1"
SOURCE = "ALPHAFORGE_ASTRA_FIELD_SOURCE"
DIRECTORY = "ALPHAFORGE_ASTRA_FIELD_DIR"
MAX_BYTES = 1024 * 1024
_sealed = {}  # One successful cut per symbol. DB uniqueness also covers restarts.


def _source():
    name = os.getenv(SOURCE, "")
    if shared_enabled() and re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", name):
        return name


def _now():
    return time.time_ns() // 1_000_000


def _key(s, end):
    return f"{SCHEMA}:{s.symbol}:{s.day}:{end}"


def _boundary(s, received):
    minute, offset = divmod(received - s.at(0), MINUTE)
    first = WINDOWS["S2"][0] - 15
    relevant = (
        first <= minute < WINDOWS["S1"][1]
        and minute % 5 == 0
        or WINDOWS["S4"][0] <= minute < WINDOWS["S4"][1]
    )
    if relevant and offset <= GRACE_MS and s.regular:
        return s.at(minute)


def _parse(s, expiry, terms, packet, end, received, source):
    """Recheck scope and field clocks on read, including the prior 15-minute cut."""
    require(
        isinstance(packet, dict)
        and set(packet) == {"schema", "source", "symbol", "session", "expiry", "end_ms", "legs"}
        and packet["schema"] == SCHEMA
        and packet["source"] == source
        and packet["symbol"] == s.symbol
        and packet["session"] == s.day
        and packet["expiry"] == expiry
        and stamp(packet["end_ms"]) == end
        and _boundary(s, received) == end
        and isinstance(packet["legs"], list)
        and 0 < len(packet["legs"]) <= len(terms) <= MAX_TERMS,
        "INVALID_FIELD_PACKET",
    )
    listed = {t["contract_key"]: t for t in terms}
    require(len(listed) == len(terms), "AMBIGUOUS_DATED_TERM")
    seen, deltas, oi = set(), {}, {}
    for leg in packet["legs"]:
        require(
            isinstance(leg, dict)
            and set(leg)
            <= {"contract_key", "side", "strike_paise", "oi", "oi_updated_ms", "delta_bps", "delta_ms"}
            and isinstance(leg.get("contract_key"), str)
            and ("oi" in leg or "delta_bps" in leg)
            and ("oi" in leg) == ("oi_updated_ms" in leg)
            and ("delta_bps" in leg) == ("delta_ms" in leg),
            "INVALID_FIELD_LEG",
        )
        key = leg["contract_key"]
        term = listed.get(key)
        require(
            term
            and key not in seen
            and key == term["instrument_key"] + "|" + expiry
            and key.startswith(s.study.segment + "|")
            and term["expiry"] == expiry
            and term["symbol"] == s.symbol
            and term["side"] == leg.get("side")
            and 0 < stamp(leg.get("strike_paise")) == paise(term["strike"]),
            "FIELD_IDENTITY_MISMATCH",
        )
        seen.add(key)
        if "oi" in leg:
            updated, value = stamp(leg["oi_updated_ms"]), leg["oi"]
            require(
                end - 4 * MINUTE <= updated <= end
                and isinstance(value, int)
                and not isinstance(value, bool)
                and 0 < value < 10**12,
                "INVALID_TIMED_OI",
            )
            oi[key] = dict(
                contract_key=key, value=int(value), updated_ms=updated, received_ms=received, source=source
            )
        if "delta_bps" in leg:
            updated, value = stamp(leg["delta_ms"]), leg["delta_bps"]
            sign = 1 if term["side"] == "CE" else -1
            require(
                end - MINUTE <= updated <= end
                and isinstance(value, int)
                and not isinstance(value, bool)
                and 0 <= sign * value <= 10000,
                "INVALID_TIMED_DELTA",
            )
            deltas[key] = dict(
                delta_bps=int(value), delta_ms=updated, delta_received_ms=received, delta_source=source
            )
    return deltas, oi


async def record(db, s, packet):
    """Admit one immutable, complete producer packet for a current cut only."""
    source = _source()
    require(source, "FIELD_FEED_DISABLED")
    received = _now()
    end = _boundary(s, received)
    require(end and isinstance(packet, dict) and stamp(packet.get("end_ms")) == end, "NOT_CURRENT_CUT")
    # A producer may reuse its input buffer while the master lookup awaits.
    packet = deepcopy(packet)
    collection = db[BOOKS]
    book = await collection.find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    require(
        book
        and book["symbol"] == s.symbol
        and book["session"] == s.day
        and s.at(0) <= stamp(book["known_ms"]) <= end,
        "UNPROVEN_MASTER",
    )
    _parse(s, book["expiry"], book["terms"], packet, end, received, source)
    doc = dict(
        _id=_key(s, end),
        received_ms=received,
        packet=packet,
        astra_discard_after=discard_after(s, book["expiry"]),
    )
    try:
        await collection.insert_one(doc)
    except DuplicateKeyError:
        original = await collection.find_one({"_id": doc["_id"]})
        require(original and original["packet"] == packet, "FIELD_CUT_SEALED")
        return "ALREADY_RECORDED"
    return "FIELDS_RECORDED"


def _unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "DUPLICATE_FIELD_KEY")
    return result


def _file(directory, symbol):
    path = Path(directory) / f"{symbol}.json"
    require(path.is_absolute() and not str(path).startswith(("//", "\\\\")), "INVALID_FIELD_DIRECTORY")
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_size <= MAX_BYTES, "INVALID_FIELD_FILE")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "INVALID_FIELD_FILE")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique)


async def poll(db, s):
    """Called by the shared worker. No provider, file write or backfill path."""
    source, directory = _source(), os.getenv(DIRECTORY)
    if not source or not directory:
        return "FIELD_FEED_DISABLED"
    end = _boundary(s, _now())
    if not end:
        return "OFF_CUT"
    key = (end, source, directory)
    if _sealed.get(s.symbol) == key:
        return "ALREADY_RECORDED"
    try:
        packet = await asyncio.wait_for(asyncio.to_thread(_file, directory, s.symbol), 1)
        result = await asyncio.wait_for(record(db, s, packet), 1)
    except FileNotFoundError:
        return "NO_FIELD_FILE"
    except MissingEvidence as exc:
        return str(exc)
    except (OSError, TimeoutError, PyMongoError):
        return "FIELD_FEED_UNAVAILABLE"
    except (KeyError, TypeError, ValueError, RecursionError, ArithmeticError):
        return "INVALID_FIELD_PACKET"
    _sealed[s.symbol] = key
    return result


async def _load(cut, end, source):
    try:
        doc = await asyncio.wait_for(cut.db[BOOKS].find_one({"_id": _key(cut.s, end)}), 0.4)
        if doc:
            received = stamp(doc["received_ms"])
            require(received <= cut.now, "FIELD_RECEIPT_AFTER_CUT")
            return _parse(cut.s, cut.expiry, cut.terms, doc["packet"], end, received, source)
    except (
        OSError,
        TimeoutError,
        PyMongoError,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        ArithmeticError,
    ):
        # Optional data loss cannot block native fields, fresh books or the basket.
        pass
    return {}, {}


async def read(cut, end):
    """One bounded cache read for both families. Cut objects live for a single observation."""
    source = _source()
    if not source:
        return {}, {}
    key = (SCHEMA, end, source)
    if key not in cut.cache:
        cut.cache[key] = asyncio.create_task(_load(cut, end, source))
    return await asyncio.shield(cut.cache[key])
