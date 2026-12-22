"""Canonical closed index minutes, point-in-time revisions, and deferred day hashes."""
from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid
from datetime import datetime, timezone

import pandas as pd
from pymongo import UpdateOne
from pymongo.errors import DuplicateKeyError

from app.bar_events import signal_bar_flushed
from app.warehouse import _hash_day, _ist_day_bounds_ms, _ms_to_ist_date

log = logging.getLogger(__name__)
FIELDS = ("open", "high", "low", "close", "volume")
META = ("bar_status", "bar_source", "bar_revision", "bar_end_ms", "available_ms",
        "repair_pending_ms")
MINUTE_MS = 60_000
LIVE_SOURCE = "upstox_ws_v3"


def asof_candle(row, asof_ms, *, allow_legacy=False):
    """Select the last finalized version *known* by the decision wall clock."""
    try:
        ts = int(row["ts"])
        when = int(asof_ms)
        if ts + MINUTE_MS > when:
            return None
        versions = [*(row.get("bar_history") or []), row]
        for version in reversed(versions):
            available = version.get("available_ms")
            legacy = available is None and version.get("bar_status") is None and not version.get("bar_revision")
            if legacy:
                if not allow_legacy:
                    continue
            elif version.get("bar_status") != "final" or available is None or int(available) > when:
                continue
            if version.get("repair_pending_ms") and int(version["repair_pending_ms"]) <= when:
                return None
            return {**{k: row[k] for k in ("instrument", "datetime", "ts") if k in row},
                    **{k: version[k] for k in (*FIELDS, *META) if k in version}}
    except (TypeError, ValueError, KeyError, OverflowError):
        pass
    return None


def _canonical_op(instrument, row, source, requested_ms, write_id):
    ts = int(row["ts"])
    prices = {k: float(row[k] if k in row else 0) for k in FIELDS}
    if not all(math.isfinite(v) for v in prices.values()) or not (
        0 < prices["low"] <= min(prices["open"], prices["close"])
        <= max(prices["open"], prices["close"]) <= prices["high"] and prices["volume"] >= 0
    ):
        raise ValueError(f"Invalid {instrument} minute OHLCV at {ts}")
    identity = {"instrument": instrument, "ts": ts}
    missing = {"$eq": [{"$type": "$open"}, "missing"]}
    change = missing
    unchanged = "$$ROOT"
    source_rank = {LIVE_SOURCE: 0, "yfinance": 1, "flattrade_tpseries": 2}.get(source, 3)
    if source != LIVE_SOURCE:
        prior_rank = {"$ifNull": ["$bar_source_rank", 0]}
        change = {"$and": [
            {"$lte": [prior_rank, source_rank]},
            {"$lte": [{"$ifNull": ["$repair_pending_ms", 0]}, requested_ms]},
            {"$or": [{"$lt": [prior_rank, source_rank]},
                     {"$lte": [{"$ifNull": ["$provider_requested_ms", 0]}, requested_ms]}]},
            {"$or": [missing, {"$eq": [{"$type": "$bar_revision"}, "missing"]},
                     {"$lt": [prior_rank, source_rank]},
                     {"$ne": [{"$ifNull": ["$repair_pending_ms", None]}, None]},
                     *[{"$ne": ["$" + k, v]} for k, v in prices.items()]]},
        ]}
        # Even matching OHLC is a newer provider observation. Fence out a
        # slower older request that might arrive later with different values.
        unchanged = {"$cond": [{"$and": [
            {"$eq": [prior_rank, source_rank]},
            {"$lt": [{"$ifNull": ["$provider_requested_ms", 0]}, requested_ms]},
            {"$lte": [{"$ifNull": ["$repair_pending_ms", 0]}, requested_ms]},
        ]}, {"$mergeObjects": ["$$ROOT", {"provider_requested_ms": requested_ms}]}, "$$ROOT"]}
    previous = {k: "$" + k for k in (*FIELDS, *META, "bar_write_id")}
    replacement = {**identity, **prices, "datetime": str(row.get("datetime", "")),
                   "available_ms": {"$toLong": "$$NOW"}, "bar_end_ms": ts + MINUTE_MS,
                   "bar_revision": {"$add": [{"$ifNull": ["$bar_revision", 0]}, 1]},
                   "bar_status": "final", "bar_source": source, "repair_pending_ms": None,
                   "bar_source_rank": source_rank, "provider_requested_ms": requested_ms,
                   "bar_write_id": write_id,
                   "hash_pending": True,
                   "bar_history": {"$cond": [missing, [], {"$concatArrays": [
                       {"$ifNull": ["$bar_history", []]}, [previous]]}]}}
    return UpdateOne(identity, [{"$replaceWith": {"$cond": [
        change, {"$mergeObjects": ["$$ROOT", replacement]}, unchanged]}}], upsert=True)


