"""Bounded restart warm-up for local ASTRA research. No trading or historical journal writes."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from urllib.parse import quote

from pymongo.errors import DuplicateKeyError

from app.nse_calendar import is_trading_day

from . import daily_sources, future_windows, recovery_inputs as history
from .budget import admission
from .config import IST, MINUTE, OPEN, REFERENCE, STUDIES, Session, preopen_study
from .coordinator import now_ms
from .daily import _calendar
from .daily_history import _ISO_MINUTE
from .directional_data import _support_bars, front_future
from .market import BOOKS, MarketCut, _minute, discard_after
from .market_inputs import _key as receipt_key, anchor, nearest
from .policy import WINDOWS
from .preopen_study import CASH_VARIANTS, fixed_keys
from .strategies.expiry import FILTER
from .terms import MissingEvidence, paise, require, stamp

log = logging.getLogger(__name__)
# Protect S5 discovery, all live minute requests and the next minute's leases.
FIRST_MS = 20_000
LAST_MS = 47_000
STOP = WINDOWS["S1"][1] - 5  # A download at 14:40 cannot benefit a later S1 cut.
MAX_KEYS = 17  # index, front future, five strikes on each side, five pinned cash names
MAX_ATTEMPTS = 2


async def _intraday(token):
    from app.upstox_client import _authenticated_get, _base_url

    path = f"/v3/historical-candle/intraday/{quote(token, safe='')}/minutes/1"
    return await _authenticated_get(_base_url().rstrip("/") + path, retry_429=False)


def _parse(cut, key, identity, payload, live, requested, received):
    """Ignore forming candles. Subsequent history may fill holes but cannot replace sealed inputs."""
    require(cut.end + FIRST_MS <= requested <= received < cut.end + LAST_MS, "INVALID_RECOVERY_CLOCK")
    require(isinstance(payload, dict) and payload.get("status") == "success", "HISTORY_PROVIDER_UNAVAILABLE")
    data = payload.get("data")
    require(isinstance(data, dict), "INVALID_HISTORY_RESPONSE")
    for obj in (payload, data):
        require(all(obj.get(k, v) == v for k, v in identity.items()), "WRONG_RECOVERY_CONTRACT")
    candles = data.get("candles")
    count = cut.minute - OPEN
    require(isinstance(candles, list) and len(candles) <= count + 1, "INVALID_HISTORY_RESPONSE")
    seen, added = set(), []
    for row in candles:
        require(isinstance(row, list) and len(row) == 7 and isinstance(row[0], str)
                and _ISO_MINUTE.fullmatch(row[0]), "INVALID_RECOVERY_BAR")
        start = int(datetime.fromisoformat(row[0]).timestamp() * 1000)
        require(cut.s.at(OPEN) <= start <= cut.end and start not in seen, "WRONG_RECOVERY_MINUTE")
        seen.add(start)
        if start == cut.end:
            continue
        end = start + MINUTE
        price = dict(zip(("open", "high", "low", "close"), row[1:5]))
        bar = _minute(key, price, end, received)
        if key != cut.s.index_key:
            vol = row[5]
            future = (cut.context.get("future") or {}).get("contract_key")
            quiet = (future_windows.enabled() and key == future and vol == 0
                     and bar["low"] == bar["high"])
            require(type(vol) in (int, float) and 0 <= vol < 10**12 and vol == int(vol)
                    and (vol or quiet), "NO_TRADED_VOLUME")
            bar["volume"] = int(vol)
        if end in live:
            require(all(bar.get(f) == live[end].get(f) for f in future_windows.FIELDS)
                    or future_windows.volume_revision(cut, live[end], bar, requested), "CONFLICTING_RECOVERY_BAR")
        else:
            added.append(dict(bar, history_request_ms=requested))
    require(len(live) + len(added) == count, "INCOMPLETE_RECOVERY_PREFIX")
    return sorted(added, key=lambda bar: bar["end_ms"])


async def _save(cut, key, added, version):
    # A concurrent restart may have committed a newer prefix. Keep the winning
    # timestamps exactly as written and never replace a previous batch.
    doc = dict(
        source=history.SOURCE, symbol=cut.s.symbol, session=cut.s.day, expiry=cut.expiry,
        master_ms=cut.master_ms, key=key, astra_discard_after=discard_after(cut.s, cut.expiry),
    )
    try:
        await cut.db[BOOKS].update_one(
            {"_id": history.cache_key(cut, key), "version": version},
            {"$setOnInsert": doc, "$push": {"rows": {"$each": added}}, "$inc": {"version": 1}},
            upsert=True,
        )
    except DuplicateKeyError:
        return False
    return True


def _identity(token, key, **extra):
    return dict(instrument_key=token, instrument_token=token, contract_key=key, **extra)


async def _scope(cut, book, now):
    """Prefer live ATM and the existing pinned basket. Do not infer pre-open selections."""
    s = cut.s
    scope = {s.index_key: _identity(s.index_key, s.index_key)}
    try:
        future = front_future(s, book["future"])
        require(is_trading_day(future["expiry"]), "MISSING_FRONT_FUTURE")
    except MissingEvidence:
        # S4's morning range is independent of the directional front future.
        if cut.expiry == s.day and cut.minute < FILTER:
            return scope, {}, []
        return {}, {}, []
    fid = future["contract_key"]
    scope[fid] = _identity(future["instrument_key"], fid, underlying=s.symbol,
                           expiry=future["expiry"], expiry_date=future["expiry"])
    price = await anchor(cut.db, s, now)
    options = {}
    chosen = nearest(book, price, 5)
    for term in sorted(book["terms"], key=lambda t: abs(t["strike_paise"] - price)):
        key, token = term["contract_key"], term["instrument_key"]
        if key not in chosen:
            continue
        require(
            term["symbol"] == s.symbol and term["expiry"] == cut.expiry and term["side"] in ("CE", "PE")
            and token.startswith(s.study.segment + "|") and token.isascii() and token.split("|", 1)[1].isdigit()
            and key == token + "|" + cut.expiry and key not in options and key != fid
            and paise(term["strike"]) == term["strike_paise"] > 0,
            "WRONG_RECOVERY_CONTRACT",
        )
        options[key] = _identity(token, key, expiry=cut.expiry, expiry_date=cut.expiry,
                                 underlying=s.symbol, strike=term["strike"], side=term["side"])
    scope.update(options)
    members = []
    if preopen_study() and cut.master_ms <= s.at(OPEN) and cut.minute < WINDOWS["S6"][1] - 5:
        doc = await cut.db.astra_directional_manifest.find_one(
            {"_id": f"{s.symbol}:{s.day}", "symbol": s.symbol, "session": s.day, "expiry": cut.expiry,
             "schema": "astra-manifest-v1", "known_ms": {"$gte": s.at(0), "$lte": s.at(OPEN)}},
            {"basket": 1},
        )
        basket = (doc or {}).get("basket") or {}
        if (basket.get("variant") in CASH_VARIANTS and basket.get("session") == s.day
                and basket.get("symbol") == s.symbol and 0 < stamp(basket.get("known_ms")) <= s.at(OPEN)):
            try:
                members = fixed_keys(s, basket)
            except MissingEvidence:
                pass  # A bad basket cannot block unrelated S1 history.
            scope.update({key: _identity(key, key) for key in members})
    require(len(scope) <= MAX_KEYS, "RECOVERY_LIMIT")
    return scope, options, [fid, *members]


async def _missing(cut, scope, options, support):
    """Prefer existing complete timely sources, then already downloaded same-session data."""
    rows, versions = await history.load(cut, scope, planning=True)
    missing = {key for key, bars in rows.items() if len(bars) < cut.minute - OPEN}
    if cut.s.index_key in missing:
        try:
            await cut.spot_bars()
            missing.remove(cut.s.index_key)
        except MissingEvidence:
            pass
    needed = [key for key in support if key in missing]
    if needed:
        missing.difference_update(await _support_bars(cut, needed))
    if options.keys() & missing:
        missing.difference_update(await cut.option_bars(sorted(options.keys() & missing)))
    return [(k, rows[k], versions.get(k, 0)) for k in scope if k in missing]


async def recover(db, s, attempts, *, clock=now_ms, sleep=asyncio.sleep, reader=_intraday):
    """One low-priority slice. False requests a later slice for unresolved prerequisites only."""
    now = clock()
    minute, elapsed = divmod(now - s.at(0), MINUTE)
    if not history.enabled() or _calendar(s) != "READY" or minute >= STOP:
        return True
    if minute < REFERENCE or not FIRST_MS <= elapsed < LAST_MS:
        return False
    book = await db[BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    if not book or stamp(book.get("known_ms")) > s.at(minute):
        return False
    cut = MarketCut(db, s, minute, book)
    if future_windows.enabled():
        cut.local = {}  # Include sealed local rows in gap planning, never the strict journal.
    require(cut.expiry >= s.day and is_trading_day(cut.expiry), "UNPROVEN_MASTER")
    deadline = cut.end + LAST_MS
    # Only one process can own this index's slice, even after a restart.
    try:
        await db[BOOKS].insert_one(dict(
            _id=f"{history.SOURCE}:claim:{s.symbol}:{cut.end}",
            astra_discard_after=discard_after(s, cut.expiry),
        ))
    except DuplicateKeyError:
        return False
    scope, options, support = await _scope(cut, book, now)
    if not scope:
        return True
    missing = await _missing(cut, scope, options, support)
    retry = bool(support and not options)
    if not missing:
        return not retry
    if await daily_sources.connection() != "SESSION_PRESENT":
        return False
    for key, live, version in missing:
        if attempts.get(key, 0) >= MAX_ATTEMPTS:
            continue
        if key not in attempts and len(attempts) >= MAX_KEYS:
            continue
        if clock() + 1_500 >= deadline or not history.enabled():
            return False
        try:
            async with admission(db, deadline, clock, sleep, allowed=history.enabled) as (requested, left):
                attempts[key] = attempts.get(key, 0) + 1
                raw = await asyncio.wait_for(reader(scope[key]["instrument_key"]), min(4, left))
                received = clock()
            require(history.enabled(), "RECOVERY_DISABLED")
            added = _parse(cut, key, scope[key], raw, live, requested, received)
            if not await _save(cut, key, added, version):
                retry = True
        except MissingEvidence as exc:
            log.info("ASTRA %s restart history deferred (%s)", s.symbol, str(exc))
            if str(exc) in ("RATE_LIMITED", "BUDGET_EXHAUSTED", "MARKET_BUSY", "RECOVERY_DISABLED"):
                return False
            if attempts.get(key, 0) < MAX_ATTEMPTS:
                retry = True
        except Exception as exc:
            # Never log authenticated response data or the transport exception text.
            log.info("ASTRA %s restart history unavailable (%s)", s.symbol, type(exc).__name__)
            return False
    return not retry


async def _resumed(db, day, minute, seen):
    """Watch existing local receipts only. A late sign-in can leave the stream manager running."""
    ids = {receipt_key(Session(symbol, day), minute): symbol for symbol in STUDIES}
    rows = await db[BOOKS].find({"_id": {"$in": list(ids)}}, {"_id": 1}).to_list(length=len(ids))
    resumed = set()
    for row in rows:
        symbol = ids[row["_id"]]
        prior = seen.get(symbol, OPEN)
        if minute - prior >= 3 or prior == OPEN and minute > OPEN + 1:
            resumed.add(symbol)
        seen[symbol] = minute
    return resumed


def _connected(stream):
    if stream is None:
        return True
    state = stream.status()
    age = state.get("last_tick_age_s")
    return (state.get("connected") is True and state.get("mode") == "full"
            and isinstance(age, (int, float)) and 0 <= age < 45)


async def run(db, stream=None):
    """Only wake history on a late start, laptop resume, delayed sign-in or recovered feed."""
    last, day, slot, offline = None, None, None, None
    pending, attempts, period = {}, {}, None
    seen = {}
    while history.enabled():
        now = now_ms()
        today = datetime.fromtimestamp(now / 1000, IST).date().isoformat()
        first = Session(next(iter(STUDIES)), today)
        if today != day:
            pending, seen, day, offline = {}, {}, today, None
        minute, elapsed = divmod(now - first.at(0), MINUTE)
        active = OPEN <= minute < STOP and first.regular
        connected = False
        if active:
            try:
                connected = _connected(stream)
            except Exception as exc:
                log.warning("ASTRA feed health unavailable (%s)", type(exc).__name__)
            resumed = connected and offline is not None and now - offline >= MINUTE
            offline = None if connected else offline or now
            if resumed or now > first.at(OPEN) and (last is None or now - last > 45_000):
                pending = {symbol: {} for symbol in STUDIES}
                seen = dict.fromkeys(STUDIES, minute)
        last = now
        if active and minute > OPEN and FIRST_MS <= elapsed < LAST_MS and slot != now // MINUTE:
            slot = now // MINUTE
            # A healthy socket can still miss a single bar. Recheck current support
            # after each five-minute decision and bound retries per quarter hour.
            if future_windows.enabled():
                if period != (today, minute // 15):
                    period = (today, minute // 15)
                    attempts = {symbol: {} for symbol in STUDIES}
                    pending = {symbol: attempts[symbol] for symbol in pending}
                if minute % 5 == 0 and minute >= REFERENCE:
                    for symbol in STUDIES:
                        pending.setdefault(symbol, attempts[symbol])
            try:
                for symbol in await asyncio.wait_for(_resumed(db, today, minute, seen), 1):
                    pending.setdefault(symbol, {})
            except Exception as exc:
                log.warning("ASTRA minute health unavailable (%s)", type(exc).__name__)
        else:
            await asyncio.sleep(10)
            continue
        if pending and connected and minute >= REFERENCE:
            symbols = list(pending)
            results = await asyncio.gather(*(
                asyncio.wait_for(recover(db, Session(symbol, today), pending[symbol]), 30)
                for symbol in symbols
            ), return_exceptions=True)
            for symbol, result in zip(symbols, results):
                if result is True:
                    pending.pop(symbol)
                elif isinstance(result, Exception):
                    log.warning("ASTRA %s restart deferred (%s)", symbol, type(result).__name__)
        await asyncio.sleep(10)
