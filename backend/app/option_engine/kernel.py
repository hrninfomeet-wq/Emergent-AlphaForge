"""Optional causal observation audit. S5 receipts are never suppressed or rewritten."""
from __future__ import annotations

from .config import END, FIRST_SIGNAL, VERSION
from .strategies import research, s5
from .terms import require

AUDIT = "astra-observation-v1"
GATED = {
    "S2": "MISSING_TIMED_OI_AND_AVWAP",
    "S3": "MISSING_EXPIRY_RANGE_STRUCTURE_AND_BOOK",
    "S4": "MISSING_PAIRED_THETA_AND_FRESH_QUOTES",
}


def arbitrate(candidates):
    """One index and cut only. No inferred breadth tie-break. Keep every source ID."""
    by_id = {}
    for candidate in candidates:
        key = candidate["id"]
        require(key not in by_id or candidate == by_id[key], "CANDIDATE_ID_COLLISION")
        by_id[key] = candidate
    ordered = sorted(by_id.values(), key=lambda c: (c["strategy"], c["id"]))
    sides = {c["side"] for c in ordered}
    require(sides <= {"CE", "PE"}, "INVALID_SIDE")
    reason = ("NO_CANDIDATE" if not sides else "SIDE_CONFLICT" if len(sides) > 1 else
              "SAME_SIDE_CONFIRMATION" if len({c["strategy"] for c in ordered}) > 1 else "OBSERVATION_ONLY")
    return dict(reason=reason, candidates=ordered, duplicates=len(candidates)-len(ordered),
                side=ordered[0]["side"] if len(sides) == 1 else None)


def reduce_step(s, previous, packet):
    old = (previous or {}).get("kernel")
    version = packet.get("kernel_version")
    if previous:
        require(version == (old or {}).get("version"), "KERNEL_CHANGED")
    require(version is None or (version == AUDIT and s.version == VERSION), "UNKNOWN_KERNEL")
    state, events = s5.advance(s, previous, packet)
    if not version:
        return state, events, None

    minute = packet["minute"]
    end = s.at(minute)
    prior = (old or {}).get("strategies", {})
    expiry = packet.get("universe", {}).get("expiry") or (old or {}).get("expiry")
    prefix = f"{AUDIT}:{s.key}:{minute}"
    common = dict(version=AUDIT, session=s.day, symbol=s.symbol, minute=minute,
                  decision_ms=packet["decision_ms"], expiry=expiry)
    blocked = next((e["reason"] for e in events if e["kind"] in ("skip", "status")), None)
    market = dict(common, id=prefix+":market", kind="market", end_ms=end, source=state.get("source"),
                  spot=packet.get("spot"), bars=packet.get("bars", []),
                  receipt_id=packet.get("capture", {}).get("id"), reason=blocked or "SEALED")
    flags = []
    if expiry:
        flags.append("EXPIRY_DAY" if expiry == s.day else "BEFORE_EXPIRY")
    if minute < FIRST_SIGNAL or minute >= END:
        flags.append("WINDOW_BLOCKED")
    if blocked == "OPENING_GAP_OVER_75_BPS":
        flags.append("OPENING_GAP")
    if blocked and blocked != "ENTRY_WINDOW":
        flags.append("CLOSED" if state["done"] else "INPUT_GAP")
    regime = dict(common, id=prefix+":regime", kind="regime", market_id=market["id"],
                  flags=flags, direction="UNKNOWN_INPUT")
    strategies = {name: {"reason": reason} for name, reason in GATED.items()}
    strategies["S5"] = dict(reason=blocked or (events[-1]["reason"] if events else "WATCHING"),
                            event_ids=[e["id"] for e in events])
    candidates = [dict(id=e["id"], strategy="S5", side=e["side"], contract_key=e["evidence"]["contract_key"])
                  for e in events if e["kind"] == "signal"]
    for name in ("S1", "S6"):
        if blocked and blocked != "ENTRY_WINDOW":
            strategies[name] = {"reason": "UNAVAILABLE_BOUNDARY"}
            continue
        entry, side = research.evaluate(s, name, packet, expiry, prior.get(name, {}))
        strategies[name] = entry
        if name == "S1" and minute % 5 == 0 and entry.get("trend"):
            regime["direction"] = entry["trend"]
            flags.append("TREND_EXPANSION")
        if entry["reason"] == "VIX_VETO" and "HIGH_VIX" not in flags:
            flags.append("HIGH_VIX")
        if name == "S6" and regime["direction"] != "UNKNOWN_INPUT":
            strategies[name] = {"reason": "TREND_VETO"}
            continue
        if name == "S6" and side:
            flags.append("FAILED_BREAK")
        if side:
            candidates.append(dict(id=prefix+":"+name+":"+side, strategy=name,
                                   side=side, contract_key=entry["contract_key"]))
    decision = dict(common, id=prefix+":arbitration", kind="arbitration", regime_id=regime["id"],
                    reasons={name: entry["reason"] for name, entry in strategies.items()},
                    **arbitrate(candidates))
    state["kernel"] = dict(version=AUDIT, expiry=expiry, strategies=strategies)
    return state, events, [market, regime, decision]
