"""Decision-time chart references only. A signal does not imply a fill or a position."""

from . import simulation
from .terms import paise, stamp


def retain_terms(s, book, result):
    """Keep only the dated price increments known when each new signal fired."""
    if (
        not book
        or not result["signals"]
        or (book.get("symbol"), book.get("session"), book.get("expiry"))
        != (s.symbol, s.day, result["expiry"])
    ):
        return {}
    known = stamp(book.get("known_ms"))
    out = {}
    for o in result["signals"]:
        if not s.at(0) <= known <= o["decision_ms"]:
            continue
        matches = [t for t in book["terms"] if t.get("contract_key") == o["contract_key"]]
        if len(matches) == 1 and matches[0].get("side") == o["side"]:
            fields = (
                "contract_key",
                "instrument_key",
                "side",
                "symbol",
                "expiry",
                "strike",
                "strike_paise",
                "tick_paise",
            )
            out[o["signal_id"]] = dict(
                known_ms=known, term={k: matches[0].get(k) for k in fields if k in matches[0]}
            )
    return out


# Describe the simulator and strategy conditions without asserting that any occurred.
TRAIL = {
    "S1": "After a partial, protect entry + 2 ticks and trail one tick below the higher of EMA 9 and VWAP.",
    "S2": "After a partial, trail one tick below the confirmed swing low, with entry as the floor.",
    "S3": "Protect entry after a partial. Once the bid exceeds 2.5× entry, trail at 80% of peak bid.",
    "S4": "After two partials, trail at 75% of the peak bid.",
    "S5": "At 1.4× entry, move the stop to entry. From 1.8×, trail at 80% of peak bid.",
    "S6": "No premium trail. Half on a futures VWAP cross, then the opposite spot range boundary.",
}


def _tick(s, event, terms, known_ms, entry, floor):
    # A retained master may be visible now but have arrived after this observation.
    if len(terms) != 1 or not s.at(0) <= stamp(known_ms) <= event["decision_ms"]:
        return None
    term = terms[0]
    strike, tick = paise(event["strike"]), term.get("tick_paise")
    if (
        all(term.get(k) == event[k] for k in ("symbol", "expiry", "contract_key", "instrument_key", "side"))
        and strike
        and paise(term.get("strike")) == strike == term.get("strike_paise", strike)
        and isinstance(tick, int)
        and not isinstance(tick, bool)
        and tick > 0
        and entry % tick == floor % tick == 0
    ):
        return tick
    return None


def price_plan(s, event, terms, known_ms):
    """Reference the observed ask/close. Missing ticks imply indicative paise precision only."""
    name = event["strategy"]
    entry = paise(event.get("premium"))
    details = event.get("details")
    if event.get("kind") != "signal" or not entry or name not in TRAIL or not isinstance(details, dict):
        return None
    basis = details.get("premium_basis")
    if basis != ("Best ask" if name in ("S3", "S4") else "Closed option candle"):
        return None
    floor = paise(event.get("stop"))
    tick = _tick(s, event, terms, known_ms, entry, floor)
    # One paise is the precision of the arithmetic, never an inferred exchange tick.
    position = dict(strategy=name, entry=entry, tick_paise=tick or 1, structure=0)
    if name == "S5" and not floor:
        floor = simulation.stop(position, entry)
    if floor >= entry:
        floor = 0
    targets = []
    if floor or name not in ("S1", "S2"):
        while True:
            level, portion = simulation.premium_target(dict(position, floor=floor, sold=len(targets)))
            if level is None:
                break
            targets.append(dict(price=level / 100, portion_bps=portion))
    spot = paise(details.get("spot_target")) if name == "S6" else 0
    return dict(
        entry=entry / 100,
        entry_basis=basis,
        stop=floor / 100 if floor else None,
        targets=targets,
        trail=TRAIL[name],
        spot_target=spot / 100 if spot else None,
        tick_paise=tick,
    )
