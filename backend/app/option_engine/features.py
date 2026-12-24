"""Pure checks shared by the live observation clock and recorded-input replay."""
from __future__ import annotations

from app.instruments import contract_identity_key
from .config import GRACE_MS, LEGACY, MINUTE, OPEN, REFERENCE, SIDES, Session
from .terms import paise, require


def checked_bars(s: Session, packet: dict, terms: list[dict]) -> dict:
    end = s.at(packet["minute"])
    start, cutoff = end - MINUTE, end + GRACE_MS
    if "recovery" in (packet.get("capture") or {}):
        from .s5_continuity import verify
        verify(s, packet, terms)
    spot = packet["spot"]
    require(spot["ts"] == start and paise(spot["close"]) and
            end <= spot["available_ms"] <= cutoff, "INVALID_SPOT_EVIDENCE")
    bars = {bar["contract_key"]: bar for bar in packet["bars"]}
    require(len(bars) == len(packet["bars"]) == len(terms) == len({t["contract_key"] for t in terms}),
            "INCOMPLETE_OPTION_MINUTE")
    require(terms, "MISSING_TERMS")
    expiry, dte = terms[0]["expiry"], terms[0].get("dte")
    if s.version == LEGACY:
        require(expiry == s.day, "NOT_DTE0")
    else:
        require(expiry >= s.day and isinstance(dte, int) and dte >= 0
                and (expiry == s.day) == (dte == 0), "INVALID_DTE")
        if "universe" in packet:
            require((expiry, dte) == (packet["universe"]["expiry"], packet["universe"]["dte"]),
                    "NOT_CURRENT_EXPIRY")
    for term in terms:
        key = term["contract_key"]
        require(term["expiry"] == expiry and term.get("dte") == dte and term["side"] in SIDES
                and term["instrument_key"].startswith(s.study.segment + "|")
                and key == contract_identity_key(term["instrument_key"], expiry),
                "OPTION_IDENTITY_MISMATCH")
        bar = bars.get(key)
        require(bar and bar["ts"] == start and end <= bar["received_ms"] <= cutoff
                and isinstance(bar["close_paise"], int) and bar["close_paise"] > 0,
                "INVALID_OPTION_EVIDENCE")
    return bars


def within_opening_gap(s: Session, inputs: dict) -> bool:
    previous, opening = paise(inputs["prior_close"]), paise(inputs["open"])
    require(inputs["index_key"] == s.index_key and previous and opening
            and s.at(OPEN) <= inputs["ts"] < s.at(REFERENCE)
            and inputs["ts"] <= inputs["received_ms"] <= s.at(REFERENCE) + GRACE_MS,
            "OPEN_OR_PRIOR_CLOSE_MISSING")
    return abs(opening - previous) * 10_000 <= previous * 75
