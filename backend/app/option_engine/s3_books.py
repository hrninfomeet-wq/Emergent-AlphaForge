"""Passive midday expiry books. This process never requests a feed key or owns a connection."""
import asyncio
from datetime import datetime
import logging
import os

from pymongo.errors import DuplicateKeyError

from . import expiry_data
from .capture import _until, now_ms
from .config import GRACE_MS, IST, MINUTE, STUDIES, Session, expiry_books, local_enabled, market_inputs
from .market import BOOKS, discard_after
from .s3_spot import original_minutes
from .strategies import s3_compression as base
from .terms import MissingEvidence, require, stamp

log = logging.getLogger(__name__)
FLAG = "ALPHAFORGE_ASTRA_S3_BOOKS"
VERSION = "astra-s3-books-v1"
LAST = base.LAST + 1 + base.HORIZON
MAX_KEYS = 18  # Three active decisions, each ATM and its neighbors on both sides.
SEAL_MS = 1000


def enabled():
    return local_enabled() and market_inputs() and expiry_books() and os.getenv(FLAG) == "1"


def _key(s, cutoff):
    return f"{VERSION}:{s.symbol}:{s.day}:{cutoff}"


async def _scope(db, s, minute, book):
    """Rebuild the recent pins from original anchor receipts, including after a restart."""
    from . import s3_shadow
    from .strategies.s3_early import aligned

    known = stamp(book["known_ms"])
    strikes = sorted({t["strike_paise"] for t in book["terms"]})
    wanted = set()
    # An interim resumption uses the next block's already-known ATM. It can
    # move beyond the previous wings. Preserve all existing book slots first.
    last = aligned(minute) if s3_shadow.enabled() else minute
    for m in range(base.FIRST, min(last, base.LAST) + 1, 5):
        end = s.at(m - 15)
        if minute > m + 1 + base.HORIZON or not s.at(0) <= known <= end:
            continue
        doc = await db.candles_1m.find_one({"instrument": s.symbol, "ts": end - MINUTE})
        anchor = original_minutes(s, [doc] if doc else [], m-16, m-15).get(m-15)
        if not anchor:
            continue
        try:
            pair = base.pin(s, m, anchor, book["terms"], known)
        except MissingEvidence:
            continue
        strike = pair["CE"]["strike_paise"]
        if m > minute:
            if 2 * (len(wanted) + 1) <= MAX_KEYS:
                wanted.add(strike)
            continue
        i = strikes.index(strike)
        wanted.update(strikes[max(i - 1, 0):i + 2])
    terms = {t["instrument_key"]: t["contract_key"] for t in book["terms"] if t["strike_paise"] in wanted}
    require(len(terms) <= MAX_KEYS, "S3_BOOK_SCOPE")
    return terms


async def capture(db, stream, s, minute, clock=now_ms, sleep=asyncio.sleep):
    cutoff = s.at(minute) + GRACE_MS
    if not (enabled() and s.regular and base.FIRST <= minute <= LAST
            and s.at(minute) <= clock() <= cutoff - 5000):
        return False
    book = await db[BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    if not book or (book["symbol"], book["session"], book["expiry"]) != (s.symbol, s.day, s.day):
        return False
    terms = await _scope(db, s, minute, book)
    if not terms or clock() > cutoff - 5000:
        return False
    await _until(cutoff - 5000, clock, sleep)
    before = stream.status()
    keys = terms.keys() & set(before.get("instrument_keys", ()))
    if not (enabled() and keys and clock() <= cutoff - 4000
            and before.get("connected") and before.get("mode") == "full"):
        return False
    queue = stream.subscribe(max_queue=2048, instrument_keys=keys)
    try:
        await _until(cutoff, clock, sleep)
    finally:
        stream.unsubscribe(queue)
    sealed, after = clock(), stream.status()
    if not enabled() or not cutoff <= sealed <= cutoff + SEAL_MS:
        return False
    rows = [queue.get_nowait() for _ in range(queue.qsize())]
    sockets = {r.get("stream_connection") for r in rows}
    intact = (not queue.dropped_count and after.get("connected") and len(sockets) == 1 and all(sockets)
              and all(before.get(k) == after.get(k) for k in ("session_id", "reconnect_count", "mode")))
    # Empty watched samples also seal the cut. A later lookup cannot rescue a broken feed.
    sample = []
    if intact:
        for token, row in expiry_data.latest(rows, keys, cutoff).items():
            if row.get("contract_key", terms[token]) != terms[token] or row.get("expiry_date", s.day) != s.day:
                continue
            fields = {k: row[k] for k in expiry_data.FIELDS if k in row}
            fields.update(contract_key=terms[token], expiry_date=s.day)
            sample.append(fields)
    try:
        await db[BOOKS].insert_one(dict(
            _id=_key(s, cutoff), symbol=s.symbol, session=s.day, expiry=s.day, master_ms=book["known_ms"],
            cutoff=cutoff, sealed_ms=sealed, keys=sorted(keys), ticks=sample,
            astra_discard_after=discard_after(s, s.day)))
        return True
    except DuplicateKeyError:
        return False


async def ticks(cut, keys, now):
    """Preserve watched failures. Only unobserved tokens can use the existing timed reader."""
    s = cut.s
    minute, offset = divmod(now - s.at(0), MINUTE)
    require(s.regular and cut.expiry == s.day and base.FIRST <= minute <= LAST
            and offset == GRACE_MS and s.at(0) <= cut.master_ms <= s.at(minute - 15), "S3_BOOK_SCOPE")
    doc = await cut.db[BOOKS].find_one({"_id": _key(s, now)}) if enabled() else None
    if not doc:
        return await expiry_data._ticks(cut, keys, now)
    require(doc["symbol"] == s.symbol and doc["session"] == doc["expiry"] == s.day
            and doc["master_ms"] == cut.master_ms and doc["cutoff"] == now
            and now <= stamp(doc["sealed_ms"]) <= now + SEAL_MS
            and len(doc["ticks"]) <= len(doc["keys"]) <= MAX_KEYS, "INVALID_S3_BOOK")
    watched = keys.intersection(doc["keys"])
    observed = expiry_data.latest(doc["ticks"], watched, now)
    other = keys - watched
    if other:
        observed.update(await expiry_data._ticks(cut, other, now))
    return observed


async def run(db, stream):
    """Schedule independently of the shared observer and the afternoon expiry window."""
    while enabled() and stream is not None:
        now = now_ms()
        day = datetime.fromtimestamp(now / 1000, IST).date().isoformat()
        sessions = [Session(symbol, day) for symbol in STUDIES]
        first = sessions[0]
        minute = (now - first.at(0)) // MINUTE
        if not first.regular or minute < base.FIRST - 1 or minute > LAST:
            await asyncio.sleep(30)
            continue
        if now > first.at(minute) + GRACE_MS - 5000 or minute < base.FIRST:
            minute += 1
        await _until(first.at(minute), now_ms, asyncio.sleep)
        if minute > LAST:
            continue
        results = await asyncio.gather(
            *(asyncio.wait_for(capture(db, stream, s, minute), 14) for s in sessions),
            return_exceptions=True)
        for s, result in zip(sessions, results):
            if isinstance(result, Exception):
                log.warning("ASTRA S3 %s book sample unavailable (%s)", s.symbol, type(result).__name__)
        await _until(first.at(minute + 1), now_ms, asyncio.sleep)
