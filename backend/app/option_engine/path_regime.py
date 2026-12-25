"""Rolling directional persistence. Context only, with the same as-of rules as v1."""

from statistics import median

from . import market_regime
from .config import MINUTE

VERSION = "astra-spot-path-v2"
SIZE = market_regime.WINDOW


def measure(opening, closes):
    """All prices in paise. Compare displacement with the scale of the intervening moves."""
    if len(closes) != SIZE or opening <= 0 or min(closes) <= 0:
        raise ValueError("INVALID_WINDOW")
    a, b, c = (median(closes[i:i+5]) for i in (0, 5, 10))
    changes = [now - prev for prev, now in zip([opening, *closes[:-1]], closes)]
    net = closes[-1] - opening
    distance = sum(map(abs, changes))
    noise_squared = sum(move * move for move in changes)
    direction = 0
    if net * net > noise_squared:
        if net > 0 and a < b < c and closes[-1] > b:
            direction = 1
        elif net < 0 and a > b > c and closes[-1] < b:
            direction = -1
    return direction, round(100 * abs(net) / distance, 2) if distance else 0.0


def classify(s, bars, minute, clock):
    end = s.at(minute)
    observed = market_regime._closed(s, bars, end, clock)
    context = market_regime._context(s, minute, clock, observed)
    result = dict(version=VERSION, end_ms=end, state="UNKNOWN", reason=context["reason"],
                  observation_only=True, efficiency_pct=None)
    if context["structure"] != "UNKNOWN":
        window = [observed[end - i * MINUTE][0] for i in reversed(range(SIZE))]
        direction, score = measure(window[0][0], [p[3] for p in window])
        result.update(state={-1: "TREND_DOWN", 0: "RANGE", 1: "TREND_UP"}[direction],
                      efficiency_pct=score, received_ms=context["received_ms"])
    return result
