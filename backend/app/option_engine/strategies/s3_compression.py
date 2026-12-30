"""Read-only expiry compression research. No live router integration."""

from .. import market_regime
from ..config import GRACE_MS, SIDES
from ..terms import require
from . import expiry, s3_morning

FIRST = 11 * 60
LAST = 13 * 60 + 30
HORIZON = 10


def pin(s, minute, anchor, terms, known):
    """Select ATM from one spot receipt and the ladder known at that time."""
    require(s.regular and FIRST <= minute <= LAST and minute % 5 == 0, "WINDOW_BLOCKED")
    s3_morning._window(s, minute - 15, [anchor], s.index_key, 1)
    frame = dict(terms=terms, master_ms=known, universe_complete=True)
    _, ladder = expiry._master(s, frame, s.at(minute - 15))
    strikes = {strike for _, strike in ladder}
    close = anchor["close"]
    require(min(strikes) <= close <= max(strikes), "OUTSIDE_LADDER")
    strike = min(strikes, key=lambda k: (abs(k-close), k))
    require(all((side, strike) in ladder for side in SIDES), "MISSING_ATM")
    return {side: ladder[side, strike] for side in SIDES}


def direction(s, minute, spot):
    require(s.regular and FIRST <= minute <= LAST and minute % 5 == 0, "WINDOW_BLOCKED")
    s3_morning._window(s, minute, spot, s.index_key, 15)
    if spot[-1]["close"] > max(b["high"] for b in spot[:10]):
        return "CE"
    if spot[-1]["close"] < min(b["low"] for b in spot[:10]):
        return "PE"
    return None


def compression(s, minute, side, pair, series):
    """Use synchronous closing sums. Summing separate high prints would overstate the range."""
    require(side in SIDES and pair["CE"]["strike_paise"] == pair["PE"]["strike_paise"],
            "INVALID_PAIR")
    for leg in SIDES:
        t = pair[leg]
        key = t["contract_key"]
        require(t["side"] == leg and key == t["instrument_key"] + "|" + s.day
                and t["instrument_key"].startswith(s.study.segment + "|"), "INVALID_PAIR")
        s3_morning._window(s, minute, series.get(key, []), key, 15, tick=t["tick_paise"])
    selected = pair[side]
    a = series[selected["contract_key"]]
    b = series[pair["PE" if side == "CE" else "CE"]["contract_key"]]
    opening = a[0]["open"] + b[0]["open"]
    closes = [x["close"] + y["close"] for x, y in zip(a, b)]
    if closes[9] >= opening:
        return dict(reason="NO_COMPRESSION")
    if closes[-1] <= max(opening, *closes[:10]):
        return dict(reason="NO_EXPANSION")
    if b[-1]["close"] >= b[9]["close"]:
        return dict(reason="NO_OPPOSITE_WEAKNESS")
    floor = s3_morning.premium(s, minute, selected, a[-5:])
    return dict(reason="SETUP", floor_paise=floor, side=side, contract_key=selected["contract_key"])


def gate(pair, books, candidate, cut):
    for side, term in pair.items():
        key = term["contract_key"]
        if side == candidate["side"]:
            require(key == candidate["contract_key"], "INVALID_PAIR")
            s3_morning.gate(term, candidate["floor_paise"], books.get(key), cut)
        else:
            expiry._book(term, books.get(key), cut)


def regime_check(s, minute, side, spot, clock):
    """One frozen S3 hypothesis. Use only the data known at this specific cut."""
    require(s.regular and FIRST <= minute <= LAST and minute % 5 == 0
            and clock == s.at(minute) + GRACE_MS and side in SIDES, "INVALID_REGIME_CUT")
    context = market_regime.classify(s, spot, minute, clock)
    if context["structure"] == "UNKNOWN":
        reason = context["reason"]
    elif context["structure"] != "HELD_BREAK":
        reason = context["structure"]
    elif context["break_direction"] != ("UP" if side == "CE" else "DOWN"):
        reason = "OPPOSING_BREAK"
    elif context["activity"] != "EXPANDING":
        reason = "NO_RANGE_EXPANSION"
    else:
        reason = "ALIGNED_EXPANSION"
    return dict(context=context, eligible=reason == "ALIGNED_EXPANSION", reason=reason)


async def observe(cut, seen, *, require_regime=False):
    """Consume the first setup even if the quote check fails, like the historical study."""
    from .. import expiry_data
    from ..market_inputs import MinuteSeries

    s, m = cut.s, cut.minute
    require(cut.expiry == s.day and s.regular, "NOT_EXPIRY_DAY")
    require(FIRST <= m <= LAST and m % 5 == 0 and cut.now == s.at(m) + GRACE_MS, "WINDOW_BLOCKED")
    if (s.symbol, s.day) in seen:
        return None
    data = await MinuteSeries.read(cut, [s.index_key], start=m-16)
    spot = data.complete().get(s.index_key, [])
    require(len(spot) == 16, "MISSING_BARS")
    pair = pin(s, m, spot[0], cut.terms, cut.master_ms)
    side = direction(s, m, spot[1:])
    if side is None:
        return None
    keys = [t["contract_key"] for t in pair.values()]
    result = compression(s, m, side, pair, await cut.option_bars(keys, start=m-15))
    if result["reason"] != "SETUP":
        return None
    # Claim before the quote read. A missing book must not select a later breakout.
    if (s.symbol, s.day) in seen:
        return None
    seen.add((s.symbol, s.day))
    assessment = regime_check(s, m, side, spot, cut.now)
    if require_regime:
        require(assessment["eligible"], assessment["reason"])
    terms = [dict(t, expiry=s.day) for t in pair.values()]
    ticks = await expiry_data._ticks(cut, {t["instrument_key"] for t in terms}, cut.now)
    books = expiry_data._books(terms, ticks)
    gate(pair, books, result, cut.now)
    return dict(result, minute=m, regime=assessment, ask_paise=books[result["contract_key"]]["ask_paise"],
                horizon_minutes=HORIZON, observation_only=True)
