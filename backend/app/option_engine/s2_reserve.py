"""Supplement a pinned S2 study with bounded prior history, never live subscriptions.

The original manifest remains immutable. One pre-open pass, existing provider budget,
no retries per token. The optional cache expires after this session's close.
"""
import asyncio
from collections import Counter

from app.nse_calendar import trading_days_in_range

from . import daily_cycle, daily_history, future_windows, market, preopen_study as study
from .config import OPEN, daily_enabled
from .strategies.directional import _fingerprint, _identity, strike_grid
from .terms import MissingEvidence, paise, require, stamp

VERSION = "s2-preopen-reserve-v1"
MAX_EXTRA = 16


def select(s, book, price, primary):
    """Choose up to six steps each side of prior ATM, nearest missing legs first."""
    core = daily_cycle._select(s, book, price)
    require({t["contract_key"] for t in core} == set(primary), "CUSTOM_CYCLE_SELECTION")
    atm = min((t["strike_paise"] for t in core), key=lambda k: (abs(k-price), k))
    step, lower, upper = strike_grid(sorted({paise(t["strike"]) for t in book["terms"]}))
    extra = []
    for t in book["terms"]:
        k = paise(t["strike"])
        if t["contract_key"] in primary or abs(k-atm) > 6*step or not lower <= k <= upper:
            continue
        require(k == t["strike_paise"], "WRONG_PRIOR_CONTRACT")
        _identity(s, t, book["expiry"])
        extra.append(t)
    require(len(extra) <= MAX_EXTRA and len({t["contract_key"] for t in extra}) == len(extra),
            "AMBIGUOUS_TERM")
    return sorted(extra, key=lambda t: (abs(t["strike_paise"]-atm), t["strike_paise"], t["side"]))


def _id(s, cycle):
    return f"{VERSION}:{s.symbol}:{s.day}:{cycle['preopen_sha256']}"


async def prepare(db, s, book, cycle, reader, clock, deadline):
    require(daily_enabled() and future_windows.enabled() and 0 < stamp(cycle["known_ms"]) <= clock()
            < deadline <= s.at(OPEN), "PREP_CUTOFF")
    table = db[market.BOOKS]
    key = _id(s, cycle)
    pinned = await table.find_one({"_id": key}, {"status": 1})
    if pinned:
        return pinned["status"]
    days = trading_days_in_range(cycle["anchor"], s.day)
    require(1 < len(days) <= 9 and days[-1] == s.day, "ANCHOR_INCOMPLETE")
    ref = cycle.get("reference") or await daily_cycle._reference(db, s, days[-2], reader, clock)
    require(ref["day"] == days[-2] and 0 < stamp(ref["received_ms"]) <= clock(), "INVALID_HISTORY_CLOCK")
    terms = select(s, book, ref["price_paise"], cycle["keys"])
    rows = {day: {} for day in days[:-1]}
    gaps = Counter()
    for term in terms:
        if clock() + 1000 >= deadline:
            gaps["PREP_CUTOFF"] += 1
            break
        try:
            contracts, _ = await daily_history.history(db, s, book, days, [term], reader, clock)
            token = term["contract_key"]
            frozen = study.freeze(s, book, dict(cycle, keys=[token], published_ms=clock()), days, dict(
                schema=study.CYCLE, symbol=s.symbol, session=s.day, expiry=book["expiry"],
                previous_expiry=cycle["previous_expiry"], contracts=contracts))
            for day in rows:
                rows[day][token] = frozen[day][token]
        except MissingEvidence as exc:
            gaps[str(exc)] += 1
            if str(exc) not in daily_history.LEG_GAPS:
                break
    now = stamp(clock())
    require(daily_enabled() and future_windows.enabled() and stamp(cycle["known_ms"]) <= now
            < deadline <= s.at(OPEN), "PREP_CUTOFF")
    usable = len(rows[days[0]])
    status = dict(selected=len(terms), usable=usable, gaps=dict(gaps))
    if usable + sum(gaps.values()) < len(terms):
        status["deferred"] = len(terms) - usable - sum(gaps.values())
    payload = dict(history=rows, price_paise=ref["price_paise"], known_ms=now, expiry=book["expiry"])
    await table.insert_one({"_id": key, "payload": payload, "digest": _fingerprint(payload),
                            "status": status, market.PRUNE_FIELD: market.discard_after(s, s.day)})
    return status


async def extend(cut, cycle, result):
    """Use only the matching pre-open receipt. Never alter the original core clocks."""
    if not future_windows.enabled() or not result["history"]:
        return result
    row = await asyncio.wait_for(cut.db[market.BOOKS].find_one({"_id": _id(cut.s, cycle)}), 0.3)
    if not row:
        return result
    data = row["payload"]
    end = stamp(data["known_ms"])
    require(_fingerprint(data) == row["digest"] and data["expiry"] == cut.expiry
            and stamp(cycle["known_ms"]) <= end < cut.s.at(OPEN), "INVALID_FROZEN_HISTORY")
    book = dict(terms=cut.terms, expiry=cut.expiry, listed_wings_v1=cut.listed_wings)
    allowed = {t["contract_key"] for t in select(cut.s, book, data["price_paise"], cycle["keys"])}
    source, reserve = result["history"], data["history"]
    require(source.keys() == reserve.keys(), "ANCHOR_INCOMPLETE")
    keys = set(next(iter(reserve.values())))
    require(keys <= allowed and all(set(series) == keys for series in reserve.values()), "ANCHOR_INCOMPLETE")
    if not keys:
        return result
    return dict(result, history={d: {**source[d], **reserve[d]} for d in source},
                reserve=dict(keys=sorted(keys), known_ms=end, digest=row["digest"], version=VERSION))
