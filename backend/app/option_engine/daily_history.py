"""Acquire completed S2 sessions for the pre-open study. Never repair the live minute tape."""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime

from app.nse_calendar import is_trading_day, trading_days_in_range
from app.session_spec import OPTIONS, session_spec

from .config import MINUTE, OPEN, SIDES, Session
from .terms import MissingEvidence, paise, require, stamp

# fromisoformat silently truncates sub-microsecond fractions. Check exact minute boundaries first.
_ISO_MINUTE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:00(?:\.0+)?(?:Z|[+-]\d\d:?\d\d)")

# Only definite absence/conflict in the individual series can be isolated.
# Service, identity, clock and authentication faults retain the daily retry path.
LEG_GAPS = frozenset({"INCOMPLETE_PRIOR_SESSION", "EMPTY_PRIOR_SESSION", "CONFLICTING_PRIOR_BAR",
                      "BAD_PRIOR_BAR", "WRONG_PRIOR_MINUTE"})


def _sessions(s, expiry, days):
    require(
        isinstance(days, list) and 2 <= len(days) <= 9 and days[-1] == s.day
        and 0 < (date.fromisoformat(s.day) - date.fromisoformat(days[0])).days <= 14
        and days == trading_days_in_range(days[0], s.day)
        and date.fromisoformat(expiry).isoformat() == expiry >= s.day and is_trading_day(expiry),
        "WRONG_PRIOR_SCOPE",
    )
    sessions = {}
    for day in days[:-1]:
        spec = session_spec(day, OPTIONS, index_expiry=expiry)
        require(
            spec.open_min == OPEN and spec.expected_candles == spec.close_min - OPEN
            and spec.expected_candles % 5 == 0,
            "INCOMPLETE_PRIOR_SESSION",
        )
        prior = Session(s.symbol, day)
        sessions[day] = range(prior.at(OPEN), prior.at(spec.close_min), MINUTE)
    return sessions


def _identity(s, book, terms):
    require(
        book.get("symbol", s.symbol) == s.symbol and book.get("session", s.day) == s.day
        and isinstance(terms, list) and 0 < len(terms) <= 10,
        "WRONG_PRIOR_SCOPE",
    )
    listed = {t["contract_key"]: t for t in book["terms"]}
    require(len(listed) == len(book["terms"]), "WRONG_PRIOR_CONTRACT")
    identities = {}
    for term in terms:
        token, key, side = term["instrument_key"], term["contract_key"], term["side"]
        strike = paise(term["strike"])
        require(
            key not in identities and listed.get(key) == term
            and token.startswith(s.study.segment + "|") and token.isascii()
            and token.split("|", 1)[1].isdigit() and key == token + "|" + book["expiry"]
            and term.get("symbol", s.symbol) == s.symbol
            and term.get("expiry", book["expiry"]) == book["expiry"]
            and side in SIDES and strike and term.get("strike_paise", strike) == strike,
            "WRONG_PRIOR_CONTRACT",
        )
        identities[key] = dict(
            instrument_key=token, contract_key=key, expiry_date=book["expiry"],
            underlying=s.symbol, side=side, strike=term["strike"],
        )
    return identities


def _minute(ts, prices, volume):
    o, h, low, c = map(paise, prices)
    require(
        0 < low <= min(o, c) <= max(o, c) <= h
        and isinstance(volume, (int, float)) and not isinstance(volume, bool)
        and 0 <= volume < 10**12 and int(volume) == volume,
        "BAD_PRIOR_BAR",
    )
    return [ts, o, h, low, c, int(volume)]


async def _read(request, timeout):
    """Only a stable reason goes to the journal, even for an authenticated provider error."""
    try:
        return await asyncio.wait_for(request, timeout)
    except MissingEvidence:
        raise
    except Exception as exc:
        raise MissingEvidence("HISTORY_READ_UNAVAILABLE") from exc


def _warehouse(rows, identities, expected, archived):
    """Keep the recorded receipt of each final candle, never its first ingestion time."""
    require(len(rows) <= len(identities) * len(expected), "WRONG_PRIOR_MINUTE")
    warehouse = {key: {} for key in identities}
    receipts = {key: {} for key in identities}
    for row in rows:
        key = row.get("contract_key")
        require(
            key in identities and all(row.get(k) == v for k, v in identities[key].items()),
            "WRONG_PRIOR_CONTRACT",
        )
        ts = row.get("ts")
        require(
            isinstance(ts, int) and ts in expected and ts not in warehouse[key]
            and isinstance(row.get("bar_end_ts"), int) and row["bar_end_ts"] == ts + MINUTE,
            "WRONG_PRIOR_MINUTE",
        )
        receipt = stamp(row.get("last_retrieved_at"))
        require(ts + MINUTE <= receipt <= archived, "INVALID_HISTORY_CLOCK")
        prices = (row.get(k) for k in ("open", "high", "low", "close"))
        warehouse[key][ts] = _minute(int(ts), prices, row.get("volume"))
        receipts[key][ts] = receipt
    return warehouse, receipts


