"""Durable point-in-time evidence and public NSE/BSE final price ingestion."""
from __future__ import annotations

import asyncio
import csv
import io
import logging
from datetime import date, timedelta
from zipfile import ZipFile

import httpx
from pymongo import UpdateOne

from app.session_spec import CAS_REVISED_ISO
from app.settlement import (book, SEGMENTS, applies, cutoff_ms, final_record,
                            ist_day, now_ms, positive)

log = logging.getLogger(__name__)


def archive_url(segment, day):
    stamp = date.fromisoformat(day).strftime("%Y%m%d")
    if segment == "NSE_FO":
        return f"https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{stamp}_F_0000.csv.zip"
    if segment == "BSE_FO":
        return f"https://www.bseindia.com/download/BhavCopy/Derivative/BhavCopy_BSE_FO_0_0_0_{stamp}_F_0000.CSV"
    raise ValueError("Unknown derivatives segment")


def read_bhavcopy(data, segment, day, received_ms):
    """Require the expired index-option rows themselves, including weekly expiries.

    OPTIDX in FOSett has a blank expiry even on non-expiry days. FUTIDX can
    point to the next monthly contract. Neither establishes today's terms.
    """
    if segment == "NSE_FO":
        with ZipFile(io.BytesIO(data)) as archive:
            files = archive.infolist()
            if len(files) != 1 or files[0].file_size > 64_000_000:
                raise ValueError("Unexpected NSE settlement archive")
            data = archive.read(files[0])
    if segment not in SEGMENTS.values() or len(data) > 64_000_000:
        raise ValueError("Unexpected settlement source")
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    required = {"TradDt", "BizDt", "Src", "Sgmt", "FinInstrmTp", "TckrSymb", "OptnTp",
                "FininstrmActlXpryDt", "SttlmPric"}
    if not required.issubset(reader.fieldnames or ()):
        raise ValueError("Missing settlement columns")
    prices = {}
    for row in reader:
        symbol = row["TckrSymb"]
        if (SEGMENTS.get(symbol) != segment or row["FinInstrmTp"] != "IDO"
                or row["FininstrmActlXpryDt"] != day or row["OptnTp"] not in ("CE", "PE")):
            continue
        price = row["SttlmPric"]
        if (row["TradDt"] != day or row["BizDt"] != day or row["Src"] != segment[:3]
                or row["Sgmt"] != "FO" or not positive(price)):
            raise ValueError("Invalid settlement identity or price")
        if prices.setdefault(symbol, float(price)) != float(price):
            raise ValueError(f"Conflicting expiry settlement values for {symbol}")
    return [final_record(sym, day, value, received_ms, segment[:3] + "_bhavcopy")
            for sym, value in prices.items()]


async def load_archive(segment, day):
    url = archive_url(segment, day)
    async with httpx.AsyncClient(timeout=25, headers={"User-Agent": "Mozilla/5.0 AlphaForge/1.0"}) as client:
        response = await client.get(url)
        response.raise_for_status()
    return await asyncio.to_thread(read_bhavcopy, response.content, segment, day, now_ms())


async def save_final(db, row):
    """First verified receipt wins. Reimport never moves it earlier or later."""
    key = {"symbol": row["symbol"], "expiry": row["expiry"], "status": "final"}
    coll = db.index_settlements
    await coll.update_one(key, {"$setOnInsert": row}, upsert=True)
    stored = await coll.find_one(key, {"_id": 0})
    if stored["cts_vwap"] != row["cts_vwap"]:
        raise ValueError("Conflicting final settlement requires review")
    book.restore(stored)


async def flush(db):
    batch = list(book.pending)[:500]
    if batch:
        ops = [UpdateOne({k: row[k] for k in ("symbol", "expiry", "status", "provider_ms")},
                         {"$setOnInsert": row}, upsert=True) for row in batch]
        await db.index_settlements.bulk_write(ops, ordered=False)
        for row in batch:
            if book.pending and book.pending[0] is row:
                book.pending.popleft()


