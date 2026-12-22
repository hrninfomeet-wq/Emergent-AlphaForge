"""Match the dated series first. A weekly flag, weekday or closest strike is never an expiry."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from app.chain_snapshot import CHAIN_SOURCE
from app.dte import compute_dte
from app.instruments import contract_identity_key
from app.nse_calendar import is_trading_day
from app.option_flow import nearest_upcoming_expiry

from .config import DISCOVERY, DISCOVERY_END, MAX_PER_SIDE, MINUTE, SIDES, Session


class MissingEvidence(ValueError):
    """Stable, user-visible reason for an observation that could not be admitted."""


def require(ok, reason):
    if not ok:
        raise MissingEvidence(reason)


def stamp(value) -> int:
    if isinstance(value, datetime):
        # BSON datetimes read by PyMongo are naive UTC by default.
        return int((value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp() * 1000)
    # BSON epoch milliseconds decode to bson.int64.Int64 (an int subclass).
    return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def paise(value) -> int:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return 0
    try:
        p = Decimal(str(value)) * 100
        if p.is_finite() and 0 < p < 10**12 and p == p.to_integral_value():
            return int(p)
    except InvalidOperation:
        pass
    return 0


def front(session: Session, rows: list[dict], cutoff: int) -> tuple[str, int]:
    """Resolve the nearest listed date before price, weekly tag or leg eligibility.

    A bad or partial front series blocks the study. Never skip it to find a better pair.
    """
    dates = set()
    for row in rows:
        if row.get("underlying") != session.symbol or stamp(row.get("first_seen_at")) > cutoff:
            continue
        expiry = row.get("expiry_date")
        try:
            require(date.fromisoformat(expiry).isoformat() == expiry, "INVALID_EXPIRY")
        except (TypeError, ValueError) as exc:
            raise MissingEvidence("INVALID_EXPIRY") from exc
        dates.add(expiry)
    expiry = nearest_upcoming_expiry(session.day, sorted(dates))
    require(expiry, "NO_CURRENT_MASTER")
    require(is_trading_day(expiry), "INVALID_EXPIRY_SESSION")
    dte = compute_dte(session.day, [expiry])
    require(dte is not None and (dte == 0) == (expiry == session.day), "INVALID_DTE")
    return expiry, dte


def contract(session: Session, row: dict, cutoff: int, expiry: str, dte: int) -> dict:
    require(row.get("expiry_date") == expiry, "NOT_CURRENT_EXPIRY")
    key = row.get("instrument_key")
    require(isinstance(key, str) and key.startswith(session.study.segment + "|")
            and len(key) <= 100 and key.split("|", 1)[1].isascii()
            and key.split("|", 1)[1].isdigit(), "INVALID_OPTION_KEY")
    cid = contract_identity_key(key, expiry)
    require(row.get("contract_key", cid) == cid
            and row.get("underlying") == session.symbol and row.get("underlying_key") == session.index_key
            and row.get("side") in SIDES and paise(row.get("strike"))
            and isinstance(row.get("lot_size"), int) and not isinstance(row["lot_size"], bool)
            and row["lot_size"] > 0, "INVALID_CONTRACT")
    first = stamp(row.get("first_seen_at"))
    master = stamp(row.get("master_snapshot_at"))
    require(row.get("source") == "current_option_contract" and 0 < first <= master <= cutoff,
            "MASTER_UNAVAILABLE_AT_DISCOVERY")
    return dict(instrument_key=key, contract_key=cid, expiry=expiry, dte=dte, side=row["side"],
                strike=row["strike"], lot_size=row["lot_size"], first_seen_ms=first,
                master_ms=master)


def freeze(session: Session, chain: dict, rows: list[dict]) -> dict:
    """Freeze before the 09:19 reference minute. Reject ambiguous in-strip identities."""
    require(session.regular, "NOT_REGULAR_SESSION")
    require(chain, "DISCOVERY_MISSING")
    require(chain.get("expiry_date") == chain.get("requested_expiry_date"), "NOT_CURRENT_EXPIRY")
    require(chain.get("source") == CHAIN_SOURCE, "UNKNOWN_CHAIN_SOURCE")
    require(chain.get("instrument") == session.symbol and chain.get("underlying_key") == session.index_key
            and chain.get("session_date") == session.day, "WRONG_CHAIN")
    captured, received = stamp(chain.get("captured_at_ms")), stamp(chain.get("received_at_ms"))
    require(session.at(DISCOVERY) <= captured <= received <= session.at(0) + DISCOVERY_END
            and received - captured <= 10_000 and stamp(chain.get("ts")) == captured // MINUTE * MINUTE,
            "LATE_DISCOVERY")
    expiry, dte = front(session, rows, captured)
    require(chain.get("expiry_date") == expiry, "NOT_CURRENT_EXPIRY")
    by_key, by_leg = {}, {}
    for row in rows:
        if row.get("underlying") != session.symbol or row.get("expiry_date") != expiry:
            continue
        if stamp(row.get("first_seen_at")) > captured:
            continue
        by_key.setdefault(row.get("instrument_key"), []).append(row)
        by_leg.setdefault((row.get("side"), paise(row.get("strike"))), []).append(row)
    require(by_key, "NO_CURRENT_MASTER")
    strikes = chain.get("strikes")
    require(isinstance(strikes, list) and len(strikes) == chain.get("strike_count"), "INCOMPLETE_CHAIN")
    lower, upper = session.study.discovery_band
    selected, counts, keys = [], {}, set()
    for side in SIDES:
        candidates = []
        for pair in strikes:
            leg = pair.get(side.lower()) or {}
            ltp = paise(leg.get("ltp"))
            if not lower <= ltp <= upper:
                continue
            strike, key = paise(pair.get("strike")), leg.get("instrument_key")
            matches = by_key.get(key, [])
            require(len(matches) == len(by_leg.get((side, strike), [])) == 1 and key not in keys,
                    "MISSING_OR_AMBIGUOUS_CONTRACT")
            term = contract(session, matches[0], captured, expiry, dte)
            require(term["side"] == side and paise(term["strike"]) == strike, "CHAIN_IDENTITY_MISMATCH")
            keys.add(key)
            candidates.append({**term, "discovery_paise": ltp})
        require(candidates, f"EMPTY_{side}_STRIP")
        counts[side] = len(candidates)
        candidates.sort(key=lambda t: (abs(t["discovery_paise"] - session.study.midpoint),
                                       t["strike"], t["instrument_key"]))
        selected.extend(candidates[:MAX_PER_SIDE])
    return dict(contracts=selected, expiry=expiry, dte=dte, candidates=counts,
                captured_ms=captured, received_ms=received,
                source=chain.get("source"), strike_count=len(strikes))
