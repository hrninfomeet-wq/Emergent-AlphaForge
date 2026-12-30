"""Opt-in one-minute evidence. One shared GET plus an isolated local stream observation."""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from contextlib import nullcontext
from datetime import datetime

from pymongo.errors import DuplicateKeyError, PyMongoError

from .budget import admission
from .capture import MarketData, _until, now_ms
from .config import (
    CAPTURES,
    END,
    GRACE_MS,
    IST,
    MINUTE,
    OPEN,
    REFERENCE,
    SHARED_JOURNAL,
    STUDIES,
    Session,
    capturing,
    local_enabled,
    market_inputs,
    preopen_study,
    shared_enabled,
)
from .market import BOOKS, _minute, discard_after
from .observer import STOP, identity
from .preopen_study import CASH_VARIANTS, fixed_keys
from .terms import MissingEvidence, paise, require, stamp

log = logging.getLogger(__name__)
SOURCE = "astra-prev-I1-v1"
WS_SOURCE = "astra-ws-I1-v1"
MAX_BATCH = 144
# Allow the current S5 writers to claim first. Never compete with their retries.
SLOT_MS = 3_000


def input_stop(s, expiry):
    from . import future_windows
    from .config import expiry_books
    # Keep two extra expiry candles for the S4 comparator. Trading windows do not change.
    return STOP + 2 if expiry == s.day and expiry_books() and future_windows.enabled() else STOP


def _prefix(s, archive=False):
    kind = "cycle" if archive else "day"
    return f"{SOURCE}:{kind}:{s.symbol}:{s.day}:"


def _key(s, minute, archive=False):
    return _prefix(s, archive) + f"{minute:04}"


async def anchor(db, s, end):
    """A spot tick selects subscriptions only. It never supplies a candle."""
    window = {"$gte": end - MINUTE, "$lte": end}
    tick = await db.ticks.find_one(
        {"instrument_key": s.index_key, "ts": window, "ingest_ts": window, "source": "upstox_ws_v3"},
        {"last_price": 1, "ts": 1, "ingest_ts": 1},
        sort=[("ts", -1), ("_id", -1)],
    )
    if tick and end - MINUTE <= stamp(tick.get("ts")) <= stamp(tick.get("ingest_ts")) <= end:
        return paise(tick.get("last_price"))
    return 0


def nearest(book, price, count):
    strikes = sorted({t["strike_paise"] for t in book["terms"]}, key=lambda k: (abs(k - price), k))
    chosen = set(strikes[:count]) if price else set()
    return {t["contract_key"] for t in book["terms"] if t["strike_paise"] in chosen}


async def _manifest(db, s, expiry):
    return (
        await db.astra_directional_manifest.find_one(
            {
                "_id": f"{s.symbol}:{s.day}",
                "symbol": s.symbol,
                "session": s.day,
                "expiry": expiry,
                "schema": "astra-manifest-v1",
                "known_ms": {"$gte": s.at(0), "$lte": s.at(OPEN)},
            }
        )
        or {}
    )


def support_tokens(s, book, manifest):
    """The shared REST plan and optional local viewer use the very same dated identities."""
    tokens = {s.index_key: s.index_key}
    future = book.get("future")
    if future and future.get("front"):
        from .directional_data import front_future

        future = front_future(s, future)
        tokens[future["instrument_key"]] = future["contract_key"]
    basket = manifest.get("basket", {})
    members = basket.get("keys", [])
    if preopen_study() and basket.get("variant") in CASH_VARIANTS:
        for key in fixed_keys(s, basket):
            tokens[key] = key
    if basket.get("adjusted") is True and len(members) == 5:
        for key in members:
            require(key.startswith(s.study.segment[:3] + "_EQ|"), "INVALID_BASKET")
            tokens[key] = key
    return tokens


