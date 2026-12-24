"""Opt-in market GETs for the S5 shortlist. No stream, warehouse or recorder writes."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from datetime import datetime
from urllib.parse import urlencode

from httpx import TimeoutException
from pymongo.errors import DuplicateKeyError

from app.chain_snapshot import CHAIN_SOURCE, normalize_chain_response
from .budget import admission
from .config import (CAPTURES, DISCOVERY, DISCOVERY_END, END, GRACE_MS, IST,
                     MAX_PER_SIDE, MINUTE, REFERENCE, SIDES, VERSION, Session, capture_index, capturing,
                     opening_retry, pair_only, shared_enabled)
from .journal import checkpoint
from .evidence import option_bar
from .terms import MissingEvidence, freeze, front, paise, require, stamp

log = logging.getLogger(__name__)
FIRST_READ_MS = 1_000
RETRY_MS = 5_000
PLAN = "universe"


def now_ms():
    return time.time_ns() // 1_000_000


class MarketData:
    """Use the app's existing authenticated GET transport. No login or shared quote lease."""

    def __init__(self):
        # Shared only by the two S5 workers of a single coordinator.
        self.waiting = {}

    @staticmethod
    async def _get(path, query):
        from app.upstox_client import _authenticated_get, _base_url
        url = _base_url().rstrip("/") + path + "?" + urlencode(query)
        payload = await _authenticated_get(url, retry_429=False)
        require(isinstance(payload, dict) and payload.get("status") == "success", "PROVIDER_ERROR")
        return payload

    async def master(self, s):
        from app.upstox_client import normalize_option_contracts
        raw = (await self._get("/v2/option/contract", {"instrument_key": s.index_key}))["data"]
        require(isinstance(raw, list) and raw and all(
            isinstance(row, dict) and row.get("underlying_key") == s.index_key for row in raw),
            "INVALID_ACTIVE_BOOK")
        terms = normalize_option_contracts(raw, s.symbol, source="current_option_contract")
        require(len(terms) == len(raw), "INCOMPLETE_ACTIVE_BOOK")
        return terms

    async def chain(self, s, expiry):
        return await self._get("/v2/option/chain", {"instrument_key": s.index_key, "expiry_date": expiry})

    async def previous(self, keys):
        return await self._get("/v3/market-quote/ohlc",
                               {"instrument_key": ",".join(sorted(keys)), "interval": "I1"})


async def _until(target, clock, sleep):
    # asyncio timers use a monotonic clock. A timer may return a few ms before
    # the wall-clock cut inside a VM. Never let an early wake select the prior slot.
    while (left := target - clock()) > 0:
        await sleep(max(0.010, left / 1000))


