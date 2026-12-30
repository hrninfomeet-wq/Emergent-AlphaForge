"""One frozen DTE0 continuation hypothesis. Offline research only."""
from .. import market_regime
from ..config import GRACE_MS
from ..terms import require
from . import s3_compression as base, s3_morning

VERSION = "s3-pullback-v1"
FAMILY = "controlled_pullback"
FAMILIES = (FAMILY,)
LOOKBACK = 25


def pattern(s, minute, spot, clock):
    """Classify the initial break at its own clock, then test the two later blocks."""
    require(s.regular and base.FIRST <= minute <= base.LAST and minute % 5 == 0
            and clock == s.at(minute) + GRACE_MS, "INVALID_PULLBACK_CUT")
    s3_morning._window(s, minute, spot, s.index_key, LOOKBACK)
    require(all(row.get("symbol", s.symbol) == s.symbol and row.get("session", s.day) == s.day
                for row in spot), "INVALID_SPOT_INPUT")
    origin = minute - 10
    trend = market_regime.classify(s, spot[:15], origin, s.at(origin) + GRACE_MS)
    require(trend["structure"] != "UNKNOWN", trend["reason"])
    if trend["structure"] != "HELD_BREAK":
        return None
    up = trend["break_direction"] == "UP"
    sign = 1 if up else -1
    level = trend["reference_high_paise" if up else "reference_low_paise"]
    if any(sign * (r["close"] - level) < 0 for r in spot[15:]):
        return None
    pullback = spot[15:20]
    if sign * (pullback[-1]["close"] - spot[14]["close"]) >= 0:
        return None
    edge = max(r["high"] for r in pullback) if up else min(r["low"] for r in pullback)
    if sign * (spot[-1]["close"] - edge) <= 0:
        return None

    # This label describes the decision time. Its shape and activity are not filters.
    context = market_regime.classify(s, spot[-15:], minute, clock)
    require(context["structure"] != "UNKNOWN", context["reason"])
    return dict(version=VERSION, family=FAMILY, side="CE" if up else "PE",
                level_paise=level, pullback_edge_paise=edge, trend=trend, context=context)


def confirm(s, minute, setup, pair, series):
    """Keep the initial trend evidence distinct from the decision-time context."""
    require(setup["family"] == FAMILY and setup["version"] == VERSION, "WRONG_SETUP")
    for ctx, end in ((setup["trend"], minute - 10), (setup["context"], minute)):
        require(ctx["version"] == market_regime.VERSION and ctx["symbol"] == s.symbol
                and ctx["session"] == s.day and ctx["end_ms"] == s.at(end)
                and ctx["as_of_ms"] == s.at(end) + GRACE_MS, "WRONG_SETUP")
    require(setup["trend"]["structure"] == "HELD_BREAK"
            and setup["trend"]["break_direction"] == ("UP" if setup["side"] == "CE" else "DOWN"),
            "WRONG_SETUP")
    return s3_morning.confirm_pair(s, minute, setup, pair, series)
