"""Optional pre-open preparation for the local ASTRA studies. Never writes to a trading feed."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from app.nse_calendar import available_calendar_years, is_trading_day, trading_days_in_range

from . import daily_cash, daily_cycle, daily_sources, future_windows, manifest, market, s2_reserve
from .config import IST, MINUTE, OPEN, STUDIES, Session, daily_enabled
from .coordinator import now_ms
from .directional_data import front_future
from .preopen_study import CYCLE
from .terms import MissingEvidence, require, stamp

log = logging.getLogger(__name__)
START = OPEN - 30
STOP_MARGIN = 10_000
MAX_RUN = 120_000
RETRY_MS = 60_000
VERSION = "daily-prep-v1"
EMPTY = ("OFF", "MISSING")


def _key(s):
    return f"{VERSION}:{s.symbol}:{s.day}"


def _end(s):
    return s.at(OPEN) - STOP_MARGIN


def _calendar(s):
    if int(s.day[:4]) not in available_calendar_years():
        return "CALENDAR_UNVERIFIED"
    if not is_trading_day(s.day) or not s.regular:
        return "NO_REGULAR_SESSION"
    return "READY"


def _blank(status, master="NOT_STARTED", **extra):
    return dict(status=status, master=master, upstox="NOT_STARTED", cycle="NOT_STARTED",
                basket="NOT_STARTED", **extra)


async def status(db, s, cutoff):
    """Return the last check known by this view's clock. No provider calls on the read path."""
    calendar = _calendar(s)
    if calendar != "READY":
        return _blank("BLOCKED", calendar)
    row = await db[market.BOOKS].find_one({"_id": _key(s)}, {"checks": 1})
    last = next((r for r in reversed((row or {}).get("checks", []))
                 if s.at(START) <= stamp(r.get("checked_ms")) <= cutoff), None)
    if last is None:
        if cutoff >= _end(s):
            # A disabled worker and a pruned cache both leave no check to attest a miss.
            return {"status": "UNAVAILABLE"}
        return _blank("WAITING", next_retry_ms=s.at(START)) if cutoff < s.at(START) else _blank("WAITING")
    if cutoff >= _end(s) and last["status"] not in ("PINNED", "PARTIAL"):
        last["status"] = "MISSED"
    if last.get("next_retry_ms", 0) <= cutoff:
        last.pop("next_retry_ms", None)
    return last


def _reason(exc):
    if isinstance(exc, MissingEvidence) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", str(exc)):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return "PREP_TIMEOUT"
    return "PREP_UNAVAILABLE"


async def _stored(db, s, book):
    doc = await db.astra_directional_manifest.find_one(
        {"_id": f"{s.symbol}:{s.day}"}, {"cycle.frozen": 0}
    ) or {}
    if doc:
        require(doc.get("symbol") == s.symbol and doc.get("session") == s.day
                and doc.get("expiry") == book["expiry"] and doc.get("schema") == manifest.SCHEMA
                and s.at(0) <= stamp(doc.get("known_ms")) <= s.at(OPEN), "MANIFEST_CONFLICT")
    return doc


async def _section(db, s, book, name, reader, clock, deadline):
    try:
        if name == "cycle":
            part = await daily_cycle.build(db, s, book, reader, clock)
        else:
            part = await daily_cash.build(db, s, reader, clock)
        received = stamp(clock())
        # A file may have arrived while the history request was in flight. It wins even if invalid.
        result = (await manifest.prepare(db, s, book, clock))[name]
        if result not in EMPTY:
            return result
        known = stamp(clock())
        require(daily_enabled() and received <= known < deadline, "PREP_CUTOFF")
        return await manifest.pin(db, s, book, name, part, received, known)
    except Exception as exc:
        return _reason(exc)


async def master_failure(db, s, exc, when):
    """Save a safe reason until the next daily check. No HTTP body, URL or exception text."""
    if not daily_enabled() or not s.at(START) <= when < _end(s):
        return
    reason = _reason(exc)
    if getattr(getattr(exc, "response", None), "status_code", None) == 429:
        reason = "MASTER_RATE_LIMITED"
    elif reason == "PREP_TIMEOUT":
        reason = "MASTER_TIMEOUT"
    elif reason == "PREP_UNAVAILABLE":
        reason = "MASTER_FETCH_OR_PARSE_FAILED"
    await db[market.BOOKS].update_one(
        {"_id": "failure:" + _key(s)},
        {"$set": {"reason": reason, "failed_ms": when, market.PRUNE_FIELD: market.discard_after(s, s.day)}},
        upsert=True,
    )