async def _prepare(db, s, reader, clock, sleep):
    """Resolve the front independently of price, then seal a dated list before 09:19."""
    cutoff = s.at(0) + DISCOVERY_END
    async with admission(db, cutoff, clock, sleep) as (_, left):
        rows = await asyncio.wait_for(reader.master(s), min(8, left))
        known = clock()
    require(s.at(DISCOVERY) <= known < cutoff, "LATE_MASTER")
    terms = [dict(r, first_seen_at=known, master_snapshot_at=known) for r in rows]
    expiry, _ = front(s, terms, known)
    # I1 identifies contracts by token only. An ambiguous active token could price
    # the wrong series even when the chain for the intended date looks correct.
    token_counts = Counter(t["instrument_key"] for t in terms if t["expiry_date"] >= s.day)
    if expiry > s.day:
        # A locally known earlier listing vetoes a rolled or incomplete provider response.
        earlier = await db.option_contracts.find_one(
            {"underlying": s.symbol, "expiry_date": {"$gte": s.day, "$lt": expiry}},
            {"expiry_date": 1})
        require(not earlier, "EARLIER_LISTING_PRESENT")

    # The existing chain recorder normally requests around :45. Reuse its first
    # timely snapshot if it was captured after the active book became known.
    await _until(s.at(DISCOVERY) + 54_000, clock, sleep)
    visible = min(clock(), cutoff)
    chain = await db.chain_snapshots.find_one({
        "instrument": s.symbol, "session_date": s.day,
        "source": CHAIN_SOURCE, "underlying_key": s.index_key,
        "requested_expiry_date": expiry, "expiry_date": expiry,
        "captured_at_ms": {"$gte": known, "$lte": visible},
        "received_at_ms": {"$gte": known, "$lte": visible},
        "$expr": {"$and": [
            {"$gte": ["$received_at_ms", "$captured_at_ms"]},
            {"$lte": ["$received_at_ms", {"$add": ["$captured_at_ms", GRACE_MS]}]},
        ]},
    }, sort=[("received_at_ms", 1), ("_id", 1)])
    origin = "chain_snapshots"
    if not chain:
        async with admission(db, cutoff, clock, sleep) as (started, left):
            require(known <= started < cutoff, "LATE_DISCOVERY")
            raw = await asyncio.wait_for(reader.chain(s, expiry), min(6, left))
            received = clock()
        data = raw.get("data")
        require(isinstance(data, list) and data and all(
            isinstance(row, dict) and row.get("underlying_key") == s.index_key
            and str(row.get("expiry", ""))[:10] == expiry for row in data), "WRONG_CHAIN")
        chain = normalize_chain_response(raw, instrument=s.symbol, session_date=s.day,
                                         captured_ts_ms=started // MINUTE * MINUTE)
        require(chain["strike_count"] == len(data), "INCOMPLETE_CHAIN")
        chain.update(captured_at_ms=started, received_at_ms=received, requested_expiry_date=expiry)
        origin = "direct_chain"
    universe = freeze(s, chain, terms)
    require(all(token_counts[t["instrument_key"]] == 1 for t in universe["contracts"]),
            "AMBIGUOUS_ACTIVE_TOKEN")
    require(universe["received_ms"] <= clock() <= cutoff, "LATE_DISCOVERY")
    if pair_only():
        universe["post_open"] = "pinned"
    return {"universe": dict(universe, origin=origin, master_source="upstox_active_book",
                             batch_index=capture_index(), opening_retry=opening_retry())}


def _index_quote(s, payload, end, started, received):
    """A final index minute needs no trade volume. Do not accept a forming or next bar."""
    matches = [r for r in payload["data"].values() if isinstance(r, dict)
               and r.get("instrument_token") == s.index_key]
    prev = matches[0].get("prev_ohlc") if len(matches) == 1 else None
    if not isinstance(prev, dict) or prev.get("ts") != end - MINUTE:
        return None
    o, h, low, close = (paise(prev.get(k)) for k in ("open", "high", "low", "close"))
    if not 0 < low <= min(o, close) <= max(o, close) <= h:
        return None
    return dict(instrument=s.symbol, instrument_key=s.index_key, ts=end-MINUTE, close=prev["close"],
                requested_ms=started, available_ms=received, bar_status="final",
                bar_source="upstox_prev_ohlc_I1")


def _extract(s, pending, payload, end, requested, received):
    """Join by token, never response position or display symbol. Ignore the forming candle."""
    data = payload.get("data") if isinstance(payload, dict) else None
    require(isinstance(data, dict), "MALFORMED_OHLC")
    quotes = [r for r in data.values() if isinstance(r, dict) and isinstance(r.get("instrument_token"), str)]
    counts = Counter(r["instrument_token"] for r in quotes)
    keyed = {r["instrument_token"]: r for r in quotes}
    found, issues = {}, {}
    for key, term in pending.items():
        try:
            require(counts[key] > 0, "MISSING_TOKEN")
            require(counts[key] == 1, "DUPLICATE_TOKEN")
            prev = keyed[key].get("prev_ohlc")
            require(isinstance(prev, dict), "MISSING_PREVIOUS_BAR")
            row = {f: prev.get(f) for f in ("open", "high", "low", "close", "volume", "ts")}
            row.update(instrument_key=key, contract_key=term["contract_key"], underlying=s.symbol,
                       side=term["side"], strike=term["strike"], expiry_date=term["expiry"],
                       source_endpoint="upstox_prev_ohlc_I1", requested_ms=requested,
                       bar_end_ts=end, last_retrieved_at=received)
            option_bar(s, term, row, end - MINUTE, end + GRACE_MS)
            found[key] = row
        except MissingEvidence as exc:
            issues[key] = str(exc)
    return found, issues


async def _read_previous(db, reader, attempt, deadline, offset, timeout, clock, sleep):
    """Join only overlapping, independently claimed S5 reads for the same cut."""
    async def send(group):
        keys = sorted(key for item in group for key in item["keys"])
        require(len(keys) == len(set(keys)), "AMBIGUOUS_INPUT_BATCH")
        async with admission(db, deadline, clock, sleep, wait_for_cooldown=True) as (started, left):
            for item in group:
                item["requested_ms"] = started
            payload = await asyncio.wait_for(reader.previous(keys), min(timeout, left))
            return started, clock(), payload

    if not shared_enabled() or not isinstance(reader, MarketData):
        return await send([attempt])

    # Never share a completed response with a late caller. Each reader's
    # extraction and retries still use only its own outstanding exact tokens.
    key = (id(db), deadline, offset, timeout)
    peer = reader.waiting.pop(key, None)
    if peer:
        group, task = peer
        group.append(attempt)
    else:
        group = [attempt]

        async def dispatch():
            try:
                if clock() + 500 < deadline:
                    await sleep(0.05)
            finally:
                reader.waiting.pop(key, None)
            return await send(group)

        task = asyncio.create_task(dispatch())
        reader.waiting[key] = group, task
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        group.remove(attempt)
        if not group:
            task.cancel()
            reader.waiting.pop(key, None)
        raise


async def _batch(db, s, universe, minute, reader, clock, sleep):
    end = s.at(minute)
    deadline = end + GRACE_MS
    terms = universe["contracts"]
    pending = {t["instrument_key"]: t for t in terms}
    counts = Counter(t["side"] for t in terms)
    require(set(counts) == set(SIDES) and max(counts.values()) <= MAX_PER_SIDE
            and len(pending) == len(terms)
            and all(t["expiry"] == universe["expiry"] and t["dte"] == universe["dte"]
                    and t["instrument_key"].startswith(s.study.segment + "|") for t in terms),
            "INVALID_FROZEN_LIST")
    rows, attempts, issues = [], [], {}
    need_index = universe.get("batch_index", False)
    index = None
    # The optional last pass can only request outstanding identities on
    # the *same* completed opening minute. Reserve room to write the receipt.
    extra = minute == REFERENCE and universe.get("opening_retry") and opening_retry()
    offsets = (FIRST_READ_MS, 4000, 7000) if extra else (FIRST_READ_MS, RETRY_MS)
    for offset in offsets:
        if not pending and not need_index:
            break
        if offset == 7000 and (clock() > deadline - 1500 or not pending):
            break
        await _until(end + offset, clock, sleep)
        started = clock()
        if not end + offset <= started < deadline or not capturing():
            break
        keys = [*pending, s.index_key] if need_index else list(pending)
        attempt = {"queued_ms": started, "keys": sorted(keys)}
        attempts.append(attempt)
        try:
            started, received, payload = await _read_previous(
                db, reader, attempt, deadline, offset, 2.5 if extra else 3.5, clock, sleep)
            attempt["received_ms"] = received
            require(started <= received <= deadline, "LATE_OHLC")
            found, issues = _extract(s, pending, payload, end, started, received)
            if need_index:
                index = _index_quote(s, payload, end, started, received)
                need_index = index is None
            attempt["issues"] = {pending[k]["contract_key"]: reason for k, reason in issues.items()}
            if minute == REFERENCE:
                attempt["observed_bar_ms"] = {
                    pending[q["instrument_token"]]["contract_key"]: stamp(q["prev_ohlc"].get("ts"))
                    for q in payload["data"].values() if isinstance(q, dict)
                    and isinstance(q.get("instrument_token"), str) and q["instrument_token"] in issues
                    and isinstance(q.get("prev_ohlc"), dict)}
            for key, row in found.items():
                rows.append(row)
                pending.pop(key)
            attempt["accepted"] = len(found)
        except (TimeoutError, asyncio.TimeoutError, TimeoutException):
            attempt["error"] = "OHLC_TIMEOUT"
        except MissingEvidence as exc:
            attempt["error"] = str(exc)
            break
        except Exception:
            # Avoid retries on authentication and rate-limit failures. Never persist response text.
            attempt["error"] = "OHLC_REQUEST_FAILED"
            break
    error = attempts[-1].get("error") if attempts else "MISSED_WINDOW"
    failures = {term["contract_key"]: error or issues.get(key, "MISSING_TOKEN")
                for key, term in pending.items()}
    return {"expiry": universe["expiry"], "dte": universe["dte"], "rows": rows, "attempts": attempts,
            "expected_bar_ms": end - MINUTE, "deadline_ms": deadline,
            "batch_index": universe.get("batch_index", False), "index": index,
            "coverage": dict(requested=len(terms), received=len(rows), failed=len(failures), issues=failures)}


async def receipt(db, s: Session, slot):
    doc = await db[CAPTURES].find_one({"_id": f"{s.key}:{slot}"})
    return checked_receipt(doc, s, slot)


def checked_receipt(doc, s, slot):
    require(not doc or doc["_id"] == f"{s.key}:{slot}", "WRONG_CAPTURE_SCOPE")
    require(doc and doc.get("sealed") is True, "SHORTLIST_UNAVAILABLE" if slot == PLAN else "CAPTURE_UNAVAILABLE")
    require(doc.get("symbol") == s.symbol and doc.get("session") == s.day
            and doc.get("slot") == slot and doc.get("version") == VERSION, "WRONG_CAPTURE_SCOPE")
    require(not doc.get("error"), doc.get("error"))
    start = s.at(DISCOVERY) if slot == PLAN else s.at(slot)
    cutoff = s.at(0) + DISCOVERY_END if slot == PLAN else start + GRACE_MS
    require(start <= stamp(doc.get("started_ms")) <= stamp(doc.get("sealed_ms")) <= cutoff, "LATE_CAPTURE")
    return doc


async def capture_once(db, s: Session, *, clock=now_ms, sleep=asyncio.sleep, reader=None):
    """Claim before any provider call. A crashed or late owner cannot rewrite a minute."""
    if not capturing() or s.version != VERSION or not s.regular:
        return False
    now = clock()
    minute, elapsed = divmod(now - s.at(0), MINUTE)
    if s.at(DISCOVERY) <= now < s.at(0) + DISCOVERY_END:
        slot = PLAN
    elif REFERENCE <= minute < END and FIRST_READ_MS <= elapsed < GRACE_MS:
        slot = minute
    else:
        return False

    selected = None
    if slot != PLAN and slot > REFERENCE:
        try:
            plan = (await receipt(db, s, PLAN))["universe"]
        except MissingEvidence:
            return False
        if plan.get("post_open") == "pinned":
            state = await checkpoint(db, s)
            if not state or state.get("done") or not state.get("pins"):
                return False
            pins = [state["pins"][side] for side in SIDES]
            identities = {t["contract_key"] for t in plan["contracts"]}
            require(all(t["side"] == side and t["contract_key"] in identities and
                        t["contract_key"] == t["instrument_key"]+"|"+plan["expiry"]
                        for side, t in zip(SIDES, pins)), "PINNED_TERM_CHANGED")
            selected = dict(plan, contracts=pins)

    collection = db[CAPTURES]
    key = f"{s.key}:{slot}"
    try:
        await collection.insert_one(dict(_id=key, version=VERSION, session=s.day, symbol=s.symbol,
                                         slot=slot, started_ms=now, sealed=False))
    except DuplicateKeyError:
        return False
    reader = reader or MarketData()
    try:
        if slot == PLAN:
            result = await _prepare(db, s, reader, clock, sleep)
        else:
            universe = (selected or plan) if minute > REFERENCE else (await receipt(db, s, PLAN))["universe"]
            result = await _batch(db, s, universe, minute, reader, clock, sleep)
            if selected:
                result["pinned_keys"] = [t["contract_key"] for t in selected["contracts"]]
                if not result["coverage"]["failed"] and len(result["attempts"]) == 1:
                    from .market import discard_after
                    result["compact_after"] = discard_after(s, universe["expiry"])
    except MissingEvidence as exc:
        result = {"error": str(exc)}
    except Exception as exc:
        log.warning("S5 input read failed for %s (%s)", key, type(exc).__name__)
        result = {"error": "CAPTURE_READ_FAILED"}
    update = await collection.update_one({"_id": key, "sealed": False},
                                        {"$set": dict(result, sealed=True, sealed_ms=clock())})
    return update.modified_count == 1


async def watch(db, symbol, reader=None):
    """Wake once per eligible minute. Run independently of the decision worker."""
    while capturing():
        now = now_ms()
        s = Session(symbol, datetime.fromtimestamp(now / 1000, IST).date().isoformat())
        try:
            capture = capture_once(db, s) if reader is None else capture_once(db, s, reader=reader)
            await asyncio.wait_for(capture, timeout=75 if now < s.at(REFERENCE) else 10)
        except Exception as exc:
            log.warning("S5 input checkpoint failed for %s (%s)", s.key, type(exc).__name__)
        now = now_ms()
        if now < s.at(DISCOVERY):
            wake = s.at(DISCOVERY)
        elif now < s.at(REFERENCE):
            wake = s.at(REFERENCE) + FIRST_READ_MS
        else:
            wake = now + MINUTE - ((now - FIRST_READ_MS) % MINUTE)
        await _until(now + max(50, min(MINUTE, wake - now)), now_ms, asyncio.sleep)
