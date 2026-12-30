"""Expiry range alternatives. Read-only observations, never a legacy S4 signal."""

from __future__ import annotations

from ..config import GRACE_MS
from ..terms import require, stamp
from . import expiry

START = 14 * 60
RANGE_END = START + 15
STOP = 14 * 60 + 50
BUDGET = 250_000  # paise for one lot
CONTINUE = "continuation"
REJECT = "rejection"


def pattern(s, minute, rows):
    """Rows are keyed by *end* minute. Only a fresh breach can arm a direction."""
    require(s.regular and RANGE_END + 2 <= minute < STOP, "WINDOW_BLOCKED")
    first = list(range(START + 1, RANGE_END + 1))
    for m in set(first + [minute - 2, minute - 1, minute]):
        bar = rows.get(m)
        require(bar and bar["key"] == s.index_key and bar["final"] is True
                and bar["end_ms"] == s.at(m)
                and s.at(m) <= stamp(bar["received_ms"]) <= s.at(m) + GRACE_MS, "MISSING_RANGE_BAR")
        o, h, low, c = (bar[k] for k in ("open", "high", "low", "close"))
        require(expiry._positive(o, h, low, c) and low <= min(c, o) <= max(c, o) <= h, "INVALID_RANGE_BAR")
    bottom = min(rows[i]["low"] for i in first)
    top = max(rows[i]["high"] for i in first)
    require(top > bottom, "FLAT_RANGE")
    before, breach, close = (rows[i]["close"] for i in (minute - 2, minute - 1, minute))
    if not bottom <= before <= top or bottom <= breach <= top:
        return None
    up = breach > top
    if (close > breach if up else close < breach):
        rule = CONTINUE
    elif bottom <= close <= top:
        rule, up = REJECT, not up
    else:
        return None
    return dict(rule=rule, side="CE" if up else "PE", anchor=breach, top=top, bottom=bottom)


def select(s, minute, setup, terms, known):
    """No price or volume access when selecting the dated strike."""
    require(stamp(known) <= s.at(minute - 1), "LATE_MASTER")
    keys, _ = expiry._master(s, dict(terms=terms, master_ms=known, universe_complete=True), s.at(minute))
    sign = 1 if setup["side"] == "CE" else -1
    otm = [t for t in keys.values() if t["side"] == setup["side"]
           and sign * (t["strike_paise"] - setup["anchor"]) > 0]
    require(otm, "NO_OTM_TERM")
    return min(otm, key=lambda t: abs(t["strike_paise"] - setup["anchor"]))


def confirm(s, minute, term, bar, book):
    """The candle confirms premium demand. A quote must separately clear the entry gate."""
    end = s.at(minute)
    require(term["contract_key"] == term["instrument_key"] + "|" + s.day
            and term["instrument_key"].startswith(s.study.segment + "|"), "WRONG_EXPIRY")
    require(bar and bar["key"] == term["contract_key"] and bar["end_ms"] == end
            and bar["final"] is True and end <= stamp(bar["received_ms"]) <= end + GRACE_MS,
            "MISSING_PREMIUM")
    tick = term["tick_paise"]
    o, high, low, c = (bar[k] for k in ("open", "high", "low", "close"))
    require(expiry._positive(o, high, low, c, bar["volume"])
            and all(v % tick == 0 for v in (o, high, low, c))
            and low <= min(o, c) <= max(o, c) <= high, "INVALID_PREMIUM")
    require(c > o, "NO_PREMIUM_CONFIRMATION")
    expiry._book(term, book, end + GRACE_MS)
    require(book["ask_paise"] * term["lot_size"] <= BUDGET, "OVER_BUDGET")
    floor = ((c * 4 + 5 * tick - 1) // (5 * tick)) * tick
    require(0 < floor < book["bid_paise"], "BELOW_STOP")
    return floor


async def observe(cut, seen):
    """Independent MarketCut adapter using only existing bounded receipts and current quotes."""
    from .. import expiry_data
    from ..market_inputs import MinuteSeries

    s, m = cut.s, cut.minute
    require(cut.expiry == s.day and s.regular, "NOT_EXPIRY_DAY")
    require(RANGE_END + 2 <= m < STOP and cut.now == s.at(m) + GRACE_MS, "WINDOW_BLOCKED")
    series = await MinuteSeries.read(cut, [s.index_key], start=START)
    bars = {i: bar for i in range(START + 1, m + 1)
            if (bar := series.slots[s.index_key].get(s.at(i)))}
    setup = pattern(s, m, bars)
    if not setup or (s.symbol, s.day, setup["rule"]) in seen:
        return None
    term = select(s, m, setup, cut.terms, cut.master_ms)
    key = term["contract_key"]
    rows = (await cut.option_bars([key], start=m-1)).get(key, [])
    ticks = await expiry_data._ticks(cut, {term["instrument_key"]}, cut.now)
    book = expiry_data._books([dict(term, expiry=s.day)], ticks).get(key)
    floor = confirm(s, m, term, rows[0] if len(rows) == 1 else None, book)
    seen.add((s.symbol, s.day, setup["rule"]))
    return dict(**setup, contract_key=key, floor_paise=floor, minute=m,
                ask_paise=book["ask_paise"], observation_only=True)
