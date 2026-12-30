"""Independent ASTRA S7 shadow observations. No master arbitration or execution outputs."""
import asyncio
import logging
from datetime import datetime
from urllib.parse import quote

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.nse_calendar import is_trading_day
from app.option_flow import nearest_upcoming_expiry
from app.session_spec import OPTIONS, session_spec
from .budget import admission
from .capture import MarketData, _until, now_ms
from .config import IST, MINUTE, Session, live_view
from .monitor_bars import _history
from .observation_store import digest
from .strategies import s7_reversal as rule
from .terms import MissingEvidence, contract, front, require, stamp

log = logging.getLogger(__name__)
COLLECTION = "astra_s7_reversals"
WAKE = 2_000


async def universe(db, s, now):
    dates = await db.option_contracts.distinct(
        "expiry_date", {"underlying": s.symbol, "expiry_date": {"$gte": s.day}})
    expiry = nearest_upcoming_expiry(s.day, dates)
    require(expiry, "NO_CURRENT_MASTER")
    rows = await db.option_contracts.find(
        {"underlying": s.symbol, "expiry_date": expiry}, {"_id": 0}, max_time_ms=1200
    ).to_list(length=None)
    expiry, dte = front(s, rows, now)
    terms = {}
    for row in rows:
        # Legacy entries may have only the dated snapshot. Use that later
        # evidence as the first knowable instant, never the historical listing date.
        if "first_seen_at" not in row and stamp(row.get("master_snapshot_at")):
            row = dict(row, first_seen_at=row["master_snapshot_at"])
        try:
            term = contract(s, row, now, expiry, dte)
        except MissingEvidence:
            continue
        # Duplicated strike/side aliases are common. The chain must identify the token.
        key = term["instrument_key"]
        require(key not in terms, "AMBIGUOUS_TOKEN")
        terms[key] = term
    require(terms, "EMPTY_MASTER")
    return expiry, terms


async def snapshots(db, s, expiry, boundary, now):
    query = dict(session_date=s.day, instrument=s.symbol, expiry_date=expiry,
                 ts={"$gte": boundary - 6 * MINUTE, "$lte": boundary},
                 received_at_ms={"$lte": now})
    return await db.chain_snapshots.find(query, {"_id": 0}, max_time_ms=1200).sort("ts", -1).limit(6).to_list(6)


def _window(rows, boundary):
    start = boundary - rule.HISTORY * MINUTE
    window = sorted((r for r in rows if start <= r["time"] * 1000 < boundary), key=lambda r: r["time"])
    require([r["time"] * 1000 for r in window] == list(range(start, boundary, MINUTE)), "PREMIUM_GAP")
    return window


async def option_minutes(db, term, boundary, clock):
    """One bounded read per matching token via the existing low-priority ASTRA transport."""
    key = term["instrument_key"]
    deadline = boundary + MINUTE - 1_500
    async with admission(db, deadline, clock, asyncio.sleep, allowed=live_view) as (_, left):
        path = "/v3/historical-candle/intraday/" + quote(key, safe="") + "/minutes/1"
        payload = await asyncio.wait_for(MarketData()._get(path, {}), min(left, 4))
        receipt = clock()
    require(boundary <= receipt < deadline, "LATE_CANDLES")
    # An intraday payload can include the forming candle. Never use it in the baseline.
    rows = []
    for raw in payload["data"]["candles"]:
        require(isinstance(raw, list) and len(raw) >= 6, "INVALID_OPTION_RESPONSE")
        when = datetime.fromisoformat(raw[0].replace("Z", "+00:00"))
        require(when.tzinfo is not None and not when.second and not when.microsecond, "INVALID_OPTION_CLOCK")
        rows.append(dict(time=int(when.timestamp()), open=raw[1], high=raw[2], low=raw[3],
                         close=raw[4], volume=raw[5]))
    return _window(rows, boundary), receipt, "intraday"


