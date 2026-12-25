"""S2 research ranking from one REST snapshot. No OI update clock is inferred."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from types import SimpleNamespace
from urllib.parse import quote

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.chain_snapshot import CHAIN_SOURCE

from .budget import admission
from .config import GRACE_MS, IST, MINUTE, OPEN, SIDES, STUDIES, Session, preopen_study
from .market import BOOKS, MAX_TERMS, discard_after
from .policy import WINDOWS
from .terms import MissingEvidence, paise, require, stamp

SCHEMA = "astra-chain-rank-v1"
QUOTE_SCHEMA = "astra-full-quote-rank-v1"
QUOTE_SOURCE = "upstox_full_quote_v2"
QUOTE_LIMIT = 500
START_BEFORE = 45_000
STOP_BEFORE = 15_000
MAX_AGE_MS = 90_000
log = logging.getLogger(__name__)


def _scope(session, expiry, end, now):
    try:
        valid = date.fromisoformat(expiry).isoformat() == expiry and expiry >= session.day
    except (TypeError, ValueError):
        valid = False
    require(
        valid
        and isinstance(end, int)
        and isinstance(now, int)
        and session.at(0) <= end <= now <= end + GRACE_MS
        and now < session.at(1440),
        "INVALID_RANK_CUT",
    )
    return dict(
        instrument=session.symbol,
        underlying_key=session.index_key,
        source=CHAIN_SOURCE,
        session_date=session.day,
        expiry_date=expiry,
        requested_expiry_date=expiry,
    )


def _listed(session, expiry, terms):
    listed = {}
    tokens = set()
    for term in terms:
        require(isinstance(term, dict), "INVALID_RANK_TERM")
        token, side, strike = term.get("instrument_key"), term.get("side"), paise(term.get("strike"))
        require(
            term.get("symbol") == session.symbol
            and term.get("expiry") == expiry
            and isinstance(token, str)
            and token.startswith(session.study.segment + "|")
            and token.isascii()
            and token.split("|", 1)[1].isdigit()
            and term.get("contract_key") == token + "|" + expiry
            and strike
            and term.get("strike_paise", strike) == strike
            and side in SIDES
            and (strike, side) not in listed
            and token not in tokens,
            "INVALID_RANK_TERM",
        )
        tokens.add(token)
        listed[strike, side] = term["contract_key"]
    return listed


def _oi(value):
    """An explicit integer-valued zero is valid. Missing and fractional fields are not."""
    require(isinstance(value, (float, int)) and not isinstance(value, bool)
            and 0 <= value < 2**53 and int(value) == value, "INVALID_RANK_OI")
    return int(value)


def values(session, expiry, end, now, terms, rank):
    """Revalidate saved evidence against the entire pinned listing, including single-sided wings."""
    scope = _scope(session, expiry, end, now)
    full = isinstance(rank, dict) and rank.get("schema") == QUOTE_SCHEMA
    if full:
        scope["source"] = QUOTE_SOURCE
    require(
        isinstance(rank, dict)
        and rank.get("schema") in (SCHEMA, QUOTE_SCHEMA)
        and isinstance(rank.get("end_ms"), int)
        and rank["end_ms"] == end
        and all(rank.get(k) == v for k, v in scope.items()),
        "INVALID_RANK_SCOPE",
    )
    captured, received = rank.get("captured_at_ms"), rank.get("received_at_ms")
    require(
        isinstance(captured, int)
        and isinstance(received, int)
        and max(session.at(0), end - MAX_AGE_MS) <= captured <= end
        and captured <= received <= now,
        "STALE_RANK_SNAPSHOT",
    )
    legs = rank.get("legs")
    require(
        isinstance(terms, list) and isinstance(legs, list) and 0 < len(terms) == len(legs) <= MAX_TERMS,
        "INCOMPLETE_RANK_SNAPSHOT",
    )
    if full:
        require(len(terms) <= QUOTE_LIMIT and end - START_BEFORE <= captured <= received < end - STOP_BEFORE,
                "INVALID_FULL_QUOTE_CUT")
    listed = _listed(session, expiry, terms)
    require(
        type(rank.get("strike_count")) is int and rank["strike_count"] == len({k for k, _ in listed}),
        "INVALID_RANK_STRIKE_COUNT",
    )
    result = {}
    for leg in legs:
        require(isinstance(leg, dict), "INVALID_RANK_LEG")
        strike, side, key = leg.get("strike_paise"), leg.get("side"), leg.get("contract_key")
        require(
            type(strike) is int
            and side in SIDES
            and isinstance(key, str)
            and listed.get((strike, side)) == key
            and key not in result,
            "RANK_IDENTITY_MISMATCH",
        )
        oi = leg.get("oi")
        if full:
            # Quote time only dates the snapshot, never an OI change.
            require(end - MAX_AGE_MS <= stamp(leg.get("quote_ms")) <= received, "STALE_RANK_QUOTE")
        else:
            require("quote_ms" not in leg, "INVALID_RANK_SCOPE")
        require(isinstance(oi, int) and not isinstance(oi, bool) and 0 <= oi < 2**53, "INVALID_RANK_OI")
        result[key] = int(oi)
    return result


async def _chain(cut, terms):
    """Read one causal snapshot. Never patch a partial snapshot with earlier legs."""
    scope = _scope(cut.s, cut.expiry, cut.end, cut.now)
    earliest = cut.end - MAX_AGE_MS
    query = dict(
        scope,
        captured_at_ms={"$gte": earliest, "$lte": cut.end},
        received_at_ms={"$gte": earliest, "$lte": cut.now},
    )
    try:
        doc = await asyncio.wait_for(
            cut.db.chain_snapshots.find_one(
                query, sort=[("captured_at_ms", -1), ("received_at_ms", -1), ("_id", -1)]
            ),
            1,
        )
    except (PyMongoError, TimeoutError, OSError) as exc:
        raise MissingEvidence("RANK_READ_UNAVAILABLE") from exc
    require(isinstance(doc, dict), "NO_RANK_SNAPSHOT")
    strikes = doc.get("strikes")
    require(
        isinstance(strikes, list)
        and 0 < len(strikes) <= MAX_TERMS
        and len(strikes) == doc.get("strike_count"),
        "INVALID_RANK_STRIKE_COUNT",
    )
    rank = {k: doc.get(k) for k in (*scope, "captured_at_ms", "received_at_ms", "strike_count")}
    legs, seen = [], set()
    for row in strikes:
        require(isinstance(row, dict), "INVALID_RANK_STRIKE")
        strike = paise(row.get("strike"))
        require(strike and strike not in seen, "INVALID_RANK_STRIKE")
        seen.add(strike)
        for side in SIDES:
            leg = row.get(side.lower())
            if leg is None:
                continue
            require(isinstance(leg, dict) and isinstance(leg.get("instrument_key"), str), "INVALID_RANK_LEG")
            # chain_snapshot._num preserves an explicit 0.0 and stores absent or invalid OI as None.
            key = leg["instrument_key"] + "|" + cut.expiry
            legs.append(dict(contract_key=key, side=side, strike_paise=strike, oi=_oi(leg.get("oi"))))
    rank.update(schema=SCHEMA, end_ms=cut.end, legs=legs)
    values(cut.s, cut.expiry, cut.end, cut.now, terms, rank)
    return rank


def from_quotes(s, expiry, end, terms, payload, captured, received):
    """Normalize one full-quote request, including any one-sided terms omitted by REST chains."""
    require(isinstance(payload, dict) and payload.get("status") == "success", "INVALID_FULL_QUOTES")
    rows = payload.get("data")
    require(isinstance(rows, dict) and 0 < len(rows) == len(terms) <= QUOTE_LIMIT, "INCOMPLETE_FULL_QUOTES")
    by_token = {t["instrument_key"]: t for t in terms}
    legs = []
    for row in rows.values():
        token = row.get("instrument_token") if isinstance(row, dict) else None
        require(isinstance(token, str) and token in by_token, "RANK_IDENTITY_MISMATCH")
        term = by_token.pop(token)
        try:
            ts = datetime.fromisoformat(row["timestamp"])
            require(ts.tzinfo is not None, "UNDATED_RANK_QUOTE")
            quote_ms = int(ts.timestamp() * 1000)
        except (ValueError, KeyError, TypeError, OverflowError, OSError) as exc:
            raise MissingEvidence("UNDATED_RANK_QUOTE") from exc
        legs.append(dict(contract_key=term["contract_key"], side=term["side"],
                         strike_paise=paise(term["strike"]), oi=_oi(row.get("oi")), quote_ms=quote_ms))
    rank = _scope(s, expiry, end, end)
    rank.update(schema=QUOTE_SCHEMA, source=QUOTE_SOURCE, captured_at_ms=captured, received_at_ms=received,
                strike_count=len({leg["strike_paise"] for leg in legs}), end_ms=end, legs=legs)
    values(s, expiry, end, end, terms, rank)
    return rank


def _large_chain(s, expiry, end, terms, payload, captured, received):
    """One fresh expiry response when the complete listing cannot fit a full quote."""
    require(QUOTE_LIMIT < len(terms) <= MAX_TERMS and end - START_BEFORE <= captured <= received
            < end - STOP_BEFORE, "INVALID_FULL_QUOTE_CUT")
    rows = payload.get("data") if isinstance(payload, dict) and payload.get("status") == "success" else None
    require(isinstance(rows, list) and 0 < len(rows) <= len(terms), "INCOMPLETE_RANK_SNAPSHOT")
    legs = []
    for row in rows:
        require(isinstance(row, dict) and row.get("expiry") == expiry
                and row.get("underlying_key") == s.index_key, "INVALID_RANK_SCOPE")
        strike = paise(row.get("strike_price"))
        require(strike and (row.get("call_options") or row.get("put_options")), "INVALID_RANK_STRIKE")
        for side, field in (("CE", "call_options"), ("PE", "put_options")):
            leg = row.get(field)
            if leg is None:
                continue
            require(isinstance(leg, dict) and isinstance(leg.get("instrument_key"), str)
                    and isinstance(leg.get("market_data"), dict), "INVALID_RANK_LEG")
            legs.append(dict(side=side, strike_paise=strike, contract_key=leg["instrument_key"]+"|"+expiry,
                             oi=_oi(leg["market_data"].get("oi"))))
    rank = dict(_scope(s, expiry, end, end), schema=SCHEMA, end_ms=end, captured_at_ms=captured,
                received_at_ms=received, strike_count=len(rows), legs=legs)
    values(s, expiry, end, end, terms, rank)
    return rank


def _id(s, expiry, end):
    return f"{QUOTE_SCHEMA}:{s.symbol}:{s.day}:{expiry}:{end}"


async def read(cut, terms):
    """The chain has priority. Local S2 may use one independent, pre-cut full listing."""
    try:
        return await _chain(cut, terms)
    except MissingEvidence:
        if getattr(cut, "local", None) is None or not preopen_study():
            raise
        try:
            row = await asyncio.wait_for(cut.db[BOOKS].find_one({
                "_id": _id(cut.s, cut.expiry, cut.end), "master_ms": cut.master_ms, "status": "SEALED",
            }), 1)
        except (PyMongoError, TimeoutError, OSError) as exc:
            raise MissingEvidence("RANK_READ_UNAVAILABLE") from exc
        if not row:
            raise
        rank = row.get("rank")
        large = len(terms) > QUOTE_LIMIT
        require(isinstance(rank, dict) and rank.get("schema") == (SCHEMA if large else QUOTE_SCHEMA)
                and (not large or row.get("route") == "expiry_chain"), "INVALID_RANK_SCOPE")
        values(cut.s, cut.expiry, cut.end, cut.now, terms, rank)
        require(cut.end - START_BEFORE <= rank["captured_at_ms"] == row.get("requested_ms")
                and rank["received_at_ms"] <= stamp(row.get("sealed_ms")) < cut.end - STOP_BEFORE,
                "INVALID_FULL_QUOTE_CUT")
        return rank


async def capture(db, s, minute, clock):
    """One pre-cut attempt per pinned cycle. A restart cannot issue a second request."""
    from app.upstox_client import _authenticated_get, _base_url
    from .preopen_study import CYCLE

    end = s.at(minute)
    deadline = end - STOP_BEFORE
    now = clock()
    if not (preopen_study() and s.regular and minute in range(*WINDOWS["S2"], 5)
            and end - START_BEFORE <= now < deadline):
        return
    table = db[BOOKS]
    early = {"$gte": s.at(0), "$lte": s.at(OPEN)}
    book = await table.find_one({"_id": f"market-v1:{s.symbol}:{s.day}", "symbol": s.symbol,
                                 "session": s.day, "known_ms": early})
    if not book:
        return
    expiry, terms = book["expiry"], book["terms"]
    _scope(s, expiry, end, end)
    pinned = await db.astra_directional_manifest.find_one({
        "_id": f"{s.symbol}:{s.day}", "schema": "astra-manifest-v1", "session": s.day, "symbol": s.symbol,
        "expiry": expiry, "known_ms": early, "cycle.variant": CYCLE, "cycle.expiry": expiry, "cycle.known_ms": early,
    }, {"_id": 1})
    if not pinned:
        return
    key = _id(s, expiry, end)
    try:
        await table.insert_one(dict(_id=key, session=s.day, symbol=s.symbol, expiry=expiry, end_ms=end,
                                    master_ms=book["known_ms"], status="PENDING", listed=len(terms),
                                    astra_discard_after=discard_after(s, expiry)))
    except DuplicateKeyError:
        return
    result = {}
    try:
        # Avoid competing with other readers when an eligible complete chain already exists.
        present = SimpleNamespace(db=db, s=s, expiry=expiry, end=now, now=now)
        try:
            chain = await _chain(present, terms)
        except MissingEvidence as exc:
            result["chain_gate"] = str(exc)
        else:
            if chain["captured_at_ms"] >= end - MAX_AGE_MS:
                result["status"] = "CHAIN_COMPLETE"
            else:
                result["chain_gate"] = "STALE_RANK_SNAPSHOT"
        if "status" not in result:
            require(0 < len(terms) <= MAX_TERMS, "FULL_QUOTE_LIMIT")
            _listed(s, expiry, terms)
            large = len(terms) > QUOTE_LIMIT
            if large:
                # Do not split a ranking across quote clocks or shrink the
                # denominator. Use the same single low-priority request slot.
                from .capture import MarketData
                result["route"] = "expiry_chain"
            else:
                keys = quote(",".join(t["instrument_key"] for t in terms), safe=",")
                url = _base_url() + "/v2/market-quote/quotes?instrument_key=" + keys
            async with admission(db, deadline, clock, asyncio.sleep, allowed=preopen_study,
                                 wait_for_cooldown=True) as (start, left):
                require(now <= start, "INVALID_FULL_QUOTE_CUT")
                result["requested_ms"] = start
                request = MarketData().chain(s, expiry) if large else _authenticated_get(url, retry_429=False)
                data = await asyncio.wait_for(request, min(left, 8))
                received = clock()
            parse = _large_chain if large else from_quotes
            result["rank"] = parse(s, expiry, end, terms, data, start, received)
            sealed = clock()
            require(preopen_study() and received <= sealed < deadline, "INVALID_FULL_QUOTE_CUT")
            result.update(status="SEALED", sealed_ms=sealed)
    except MissingEvidence as exc:
        result.pop("rank", None)
        result["status"] = str(exc)
    except Exception:
        result = dict(status="FULL_QUOTE_UNAVAILABLE")
    await table.update_one({"_id": key, "status": "PENDING"}, {"$set": result})
    return result["status"]


async def run(db):
    """The primary chain recorder and signal decisions never wait for this optional reader."""
    from .coordinator import now_ms

    previous = None
    while preopen_study():
        now = now_ms()
        day = datetime.fromtimestamp(now / 1000, IST).date().isoformat()
        midnight = Session("NIFTY", day).at(0)
        minute = ((now - midnight) // (5 * MINUTE) + 1) * 5
        remaining = midnight + minute * MINUTE - now
        if (minute in range(*WINDOWS["S2"], 5) and STOP_BEFORE < remaining <= START_BEFORE
                and previous != (day, minute)):
            previous = day, minute
            for symbol in STUDIES:
                try:
                    await capture(db, Session(symbol, day), minute, now_ms)
                except Exception as exc:
                    log.warning("ASTRA %s S2 rank unavailable (%s)", symbol, type(exc).__name__)
        await asyncio.sleep(5)
