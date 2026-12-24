"""Derive the current weekly S2 cycle from dated evidence, never a weekday."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import date, datetime, timedelta

from app.candle_versions import asof_candle
from app.chain_snapshot import CHAIN_SOURCE
from app.nse_calendar import is_trading_day, trading_days_in_range
from app.session_spec import SPOT, session_spec

from . import daily_history, future_windows, manifest, preopen_study as study
from .config import MINUTE, OPEN, Session
from .strategies.directional import _identity, listed_wings, strike_grid
from .terms import MissingEvidence, paise, require, stamp


async def _previous(db, s, expiry, sessions, reader):
    """The chain recorder requests the nearest listing. Require an unbroken run back to expiry."""
    observed = []
    for day in reversed(sessions):
        prior = Session(s.symbol, day)
        row = await db.chain_snapshots.find_one(
            dict(instrument=s.symbol, underlying_key=s.index_key, source=CHAIN_SOURCE, session_date=day,
                 captured_at_ms={"$gte": prior.at(OPEN)}, received_at_ms={"$lt": prior.at(1440)},
                 strike_count={"$gt": 0}),
            dict(expiry_date=1, requested_expiry_date=1, captured_at_ms=1, received_at_ms=1),
            sort=[("received_at_ms", -1)],
        )
        if not row:
            break
        requested = row.get("requested_expiry_date")
        if (requested != row.get("expiry_date") or requested not in (expiry, day)
                or not prior.at(OPEN) <= stamp(row.get("captured_at_ms"))
                <= stamp(row.get("received_at_ms")) < prior.at(1440)):
            break
        if requested == day:
            return day, "chain_snapshots"
        observed.append(day)

    raw = await reader.expiries(s)
    require(isinstance(raw, dict) and raw.get("status") == "success"
            and raw.get("instrument_key", s.index_key) == s.index_key
            and isinstance(raw.get("data"), list) and 0 < len(raw["data"]) <= 512, "MISSING_PRIOR_EXPIRY")
    try:
        dates = raw["data"]
        require(all(date.fromisoformat(d).isoformat() == d for d in dates), "MISSING_PRIOR_EXPIRY")
    except (TypeError, ValueError):
        raise MissingEvidence("MISSING_PRIOR_EXPIRY") from None
    previous = max((d for d in dates if d < s.day), default=None)
    require(previous in sessions and all(d > previous for d in observed), "MISSING_PRIOR_EXPIRY")
    require(not any(s.day <= d < expiry for d in dates), "EARLIER_LISTING_PRESENT")
    return previous, "upstox_expiries"


async def _reference(db, s, day, reader, clock):
    """Last completed spot minute selects subscriptions only. No signal can use this as a fill."""
    session = Session(s.symbol, day)
    end = session.at(session_spec(day, SPOT).close_min)
    start = end - MINUTE
    row = await db.candles_1m.find_one(dict(instrument=s.symbol, ts=start))
    now = clock()
    bar = asof_candle(row, now) if row else None
    if (bar and end <= stamp(bar.get("available_ms")) <= now
            and bar.get("bar_end_ms", end) == bar.get("bar_end_ts", end) == end and paise(bar.get("close"))):
        return dict(day=day, ts=start, price_paise=paise(bar["close"]), source="candles_1m",
                    received_ms=stamp(bar["available_ms"]))
    raw = await reader.history(s.index_key, day, day)
    data = raw.get("data") if isinstance(raw, dict) else None
    require(isinstance(data, dict) and raw.get("status") == "success"
            and all(d.get("instrument_key", s.index_key) == s.index_key for d in (raw, data))
            and isinstance(data.get("candles"), list) and len(data["candles"]) <= 1440,
            "MISSING_SPOT_REFERENCE")
    matches = []
    for item in data["candles"]:
        require(isinstance(item, list) and len(item) == 7, "INVALID_SPOT_REFERENCE")
        dt = datetime.fromisoformat(item[0])
        require(dt.tzinfo is not None, "INVALID_SPOT_REFERENCE")
        if dt.timestamp() * 1000 == start:
            matches.append(daily_history._minute(start, item[1:5], item[5])[4])
    require(len(matches) == 1, "MISSING_SPOT_REFERENCE")
    return dict(day=day, ts=start, price_paise=matches[0], source="upstox_v3", received_ms=clock())


def _select(s, book, price):
    terms = book["terms"]
    require(listed_wings(terms) == book.get("listed_wings_v1", []), "INCOMPLETE_LADDER")
    strikes = sorted({paise(t["strike"]) for t in terms})
    step, lower, upper = strike_grid(strikes)
    require(strikes[0] and lower <= price <= upper, "OUTSIDE_LADDER")
    atm = min(strikes, key=lambda k: (abs(price - k), k))
    by_leg = {(paise(t["strike"]), t["side"]): t for t in terms}
    selected = []
    for side, sign in (("CE", 1), ("PE", -1)):
        for offset in range(-1, 4):
            strike = atm + sign * offset * step
            term = by_leg.get((strike, side))
            require(term and lower <= strike <= upper and term["strike_paise"] == strike,
                    "MISSING_ADJACENT_STRIKE")
            _identity(s, term, book["expiry"])
            selected.append(term)
    require(len({t["contract_key"] for t in selected}) == 10, "AMBIGUOUS_TERM")
    return selected


def _freeze(s, book, part, days, contracts):
    payload = dict(schema=study.CYCLE, symbol=s.symbol, session=s.day, expiry=book["expiry"],
                   previous_expiry=part["previous_expiry"], contracts=contracts)
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    evidence = part
    if len(days) > 1 and set(contracts) != set(part["keys"]):
        require(contracts and set(contracts) < set(part["keys"]) and
                set(part["keys"]) - set(contracts) == set(part.get("acquisition", {}).get("missing_histories", {})),
                "WRONG_PRIOR_SCOPE")
        evidence = dict(part, keys=sorted(contracts))
    frozen = study.freeze(s, book, evidence, days, payload) if len(days) > 1 else {}
    return dict(part, variant=study.CYCLE, preopen_sha256=digest, frozen=frozen)


async def build(db, s, book, reader, clock):
    today = date.fromisoformat(s.day)
    sessions = trading_days_in_range((today - timedelta(days=14)).isoformat(), s.day)
    require(len(sessions) >= 2 and sessions[-1] == s.day and is_trading_day(s.day), "ANCHOR_INCOMPLETE")
    previous, source = await _previous(db, s, book["expiry"], sessions[:-1], reader)
    days = sessions[sessions.index(previous) + 1:]
    reference = await _reference(db, s, sessions[-2], reader, clock)
    terms = _select(s, book, reference["price_paise"])
    part = dict(previous_expiry=previous, keys=[t["contract_key"] for t in terms], published_ms=clock(),
                source="daily-cycle", version=study.DAILY_CYCLE_VERSION)
    validated = await manifest._cycle(db, s, book, part)
    contracts, counts = {}, {}
    if len(days) > 1:
        acquire = daily_history.available if future_windows.enabled() else daily_history.history
        contracts, counts = await acquire(db, s, book, days, terms, reader, clock)
    validated.update(published_ms=clock(), reference=reference, previous_source=source, acquisition=counts)
    return await asyncio.to_thread(_freeze, s, book, validated, days, contracts)
