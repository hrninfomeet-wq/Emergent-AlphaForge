"""Re-evaluate retained, normalized receipts without asking a mutable warehouse."""
from __future__ import annotations

from .config import END, REFERENCE, VERSION, Session
from .kernel import reduce_step
from .terms import require


def snapshot(s: Session, document, cutoff: int, *, enabled: bool, replay: bool):
    result = dict(enabled=enabled, symbol=s.symbol, session=s.day, mode="observation",
                  version=s.version, through_ms=None, events=[], expiry=None, dte=None)
    if replay:
        result["verified"] = False
    if not document or not enabled:
        return result
    require(document["_id"] == s.key, "WRONG_SESSION")
    state = None
    for step in document["steps"]:
        packet = step["packet"]
        decision = packet["decision_ms"]
        if decision > cutoff:
            break
        require(decision > (result["through_ms"] or 0) and s.at(0) <= decision < s.at(1440),
                "INVALID_JOURNAL_CLOCK")
        # The snapshot drives charts, so it must also fail closed on divergence.
        # Check only the visible prefix, never a later checkpoint on a rewind.
        state, derived, audit = reduce_step(s, state, packet)
        require(derived == step["events"], "REPLAY_DIVERGED")
        require(audit == step.get("audit"), "AUDIT_DIVERGED")
        if audit is not None:
            result.setdefault("audit", []).extend(audit)
            result["strategy_state"] = state["kernel"]["strategies"]
        if s.version == VERSION and packet.get("universe"):
            universe = packet["universe"]
            result.update(expiry=universe["expiry"], dte=universe["dte"])
        if state["pins"]:
            pin = state["pins"]["CE"]
            result.update(expiry=pin["expiry"], dte=pin.get("dte", 0))
        if packet.get("source") == "shortlist" and packet.get("universe"):
            result["capture_summary"] = dict(slots=0, complete=0, received=0, expected=0,
                                             size=len(packet["universe"]["contracts"]))
            if packet["universe"].get("post_open") == "pinned":
                result["capture_summary"]["post_open"] = "pinned"
        if "capture_summary" in result:
            summary = result["capture_summary"]
            summary["slots"] = min(packet["minute"], END-1) - REFERENCE + 1
            following = 2 if summary.get("post_open") == "pinned" else summary["size"]
            summary["expected"] = summary["size"] + (summary["slots"] - 1) * following
            batch = packet.get("capture")
            if batch:
                require(batch["requested"] == (summary["size"] if packet["minute"] == REFERENCE else following)
                        and batch["failed"] == len(batch["issues"])
                        and batch["requested"] == batch["received"] + batch["failed"],
                        "INVALID_CAPTURE_COUNTS")
                summary["complete"] += int(batch["failed"] == 0)
                summary["received"] += batch["received"]
        result["events"].extend(derived if replay else step["events"])
        result["through_ms"] = decision
    else:
        require(state == document["state"], "CHECKPOINT_DIVERGED")
    if replay:
        result["verified"] = state is not None
    return result
