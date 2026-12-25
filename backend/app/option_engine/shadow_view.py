"""Read only S3 pullback decisions, isolated from published calls and simulated results."""

import asyncio

from pymongo.errors import PyMongoError

from . import s3_minute, s3_shadow
from .config import GRACE_MS, SIDES
from .strategies import expiry, s3_morning, s3_pullback
from .terms import require, stamp


def _marker(s, setup, cutoff, *, early=False):
    m, observed = setup["minute"], stamp(setup["observed_ms"])
    require(isinstance(m, int) and s3_shadow.FIRST <= m <= s3_shadow.LAST and bool(m % 5) == early,
            "INVALID_SHADOW_MINUTE")
    decision = s.at(m) + GRACE_MS
    wake = s3_minute.WAKE if early else s3_shadow.WAKE
    require(setup["decision_ms"] == decision and s.at(m) + wake <= observed <= cutoff
            and (not early or observed < s.at(m)+20_000),
            "INVALID_SHADOW_CLOCK")
    term, side = setup["term"], setup["side"]
    token, key = term["instrument_key"], term["contract_key"]
    require(side in SIDES and term["side"] == side and isinstance(token, str)
            and token.startswith(s.study.segment + "|") and token.isascii()
            and token.split("|", 1)[1].isdigit() and key == token + "|" + s.day
            and expiry._positive(term["strike_paise"], term["tick_paise"], term["lot_size"]),
            "INVALID_SHADOW_TERM")
    spot, book = setup["spot"][-1], setup["books"][key]
    s3_morning._window(s, m, [spot], s.index_key, 1)
    s3_morning.gate(term, setup["floor_paise"], book, decision)
    version = s3_minute.VERSION if early else s3_shadow.VERSION
    return dict(
        id=f"{version}:{s.symbol}:{s.day}:{m}:{key}", signal_id=None,
        kind="shadow", mode="shadow", observation_only=True,
        strategy="S3", variant="controlled_pullback_1m" if early else s3_pullback.FAMILY,
        reason="CONTROLLED_PULLBACK_1M" if early else "CONTROLLED_PULLBACK",
        symbol=s.symbol, session=s.day, expiry=s.day, side=side,
        contract_key=key, instrument_key=token, strike=term["strike_paise"] / 100,
        decision_ms=decision, observed_ms=observed, spot=spot["close"] / 100,
        premium=book["ask_paise"] / 100, details={"premium_basis": "Best ask"},
    )


async def events(db, s, cutoff):
    """One optional lookup. Never borrow the comparison arm, path or latest state."""
    if not (s3_shadow.enabled() and s.regular and cutoff >= s.at(s3_shadow.FIRST) + s3_shadow.WAKE):
        return []
    scope = dict(_id=f"{s.symbol}:{s.day}", symbol=s.symbol, session=s.day, expiry=s.day,
                 version=s3_shadow.VERSION, observation_only=True)
    prefix = "arms.pullback.setup."
    fields = ("minute", "decision_ms", "observed_ms", "side", "term", "floor_paise", "books", "spot")
    query = {**scope, prefix + "observed_ms": {"$lte": cutoff}}
    try:
        doc = await asyncio.wait_for(
            db[s3_shadow.COLLECTION].find_one(query, {prefix + field: 1 for field in fields}),
            timeout=0.25,
        )
        return [_marker(s, doc["arms"]["pullback"]["setup"], cutoff)] if doc else []
    except (asyncio.TimeoutError, PyMongoError, KeyError, IndexError, TypeError, ValueError,
            ArithmeticError, AttributeError):
        return []
