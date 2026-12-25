"""Intrabar price conditions from the last sealed inputs. No confirmation or trading APIs."""

from dataclasses import dataclass
from math import ceil, floor

from .config import END, FIRST_SIGNAL
from .local_fields import MODE
from .policy import ARMS, blocked, settings
from .strategies import directional as d, expiry
from .terms import paise, require

POLICY = settings({"enabled": list(ARMS)})


@dataclass(frozen=True)
class Level:
    event: dict
    start: int
    end: int
    tick: int
    minimum: int
    condition: str
    other: str = ""
    ceiling: int = 0
    spot_range: tuple = ()
    retest: bool = False

    @property
    def token(self):
        return self.event["instrument_key"]

    @property
    def keys(self):
        return (self.token, self.other) if self.other else (self.token,)


def _level(s, name, term, front, at, end, minimum, condition, local=False, variant=None, **extra):
    key, token, side = term["contract_key"], term["instrument_key"], term["side"]
    strike = term.get("strike") or term["strike_paise"] / 100
    tick = term.get("tick_paise", 1)
    require(s.day <= front and key == token + "|" + front and token.startswith(s.study.segment + "|")
            and token.isascii() and token.split("|", 1)[1].isdigit() and side in ("CE", "PE")
            and term.get("expiry", front) == front and paise(strike) and type(tick) is int
            and tick > 0 and minimum > 0 and at < end, "INVALID_WATCH_LEVEL")
    event = dict(symbol=s.symbol, session=s.day, strategy=name, side=side, expiry=front,
                 instrument_key=token, contract_key=key, strike=strike, observation_only=True,
                 signal_id=None, mode=MODE if local else "strict")
    if variant:
        event["variant"] = variant
    return Level(event, at, end, tick, ((minimum + tick - 1) // tick) * tick, condition, **extra)


def pinned(s, state):
    """A missed, already-above or consumed S5 crossing must never re-arm on a tick."""
    m = state["last"] + 1
    if not state["done"] and FIRST_SIGNAL <= m < END:
        for pin in state["pins"].values():
            if not pin["used"] and not pin["above"]:
                yield _level(s, "S5", pin, pin["expiry"], state["through_ms"], s.at(m),
                             (3 * pin["base_paise"] + 1) // 2, "PREMIUM_ABOVE_TRIGGER")


def _expiry_levels(name, state):
    for side, term in state["pair"].items():
        prior = state["history"][side]
        if not prior or state["variant"] != "close":
            continue
        previous = prior["bars"][-1]["close"]
        if name == "S3":
            pattern = expiry._structure(prior)
            if pattern and previous <= pattern[0] and len(prior["bars"]) >= 20:
                yield term, pattern[0] + 1, "PREMIUM_PIVOT_BREAK"
        else:
            peak = next((p for p in reversed(prior["pivots"]) if p["kind"] == "high"), None)
            levels = []
            if peak and previous <= peak["price"]:
                levels.append((peak["price"] + 1, "PREMIUM_PIVOT_BREAK"))
            if len(prior["bars"]) >= 20 and 10 * previous < 13 * prior["low"]:
                levels.append(((13 * prior["low"] + 9) // 10, "PREMIUM_SURGE"))
            if levels:
                yield term, *min(levels)


def shared(s, name, state, packet, local):
    """Only use the exact series available at this cut. Never substitute a nearby strike."""
    m, front = packet["minute"], packet["expiry"]
    boundary = m + (1 if name in expiry.STOP else 5)
    frame = packet["inputs"][name]
    if (not isinstance(frame, dict) or state.get("minute") != m or state.get("candidate")
            or blocked(name, boundary, POLICY, {})):
        return

    def level(term, minimum, reason, **kwargs):
        return _level(s, name, term, front, packet["decision_ms"], s.at(boundary), minimum,
                      reason, local, packet.get("variants", {}).get(name), **kwargs)

    if name in expiry.STOP:
        if (front == s.day and state.get("scope") == s.key and state.get("history")
                and state.get("reason") in {"NO_CONFIRMED_RECLAIM", "NO_FRESH_THETA_BREAK",
                                           "NO_OI_DOMINANCE", "LOW_ANCHOR_WARMUP"}):
            for term, minimum, reason in _expiry_levels(name, state):
                yield level(term, minimum, reason)
        return
    if not (state.get("pair") or state.get("arm") or state.get("top_three")):
        return
    cut = d._Cut(s, m, front, frame, local=local)
    if name == "S6" and (arm := state.get("arm")):
        term = cut.term(arm["strike"], arm["side"])
        vwap = cut.series(term["contract_key"])[-1]["vwap"]
        yield level(term, floor(vwap) + 1, "SPOT_SNAPBACK", other=s.index_key,
                    spot_range=tuple(sorted((arm["level"], arm["target"]))))
    if name == "S1" and state.get("pair") and boundary - state["anchor"] >= 15:
        # Detection pair only. Execution strike and delta must be selected at the close.
        ce, pe = cut.pair(state["strike"])
        if d._expands(ce, pe, -1) <= 0:
            return
        for i, (leg, opp) in enumerate(((ce, pe), (pe, ce))):
            term, other = (cut.by_key[state["pair"][j]] for j in (i, 1-i))
            if state.get("eligible") != term["side"]:
                yield level(term, floor(leg[-1]["vwap"]) + 1, "STRADDLE_LEAD",
                            other=other["instrument_key"], ceiling=ceil(opp[-1]["vwap"]))
    if name == "S2" and state.get("top_three"):
        days = d._cycle(cut)
        atm = cut.atm(cut.spot[-1]["close"])
        for key in state["top_three"]:
            term = cut.by_key[key]
            if term["strike"] not in (atm, atm + (1 if term["side"] == "CE" else -1) * cut.step):
                continue
            tick = term["tick_paise"]
            _, ref, touched, weekly = d.reclaim_reference(cut, key, days, tick)
            bar = cut.series(key)[-1]
            if bar["close"] <= ref:
                yield level(term, floor(ref) + 1, "VWAP_RECLAIM")
            elif not touched and bar["vwap"] > weekly:
                yield level(term, floor(ref) + 1, "VWAP_RETEST", retest=True)