def _provider(payload, identity, expected, known):
    """The raw V3 rows are bound to the requested token. Check any echoed identity as well."""
    require(isinstance(payload, dict) and payload.get("status") == "success", "HISTORY_PROVIDER_UNAVAILABLE")
    data = payload.get("data")
    require(isinstance(data, dict), "INVALID_HISTORY_RESPONSE")
    for obj in (payload, data):
        require(all(obj.get(k, v) == v for k, v in identity.items()), "WRONG_PRIOR_CONTRACT")
        require(obj.get("expiry", identity["expiry_date"]) == identity["expiry_date"], "WRONG_PRIOR_CONTRACT")
    candles = data.get("candles")
    require(isinstance(candles, list) and len(candles) <= len(expected), "INVALID_HISTORY_RESPONSE")
    result = {}
    for row in candles:
        require(isinstance(row, list) and len(row) == 7 and isinstance(row[0], str), "BAD_PRIOR_BAR")
        require(_ISO_MINUTE.fullmatch(row[0]), "WRONG_PRIOR_MINUTE")
        ts = int(datetime.fromisoformat(row[0]).timestamp() * 1000)
        require(ts in expected and ts not in result, "WRONG_PRIOR_MINUTE")
        bar = _minute(ts, row[1:5], row[5])
        require(ts not in known or known[ts] == bar, "CONFLICTING_PRIOR_BAR")
        result[ts] = bar
    return result


async def history(db, s, book, days, terms, reader, clock):
    """Return study.freeze's contracts and acquisition counts. One range request per affected token."""
    try:
        sessions = _sessions(s, book["expiry"], days)
        identities = _identity(s, book, terms)
        expected = {ts for minutes in sessions.values() for ts in minutes}
        deadline = s.at(OPEN)
        now = stamp(clock())
        require(sessions[days[-2]].stop <= now <= deadline, "INVALID_HISTORY_CLOCK")
        limit = len(expected) * len(identities)
        query = {
            "contract_key": {"$in": list(identities)},
            "ts": {"$gte": sessions[days[0]].start, "$lt": sessions[days[-2]].stop},
        }
        rows = await _read(db.options_1m.find(query).to_list(length=limit + 1), 10)
        archived = stamp(clock())
        require(now <= archived <= deadline, "INVALID_HISTORY_CLOCK")
        warehouse, receipts = await asyncio.to_thread(_warehouse, rows, identities, expected, archived)
        counts = dict(
            warehouse_days=0, provider_days=0, provider_calls=0, matched_minutes=0, zero_volume_minutes=0
        )
        contracts = {}
        for key, identity in identities.items():
            known = warehouse[key]
            # The legacy warehouse normalizer can coerce absent volume to zero. Confirm such days at source.
            needed = {
                day for day, slots in sessions.items() if any(t not in known or not known[t][5] for t in slots)
            }
            if needed:
                now = stamp(clock())
                require(archived <= now < deadline, "INVALID_HISTORY_CLOCK")
                response = await _read(
                    reader.history(identity["instrument_key"], days[0], days[-2]),
                    min(15, (deadline - now) / 1000),
                )
                archived = stamp(clock())
                require(now <= archived <= deadline, "INVALID_HISTORY_CLOCK")
                fetched = await asyncio.to_thread(_provider, response, identity, expected, known)
                counts["provider_calls"] += 1
                counts["matched_minutes"] += len(known.keys() & fetched.keys())
            by_day = {}
            for day, slots in sessions.items():
                if day in needed:
                    require(all(ts in fetched for ts in slots), "INCOMPLETE_PRIOR_SESSION")
                    source, downloaded = fetched, archived
                    counts["provider_days"] += 1
                else:
                    source, downloaded = known, max(receipts[key][ts] for ts in slots)
                    counts["warehouse_days"] += 1
                minutes = [source[ts] for ts in slots]
                zeros = sum(row[5] == 0 for row in minutes)
                require(zeros < len(minutes), "EMPTY_PRIOR_SESSION")
                counts["zero_volume_minutes"] += zeros
                by_day[day] = dict(minutes=minutes, downloaded_ms=downloaded)
            contracts[key] = dict(side=identity["side"], strike_paise=paise(identity["strike"]), days=by_day)
        counts["archived_ms"] = stamp(clock())
        require(archived <= counts["archived_ms"] <= deadline, "INVALID_HISTORY_CLOCK")
        return contracts, counts
    except MissingEvidence:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError) as exc:
        raise MissingEvidence("INVALID_HISTORY_RESPONSE") from exc


async def available(db, s, book, days, terms, reader, clock):
    """Preserve complete contracts only. Never join different tokens or pad missing minutes."""
    _identity(s, book, terms)
    complete, totals, missing = {}, {}, {}
    for term in terms:
        try:
            contracts, counts = await history(db, s, book, days, [term], reader, clock)
        except MissingEvidence as exc:
            if str(exc) not in LEG_GAPS:
                raise
            missing[term["contract_key"]] = str(exc)
            continue
        complete.update(contracts)
        for name, value in counts.items():
            totals[name] = value if name == "archived_ms" else totals.get(name, 0) + value
    require(complete, "INCOMPLETE_PRIOR_SESSION")
    if missing:
        totals["missing_histories"] = missing
    return complete, totals