async def plan(db, s, minute):
    """Resolve tokens only from the first saved catalogue for this symbol and date."""
    end = s.at(minute)
    book = await db[BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    if not (
        book
        and (book["symbol"], book["session"]) == (s.symbol, s.day)
        and s.at(0) <= stamp(book["known_ms"]) <= end - MINUTE
        and book["expiry"] >= s.day
    ):
        return None
    expiry = book["expiry"]
    if minute >= input_stop(s, expiry) and expiry == s.day:
        return None
    manifest = await _manifest(db, s, expiry)
    options = {t["contract_key"]: t for t in book["terms"]}
    cycle = set(manifest.get("cycle", {}).get("keys", []))
    require(len(cycle) <= 10 and cycle <= options.keys(), "INVALID_CYCLE_KEYS")
    # Later sessions use only the explicitly pinned S2 series. Release everything else daily.
    keep = cycle if expiry > s.day else set()
    needed, tokens = set(keep), {}
    if minute < input_stop(s, expiry):
        tokens.update(support_tokens(s, book, manifest))
        reference = await anchor(db, s, end)
        needed.update(nearest(book, reference, 17))
        needed.update(cycle)
        if expiry == s.day and minute > END:
            saved = await db[SHARED_JOURNAL].find_one({"_id": identity(s)}, {"state.states": 1})
            states = (saved or {}).get("state", {}).get("states", {})
            for arm in ("S3", "S4"):
                needed.update(t["contract_key"] for t in states.get(arm, {}).get("pair", {}).values())
            if local_enabled():
                # Local S4 can keep a different pair following a strict data gap.
                # Its optional keys may never displace a strict or S5 input.
                try:
                    saved = await asyncio.wait_for(
                        db[SHARED_JOURNAL].find_one(
                            {
                                "_id": identity(s, local=True),
                                "state.expiry": expiry,
                                "state.last": minute - 1,
                            },
                            {"state.states.S4.pair": 1},
                        ),
                        0.25,
                    )
                    if saved:
                        pair = saved["state"]["states"]["S4"]["pair"]
                        extra = {pair[side]["contract_key"] for side in ("CE", "PE")}
                        if (
                            len(extra) == 2
                            and extra <= options.keys()
                            and len(needed | extra) + len(tokens) <= MAX_BATCH // 2
                            and all(
                                options[pair[side]["contract_key"]]["side"] == side for side in ("CE", "PE")
                            )
                        ):
                            needed.update(extra)
                except (KeyError, TypeError, AttributeError, TimeoutError, OSError, PyMongoError):
                    pass
    if not tokens and not needed:
        return None
    for key in sorted(needed):
        t = options[key]
        token = t["instrument_key"]
        require(
            t["expiry"] == expiry
            and key == token + "|" + expiry
            and token not in tokens
            and token.startswith(s.study.segment + "|"),
            "WRONG_OPTION_SCOPE",
        )
        tokens[token] = key
    require(len(tokens) <= MAX_BATCH // 2, "INPUT_LIMIT")
    return dict(
        s=s,
        expiry=expiry,
        master_ms=book["known_ms"],
        future_key=(book.get("future") or {}).get("contract_key"),
        front_future=book.get("future"),
        tokens=tokens,
        keep=keep,
        identities={k: [options[k]["side"], options[k]["strike_paise"]] for k in keep},
    )


def _completed(s, key, row, end, received, *, future_key=None):
    require(isinstance(row, dict) and stamp(row.get("ts")) == end - MINUTE, "WRONG_MINUTE")
    bar = _minute(key, row, end, received)
    if key != s.index_key:
        vol = row.get("volume")
        # Only an explicit zero on the dated future can be quiet. Store it
        # apart from traded minutes until the local reducer proves continuity.
        if (key == future_key and type(vol) in (int, float) and vol == 0
                and bar["low"] == bar["high"]):
            return dict(bar, volume=0)
        require(
            isinstance(vol, (int, float)) and not isinstance(vol, bool)
            and 0 < vol < 10**12 and vol == int(vol), "NO_TRADED_VOLUME",
        )
        bar["volume"] = int(vol)
    return bar


def _quiet_key(item):
    from . import future_windows
    if future_windows.enabled():
        return item.get("future_key")


def _separate_quiet(item, bars, gaps):
    key = item.get("future_key")
    if key and bars.get(key, {}).get("volume") == 0:
        gaps[key] = "NO_TRADED_VOLUME"
        return {"quiet_future": bars.pop(key)}
    return {}


def _extract(item, quotes, minute, requested, received):
    """Only the exact completed I1 candle is admissible. Never derive volume from LTP."""
    s = item["s"]
    end = s.at(minute)
    require(end <= requested <= received <= end + GRACE_MS, "LATE_OHLC")
    counts = Counter(q.get("instrument_token") for q in quotes)
    by_key = {q.get("instrument_token"): q.get("prev_ohlc") for q in quotes}
    bars, gaps = {}, {}
    future_key = _quiet_key(item)
    for token, key in item["tokens"].items():
        try:
            require(counts[token], "MISSING_TOKEN")
            require(counts[token] == 1, "DUPLICATE_TOKEN")
            bars[key] = _completed(s, key, by_key[token], end, received, future_key=future_key)
        except MissingEvidence as exc:
            gaps[key] = str(exc)
    return bars, gaps


def _log_support(item, minute, source, bars, gaps):
    """Keep the cause observable after session cache expiry, without prices or raw frames."""
    s = item["s"]
    if s.index_key not in item["tokens"]:
        return
    future = item.get("future_key")
    cash = [k for k in item["tokens"] if "_EQ|" in k]
    missing = Counter(gaps[k] for k in cash if k in gaps)
    log.info(
        "ASTRA inputs %s %s %04d %s spot=%s future=%s cash=%d/%d cash_gaps=%s",
        s.symbol, s.day, minute, source, gaps.get(s.index_key, "OK"),
        "OK" if future in bars else gaps.get(future, "NOT_REQUESTED"),
        sum(k in bars for k in cash), len(cash), dict(missing),
    )


async def _save(db, item, quotes, minute, started, received):
    s, expiry = item["s"], item["expiry"]
    bars, gaps = _extract(item, quotes, minute, started, received)
    quiet = _separate_quiet(item, bars, gaps)
    for archive in (False, True):
        if (archive and not item["keep"]) or (not archive and minute >= input_stop(s, expiry)):
            continue
        retain = Session(s.symbol, expiry) if archive else s

        def select(records):
            return {k: v for k, v in records.items() if not archive or k in item["keep"]}

        doc = dict(
            _id=_key(s, minute, archive),
            symbol=s.symbol,
            session=s.day,
            expiry=expiry,
            source=SOURCE,
            master_ms=item["master_ms"],
            minute=minute,
            requested_ms=started,
            received_ms=received,
            bars=select(bars),
            gaps=select(gaps),
            astra_discard_after=discard_after(retain, expiry),
        )
        if archive:
            doc["identities"] = item["identities"]
        else:
            doc.update(quiet)
        try:
            await db[BOOKS].insert_one(doc)
            if not archive:
                _log_support(item, minute, SOURCE, bars, gaps)
                from .config import tick_watch_enabled
                if tick_watch_enabled():
                    from .tick_watch import minute_ready
                    minute_ready(db, s, minute)
        except DuplicateKeyError:
            pass
    return len(bars), len(gaps)


def _ws_key(s, minute):
    return f"{WS_SOURCE}:{s.symbol}:{s.day}:{minute:04}"


async def _observe(db, stream, items, keys, minute, end, clock, sleep, early=None):
    """Sample the existing full feed even when the independent REST budget is blocked."""
    try:
        armed = early[2] if early and len(early) == 3 else early[0] if early else ()
        with stream.watch_i1([k for k in keys if k not in armed], end - MINUTE) as rows:
            await _until(end + GRACE_MS - 1_000, clock, sleep)
            if early:
                # Freeze the pre-armed window before database writes yield to the stream.
                rows = {**rows, **early[1]}
        sealed = clock()
        if not (market_inputs() and local_enabled() and end <= sealed <= end + GRACE_MS):
            return
        for item in items:
            s, bars, gaps = item["s"], {}, {}
            future_key = _quiet_key(item)
            for token, key in item["tokens"].items():
                frame = rows.get(token)
                try:
                    require(token in rows, "NO_STREAM_MINUTE")
                    require(frame, "CONFLICTING_STREAM_MINUTE")
                    published, seen = stamp(frame["frame_ms"]), stamp(frame["received_ms"])
                    require(end <= published <= seen <= sealed, "LATE_STREAM_MINUTE")
                    bar = _completed(s, key, frame["bar"], end, seen, future_key=future_key)
                    bars[key] = dict(bar, source=WS_SOURCE, frame_ms=published)
                except MissingEvidence as exc:
                    gaps[key] = str(exc)
            quiet = _separate_quiet(item, bars, gaps)
            try:
                await db[BOOKS].insert_one(dict(
                    _id=_ws_key(s, minute), symbol=s.symbol, session=s.day, expiry=item["expiry"],
                    master_ms=item["master_ms"], source=WS_SOURCE, minute=minute, sealed_ms=sealed,
                    bars=bars, gaps=gaps, astra_discard_after=discard_after(s, item["expiry"]), **quiet,
                ))
                _log_support(item, minute, WS_SOURCE, bars, gaps)
            except DuplicateKeyError:
                pass
    except Exception as exc:
        log.warning("ASTRA optional minute viewer unavailable (%s)", type(exc).__name__)


async def capture_once(db, day, minute, *, reader=None, clock=now_ms, sleep=asyncio.sleep, stream=None,
                       early=None):
    """One durable slot across indices/processes. Never attempt an earlier minute."""
    sessions = [Session(symbol, day) for symbol in STUDIES]
    first = sessions[0]
    end = first.at(minute)
    if not (
        market_inputs() and first.regular and OPEN < minute <= _close(day) and end <= clock() < end + GRACE_MS
    ):
        return {}
    planned = await asyncio.gather(*(plan(db, s, minute) for s in sessions), return_exceptions=True)
    items = [p for p in planned if isinstance(p, dict)]
    for s, result in zip(sessions, planned):
        if isinstance(result, Exception):
            log.warning("ASTRA %s plan unavailable (%s)", s.key, type(result).__name__)
    if not items:
        return {}
    if early:
        for item in items:
            # Never evict a scheduled instrument. The pre-arm is limited to two dated pins per index.
            extra = {token: cid for token, cid in early[0].items()
                     if token.startswith(item["s"].study.segment+"|") and cid == token+"|"+item["expiry"]}
            if len(item["tokens"].keys() | extra.keys()) <= MAX_BATCH // 2:
                for token, cid in extra.items():
                    item["tokens"].setdefault(token, cid)
    # A configured SENSEX study and a NIFTY basket can request the very same
    # NSE cash ISIN. Share only identical equity requests, never derivatives.
    keys = [k for item in items for k in item["tokens"]]
    if preopen_study():
        require(all(n == 1 or k.startswith("NSE_EQ|") for k, n in Counter(keys).items()),
                "AMBIGUOUS_INPUT_BATCH")
        keys = list(dict.fromkeys(keys))
    require(len(keys) == len(set(keys)) <= MAX_BATCH, "AMBIGUOUS_INPUT_BATCH")
    # A competing service that wins this slot owns the only request. No post-crash repair.
    slot = f"{SOURCE}:claim:{end}"
    try:
        await db[BOOKS].insert_one(dict(_id=slot, astra_discard_after=discard_after(first, day)))
    except DuplicateKeyError:
        return {}
    rest = _request(db, items, keys, sessions, minute, end, reader, clock, sleep)
    if stream is None or not local_enabled() or all(minute >= input_stop(p["s"], p["expiry"]) for p in items):
        return await rest
    _, result = await asyncio.gather(
        _observe(db, stream, items, keys, minute, end, clock, sleep, early), rest, return_exceptions=True
    )
    if isinstance(result, BaseException):
        raise result
    return result


async def _request(db, items, keys, sessions, minute, end, reader, clock, sleep):
    await _until(end + SLOT_MS, clock, sleep)
    limit = end + GRACE_MS
    if capturing() and REFERENCE <= minute < END:
        ids = [f"{s.key}:{minute}" for s in sessions]
        # At the opening both capture workers always claim, even on a failed plan.
        # Later a finished study may have no claim. Never take the lease while
        # an outstanding S5 attempt could need another GET.
        while True:
            claims = await db[CAPTURES].find({"_id": {"$in": ids}}, {"sealed": 1}).to_list(length=len(ids))
            if all(row.get("sealed") is True for row in claims) and (
                minute != REFERENCE or len(claims) == len(ids)
            ):
                break
            require(clock() < limit - 750 and market_inputs(), "S5_CAPTURE_PENDING")
            await sleep(0.15)
    async with admission(db, limit, clock, sleep, allowed=market_inputs, wait_for_cooldown=True) as (started, left):
        require(started >= end + SLOT_MS, "INPUT_SLOT_MISSED")
        raw = await asyncio.wait_for((reader or MarketData()).previous(keys), min(3, left))
        received = clock()
    require(market_inputs() and started <= received <= limit, "LATE_OHLC")
    require(isinstance(raw, dict) and isinstance(raw.get("data"), dict), "MALFORMED_OHLC")
    quotes = [
        q for q in raw["data"].values() if isinstance(q, dict) and isinstance(q.get("instrument_token"), str)
    ]
    results = await asyncio.gather(
        *(_save(db, item, quotes, minute, started, received) for item in items), return_exceptions=True
    )
    for item, result in zip(items, results):
        if isinstance(result, Exception):
            log.warning("ASTRA %s input save failed (%s)", item["s"].key, type(result).__name__)
    # Optional, budgeted five-minute support. No duplicate path for injected readers.
    if reader is None and minute % 5 == 0:
        from . import future_windows
        if future_windows.enabled():
            await asyncio.gather(*(future_windows.observe(db, item, minute, clock, sleep)
                                   for item in items), return_exceptions=True)
    return {item["s"].symbol: result for item, result in zip(items, results) if isinstance(result, tuple)}


def _close(day):
    from app.session_spec import OPTIONS, session_spec

    return session_spec(day, OPTIONS).close_min


async def _pins(db, day):
    from .journal import checkpoint

    async def pair(s):
        state = await checkpoint(db, s)
        if not state or state["done"] or state.get("source") != "shortlist":
            return {}
        result = {}
        for side in ("CE", "PE"):
            pin = state["pins"][side]
            token = pin["instrument_key"]
            if not (token.startswith(s.study.segment+"|") and token.split("|", 1)[1].isdigit()
                    and pin["side"] == side and pin["expiry"] >= s.day
                    and pin["contract_key"] == token+"|"+pin["expiry"]):
                return {}
            result[token] = pin["contract_key"]
        return result if len(result) == 2 else {}

    parts = await asyncio.gather(*(pair(Session(sym, day)) for sym in STUDIES), return_exceptions=True)
    return {k: v for part in parts if isinstance(part, dict) for k, v in part.items()}


def _arm_due(s, minute, stream):
    from . import future_windows, s5_continuity

    return stream is not None and s.regular and (
        (REFERENCE < minute < END and s5_continuity.enabled()) or
        (OPEN < minute <= STOP + 1 and future_windows.enabled()))


async def _prearm(db, day, minute):
    """Listen before rollover. Only the post-close plan admits a bar or adds a GET key."""
    from . import future_windows, s5_continuity

    async def passive(s):
        item = await plan(db, s, minute)
        return set(item["tokens"]) if item else set()

    async def shortlist():
        if REFERENCE < minute < END and s5_continuity.enabled():
            return await _pins(db, day)
        return {}

    # The S5 pins remain a separate, tightly bounded request allowance. A slow
    # catalogue must neither prevent their collection nor hold the live cut.
    work = [shortlist()]
    if future_windows.enabled():
        work.extend(passive(Session(symbol, day)) for symbol in STUDIES)
    pins, *parts = await asyncio.gather(
        *(asyncio.wait_for(task, 0.45) for task in work), return_exceptions=True)
    pins = pins if isinstance(pins, dict) else {}
    armed = set(pins)
    for part in parts:
        if isinstance(part, set) and len(part) <= MAX_BATCH // 2:
            armed.update(part)
    return pins, armed


async def run(db, stream=None):
    while market_inputs():
        now = now_ms()
        today = datetime.fromtimestamp(now / 1000, IST).date().isoformat()
        s = Session(next(iter(STUDIES)), today)
        minute = (now - s.at(0)) // MINUTE
        pins, armed = {}, set()
        if _arm_due(s, minute + 1, stream) and s.at(minute + 1) - now <= 3000:
            minute += 1
            pins, armed = await _prearm(db, today, minute)
        try:
            watch = stream.watch_i1(armed, s.at(minute-1)) if armed else nullcontext()
            with watch as rows:
                await _until(s.at(minute) + 50, now_ms, asyncio.sleep)
                counts = await asyncio.wait_for(capture_once(
                    db, today, minute, stream=stream, early=(pins, rows, armed) if armed else None), 11)
            if counts and any(gaps for _, gaps in counts.values()):
                log.info("ASTRA %s %s accepted and missing minute inputs %s", today, minute, counts)
        except Exception as exc:
            log.warning(
                "ASTRA shared minute unavailable %s %04d (%s)", today, minute,
                str(exc) if isinstance(exc, MissingEvidence) else type(exc).__name__,
            )
        lead = 2000 if _arm_due(s, minute + 1, stream) else -50
        await _until(s.at(minute + 1) - lead, now_ms, asyncio.sleep)


async def _poll(db, s):
    from .field_clocks import poll

    try:
        result = await asyncio.wait_for(poll(db, s), 0.9)
        if result not in (
            None,
            "OFF_CUT",
            "FIELD_FEED_DISABLED",
            "NOT_CURRENT_CUT",
            "FIELDS_RECORDED",
            "ALREADY_RECORDED",
        ):
            log.debug("ASTRA %s field input %s", s.key, result)
    except Exception as exc:
        log.warning("ASTRA %s field input unavailable (%s)", s.key, type(exc).__name__)


async def run_fields(db):
    while shared_enabled():
        now = now_ms()
        today = datetime.fromtimestamp(now / 1000, IST).date().isoformat()
        if now % MINUTE <= GRACE_MS:
            await asyncio.gather(*(_poll(db, Session(symbol, today)) for symbol in STUDIES))
        delay = 1 if now % MINUTE <= GRACE_MS else (MINUTE - now % MINUTE) / 1000
        await asyncio.sleep(delay)


async def prefixes(cut, keys, start=OPEN, *, previous=None, close=None, sparse=False, _ws=False):
    """Only current-session assembly and restart planning may read individual receipts."""
    if not market_inputs() or not keys:
        return {}
    s, stop = (previous, close) if previous else (cut.s, cut.minute)
    archive = previous is not None
    local = not archive and sparse and local_enabled() and getattr(cut, "local", None) is not None
    if _ws and not local:
        return {}
    source = WS_SOURCE if _ws else SOURCE
    from . import future_windows
    future_key = None
    if local and future_windows.enabled():
        future_key = ((getattr(cut, "context", None) or {}).get("future") or {}).get("contract_key")
    cache_key = (source, s.day, start, stop, tuple(sorted(keys)) if archive else None, sparse, future_key)
    if cache_key not in cut.cache:
        first, last = ((_ws_key(s, start + 1), _ws_key(s, stop)) if _ws
                       else (_key(s, start + 1, archive), _key(s, stop, archive)))
        query = {"_id": {"$gte": first, "$lte": last}}
        docs = await cut.db[BOOKS].find(query).sort("_id", 1).to_list(length=stop - start + 1)
        validated = []
        if archive:
            expected = {
                t["contract_key"]: [t["side"], paise(t["strike"])]
                for t in cut.terms
                if t["contract_key"] in keys
            }
            if set(expected) != set(keys):
                return {}
        if sparse or len(docs) == stop - start:
            for m, doc in enumerate(docs, start + 1):
                if sparse:
                    m = doc.get("minute")
                    require(not archive and type(m) is int and start < m <= stop, "INVALID_RECEIPT_SCOPE")
                end = s.at(m)
                received = stamp(doc.get("sealed_ms" if _ws else "received_ms"))
                known = stamp(doc.get("master_ms"))
                if not (
                    doc.get("_id") == (_ws_key(s, m) if _ws else _key(s, m, archive))
                    and doc.get("source") == source
                    and doc.get("minute") == m
                    and doc.get("symbol") == s.symbol
                    and doc.get("session") == s.day
                    and doc.get("expiry") == cut.expiry
                    and s.at(0) <= known <= end - MINUTE
                    and (archive or known == cut.master_ms)
                    and end <= (end if _ws else stamp(doc.get("requested_ms"))) <= received <= end + GRACE_MS
                    and isinstance(doc.get("bars"), dict)
                ):
                    if sparse:
                        raise MissingEvidence("INVALID_RECEIPT_SCOPE")
                    break
                if archive and any(doc.get("identities", {}).get(k) != expected[k] for k in keys):
                    break
                validated.append((end, received, doc["bars"], doc.get("quiet_future")))
        cut.cache[cache_key] = validated
    docs = cut.cache[cache_key]
    if not sparse and len(docs) != stop - start:
        return {}
    result = {}
    for key in keys:
        rows = []
        for end, received, bars, quiet in docs:
            row = bars.get(key)
            flat = bool(key == future_key and key not in bars and quiet is not None)
            if flat:
                row = quiet
            elif sparse and key not in bars:
                continue
            if not (
                isinstance(row, dict)
                and row.get("key") == key
                and row.get("final") is True
                and stamp(row.get("end_ms")) == end
                and ((row.get("source") == WS_SOURCE
                      and end <= stamp(row.get("frame_ms")) <= stamp(row.get("received_ms")) <= received)
                     if _ws else stamp(row.get("received_ms")) == received)
                and all(
                    type(row.get(f)) is int and 0 < row[f] < 10**12 for f in ("open", "high", "low", "close")
                )
                and row["low"]
                <= min(row["open"], row["close"])
                <= max(row["open"], row["close"])
                <= row["high"]
                and (key == s.index_key or type(row.get("volume")) is int and (
                    (row["volume"] == 0 and row["high"] == row["low"]) if flat
                    else 0 < row["volume"] < 10**12))
            ):
                if sparse:
                    raise MissingEvidence("INVALID_RECEIPT_BAR")
                break
            rows.append(dict(row, quiet_i1=source) if flat else row)
        else:
            result[key] = rows
    if local and not _ws:
        missing = [key for key in keys if len(result[key]) < stop - start or
                   (key == future_key and any("quiet_i1" in bar for bar in result[key]))]
        if missing:
            try:
                observed = await prefixes(cut, missing, start, sparse=True, _ws=True)
            except (MissingEvidence, PyMongoError, TimeoutError):
                observed = {}
            for key, supplemental in observed.items():
                # A second source never overwrites a sealed primary observation.
                slots = {bar["end_ms"]: bar for bar in result[key]}
                for bar in supplemental:
                    prior = slots.get(bar["end_ms"])
                    if prior and ("quiet_i1" in prior or "quiet_i1" in bar):
                        require(all(prior[k] == bar[k] for k in future_windows.FIELDS),
                                "CONFLICTING_FUTURE_WINDOW")
                    slots.setdefault(bar["end_ms"], bar)
                result[key] = [slots[t] for t in sorted(slots)]
            await future_windows.supplement(cut, result, start)
    return result


class MinuteSeries:
    """Keep sealed I1 receipts. Fill only uncovered whole minutes from a timed second source."""

    @classmethod
    async def read(cls, cut, keys, start=OPEN):
        rows = await prefixes(cut, keys, start, sparse=True)
        return cls(cut, keys, start, rows)

    def __init__(self, cut, keys, start, rows):
        self.first = cut.s.at(start)
        self.end = cut.end
        self.size = cut.minute - start
        self.slots = {k: {r["end_ms"]: r for r in rows.get(k, ())} for k in keys}
        self.missing = [k for k, slots in self.slots.items() if len(slots) != self.size]
        self.seen = set()
        self.ambiguous = set()

    def uncovered(self, key, ts):
        if key not in self.slots or not (self.first <= ts < self.end) or (ts - self.first) % MINUTE:
            return False
        if (key, ts) in self.seen:
            self.ambiguous.add(key)
            return False
        if ts + MINUTE in self.slots[key]:
            return False
        self.seen.add((key, ts))
        return True

    def add(self, bar):
        self.slots[bar["key"]][bar["end_ms"]] = bar

    def complete(self):
        return {k: [slots[end] for end in sorted(slots)] for k, slots in self.slots.items()
                if k not in self.ambiguous and len(slots) == self.size}
