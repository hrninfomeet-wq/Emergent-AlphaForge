"""Post-close compaction. Only redundant, verified current-study pair copies qualify."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from .capture import checked_receipt
from .config import CAPTURES, COLLECTION, END, GRACE_MS, MINUTE, REFERENCE, VERSION, Session, shared_enabled
from .evidence import index_bar, option_bar
from .market import BOOKS, PRUNE_FIELD, discard_after
from .replay import snapshot
from .terms import require, stamp

log = logging.getLogger(__name__)


def _duplicate(s, doc, packet, pins, now):
    """Match both normalized journal prices and receipt clocks before shedding raw OHLCV."""
    minute = doc["slot"]
    require(REFERENCE < minute < END and doc["version"] == VERSION, "PROTECTED_SLOT")
    checked_receipt(doc, s, minute)
    keys = [pins[k]["contract_key"] for k in ("CE", "PE")]
    expiry = pins["CE"]["expiry"]
    due = stamp(discard_after(s, expiry))
    require(
        due == stamp(doc["compact_after"]) <= now
        and doc["pinned_keys"] == keys
        and doc["dte"] == pins["CE"]["dte"]
        and doc["batch_index"] is (doc["index"] is not None)
        and doc["expiry"] == expiry
        and packet.get("source") == "shortlist"
        and not packet.get("error")
        and packet["capture"]["id"] == doc["_id"]
        and packet["capture"]["sealed_ms"] == doc["sealed_ms"]
        and doc["coverage"] == dict(requested=2, received=2, failed=0, issues={}),
        "NOT_DISPOSABLE",
    )
    rows = {r["contract_key"]: r for r in doc["rows"]}
    require(len(doc["rows"]) == 2 and set(rows) == set(keys), "WRONG_PAIR")
    end = s.at(minute)
    require(len(doc["attempts"]) == 1, "PRESERVE_RETRY_DIAGNOSTICS")
    attempt = doc["attempts"][0]
    sent, received = stamp(attempt["requested_ms"]), stamp(attempt["received_ms"])
    tokens = [t["instrument_key"] for t in pins.values()]
    if doc["batch_index"]:
        tokens.append(s.index_key)
        spot = doc["index"]
        require(
            spot["instrument_key"] == s.index_key
            and spot["requested_ms"] == sent
            and spot["available_ms"] == received
            and spot["bar_source"] == "upstox_prev_ohlc_I1"
            and index_bar(s, spot, end - MINUTE, end + GRACE_MS) == packet["spot"],
            "INDEX_CHANGED",
        )
    require(
        attempt["keys"] == sorted(tokens)
        and attempt["accepted"] == 2
        and not attempt.get("error")
        and not attempt["issues"]
        and end <= doc["started_ms"] <= attempt["queued_ms"] <= sent <= received <= doc["sealed_ms"]
        and all(r["requested_ms"] == sent and r["last_retrieved_at"] == received for r in rows.values()),
        "RECEIPT_CHANGED",
    )
    expected = [
        option_bar(s, term, rows[term["contract_key"]], end - MINUTE, end + GRACE_MS)
        for term in pins.values()
    ]
    require(sorted(expected, key=lambda r: r["contract_key"]) == packet["bars"], "JOURNAL_MISMATCH")


async def compact(db, now, limit=600, cursor=None):
    collection = db[CAPTURES]
    query = {
        "version": VERSION,
        "sealed": True,
        "slot": {"$gt": REFERENCE, "$lt": END},
        "compact_after": {"$lte": datetime.fromtimestamp(now / 1000, timezone.utc)},
    }
    if cursor:
        when, key = cursor["last"]
        query["$or"] = [{"compact_after": {"$gt": when}}, {"compact_after": when, "_id": {"$gt": key}}]
    docs = await collection.find(query).sort([("compact_after", 1), ("_id", 1)]).to_list(length=limit)
    if cursor is not None:
        cursor.clear()
        if len(docs) == limit:
            cursor["last"] = (docs[-1]["compact_after"], docs[-1]["_id"])
    sessions = {}
    removed = 0
    for doc in docs:
        try:
            s = Session(doc["symbol"], doc["session"])
            if s.key not in sessions:
                journal = await db[COLLECTION].find_one({"_id": s.key})
                sessions[s.key] = None
                if (
                    not journal
                    or journal["steps"][0]["packet"].get("universe", {}).get("post_open") != "pinned"
                ):
                    continue
                check = await asyncio.to_thread(snapshot, s, journal, s.at(1440), enabled=True, replay=True)
                if check["verified"]:
                    sessions[s.key] = (
                        journal["state"]["pins"],
                        {st["packet"]["minute"]: st["packet"] for st in journal["steps"]},
                    )
            if not sessions[s.key]:
                continue
            pins, packets = sessions[s.key]
            _duplicate(s, doc, packets[doc["slot"]], pins, now)
            match = {
                k: doc[k]
                for k in (
                    "_id",
                    "symbol",
                    "session",
                    "expiry",
                    "dte",
                    "slot",
                    "version",
                    "sealed",
                    "sealed_ms",
                    "compact_after",
                    "pinned_keys",
                    "rows",
                    "attempts",
                    "batch_index",
                    "index",
                    "coverage",
                )
            }
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError, IndexError):
            continue  # No positive proof of redundancy. Keep the original.
        # Compare-and-set on the exact payload. A concurrent correction invalidates the check.
        result = await collection.update_one(
            match,
            {
                "$unset": {"rows": "", "index": "", "attempts": "", "compact_after": ""},
                "$set": {"compact": "journal-pair-v1"},
            },
        )
        removed += result.modified_count
    return removed


async def indexes(db):
    # A TTL index is deliberately confined to the new disposable cache.
    await db[BOOKS].create_index(PRUNE_FIELD, expireAfterSeconds=0, name="astra_cache_expiry")
    await db[CAPTURES].create_index(
        [("compact_after", 1), ("_id", 1)],
        partialFilterExpression={"compact_after": {"$exists": True}},
        name="astra_pairs_due",
    )


async def maintain(db):
    ready = False
    cursor = {}
    while shared_enabled():
        try:
            if not ready:
                await indexes(db)
                ready = True
            count = await compact(db, int(datetime.now(timezone.utc).timestamp() * 1000), cursor=cursor)
            if count:
                log.info("ASTRA compacted %d redundant pair batches", count)
        except Exception as exc:
            log.warning("ASTRA maintenance deferred (%s)", type(exc).__name__)
        await asyncio.sleep(1800)
