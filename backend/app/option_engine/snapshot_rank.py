"""Optional S2 research ranking from one recorded REST chain. No OI update clock is inferred."""

from __future__ import annotations

import asyncio
from datetime import date

from pymongo.errors import PyMongoError

from app.chain_snapshot import CHAIN_SOURCE

from .config import GRACE_MS, SIDES
from .market import MAX_TERMS
from .terms import MissingEvidence, paise, require

SCHEMA = "astra-chain-rank-v1"
MAX_AGE_MS = 90_000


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


def values(session, expiry, end, now, terms, rank):
    """Revalidate saved evidence against the entire pinned listing, including single-sided wings."""
    scope = _scope(session, expiry, end, now)
    require(
        isinstance(rank, dict)
        and rank.get("schema") == SCHEMA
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
    listed = {}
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
            and (strike, side) not in listed,
            "INVALID_RANK_TERM",
        )
        listed[strike, side] = term["contract_key"]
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
        require(isinstance(oi, int) and not isinstance(oi, bool) and 0 <= oi < 2**53, "INVALID_RANK_OI")
        result[key] = int(oi)
    return result


async def read(cut, terms):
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
            oi = leg.get("oi")
            require(
                isinstance(oi, (float, int))
                and not isinstance(oi, bool)
                and 0 <= oi < 2**53
                and int(oi) == oi,
                "INVALID_RANK_OI",
            )
            key = leg["instrument_key"] + "|" + cut.expiry
            legs.append(dict(contract_key=key, side=side, strike_paise=strike, oi=int(oi)))
    rank.update(schema=SCHEMA, end_ms=cut.end, legs=legs)
    values(cut.s, cut.expiry, cut.end, cut.now, terms, rank)
    return rank
