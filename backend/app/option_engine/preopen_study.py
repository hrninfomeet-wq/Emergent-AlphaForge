"""Optional prior-day S2 and fixed-cash S6 studies. No changes to the strict clock."""

from __future__ import annotations

import re
from datetime import date, timedelta
from fractions import Fraction

from app.nse_calendar import trading_days_in_range
from app.session_spec import OPTIONS, session_spec

from .config import OPEN, Session
from .terms import paise, require, stamp

CYCLE = "preopen_cycle_v1"
DAILY_CYCLE_VERSION = "daily-cycle-v1"
CASH = "fixed_cash_v1"
DAILY_CASH = "daily_cash_v1"
CASH_VARIANTS = (CASH, DAILY_CASH)
VARIANTS = {"S2": CYCLE, "S6": CASH}
MAX_HISTORY_BYTES = 2_500_000


def valid_variant(name, value, symbol):
    if name == "S6":
        return (value == CASH and symbol == "SENSEX") or (
            value == DAILY_CASH and symbol in ("NIFTY", "SENSEX")
        )
    return name == "S2" and value == CYCLE


def fixed_keys(s, part):
    keys = part.get("keys")
    require(
        valid_variant("S6", part.get("variant"), s.symbol)
        and isinstance(keys, list) and len(keys) == 5
        and all(isinstance(k, str) and re.fullmatch(r"NSE_EQ\|IN[A-Z0-9]{9}[0-9]", k) for k in keys)
        and len(set(keys)) == 5,
        "INVALID_FIXED_CASH",
    )
    return keys


async def membership(db, s, part):
    """The operator checks actions and cross-listing. Verify ISINs against the last session."""
    keys = fixed_keys(s, part)
    day = date.fromisoformat(s.day)
    days = trading_days_in_range((day - timedelta(days=14)).isoformat(), (day - timedelta(days=1)).isoformat())
    require(days and part.get("membership_id") == f"{days[-1]}:{s.symbol}", "WRONG_MEMBERSHIP_DAY")
    prior = Session(s.symbol, days[-1])
    row = await db.shadow_index_membership.find_one({"_id": part["membership_id"]})
    require(
        row and row.get("symbol") == s.symbol and row.get("session_date") == prior.day
        and isinstance(row.get("keys"), list) and len(row["keys"]) == 30
        and all(isinstance(k, str) for k in row["keys"]) and len(set(row["keys"])) == 30
        and all("BSE_EQ|" + key.split("|")[1] in row["keys"] for key in keys)
        and prior.at(0) <= stamp(row.get("observed_ms")) < prior.at(1440)
        and prior.at(930) <= stamp(part.get("actions_checked_ms")) <= stamp(part["published_ms"])
        and stamp(row["observed_ms"]) <= stamp(part["published_ms"]),
        "UNVERIFIED_FIXED_CASH",
    )
    return dict(part, membership_observed_ms=stamp(row["observed_ms"]))


def _summarize(session, expiry, data, published):
    """Keep exactly the fields prior-session AVWAP and first-bounce evaluation consume."""
    spec = session_spec(session.day, OPTIONS, index_expiry=expiry)
    rows = data.get("minutes") if isinstance(data, dict) else None
    require(
        spec.open_min == OPEN and spec.expected_candles == spec.close_min - OPEN
        and spec.expected_candles % 5 == 0 and isinstance(rows, list) and len(rows) == spec.expected_candles,
        "INCOMPLETE_PRIOR_SESSION",
    )
    received = stamp(data.get("downloaded_ms"))
    require(session.at(spec.close_min) <= received <= published, "INVALID_HISTORY_CLOCK")
    groups = []
    traded = 0
    for index, row in enumerate(rows):
        require(
            isinstance(row, list) and len(row) == 6 and all(type(n) is int for n in row)
            and row[0] == session.at(OPEN + index),
            "WRONG_PRIOR_MINUTE",
        )
        _, o, h, low, c, v = row
        require(0 < low <= min(o, c) <= max(o, c) <= h < 10**12 and 0 <= v < 10**12, "BAD_PRIOR_BAR")
        if index % 5 == 0:
            floor = last = volume = numerator = 0
        # Zero is an explicit no-trade minute. Its quoted OHLC cannot create a bounce.
        if v:
            floor = min(floor, low) if volume else low
            last = c
            volume += v
            numerator += (h + low + c) * v
            traded += 1
        if index % 5 == 4:
            require(numerator < 2**63, "BAD_PRIOR_BAR")
            groups.append([floor, last, volume, numerator] if volume else None)
    require(traded, "EMPTY_PRIOR_SESSION")
    return dict(downloaded_ms=received, traded_minutes=traded, groups=groups)


def freeze(s, book, cycle, days, payload):
    """Validate every source minute once. The digest binds the original dated input file."""
    require(
        isinstance(payload, dict) and len(days) >= 2
        and (payload.get("schema"), payload.get("symbol"), payload.get("session"), payload.get("expiry"),
             payload.get("previous_expiry")) == (CYCLE, s.symbol, s.day, book["expiry"], cycle["previous_expiry"])
        and isinstance(payload.get("contracts"), dict) and set(payload["contracts"]) == set(cycle["keys"]),
        "WRONG_PRIOR_SCOPE",
    )
    listed = {t["contract_key"]: t for t in book["terms"]}
    history = {day: {} for day in days[:-1]}
    for key, item in payload["contracts"].items():
        term = listed[key]
        require(
            isinstance(item, dict) and item.get("side") == term["side"]
            and type(item.get("strike_paise")) is int and item["strike_paise"] == paise(term["strike"])
            and key == term["instrument_key"] + "|" + book["expiry"]
            and isinstance(item.get("days"), dict) and set(item["days"]) == set(history),
            "WRONG_PRIOR_CONTRACT",
        )
        for day in history:
            history[day][key] = _summarize(
                Session(s.symbol, day), book["expiry"], item["days"][day], stamp(cycle["published_ms"])
            )
    return history


def prior_bars(cut, day, info, *, key=None):
    """Rebuild exact VWAP ratios. A whole empty interval breaks crossing continuity."""
    session = Session(cut.s.symbol, day)
    spec = session_spec(day, OPTIONS, index_expiry=cut.expiry)
    cycle = cut.frame["cycle"]
    published = stamp(cycle["provenance"]["published_ms"])
    reserve = cycle.get("reserve", {})
    received = stamp(cycle["provenance"]["received_ms"])
    known = stamp(cycle["known_ms"])
    if key in reserve.get("keys", ()):
        require(key not in cycle["provenance"]["keys"] and 0 < published <= received <= known
                <= stamp(reserve["known_ms"]) < cut.s.at(OPEN), "INVALID_FROZEN_HISTORY")
        published = received = known = stamp(reserve["known_ms"])
    require(
        cut.local and cycle.get("variant") == CYCLE and day < cut.s.day
        and session.at(spec.close_min) <= stamp(info["downloaded_ms"]) <= published
        <= received <= known <= cut.s.at(OPEN)
        and len(info["groups"]) * 5 == spec.expected_candles,
        "INVALID_FROZEN_HISTORY",
    )
    result = []
    volume = numerator = 0
    for group in info["groups"]:
        if group is None:
            result.append(None)
            continue
        low, last, weight, delta = group
        require(all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in group)
                and low <= last, "INVALID_FROZEN_HISTORY")
        volume += weight
        numerator += delta
        result.append(dict(low=low, close=last, weight=volume, numerator=numerator, vwap=Fraction(numerator, 3*volume)))
    require(volume, "EMPTY_PRIOR_SESSION")
    return result