async def _prepare(db, s, reader, clock, deadline, check):
    # Reuse the observer's first-write-only catalogue. Never start a competing master download.
    book = await db[market.BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    if not book:
        failure = await db[market.BOOKS].find_one(
            {"_id": "failure:" + _key(s), "failed_ms": {"$gte": s.at(START), "$lte": clock()}}
        )
        check.update(master=failure["reason"] if failure else "MISSING", status="WAITING")
        if failure:
            check["master_failed_ms"] = failure["failed_ms"]
        return
    require(book.get("symbol") == s.symbol and book.get("session") == s.day
            and s.at(0) <= stamp(book.get("known_ms")) <= clock()
            and isinstance(book.get("expiry"), str) and book["expiry"] >= s.day
            and is_trading_day(book["expiry"]), "UNPROVEN_MASTER")
    front_future(s, book.get("future"))
    check.update(master="READY")
    current = await manifest.prepare(db, s, book, clock)
    doc = await _stored(db, s, book)
    pending = []
    for name in manifest.PARTS:
        check[name] = "PINNED" if name in doc else current[name]
        if check[name] in EMPTY:
            if reader.auth == "SESSION_PRESENT":
                pending.append(name)
                check[name] = "PREPARING"
            else:
                check[name] = reader.auth
    if pending:
        results = await asyncio.gather(*(_section(db, s, book, name, reader, clock, deadline) for name in pending))
        check.update(zip(pending, results))
        doc = await _stored(db, s, book)
    for name in manifest.PARTS:
        if name in doc:
            check[name] = "PINNED"
    if "cycle" in doc:
        part = doc["cycle"]
        check.update(cycle_keys=len(part["keys"]))
        check.update(prior_sessions=len(trading_days_in_range(part["anchor"], s.day)) - 1)
        if part.get("acquisition", {}).get("missing_histories"):
            check["missing_histories"] = len(part["acquisition"]["missing_histories"])
        if (future_windows.enabled() and check["prior_sessions"] and part.get("variant") == CYCLE
                and reader.auth == "SESSION_PRESENT" and clock() + 5000 < deadline):
            # Run only after the mandatory sections. Preserve their deadlines and receipts.
            try:
                stop = deadline - 3000
                check["s2_reserve"] = await asyncio.wait_for(
                    s2_reserve.prepare(db, s, book, part, reader, clock, stop), (stop - clock()) / 1000
                )
            except Exception as exc:
                check["s2_reserve"] = _reason(exc)
    if "basket" in doc:
        check.update(member_count=len(doc["basket"]["keys"]))
    check["upstox"] = reader.auth
    count = sum(check[k] == "PINNED" for k in manifest.PARTS)
    if count == len(manifest.PARTS) and reader.auth == "SESSION_PRESENT":
        check["status"] = "PINNED"
    elif count:
        check["status"] = "PARTIAL"
    else:
        check["status"] = "WAITING" if reader.auth != "SESSION_PRESENT" else "BLOCKED"


async def prepare(db, s, reader, clock=now_ms):
    """One bounded attempt per index. Concurrent workers and restarts use the same expiring lease."""
    now = clock()
    if not (daily_enabled() and _calendar(s) == "READY" and s.at(START) <= now < _end(s)):
        return
    table = db[market.BOOKS]
    owner = uuid4().hex
    deadline = min(now + MAX_RUN, _end(s))
    check = _blank("PREPARING", checked_ms=now)
    check["upstox"] = reader.auth
    try:
        await table.update_one(
            {"_id": _key(s), "next_ms": {"$lte": now}, "complete": {"$ne": True}},
            {"$set": {"owner": owner, "next_ms": deadline + 5_000,
                      market.PRUNE_FIELD: market.discard_after(s, s.day)},
             "$push": {"checks": {"$each": [check], "$slice": -128}}},
            upsert=True,
        )
    except DuplicateKeyError:
        return
    try:
        left = (deadline - clock()) / 1000
        require(left > 0, "PREP_CUTOFF")
        await asyncio.wait_for(_prepare(db, s, reader, clock, deadline, check), left)
    except Exception as exc:
        reason = _reason(exc)
        if check["master"] == "NOT_STARTED":
            check["master"] = reason
        for name in manifest.PARTS:
            if check[name] != "PINNED":
                check[name] = reason
        check["status"] = "PARTIAL" if "PINNED" in (check["cycle"], check["basket"]) else "BLOCKED"
    check["checked_ms"] = max(now, clock())
    complete = check["status"] == "PINNED"
    delay = RETRY_MS if check["status"] == "WAITING" or check["upstox"] != "SESSION_PRESENT" else 3 * MINUTE
    retry = min(check["checked_ms"] + delay, _end(s) - 30_000)
    if not complete and retry > check["checked_ms"]:
        check["next_retry_ms"] = retry
    await table.update_one(
        {"_id": _key(s), "owner": owner},
        {"$set": {"next_ms": check.get("next_retry_ms", _end(s)), "complete": complete, "owner": None},
         "$push": {"checks": {"$each": [check], "$slice": -128}}},
    )
    return check


async def tick(db, clock=now_ms):
    now = clock()
    day = datetime.fromtimestamp(now / 1000, IST).date().isoformat()
    sessions = [Session(symbol, day) for symbol in STUDIES]
    first = sessions[0]
    if not (daily_enabled() and _calendar(first) == "READY" and first.at(START) <= now < _end(first)):
        return
    # Skip the broker metadata lookup and lease attempts while both sessions are settled or cooling down.
    keys = [_key(s) for s in sessions]
    held = await db[market.BOOKS].find(
        {"_id": {"$in": keys}, "$or": [{"complete": True}, {"next_ms": {"$gt": now}}]}, {"_id": 1}
    ).to_list(length=len(keys))
    if len(held) == len(sessions):
        return [None] * len(sessions)
    reader = daily_sources.Reader(db, day, _end(first), clock, await daily_sources.connection())
    results = await asyncio.gather(*(prepare(db, s, reader, clock) for s in sessions), return_exceptions=True)
    for s, result in zip(sessions, results):
        if isinstance(result, Exception):
            log.warning("ASTRA %s preparation unavailable (%s)", s.symbol, _reason(result))
    return results


async def run(db):
    while daily_enabled():
        try:
            await tick(db)
        except Exception as exc:
            log.warning("ASTRA daily preparation deferred (%s)", _reason(exc))
        await asyncio.sleep(15)
