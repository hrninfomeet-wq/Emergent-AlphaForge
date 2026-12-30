"""Morning expiry impulse study. Pure setup tests and an isolated read-only adapter.

The two directions after a pullback are separate research hypotheses. A historical
setup is never routed through the live book gate or reported as an executable fill.
"""

from ..config import GRACE_MS, OPEN, SIDES
from ..terms import require, stamp
from . import expiry

FIRST = OPEN + 30
LAST = 11 * 60
HORIZON = 15
RESUME = "resumption"
REVERSE = "reversal"
VARIANTS = (RESUME, REVERSE)


def _window(s, minute, rows, key, count, *, tick=None):
    require(len(rows) == count, "MISSING_BARS")
    for i, r in enumerate(rows, minute - count + 1):
        end = s.at(i)
        require(r.get("key") == key and r.get("final") is True and stamp(r.get("end_ms")) == end
                and end <= stamp(r.get("received_ms")) <= end + GRACE_MS, "INVALID_RECEIPT")
        o, h, low, c = (r.get(k) for k in ("open", "high", "low", "close"))
        require(expiry._positive(o, h, low, c) and low <= min(o, c) <= max(o, c) <= h, "INVALID_OHLC")
        if tick is not None:
            require(expiry._positive(tick, r.get("volume")) and all(v % tick == 0 for v in (o, h, low, c)),
                    "INVALID_TRADED_BAR")


def pattern(s, minute, spot):
    """Consume exactly 30 closed minutes. Use signed prices to mirror CE and PE decisions."""
    require(s.regular and FIRST <= minute <= LAST and minute % 5 == 0, "WINDOW_BLOCKED")
    _window(s, minute, spot, s.index_key, 30)
    impulse, pullback = spot[:20], spot[20:25]
    start, last = impulse[0]["open"], impulse[-1]["close"]
    move = abs(last - start)
    span = max(r["high"] for r in impulse) - min(r["low"] for r in impulse)
    if move * 10_000 < start * 15 or move * 2 < span:
        return None
    sign = 1 if last > start else -1
    if any(sign * (block[-1]["close"] - block[0]["open"]) <= 0
           for block in (impulse[:10], impulse[10:])):
        return None
    anchor = pullback[-1]["close"]
    retrace = sign * (last - anchor)
    if retrace <= 0:
        return None
    variant = RESUME if 2 * retrace < move else REVERSE
    direction = sign if variant == RESUME else -sign
    extreme = max(r["high"] for r in pullback) if direction > 0 else min(r["low"] for r in pullback)
    if direction * (spot[-1]["close"] - extreme) <= 0:
        return None
    return dict(variant=variant, side="CE" if direction > 0 else "PE", anchor_paise=anchor)


def contract(s, minute, setup, terms, known):
    """Require the prior ATM itself. An unobserved leg is never replaced with a covered one."""
    master = dict(terms=terms, master_ms=known, universe_complete=True)
    _, ladder = expiry._master(s, master, s.at(minute - 5))
    anchor = setup["anchor_paise"]
    strikes = {strike for _, strike in ladder}
    require(min(strikes) <= anchor <= max(strikes), "OUTSIDE_LADDER")
    k = min(strikes, key=lambda strike: (abs(strike - anchor), strike))
    term = ladder.get((setup["side"], k))
    require(term, "MISSING_ATM")
    return term


def premium(s, minute, term, bars):
    """Last five spot-confirmation minutes on one exact option, VWAP using typical prices."""
    tick, key = term["tick_paise"], term["contract_key"]
    require(key == term["instrument_key"] + "|" + s.day
            and term["instrument_key"].startswith(s.study.segment + "|"), "WRONG_CONTRACT")
    _window(s, minute, bars, key, 5, tick=tick)
    close = bars[-1]["close"]
    turnover = sum((r["high"] + r["low"] + r["close"]) * r["volume"] for r in bars)
    require(close > bars[0]["open"] and 3 * close * sum(r["volume"] for r in bars) > turnover,
            "NO_PREMIUM_STRENGTH")
    return ((4 * close + 5 * tick - 1) // (5 * tick)) * tick


def confirm_pair(s, minute, setup, pair, series):
    """Shared midday check on 15 traded minutes of both pinned legs."""
    side = setup["side"]
    require(side in SIDES, "INVALID_PAIR")
    require(set(pair) == set(SIDES) and pair["CE"]["strike_paise"] == pair["PE"]["strike_paise"]
            and pair["CE"]["lot_size"] == pair["PE"]["lot_size"], "INVALID_PAIR")
    for name, term in pair.items():
        token, key = term["instrument_key"], term["contract_key"]
        require(term["side"] == name and key == token+"|"+s.day
                and token.startswith(s.study.segment+"|"), "INVALID_PAIR")
        _window(s, minute, series.get(key, []), key, 15, tick=term["tick_paise"])
    opposite = series[pair["PE" if side == "CE" else "CE"]["contract_key"]]
    require(opposite[-1]["close"] < opposite[9]["close"], "NO_OPPOSITE_WEAKNESS")
    chosen = pair[side]
    key = chosen["contract_key"]
    floor = premium(s, minute, chosen, series[key][-5:])
    return dict(setup, contract_key=key, floor_paise=floor)


def gate(term, floor, book, cut):
    expiry._book(term, book, cut)
    require(0 < floor < book["bid_paise"], "BELOW_STOP")


async def observe(cut, seen):
    """Observation only. No subscriptions or historical fills. One setup per branch per session."""
    from .. import expiry_data
    from ..market_inputs import MinuteSeries

    s, m = cut.s, cut.minute
    require(cut.expiry == s.day and s.regular, "NOT_EXPIRY_DAY")
    require(FIRST <= m <= LAST and m % 5 == 0 and cut.now == s.at(m) + GRACE_MS, "WINDOW_BLOCKED")
    series = await MinuteSeries.read(cut, [s.index_key], start=m - 30)
    setup = pattern(s, m, series.complete().get(s.index_key, []))
    if not setup or (s.symbol, s.day, setup["variant"]) in seen:
        return None
    term = contract(s, m, setup, cut.terms, cut.master_ms)
    key = term["contract_key"]
    rows = (await cut.option_bars([key], start=m - 5)).get(key, [])
    floor = premium(s, m, term, rows)
    ticks = await expiry_data._ticks(cut, {term["instrument_key"]}, cut.now)
    book = expiry_data._books([dict(term, expiry=s.day)], ticks).get(key)
    gate(term, floor, book, cut.now)
    seen.add((s.symbol, s.day, setup["variant"]))
    return dict(**setup, minute=m, contract_key=key, floor_paise=floor,
                ask_paise=book["ask_paise"], horizon_minutes=HORIZON, observation_only=True)