async def history(db, symbol, as_of_ms):
    """Only values actually known by the cursor, including late official data."""
    at = min(now_ms(), as_of_ms) if as_of_ms is not None else now_ms()
    query = {"symbol": symbol, "available_at_ms": {"$lte": at}}
    rows = await db.index_settlements.find(query, {"_id": 0}).sort("available_at_ms", -1).limit(10000).to_list(10000)
    points = {(r["expiry"], r["status"], r.get("provider_ms")): r for r in rows}
    for (sym, day), values in book.observations.items():
        if sym == symbol:
            for row in values:
                if row["available_at_ms"] <= at:
                    points[day, "indicative", row["provider_ms"]] = row
    # A market-wide CTS feed alone cannot prove a listed expiry. Require
    # a dated contract or an actual final price. Downsample only AFTER the
    # as-of filter so a later update cannot hide an earlier observation.
    days = set(await db.option_contracts.distinct("expiry_date", {
        "underlying": symbol, "expiry_date": {"$gte": CAS_REVISED_ISO, "$lte": ist_day(at)}}))
    for (sym, day), row in book.finals.items():
        if sym == symbol and row["available_at_ms"] <= at:
            points[day, "final", None] = row
    days.update(r["expiry"] for r in points.values() if r["status"] == "final")
    samples = {}
    for row in sorted(points.values(), key=lambda r: r["available_at_ms"]):
        if row["expiry"] in days:
            samples[row["expiry"], row["status"], row["available_at_ms"] // 60_000] = row
    return list(samples.values())


async def reconcile(db, attempts):
    """Recover missed closes from dated master and paper positions, never from weekday guesses."""
    at = now_ms()
    day = ist_day(at)
    if day < CAS_REVISED_ISO:
        return
    from app.paper_settlement import recover_terms, resolve_expired_trade
    positions = await db.paper_trades.find({"status": "OPEN"}, {"_id": 0}).to_list(None)
    earliest = max(CAS_REVISED_ISO, (date.fromisoformat(day) - timedelta(days=6)).isoformat())
    book.watched = {(s, d) for s, d in book.watched if d >= earliest}
    required = set(book.watched)
    for symbol in SEGMENTS:
        dates = await db.option_contracts.distinct(
            "expiry_date", {"underlying": symbol, "expiry_date": {"$gte": earliest, "$lte": day}})
        required.update((symbol, d) for d in dates if applies(symbol, d))
    for trade in positions:
        await recover_terms(db, trade)
        c = trade.get("option_contract") or {}
        if applies(c.get("underlying"), c.get("expiry_date")):
            required.add((c["underlying"], c["expiry_date"]))
    for symbol, expiry in sorted(required, key=lambda p: p[1], reverse=True):
        if (symbol, expiry) in book.finals or at < cutoff_ms(expiry):
            continue
        key = SEGMENTS[symbol], expiry
        if at - attempts.get(key, 0) < 15 * 60_000:
            continue
        attempts[key] = at
        try:
            for record in await load_archive(*key):
                await save_final(db, record)
        except Exception as exc:
            log.warning("Awaiting official %s %s expiry file (%s)", key[0], expiry, type(exc).__name__)
    for trade in positions:
        try:
            await resolve_expired_trade(db, trade, now_ms())
        except Exception:
            log.exception("Could not reconcile paper settlement %s", trade.get("id"))


async def run_settlements(db):
    attempts = {}
    last_check = 0
    restored = False
    while True:
        try:
            if not restored:
                async for row in db.index_settlements.find({"status": "final"}, {"_id": 0}):
                    try:
                        book.restore(row)
                    except (KeyError, TypeError, ValueError):
                        log.warning("Rejected invalid stored settlement for %s %s",
                                    row.get("symbol"), row.get("expiry"))
                restored = True
            await flush(db)
            if now_ms() - last_check >= 60_000:
                last_check = now_ms()
                await reconcile(db, attempts)
        except Exception:
            log.exception("Settlement update unavailable")
        await asyncio.sleep(2)
