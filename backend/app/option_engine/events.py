"""Observation records are facts about completed minutes, never trading instructions."""
from __future__ import annotations

from .config import MINUTE, Session


def event(s: Session, packet: dict, kind: str, reason: str, *, pin=None, bar=None, **evidence):
    pin = pin or {}
    side = pin.get("side")
    base = pin.get("base_paise")
    spot = packet.get("spot") or {}
    if spot:
        evidence["spot"] = spot
    if bar:
        evidence["option"] = bar
    if side:
        evidence["contract_key"] = pin["contract_key"]
    if "manifest" in packet:
        evidence["recorder"] = packet["manifest"]
    if "coverage" in packet:
        evidence["coverage"] = packet["coverage"]
    if "capture" in packet:
        evidence["capture"] = packet["capture"]
    if "source" in packet:
        evidence["source"] = packet["source"]
    if kind == "skip" and packet.get("error"):
        evidence["expected_bar_ms"] = s.at(packet["minute"]) - MINUTE
        if "universe" not in packet:
            evidence["available_bars"] = packet.get("bars", [])
    if "context" in packet:
        evidence["gap_inputs"] = packet["context"]
    if "universe" in packet:
        evidence["universe"] = packet["universe"]
        evidence["reference_bars"] = packet.get("bars", [])
    return {
        "id": f"{s.key}:{packet['minute']}:{side or 'ALL'}:{kind}",
        "symbol": s.symbol, "strategy": "S5", "session": s.day,
        "decision_ms": packet["decision_ms"], "kind": kind, "reason": reason,
        "bar_ms": s.at(packet["minute"]) - MINUTE if spot else None,
        "spot": spot.get("close"), "premium": bar["close_paise"] / 100 if bar else None,
        "base": base / 100 if base else None,
        # Mathematical comparator. No price is rounded for an order.
        "trigger": 3 * base / 200 if base else None,
        "side": side, "expiry": pin.get("expiry"), "dte": pin.get("dte", 0) if side else None,
        "strike": pin.get("strike"), "instrument_key": pin.get("instrument_key"),
        "evidence": evidence,
    }
