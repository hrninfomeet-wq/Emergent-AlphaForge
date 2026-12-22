"""Offline, five-minute setup diagnostics only. No producer on the observer path."""
from __future__ import annotations

from ..terms import MissingEvidence, require, stamp
from ..config import GRACE_MS, SIDES


def _price(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 10**12


def _current(s, frame, minute):
    end = s.at(minute)
    require(frame["end_ms"] == end and end <= stamp(frame["received_ms"]) <= end + GRACE_MS
            and frame["minutes"] == list(range(minute - 4, minute + 1)), "INCOMPLETE_FIVE_MINUTES")


def _pair(s, frame, expiry):
    legs = frame["legs"]
    require(set(legs) == set(SIDES) and legs["CE"]["strike"] == legs["PE"]["strike"]
            and legs["CE"]["key"] != legs["PE"]["key"], "PAIR_MISMATCH")
    for side, leg in legs.items():
        key = leg["key"]
        require(key.startswith(s.study.segment + "|") and key.split("|", 1)[1].isdigit()
                and leg["contract_key"] == f"{key}|{expiry}" and leg["side"] == side
                and all(_price(leg[k]) for k in ("strike", "close", "vwap", "volume")),
                "UNPROVEN_LEG")
    return legs


def _s1(s, frame, legs, old, minute, expiry, breadth):
    # Track only consecutive closes of the same frozen pair.
    pair = [legs[side]["contract_key"] for side in SIDES]
    history = old.get("history", []) if old.get("pair") == pair and old.get("minute") == minute-5 else []
    ce, pe = legs["CE"], legs["PE"]
    value, reference = ce["close"] + pe["close"], ce["vwap"] + pe["vwap"]
    above = value > reference
    history = [*history[-2:], [ce["close"], pe["close"], above]]
    state = dict(pair=pair, minute=minute, history=history, reason="PAIR_WARMUP")
    if above and len(history) >= 2 and history[-2][2] and (breadth >= 4 or breadth <= 1):
        state["trend"] = "CE" if breadth >= 4 else "PE"
    if len(history) < 3:
        return state
    dc, dp = ce["close"] - history[0][0], pe["close"] - history[0][1]
    if (not above or not history[-2][2] or dc+dp <= 0 or
            100 * (value - reference) > (20 if expiry == s.day else 7) * reference):
        return dict(state, reason="NO_EXPANSION")
    future = frame["future"]
    require(_price(future["opening_low"]) and _price(future["opening_high"])
            and future["opening_high"] >= future["opening_low"], "OPENING_RANGE_MISSING")
    for side, change in (("CE", dc), ("PE", dp)):
        sign = 1 if side == "CE" else -1
        other = pe if sign == 1 else ce
        leg = legs[side]
        level = future["opening_high" if sign == 1 else "opening_low"]
        if (change * 100 >= 65 * (abs(dc)+abs(dp)) and leg["close"] > leg["vwap"]
                and other["close"] < other["vwap"] and (breadth >= 4 if sign == 1 else breadth <= 1)
                and sign*(future["close"]-future["vwap"]) > 0 and sign*(future["close"]-level) > 0
                and 5000 <= sign*leg["delta_bps"] <= 6000):
            return dict(state, reason="EXPANSION_SETUP", side=side, contract_key=leg["contract_key"])
    return dict(state, reason="NO_DIRECTIONAL_CONFIRMATION")


def _s6(frame, legs, old, minute, breadth):
    spot = frame["spot"]
    require(spot["prior_count"] == 6 and all(_price(spot[k]) for k in
            ("prior_low", "prior_high", "high", "low", "close"))
            and spot["prior_low"] < spot["prior_high"]
            and spot["low"] <= spot["close"] <= spot["high"], "MISSING_PRIOR_RANGE")
    pair = [legs[k]["contract_key"] for k in SIDES]
    high, low = spot["high"] > spot["prior_high"], spot["low"] < spot["prior_low"]
    if high and low:
        return {"reason": "AMBIGUOUS_BREAK"}
    members = frame["members"]
    if (old.get("arm") and old["pair"] == pair and old["basket"] == frame["basket"]
            and old["minute"] == minute-5 and minute-old["armed"] <= 10):
        side = old["arm"]
        failed = spot["close"] < old["level"] if side == "PE" else spot["close"] > old["level"]
        if (breadth <= 2 if side == "PE" else breadth >= 3) and not (low if side == "PE" else high):
            if failed and legs[side]["close"] > legs[side]["vwap"]:
                return dict(reason="FAILED_BREAK_SETUP", side=side, contract_key=legs[side]["contract_key"])
            return dict(old, minute=minute) if minute-old["armed"] < 10 else {"reason": "ARM_EXPIRED"}
        return {"reason": "ARM_INVALIDATED"}
    if ((high and breadth <= 2 and sum(r["new_high"] for r in members) <= 1) or
            (low and breadth >= 3 and sum(r["new_low"] for r in members) <= 1)):
        return dict(arm="PE" if high else "CE", armed=minute, minute=minute, pair=pair,
                    basket=frame["basket"], level=spot["prior_high" if high else "prior_low"], reason="ARMED")
    return {"reason": "NO_DIVERGENCE"}


def evaluate(s, name, packet, expiry, previous):
    """Untrusted offline features fail per strategy. No LTP, inferred breadth or forward fill."""
    minute = packet["minute"]
    if minute % 5:
        return previous, None
    frames = packet.get("research", {})
    frame = frames.get(name) if isinstance(frames, dict) else None
    if not frame:
        return {"reason": "MISSING_FIXED_PAIR_FUTURES" if name == "S1" else "MISSING_DATED_BREADTH"}, None
    try:
        require(expiry and frame["expiry"] == expiry and frame["symbol"] == s.symbol
                and frame["session"] == s.day and frame["schema"] == "sealed-5m-v1", "FRAME_SCOPE")
        _current(s, frame, minute)
        require((minute >= 575 if name == "S1" else minute >= 590)
                and not 720 <= minute < 810, "WINDOW_BLOCKED")
        future = frame["future"]
        require(future["expiry"] >= s.day and future["key"].startswith(s.study.segment + "|")
                and future["contract_key"] == future["key"] + "|" + future["expiry"]
                and all(_price(future[k]) for k in ("close", "vwap", "volume")), "MISSING_FUTURES")
        require(_price(frame["vix_bps"]) and frame["vix_bps"] <= 2000, "VIX_VETO")
        members = frame["members"]
        require(frame["basket"] and len(members) == len({m["key"] for m in members}) == 5
                and all(m["key"] and _price(m["volume"]) and _price(m["vwap"]) and _price(m["close"])
                        and type(m["new_low"]) is bool and type(m["new_high"]) is bool for m in members),
                "INCOMPLETE_BREADTH")
        breadth = sum(m["close"] > m["vwap"] for m in members)
        legs = _pair(s, frame, expiry)
        state = (_s1(s, frame, legs, previous, minute, expiry, breadth) if name == "S1"
                 else _s6(frame, legs, previous, minute, breadth))
        return dict(state, above_vwap=breadth), state.get("side")
    except MissingEvidence as exc:
        return {"reason": str(exc)}, None
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return {"reason": "INVALID_RESEARCH_FRAME"}, None
