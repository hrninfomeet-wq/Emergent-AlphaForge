"""Low-priority ASTRA GETs. One durable lease shared by both indices and processes."""
from __future__ import annotations

from contextlib import asynccontextmanager
from math import ceil
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from .config import CAPTURES, capturing
from .terms import MissingEvidence, require

BUDGET = "astra:market-gets"
SPACING_MS = 1000
LEASE_MS = 11_000  # longer than the longest bounded single GET
WRITE_MARGIN_MS = 350


@asynccontextmanager
async def admission(db, deadline, clock, sleep, *, allowed=None, wait_for_cooldown=False):
    """Never queue work past its own cut. A lost owner costs a bounded gap."""
    from app.upstox_client import MarketRateLimit, market_read_pressure

    collection = db[CAPTURES]
    allowed = allowed or capturing
    owner = uuid4().hex
    stop = deadline - WRITE_MARGIN_MS
    while True:
        now = clock()
        busy, cooldown = market_read_pressure()
        if cooldown:
            # A previous slot's cooldown can finish during this one. Wait for
            # the entire remaining interval, then recheck both gates. Never
            # retry a refused GET or borrow time from the write margin.
            wait = ceil(cooldown * 1000)
            require(wait_for_cooldown and allowed() and now + wait < stop, "RATE_LIMITED")
            await sleep(wait / 1000)
            continue
        require(allowed() and now < stop, "MARKET_BUSY" if busy else "BUDGET_EXHAUSTED")
        if busy:
            await sleep(min(100, stop - now) / 1000)
            continue
        try:
            # Conditional upsert on the unique key. A live lease, spacing guard
            # or cooldown makes the insert lose, including after a restart.
            await collection.update_one(
                {"_id": BUDGET, "next_ms": {"$lte": now}},
                {"$set": {"owner": owner, "next_ms": now + LEASE_MS, "limited": False}},
                upsert=True)
            break
        except DuplicateKeyError:
            held = await collection.find_one({"_id": BUDGET})
            require(held and (not held["limited"] or
                    (wait_for_cooldown and held["next_ms"] < stop)), "RATE_LIMITED")
            delay = min(200 if held["owner"] else SPACING_MS, max(1, held["next_ms"] - now))
            await sleep(min(delay, stop - now) / 1000)

    start = clock()
    release = start + SPACING_MS
    limited = False
    try:
        require(start < stop and start - now < 1000 and allowed(), "BUDGET_EXHAUSTED")
        busy, cooldown = market_read_pressure()
        require(not cooldown, "RATE_LIMITED")
        require(not busy, "MARKET_BUSY")
        yield start, (stop - start) / 1000
    except MarketRateLimit as exc:
        release = clock() + exc.seconds * 1000
        limited = True
        raise MissingEvidence("RATE_LIMITED") from None
    finally:
        await collection.update_one(
            {"_id": BUDGET, "owner": owner},
            {"$set": {"next_ms": release, "owner": None, "limited": limited}})