async def _invalidated(db, s, side, test, boundary, now):
    invalid_price = {"$gt": 0, "$lt": test["low"]} if side == "CE" else {"$gt": test["high"]}
    return await db.ticks.find_one(
        dict(instrument_key=s.index_key, source="upstox_ws_v3", initial_snapshot=False,
             ts={"$gte": boundary, "$lte": now}, ingest_ts={"$lte": now},
             last_price=invalid_price),
        {"_id": 1}, max_time_ms=600)


async def _record(db, event, evidence):
    record = dict(_id=event["id"], version=rule.VERSION, session=event["session"],
                  observed_ms=event["observed_ms"], event=event, evidence=evidence,
                  checksum=digest(event), observation_only=True)
    try:
        await db[COLLECTION].insert_one(record)
        return True
    except DuplicateKeyError:
        return False


async def _observe(db, stream, s, minute, spot, side, clock, read):
    boundary = s.at(minute)
    expiry, master = await universe(db, s, clock())
    tested, captured, gaps = {}, set(), set()
    last, refresh, pending = None, 0, None
    picks, matched = [], 0
    try:
        while clock() < boundary + MINUTE - 500:
            now = clock()
            changed = last is None
            if last is not None and last < boundary and now >= refresh:
                refresh = now + 1000
                changed = await db.chain_snapshots.find_one(
                    dict(session_date=s.day, instrument=s.symbol, expiry_date=expiry,
                         ts=boundary, received_at_ms={"$lte": now}), {"_id": 1}, max_time_ms=600)
            if changed:
                docs = await snapshots(db, s, expiry, boundary, now)
                picks, matched = rule.screen(s, expiry, docs, master, now, side)
                last, refresh = docs[0]["ts"], now + 1500
            if pending and pending[1].done():
                key, task = pending
                pending = None
                try:
                    bars, receipt, source = task.result()
                    require(boundary <= receipt <= clock(), "CANDLE_CLOCK")
                    move = rule.recovery(bars)
                    tested[key] = (move, bars, receipt, source) if move else None
                except Exception as exc:
                    gaps.add(key)
                    tested[key] = None
                    log.debug("S7 missing option minutes for %s (%s)", key, type(exc).__name__)
            # At most one candle read in flight. The current book is checked independently.
            if not pending:
                for pick in picks:
                    term = pick["term"]
                    if term["instrument_key"] not in tested:
                        pending = term["instrument_key"], asyncio.create_task(read(db, term, boundary, clock))
                        break
            live = [p for p in picks if p["term"]["instrument_key"] not in captured
                    and tested.get(p["term"]["instrument_key"])]
            if live:
                if await _invalidated(db, s, side, spot[-2], boundary, clock()):
                    return "INVALIDATED", len(captured), matched, len(gaps)
                for pick in live:
                    key = pick["term"]["instrument_key"]
                    move, bars, receipt, source = tested[key]
                    index = stream.latest_tick_for(s.index_key)
                    book = stream.latest_tick_for(key)
                    try:
                        event = rule.marker(s, minute, pick, spot[-2], move, index, book, clock())
                    except MissingEvidence:
                        gaps.add(key)
                        continue
                    gaps.discard(key)
                    if event:
                        evidence = dict(spot=spot, candles=bars, candles_ms=receipt, source=source,
                                        term=pick["term"], chain_ms=pick["capture"],
                                        spot_ms=index["ts"], spot_received_ms=index["ingest_ts"])
                        await _record(db, event, evidence)
                        captured.add(key)
            if last == boundary and not pending and all(
                    p["term"]["instrument_key"] in captured or not tested.get(p["term"]["instrument_key"])
                    for p in picks):
                break
            await asyncio.sleep(0.4)
    finally:
        if pending:
            pending[1].cancel()
            await asyncio.gather(pending[1], return_exceptions=True)
    gaps.update(p["term"]["instrument_key"] for p in picks if p["term"]["instrument_key"] not in tested)
    if last != boundary:
        gaps.add("chain")
    return ("OBSERVED" if captured else "INCOMPLETE" if gaps else "NO_CONFIRMATION",
            len(captured), matched, len(gaps))


