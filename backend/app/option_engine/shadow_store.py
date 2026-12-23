"""Independent P1 receipts. Commit raw observations first and never update them here."""

from __future__ import annotations

import asyncio
import json

from . import local_fields, shadow, shadow_inputs
from .config import SHARED_JOURNAL
from .observation_store import digest
from .observer import identity
from .terms import require


def key(s, local):
    return f"{shadow.VERSION}:{identity(s, local=local)}"


def _plain(row):
    # PyMongo decodes millisecond clocks as Int64. The replay policy expects plain JSON integers.
    return json.loads(json.dumps(row, allow_nan=False))


def _chain(previous, source, evidence, result, recorded):
    return digest([shadow.VERSION, previous, source, evidence, result, recorded])


async def record(db, s, source, inputs, book, frame, clock, *, local):
    table = db[SHARED_JOURNAL]
    scope = key(s, local)
    doc = await table.find_one({"_id": scope}, {"state": 1, "checkpoint": 1, "chain": 1})
    old = _plain(doc["state"]) if doc else {}
    previous = doc["chain"] if doc else scope
    require(not doc or digest([old, previous]) == doc["checkpoint"], "SHADOW_CHECKPOINT_CHANGED")
    raw = source["result"]
    if old.get("minute", -1) >= raw["minute"]:
        return False
    market = await shadow_inputs.collect(db, s, book, raw, inputs, frame, local=local)
    state, result = shadow.decide(s, old, raw, market)
    recorded = clock()
    require(raw["decision_ms"] <= recorded < s.at(raw["minute"] + 1), "SHADOW_LATE")
    chain = _chain(previous, source["checksum"], market, result, recorded)
    step = dict(market=market, decision=result, recorded_ms=recorded, chain=chain)
    match = {"_id": scope, "chain": previous if doc else {"$exists": False}}
    change = {"$set": dict(state=state, chain=chain, checkpoint=digest([state, chain])),
              "$push": {"steps": step}}
    write = await table.update_one(match, change, upsert=not doc)
    return bool(write.modified_count or write.upserted_id)


def summary(s, raw, doc, cutoff, *, local):
    """Re-evaluate the visible chain against the already checked raw receipt prefix."""
    mode = local_fields.MODE if local else "strict"
    scope = key(s, local)
    steps = {step["result"]["minute"]: step for step in (raw or {}).get("steps", [])
             if step["result"]["decision_ms"] <= cutoff}
    require(not doc or doc["_id"] == scope, "WRONG_SHADOW_SCOPE")
    state, previous = {}, scope
    decisions, latest, seen, covered = [], None, set(), 0
    for saved in (doc or {}).get("steps", []):
        if saved["recorded_ms"] > cutoff:
            break
        item = _plain(saved)
        source = steps[item["decision"]["minute"]]
        row = source["result"]
        require(digest([row, source["evidence"]]) == source["checksum"]
                and row["decision_ms"] <= item["recorded_ms"] < s.at(row["minute"] + 1),
                "SHADOW_SOURCE_CHANGED")
        state, checked = shadow.decide(s, state, row, item["market"])
        previous = _chain(previous, source["checksum"], item["market"], checked, item["recorded_ms"])
        require(checked == item["decision"] and previous == item["chain"], "SHADOW_DIVERGED")
        covered += 1
        latest = dict(checked, recorded_ms=item["recorded_ms"], metrics=state["regime"].get("evidence"))
        for decision in checked["decisions"]:
            seen.add(decision["signal_id"])
            decisions.append(dict(decision, flags=checked["flags"], recorded_ms=item["recorded_ms"],
                                  basket_variant=checked["basket_variant"]))
    else:
        if doc:
            require(previous == doc["chain"] and digest([state, previous]) == doc["checkpoint"],
                    "SHADOW_CHECKPOINT_CHANGED")
    missed = [o["signal_id"] for step in steps.values() for o in step["result"]["signals"]
              if o["signal_id"] not in seen]
    return dict(mode=mode, status="VERIFIED" if latest else "EMPTY", latest=latest,
                compared_minutes=covered, raw_minutes=len(steps),
                decisions=decisions, unmatched=missed, through_ms=latest and latest["recorded_ms"])


async def load(db, s, strict, local_doc, cutoff, events):
    async def lane(doc, local):
        try:
            stored = await asyncio.wait_for(db[SHARED_JOURNAL].find_one({"_id": key(s, local)}), 1)
            result = await asyncio.to_thread(summary, s, doc, stored, cutoff, local=local)
            seen = {d["signal_id"] for d in result["decisions"]}
            # Independent S5 observations may predate the shared observer.
            ids = {e["signal_id"] for e in events if e["mode"] == result["mode"] and e["signal_id"]}
            result["unmatched"] = sorted(set(result["unmatched"]) | (ids - seen))
            return result
        except Exception:
            return dict(mode=local_fields.MODE if local else "strict", status="UNAVAILABLE")

    return dict(version=shadow.VERSION, lanes=await asyncio.gather(
        *(lane(doc, local) for doc, local in ((strict, False), (local_doc, True)) if doc or (events and not local))
    ))