async def persist_minutes(db, instrument, df, *, source):
    """Persist authoritative provider minutes or insert-only complete WS minutes."""
    result = {"upserted": 0, "modified": 0, "matched": 0, "dates": []}
    if df.empty:
        return result
    instrument = instrument.upper()
    now = int(time.time() * 1000)
    requested_ms = min(now, int(df.attrs.get("requested_ms", now)))
    write_id = uuid.uuid4().hex
    ops = []
    dates = set()
    for row in df.drop_duplicates(subset=["ts"], keep="last").to_dict("records"):
        ts = int(row["ts"])
        if ts <= 0 or ts % MINUTE_MS:
            raise ValueError(f"Unaligned {instrument} minute {ts}")
        if row.get("bar_status") == "partial":
            partial = {k: row[k] for k in (*FIELDS, "bar_reason") if k in row}
            await db.candle_partials_1m.update_one(
                {"_id": f"{instrument}:{ts}"}, {"$set": {**partial, "instrument": instrument,
                 "ts": ts, "bar_end_ms": ts + MINUTE_MS, "bar_status": "partial",
                 "bar_source": source, "observed_ms": now}}, upsert=True)
            # A late quote only challenges a bar derived from this tick stream.
            if row.get("bar_reason") == "late_tick":
                await db.candles_1m.update_one(
                    {"instrument": instrument, "ts": ts, "bar_source": LIVE_SOURCE,
                     "repair_pending_ms": None},
                    {"$set": {"repair_pending_ms": now}})
            continue
        row_requested = row.get("provider_requested_ms")
        requested = min(now, int(row_requested)) if pd.notna(row_requested) else requested_ms
        if ts + MINUTE_MS > requested:
            continue
        ops.append(_canonical_op(instrument, row, source, requested, write_id))
        dates.add(_ms_to_ist_date(ts).isoformat())
    if ops:
        saved = await db.candles_1m.bulk_write(ops, ordered=False)
        modified = saved.modified_count
        if source != LIVE_SOURCE and modified:
            # A newer matching observation advances only the request fence.
            # Keep import counts and wakeups tied to actual candle revisions,
            # including revisions another importer superseded before this read.
            lo, _ = _ist_day_bounds_ms(min(dates))
            _, hi = _ist_day_bounds_ms(max(dates))
            changed = await db.candles_1m.count_documents({
                "instrument": instrument, "ts": {"$gte": lo, "$lte": hi},
                "$or": [{"bar_write_id": write_id}, {"bar_history.bar_write_id": write_id}],
            })
            modified = max(0, changed - saved.upserted_count)
        result.update(upserted=saved.upserted_count, modified=modified,
                      matched=saved.matched_count, dates=sorted(dates))
        if saved.upserted_count or modified:
            signal_bar_flushed()
            if source != LIVE_SOURCE:
                for day in sorted(dates):
                    await refresh_integrity_day(db, instrument, day)
    return result


async def refresh_integrity_day(db, instrument, day):
    """CAS the hash, then clear only the exact dirty revisions that were hashed.

    A concurrent correction keeps its dirty bit. A concurrent worker which
    already published invalidates this worker's snapshot through hash_epoch.
    """
    key = {"instrument": instrument, "date": day}
    old = await db.integrity_hashes.find_one(key, {"hash_epoch": 1})
    lo, hi = _ist_day_bounds_ms(day)
    query = {"instrument": instrument, "ts": {"$gte": lo, "$lte": hi}}
    projection = {k: 1 for k in (*FIELDS, "ts", "hash_pending", "bar_revision")}
    rows = await db.candles_1m.find(query, projection).sort("ts", 1).to_list(length=2000)
    if not rows:
        return
    digest = await asyncio.to_thread(lambda: _hash_day(pd.DataFrame(rows)))
    try:
        saved = await db.integrity_hashes.update_one(
            {**key, "hash_epoch": (old or {}).get("hash_epoch")},
            {"$set": {"hash_epoch": uuid.uuid4().hex, "hash": digest, "candle_count": len(rows),
                      "computed_at": datetime.now(timezone.utc).isoformat()}}, upsert=old is None)
    except DuplicateKeyError:
        return
    if not (saved.matched_count or saved.upserted_id is not None):
        return
    dirty = [UpdateOne({"_id": r["_id"], "bar_revision": r["bar_revision"]},
                       {"$unset": {"hash_pending": ""}})
             for r in rows if r.get("hash_pending")]
    if dirty:
        await db.candles_1m.bulk_write(dirty, ordered=False)


async def run_integrity_worker(db):
    """Coalesce index-minute writes and resume unfinished hashes after restart."""
    while True:
        try:
            await db.candles_1m.create_index("hash_pending", partialFilterExpression={"hash_pending": True})
            break
        except Exception:
            log.exception("Index for deferred candle integrity unavailable")
            await asyncio.sleep(30)
    while True:
        try:
            while row := await db.candles_1m.find_one({"hash_pending": True}, {"ts": 1, "instrument": 1}):
                await refresh_integrity_day(db, row["instrument"], _ms_to_ist_date(row["ts"]).isoformat())
        except Exception:
            log.exception("Could not refresh candle integrity")
        await asyncio.sleep(15)