async def check(db, stream, s, clock=now_ms, read=option_minutes):
    now = clock()
    minute, offset = divmod(now - s.at(0), MINUTE)
    if (s.symbol != "SENSEX" or not rule.FIRST <= minute < rule.CLOSE or offset < WAKE
            or not s.regular or not is_trading_day(s.day) or minute >= session_spec(s.day, OPTIONS).close_min):
        return "IDLE", 0, 0, 0
    b = s.at(minute)
    rows = await _history(db, s, None, None, b - 16 * MINUTE, b, now)
    require([r["time"] * 1000 for r in rows] == list(range(b - 16 * MINUTE, b, MINUTE)), "SPOT_GAP")
    side = rule.spot_turn(rows)
    if not side:
        return "NO_SPOT_TURN", 0, 0, 0
    return await _observe(db, stream, s, minute, rows, side, clock, read)


async def run(db, stream):
    """One independent task within the existing ASTRA observer. Never backfill late alerts."""
    ready = False
    while live_view():
        now = now_ms()
        b = now // MINUTE * MINUTE
        s = Session("SENSEX", datetime.fromtimestamp(now / 1000, IST).date().isoformat())
        target = b + MINUTE + WAKE
        try:
            if not ready:
                await db[COLLECTION].create_index([("session", 1), ("observed_ms", 1)])
                ready = True
            await _until(b + WAKE, now_ms, asyncio.sleep)
            try:
                status, count, matched, gaps = await check(db, stream, s)
            except MissingEvidence as exc:
                if str(exc) in ("SPOT_GAP", "CHAIN_GAP", "STALE_CHAIN") and now_ms() < b + 12_000:
                    await _until(b + 12_000, now_ms, asyncio.sleep)
                    status, count, matched, gaps = await check(db, stream, s)
                else:
                    raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            status = str(exc) if isinstance(exc, MissingEvidence) else type(exc).__name__
            count, matched, gaps = 0, 0, 1
            log.warning("ASTRA S7 incomplete observation (%s)", status)
        try:
            await db[COLLECTION].replace_one({"_id": "worker"}, dict(
                version=rule.VERSION, session=s.day, checked_ms=now_ms(), status=status,
                observations=count, matched=matched, gaps=gaps, observation_only=True), upsert=True)
        except PyMongoError:
            log.warning("S7 status unavailable")
        await _until(target, now_ms, asyncio.sleep)


async def events(db, s, cutoff):
    """Cursor-safe shadow projection. Standalone even on a non-expiry session."""
    if s.symbol != "SENSEX" or cutoff < s.at(rule.FIRST):
        return []
    query = dict(version=rule.VERSION, session=s.day, observation_only=True, observed_ms={"$lte": cutoff})
    try:
        cursor = db[COLLECTION].find(query, {"evidence": 0}, max_time_ms=650).sort("observed_ms", 1)
        records = await asyncio.wait_for(cursor.to_list(length=None), timeout=1)
    except (PyMongoError, asyncio.TimeoutError):
        log.warning("S7 chart records unavailable")
        return []
    result = []
    for doc in records:
        event = doc.get("event") or {}
        try:
            if not isinstance(event, dict) or digest(event) != doc.get("checksum"):
                continue
        except (ValueError, TypeError):
            continue
        if (event.get("symbol") == s.symbol and event.get("session") == s.day
                and event.get("kind") == "shadow" and event.get("strategy") == "S7"
                and event.get("observation_only") is True and event.get("signal_id") is None
                and event.get("observed_ms") == event.get("decision_ms") == doc["observed_ms"]
                and s.at(rule.FIRST) <= stamp(doc["observed_ms"]) < s.at(rule.CLOSE)
                and event.get("id") == doc["_id"]):
            result.append(event)
    return result
