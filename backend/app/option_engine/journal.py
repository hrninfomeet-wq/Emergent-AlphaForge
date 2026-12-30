"""One bounded, versioned document per index and session. No cross-collection writes."""
from __future__ import annotations

from pymongo.errors import DuplicateKeyError

from . import latency
from .config import COLLECTION, Session, tick_watch_enabled
from .kernel import reduce_step


async def checkpoint(db, session: Session):
    doc = await db[COLLECTION].find_one({"_id": session.key}, {"state": 1})
    return doc["state"] if doc else None


async def append(db, session: Session, previous: dict | None, packet: dict) -> bool:
    """Persist inputs, decisions and recovery state together or publish nothing.

    Duplicate owners may compute the same minute. Only the first owner can advance
    the previous checkpoint. A retry after a lost acknowledgement reads it back.
    """
    state, events, audit = reduce_step(session, previous, packet)
    step = {"packet": packet, "events": events}
    if audit is not None:
        step["audit"] = audit
    journal = db[COLLECTION]
    if not previous:
        try:
            await journal.insert_one({"_id": session.key, "state": state, "steps": [step]})
        except DuplicateKeyError:
            return False
    else:
        update = await journal.update_one(
            {"_id": session.key, "state.last": previous["last"], "state.done": False},
            {"$push": {"steps": step}, "$set": {"state": state}},
        )
        if update.modified_count != 1:
            return False
    latency.commit(session, "s5", packet["minute"], packet["decision_ms"],
                   [e for e in events if e["kind"] in ("opening", "signal")])
    if tick_watch_enabled():
        from .tick_watch import confirmed, pinned
        if any(e["kind"] == "signal" for e in events):
            confirmed(db, session, events)
        pinned(db, session, state, events)
    return True
