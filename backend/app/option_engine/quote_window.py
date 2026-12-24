"""Expiry-only temporary viewers on an already connected full-depth feed."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from pymongo.errors import DuplicateKeyError

from .capture import _until, now_ms
from .config import GRACE_MS, IST, MINUTE, Session, expiry_books
from .expiry_data import FIELDS, VIX, latest
from .market import BOOKS, discard_after
from .market_inputs import anchor, nearest
from .strategies.expiry import FILTER, MAX_TERMS, START, STOP
from .terms import MissingEvidence, require, stamp

log = logging.getLogger(__name__)
END = max(STOP.values())
HEADROOM = 100
VERSION = "astra-book-window-v1"


def window_end():
    # Last 14:49 rejection can need the 15:00 bid after its ten-minute hold.
    from .future_windows import enabled
    return END + int(enabled())


def _key(s, cutoff):
    return f"{VERSION}:{s.symbol}:{s.day}:{cutoff}"


async def window(db, s, book, stream, clock=now_ms, sleep=asyncio.sleep):
    """Use a bounded viewer lease, never start or reconfigure the app's connection."""
    now = clock()
    require(
        expiry_books()
        and s.regular
        and s.at(FILTER - 1) <= now < s.at(window_end())
        and book
        and (book["symbol"], book["session"], book["expiry"]) == (s.symbol, s.day, s.day)
        and s.at(0) <= stamp(book["known_ms"]) <= now,
        "NOT_EXPIRY_WINDOW",
    )
    status = stream.status()
    require(status.get("connected") and status.get("mode") == "full", "NO_CONNECTED_FULL_FEED")
    spot = await anchor(db, s, now)
    require(spot, "NO_SCAN_ANCHOR")
    selected = nearest(book, spot, 41)
    terms = {t["instrument_key"]: t["contract_key"] for t in book["terms"] if t["contract_key"] in selected}
    require(
        0 < len(selected) == len(terms) <= 82
        and all(k.startswith(s.study.segment + "|") and v == k + "|" + s.day for k, v in terms.items()),
        "INVALID_SCAN_SCOPE",
    )
    keys = set(terms) | {s.index_key, VIX}
    require(len(set(status["instrument_keys"]) | keys) <= 1500 - HEADROOM, "INSUFFICIENT_FEED_HEADROOM")
    lease = await asyncio.wait_for(stream.acquire_quote_batch(sorted(keys)), 2)
    try:
        # Subscribe locally for the last five seconds of each relevant cut only.
        for cutoff in [s.at(FILTER), *(s.at(m) + GRACE_MS for m in range(START, window_end()))]:
            if not expiry_books():
                break
            if clock() > cutoff - 5000:
                continue
            await _until(cutoff - 5000, clock, sleep)
            if not expiry_books() or clock() >= cutoff:
                continue
            watch = {VIX} if cutoff == s.at(FILTER) else keys
            queue = stream.subscribe(max_queue=MAX_TERMS, instrument_keys=watch)
            try:
                await _until(cutoff, clock, sleep)
            finally:
                stream.unsubscribe(queue)
            if not expiry_books() or queue.dropped_count or not stream.status().get("connected"):
                continue
            rows = [queue.get_nowait() for _ in range(queue.qsize())]
            # A reconnect halfway through a collection must not join two streams.
            if len({r.get("stream_connection") for r in rows}) > 1:
                continue
            accepted = latest(rows, watch, cutoff)
            sample = []
            for key, row in accepted.items():
                fields = {k: row[k] for k in FIELDS if k in row}
                if key in terms:
                    if (
                        row.get("contract_key", terms[key]) != terms[key]
                        or row.get("expiry_date", s.day) != s.day
                    ):
                        continue
                    fields.update(contract_key=terms[key], expiry_date=s.day)
                sample.append(fields)
            try:
                await db[BOOKS].insert_one(
                    dict(
                        _id=_key(s, cutoff),
                        symbol=s.symbol,
                        session=s.day,
                        expiry=s.day,
                        master_ms=book["known_ms"],
                        cutoff=cutoff,
                        keys=sorted(watch),
                        ticks=sample,
                        astra_discard_after=discard_after(s, s.day),
                    )
                )
            except DuplicateKeyError:
                pass
    finally:
        await stream.release_quote_batch(lease)


async def cached(cut, keys, now):
    if not expiry_books():
        return {}, set()
    s = cut.s
    doc = await cut.db[BOOKS].find_one({"_id": _key(s, now)})
    if not doc:
        return {}, set()
    require(
        doc["symbol"] == s.symbol
        and doc["session"] == doc["expiry"] == cut.expiry == s.day
        and doc["master_ms"] == cut.master_ms
        and doc["cutoff"] == now
        and len(doc["ticks"]) <= len(doc["keys"]) <= 84,
        "INVALID_QUOTE_WINDOW",
    )
    watched = set(doc["keys"]) & keys
    return latest(doc["ticks"], watched, now), watched


async def run_quotes(db, stream, symbol):
    while expiry_books():
        now = now_ms()
        s = Session(symbol, datetime.fromtimestamp(now / 1000, IST).date().isoformat())
        if s.regular and s.at(FILTER - 1) <= now < s.at(window_end()):
            try:
                book = await db[BOOKS].find_one({"_id": f"market-v1:{symbol}:{s.day}"})
                if book and book["expiry"] == s.day:
                    await window(db, s, book, stream)
            except Exception as exc:
                log.warning(
                    "ASTRA %s book viewer unavailable (%s)",
                    symbol,
                    str(exc) if isinstance(exc, MissingEvidence) else type(exc).__name__,
                )
        await asyncio.sleep(10 if s.at(FILTER - 1) <= now < s.at(window_end()) else 30)
