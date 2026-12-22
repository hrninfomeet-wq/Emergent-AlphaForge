"""Restricted S5, pinned current expiry, price band, completed close. No orders or positions."""
from __future__ import annotations

from copy import deepcopy

from ..config import END, FIRST_SIGNAL, GRACE_MS, MINUTE, REFERENCE, SIDES, Session
from ..events import event
from ..features import checked_bars, within_opening_gap
from ..terms import require


def _open(s, packet, state):
    if not within_opening_gap(s, packet["context"]):
        state["done"] = True
        return [event(s, packet, "skip", "OPENING_GAP_OVER_75_BPS")]
    terms = packet["universe"]["contracts"]
    bars = checked_bars(s, packet, terms)
    low, high = s.study.band
    pins, events = {}, []
    for side in SIDES:
        eligible = []
        for term in terms:
            price = bars[term["contract_key"]]["close_paise"]
            if term["side"] == side and low <= price <= high:
                eligible.append({**term, "base_paise": price})
        if not eligible:
            state["done"] = True
            return [event(s, packet, "skip", f"NO_{side}_IN_REFERENCE_BAND")]
        pin = min(eligible, key=lambda t: (abs(t["base_paise"] - s.study.midpoint),
                                           t["strike"], t["instrument_key"]))
        record = event(s, packet, "opening", "REFERENCE_FROZEN", pin=pin, bar=bars[pin["contract_key"]])
        pins[side] = {**pin, "opening_id": record["id"], "above": False, "used": False}
        events.append(record)
    state["pins"] = pins
    return events


def advance(s: Session, previous: dict | None, packet: dict) -> tuple[dict, list[dict]]:
    """One atomic journal step. A blind interval requires a later observed reset."""
    minute, decision = packet["minute"], packet["decision_ms"]
    state = deepcopy(previous) if previous else {"last": REFERENCE - 1, "done": False, "pins": {}}
    last = state["last"]
    require(s.regular and not state["done"] and last < minute <= END
            and state.get("through_ms", 0) < decision < s.at(1440),
            "NON_MONOTONIC_STEP")
    require(decision >= s.at(minute) + (GRACE_MS if minute < END else 0), "UNSEALED_MINUTE")
    state.update(last=minute, through_ms=decision)
    if not previous and "source" in packet:
        state["source"] = packet["source"]
    if not previous and packet.get("universe", {}).get("batch_index"):
        state["batch_index"] = True
    if previous and not packet.get("error") and minute < END:
        require(packet.get("source") == previous.get("source"), "INPUT_MODE_CHANGED")
    missing = {}
    if minute > last + 1:
        missing = {"missing_from_ms": s.at(last + 1), "missing_through_ms": s.at(minute - 1)}

    if decision >= s.at(END):
        state["done"] = True
        return state, [event(s, packet, "status", "OBSERVATION_WINDOW_CLOSED", **missing)]
    if not previous and (minute != REFERENCE or decision >= s.at(REFERENCE + 1)):
        state["done"] = True
        return state, [event(s, packet, "skip", "MISSED_OPENING", **missing)]

    reason = packet.get("error")
    if decision >= s.at(minute) + MINUTE:
        reason = "DECISION_TOO_LATE"
    events = []
    if reason or missing:
        for pin in state["pins"].values():
            pin["above"] = True
        events.append(event(s, packet, "skip", reason or "MISSING_INTERVAL", **missing))
        if reason:
            state["done"] = not previous
            return state, events

    if not previous:
        return state, _open(s, packet, state)

    pins = state["pins"]
    bars = checked_bars(s, packet, list(pins.values()))
    for pin in pins.values():
        if pin["used"]:
            continue
        bar = bars[pin["contract_key"]]
        above = 2 * bar["close_paise"] >= 3 * pin["base_paise"]
        crossing = above and not pin["above"]
        pin["above"] = above
        if not crossing:
            continue
        admitted = minute >= FIRST_SIGNAL
        pin["used"] = admitted
        events.append(event(s, packet, "signal" if admitted else "skip",
                            "CLOSE_AT_OR_ABOVE_150_PERCENT" if admitted else "ENTRY_WINDOW",
                            pin=pin, bar=bar, opening_id=pin["opening_id"]))
    state["done"] = all(p["used"] for p in pins.values())
    return state, events
