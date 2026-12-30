"""Anchored S3 research. Only the last block may be partially complete."""

from .. import market_regime
from ..config import GRACE_MS, SIDES
from ..terms import require
from . import s3_compression as base, s3_morning

VERSION = "s3-early-v1"
FAMILY = "controlled_pullback_early"


def aligned(minute):
    """Original five-minute endpoint. This is a schedule, never a data cutoff."""
    return minute + (-minute % 5)


def pattern(s, minute, spot, clock):
    """Use 20 fixed minutes followed by 1–5 completed resumption minutes."""
    require(s.regular and base.FIRST <= minute <= base.LAST
            and clock == s.at(minute)+GRACE_MS, "INVALID_PULLBACK_CUT")
    end = aligned(minute)
    width = minute - (end-5)
    s3_morning._window(s, minute, spot, s.index_key, 20+width)
    require(all(r.get("symbol", s.symbol) == s.symbol and r.get("session", s.day) == s.day
                for r in spot), "INVALID_SPOT_INPUT")
    origin = end-10
    trend = market_regime.classify(s, spot[:15], origin, s.at(origin)+GRACE_MS)
    require(trend["structure"] != "UNKNOWN", trend["reason"])
    if trend["structure"] != "HELD_BREAK":
        return None
    up = trend["break_direction"] == "UP"
    sign = 1 if up else -1
    level = trend["reference_high_paise" if up else "reference_low_paise"]
    if any(sign * (r["close"]-level) < 0 for r in spot[15:]):
        return None
    pullback = spot[15:20]
    if sign * (pullback[-1]["close"]-spot[14]["close"]) >= 0:
        return None
    edge = max(r["high"] for r in pullback) if up else min(r["low"] for r in pullback)
    if sign * (spot[-1]["close"]-edge) <= 0:
        return None
    context = market_regime.classify(s, spot[-15:], minute, clock)
    require(context["structure"] != "UNKNOWN", context["reason"])
    return dict(version=VERSION, family=FAMILY, aligned_minute=end, resumption_minutes=width,
                side="CE" if up else "PE", level_paise=level, pullback_edge_paise=edge,
                trend=trend, context=context)


def confirm(s, minute, setup, pair, series):
    """Pin with base.pin(s, aligned(minute), spot[9], ...) before calling.

    Both legs require 15 traded bars ending now. Earlier pre-pin bars only test
    completeness. Compare each premium to the same start of the resumption block.
    """
    end = aligned(minute)
    width = minute - (end-5)
    side = setup["side"]
    require(s.regular and base.FIRST <= minute <= base.LAST and side in SIDES
            and setup["version"] == VERSION and setup["family"] == FAMILY
            and setup["aligned_minute"] == end and setup["resumption_minutes"] == width,
            "WRONG_SETUP")
    for ctx, at in ((setup["trend"], end-10), (setup["context"], minute)):
        require(ctx["version"] == market_regime.VERSION and ctx["symbol"] == s.symbol
                and ctx["session"] == s.day and ctx["end_ms"] == s.at(at)
                and ctx["as_of_ms"] == s.at(at)+GRACE_MS, "WRONG_SETUP")
    require(setup["trend"]["structure"] == "HELD_BREAK"
            and setup["trend"]["break_direction"] == ("UP" if side == "CE" else "DOWN"),
            "WRONG_SETUP")
    require(set(pair) == set(SIDES) and pair["CE"]["strike_paise"] == pair["PE"]["strike_paise"]
            and pair["CE"]["lot_size"] == pair["PE"]["lot_size"], "INVALID_PAIR")
    for name, term in pair.items():
        token, key = term["instrument_key"], term["contract_key"]
        require(term["side"] == name and key == token+"|"+s.day
                and token.startswith(s.study.segment+"|"), "INVALID_PAIR")
        s3_morning._window(s, minute, series.get(key, []), key, 15, tick=term["tick_paise"])
    opposite = series[pair["PE" if side == "CE" else "CE"]["contract_key"]]
    require(opposite[-1]["close"] < opposite[-1-width]["close"], "NO_OPPOSITE_WEAKNESS")
    key, tick = pair[side]["contract_key"], pair[side]["tick_paise"]
    bars = series[key][-width:]
    close = bars[-1]["close"]
    turnover = sum((r["high"]+r["low"]+r["close"])*r["volume"] for r in bars)
    require(close > bars[0]["open"] and 3*close*sum(r["volume"] for r in bars) > turnover,
            "NO_PREMIUM_STRENGTH")
    floor = ((4*close+5*tick-1)//(5*tick))*tick
    return dict(setup, contract_key=key, floor_paise=floor)
