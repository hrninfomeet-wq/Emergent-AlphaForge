"""Build the daily fixed S6 observation basket before open. No shadow writes."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime

from .config import OPEN
from .market import NIFTY_ARCHIVE, NIFTY_LIST, SENSEX_CHECK, SENSEX_LIST
from .preopen_study import DAILY_CASH, fixed_keys
from .terms import MissingEvidence, require, stamp

DEFAULT_ISINS = {
    "HDFCBANK": "INE040A01034",
    "RELIANCE": "INE002A01018",
    "ICICIBANK": "INE090A01021",
    "INFY": "INE009A01021",
    "BHARTIARTL": "INE397D01024",
}


async def _read(request, reason):
    """Keep provider messages, response bodies and credentials out of the journal."""
    try:
        return await request
    except MissingEvidence:
        raise
    except Exception as exc:
        raise MissingEvidence(reason) from exc


def _members(s, row):
    """Recheck cached and fresh rows against the same shadow membership contract."""
    require(isinstance(row, dict), "INVALID_CASH_MEMBERSHIP")
    keys, sources, reference = row.get("keys"), row.get("sources"), row.get("provider_date")
    sensex = s.symbol == "SENSEX"
    prefix = "BSE_EQ|" if sensex else "NSE_EQ|"
    size = 30 if sensex else 50
    require(
        isinstance(keys, list) and len(keys) == size
        and all(isinstance(k, str) and k.startswith(prefix)
                and re.fullmatch(r"IN[A-Z0-9]{9}[0-9]", k[len(prefix):]) for k in keys)
        and len(set(keys)) == size,
        "INVALID_CASH_MEMBERSHIP",
    )
    require(
        isinstance(sources, list) and all(isinstance(url, str) for url in sources)
        and (len(sources) == 2 and set(sources) == {SENSEX_LIST, SENSEX_CHECK} if sensex
             else sources in ([NIFTY_ARCHIVE], [NIFTY_LIST])),
        "UNVERIFIED_MEMBERSHIP_SOURCE",
    )
    if sensex or "provider_date" in row:
        try:
            day = date.fromisoformat(reference)
        except (TypeError, ValueError) as exc:
            raise MissingEvidence("INVALID_MEMBERSHIP_DATE") from exc
        require(day.isoformat() == reference and 0 <= (date.fromisoformat(s.day) - day).days <= 45,
                "STALE_MEMBERSHIP_DATE")
    return dict(keys=sorted(keys), sources=list(sources), provider_date=reference)


async def _membership(db, s, reader, clock):
    identity = f"{s.day}:{s.symbol}"
    row = await _read(db.shadow_index_membership.find_one({"_id": identity}), "CASH_MEMBERSHIP_UNAVAILABLE")
    received = clock()
    if (isinstance(row, dict) and row.get("_id") == identity and row.get("symbol") == s.symbol
            and row.get("session_date") == s.day
            and s.at(0) <= stamp(row.get("observed_ms")) <= received):
        try:
            return dict(_members(s, row), membership_id=identity), stamp(row["observed_ms"])
        except MissingEvidence:
            pass  # An incomplete cache cannot attest membership. Try the public lists.
    row = await _read(reader.membership(s), "CASH_MEMBERSHIP_UNAVAILABLE")
    require(isinstance(row, dict) and set(row) <= {"keys", "sources", "provider_date"},
            "INVALID_CASH_MEMBERSHIP")
    return _members(s, row), clock()


def _listings(master):
    """The reader validates master freshness and unique ISINs. Reject symbol collisions too."""
    require(isinstance(master, Mapping), "CASH_MASTER_UNAVAILABLE")
    for symbol, isin in DEFAULT_ISINS.items():
        require(isin in master, "MISSING_CASH_LISTING")
        require(master[isin] == symbol, "WRONG_CASH_ISIN")
    require(sum(t in DEFAULT_ISINS for t in master.values() if isinstance(t, str)) == len(DEFAULT_ISINS),
            "AMBIGUOUS_CASH_LISTING")


def _effective_date(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"[0-9]{1,2} [A-Za-z]{3} [0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2}", value),
        "INVALID_ACTION_DATE",
    )
    try:
        return datetime.strptime(value, "%d %b %Y" if " " in value else "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise MissingEvidence("INVALID_ACTION_DATE") from exc


def _screen(payload, isin, session):
    require(isinstance(payload, dict) and payload.get("status") == "success"
            and payload.get("isin", isin) == isin and isinstance(payload.get("data"), list)
            and payload["data"], "CASH_ACTIONS_UNAVAILABLE")
    for event in payload["data"]:
        require(isinstance(event, dict) and event.get("isin", isin) == isin, "INVALID_CASH_ACTION")
        day = _effective_date(event.get("expiry_date"))
        require(day != session, "CASH_ACTION_ON_SESSION")
        details = event.get("event_details", [])
        require(isinstance(details, list), "INVALID_CASH_ACTION")
        for detail in details:
            require(isinstance(detail, dict) and isinstance(detail.get("name"), str), "INVALID_CASH_ACTION")
            label = re.sub(r"[-_\s]+", " ", detail["name"].strip().lower())
            if label.startswith(("ex ", "effective ")) and label.endswith("date"):
                require(_effective_date(detail.get("value")) == day, "CONFLICTING_ACTION_DATES")
    return len(payload["data"])


async def build(db, s, reader, clock):
    """Return validated inputs only. The caller pins receipt and session scope."""
    last = s.at(0)

    def now():
        nonlocal last
        current = stamp(clock())
        require(last <= current <= s.at(OPEN), "INVALID_CASH_CLOCK")
        last = current
        return current

    now()
    membership, observed = await _membership(db, s, reader, now)
    isins = list(DEFAULT_ISINS.values())
    venue = s.study.segment[:3]
    require(all(f"{venue}_EQ|{isin}" in membership["keys"] for isin in isins), "CASH_NOT_INDEX_MEMBER")
    keys = fixed_keys(s, dict(variant=DAILY_CASH, keys=[f"NSE_EQ|{isin}" for isin in isins]))
    for exchange in (("NSE", "BSE") if s.symbol == "SENSEX" else ("NSE",)):
        now()
        _listings(await _read(reader.equities(exchange), "CASH_MASTER_UNAVAILABLE"))
    counts = {}
    for isin in isins:
        now()
        payload = await _read(reader.actions(isin), "CASH_ACTIONS_UNAVAILABLE")
        counts[isin] = _screen(payload, isin, s.day)
    return dict(
        source="index-membership+upstox-equities-actions", version=f"{DAILY_CASH}:{s.symbol}:{s.day}",
        variant=DAILY_CASH, keys=keys, symbols=list(DEFAULT_ISINS),
        membership=membership, membership_observed_ms=observed,
        action_counts=counts, actions_checked_ms=now(), published_ms=now(),
    )
