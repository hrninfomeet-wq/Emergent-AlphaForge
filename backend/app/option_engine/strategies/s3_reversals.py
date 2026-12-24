"""Two frozen, expiry-only S3 hypotheses. Observation only, no live router."""
from .. import market_regime
from ..config import GRACE_MS, SIDES
from ..terms import require
from . import s3_compression as base, s3_morning

FAILED = "failed_breakout"
SWEEP = "wick_sweep"
FAMILIES = (FAILED, SWEEP)
VERSION = "s3-reversals-v1"


def pattern(s, minute, spot, clock):
    """Exactly 15 closed minutes. The sweep proxy is not an order-flow observation."""
    require(s.regular and base.FIRST <= minute <= base.LAST and minute % 5 == 0
            and clock == s.at(minute)+GRACE_MS, "INVALID_REVERSAL_CUT")
    s3_morning._window(s, minute, spot, s.index_key, 15)
    context = market_regime.classify(s, spot, minute, clock)
    structure = context["structure"]
    require(structure != "UNKNOWN", context["reason"])
    high, low = context["reference_high_paise"], context["reference_low_paise"]
    if structure == "FAILED_BREAK":
        family = FAILED
        up = context["break_direction"] == "UP"
    elif structure == "INSIDE_RANGE":
        last = spot[-5:]
        if not all(low <= row["open"] <= high for row in last):
            return None
        up = any(row["high"] > high for row in last)
        down = any(row["low"] < low for row in last)
        if up == down:
            return None
        family = SWEEP
    else:
        return None
    return dict(version=VERSION, family=family, side="PE" if up else "CE",
                level_paise=high if up else low, context=context)


def confirm(s, minute, setup, pair, series):
    """Keep the original premium, volume, identity and structural floor requirements."""
    side = setup["side"]
    ctx = setup["context"]
    require(side in SIDES and setup["family"] in FAMILIES and setup["version"] == VERSION
            and ctx["version"] == market_regime.VERSION and ctx["symbol"] == s.symbol
            and ctx["session"] == s.day and ctx["end_ms"] == s.at(minute)
            and ctx["as_of_ms"] == s.at(minute)+GRACE_MS, "WRONG_SETUP")
    require(set(pair) == set(SIDES) and pair["CE"]["strike_paise"] == pair["PE"]["strike_paise"]
            and pair["CE"]["lot_size"] == pair["PE"]["lot_size"], "INVALID_PAIR")
    for name, term in pair.items():
        token, key = term["instrument_key"], term["contract_key"]
        require(term["side"] == name and key == token+"|"+s.day
                and token.startswith(s.study.segment+"|"), "INVALID_PAIR")
        s3_morning._window(s, minute, series.get(key, []), key, 15, tick=term["tick_paise"])
    opposite = series[pair["PE" if side == "CE" else "CE"]["contract_key"]]
    require(opposite[-1]["close"] < opposite[9]["close"], "NO_OPPOSITE_WEAKNESS")
    chosen = pair[side]
    key = chosen["contract_key"]
    floor = s3_morning.premium(s, minute, chosen, series[key][-5:])
    return dict(setup, contract_key=key, floor_paise=floor)


async def observe(cut, seen):
    """At most one candle setup per family per session. Both fresh books are mandatory."""
    from .. import expiry_data
    from ..market_inputs import MinuteSeries

    s, m = cut.s, cut.minute
    require(cut.expiry == s.day and s.regular, "NOT_EXPIRY_DAY")
    require(base.FIRST <= m <= base.LAST and m % 5 == 0 and cut.now == s.at(m)+GRACE_MS,
            "INVALID_REVERSAL_CUT")
    if all((s.symbol, s.day, family) in seen for family in FAMILIES):
        return None
    data = await MinuteSeries.read(cut, [s.index_key], start=m-16)
    spot = data.complete().get(s.index_key, [])
    require(len(spot) == 16, "MISSING_SPOT")
    setup = pattern(s, m, spot[1:], cut.now)
    if not setup:
        return None
    slot = (s.symbol, s.day, setup["family"])
    if slot in seen:
        return None
    pair = base.pin(s, m, spot[0], cut.terms, cut.master_ms)
    keys = [t["contract_key"] for t in pair.values()]
    candidate = confirm(s, m, setup, pair, await cut.option_bars(keys, start=m-15))
    if slot in seen:
        return None
    seen.add(slot)  # A bad book or an unavailable exit cannot select another setup.
    terms = [dict(t, expiry=s.day) for t in pair.values()]
    ticks = await expiry_data._ticks(cut, {t["instrument_key"] for t in terms}, cut.now)
    books = expiry_data._books(terms, ticks)
    base.gate(pair, books, candidate, cut.now)
    return dict(candidate, minute=m, ask_paise=books[candidate["contract_key"]]["ask_paise"],
                observation_only=True, horizon_minutes=base.HORIZON)
