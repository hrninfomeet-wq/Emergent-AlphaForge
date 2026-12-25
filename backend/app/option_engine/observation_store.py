"""One atomic journal per session and index. Store each repeated evidence block once."""

from __future__ import annotations

import asyncio
import hashlib
import json
import zlib

from pymongo.errors import DuplicateKeyError

from . import local_fields
from .config import SHARED_JOURNAL
from .observer import VERSION, identity, reduce
from .terms import require


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _pack(packet):
    # Both expiry arms see the same books. Consecutive five-minute frames
    # share their history, ladder and all complete half-hour minute chunks.
    blocks = {}

    def save(value):
        data = _json(value)
        key = hashlib.sha256(data).hexdigest()
        if key not in blocks:
            blocks[key] = zlib.compress(data, level=3)
        return key

    inputs = {}
    for name, frame in packet["inputs"].items():
        if name == "S5" or isinstance(frame, str):
            inputs[name] = frame
            continue
        obj = dict(frame)
        for field in ("terms", "books", "cycle", "oi"):
            if field in obj:
                obj[field] = save(obj[field])
        if name in ("S1", "S2", "S6"):
            obj["bars"] = {
                k: [save(rows[i : i + 30]) for i in range(0, len(rows), 30)]
                for k, rows in frame["bars"].items()
            }
        inputs[name] = obj
    return save(dict(packet, inputs=inputs)), blocks


def _unpack(key, blocks):
    def read(ref):
        data = zlib.decompress(blocks[ref])
        require(hashlib.sha256(data).hexdigest() == ref, "EVIDENCE_CHANGED")
        return json.loads(data)

    packet = read(key)
    for name, frame in packet["inputs"].items():
        if name == "S5" or isinstance(frame, str):
            continue
        for field in ("terms", "books", "cycle", "oi"):
            if field in frame:
                frame[field] = read(frame[field])
        if name in ("S1", "S2", "S6"):
            frame["bars"] = {
                k: [row for ref in refs for row in read(ref)] for k, refs in frame["bars"].items()
            }
    return packet


def _transition(s, previous, packet, local=False):
    state, result = reduce(s, previous, packet, local=local)
    ref, blocks = _pack(packet)
    return state, dict(result=result, evidence=ref, checksum=digest([result, ref])), blocks


async def commit(db, s, previous, packet, *, local=False, return_step=False, chart_book=None, state_out=None):
    state, step, blocks = await asyncio.to_thread(_transition, s, previous, packet, local)
    if chart_book and step["result"]["signals"]:
        from .chart_levels import retain_terms
        try:
            # Separate optional attachment. Preserve the canonical replay and checksum.
            terms = retain_terms(s, chart_book, step["result"])
            if terms:
                step["chart_terms_v1"] = dict(rows=terms, checksum=digest([step["checksum"], terms]))
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    key = identity(s, local=local)
    table = db[SHARED_JOURNAL]
    if not previous:
        try:
            await table.insert_one(
                dict(
                    _id=key,
                    version=local_fields.VERSION if local else VERSION,
                    state=state,
                    steps=[step],
                    blocks=blocks,
                    checkpoint=digest(state),
                )
            )
            if state_out is not None:
                state_out.update(state["states"])
            return step if return_step else True
        except DuplicateKeyError:
            return False
    changed = {
        "state": state,
        "checkpoint": digest(state),
        **{"blocks." + key: value for key, value in blocks.items()},
    }
    result = await table.update_one(
        {"_id": key, "state.last": previous["last"], "checkpoint": digest(previous)},
        {"$set": changed, "$push": {"steps": step}},
    )
    if result.modified_count != 1:
        return False
    if state_out is not None:
        state_out.update(state["states"])
    return step if return_step else True


def report(s, doc, cutoff, *, verify=False, local=False):
    """Cursor reads use saved receipts. Deep verification also re-runs frozen inputs offline."""
    out = dict(
        symbol=s.symbol,
        session=s.day,
        status="EMPTY",
        expiry=None,
        through_ms=None,
        strategies={},
        signals=[],
    )
    if local:
        out.update(mode=local_fields.MODE, evidence=None)
    if not doc:
        return out
    require(
        doc["_id"] == identity(s, local=local)
        and doc["version"] == (local_fields.VERSION if local else VERSION),
        "INVALID_OBSERVATION_SCOPE",
    )
    state = {}
    for step in doc["steps"]:
        result = step["result"]
        clock = result["decision_ms"]
        if clock > cutoff:
            break
        require(
            (out["through_ms"] or s.at(0)) < clock < s.at(1440)
            and step["checksum"] == digest([result, step["evidence"]]),
            "RECEIPT_CHANGED",
        )
        require(result.get("mode") == (local_fields.MODE if local else None), "INVALID_OBSERVATION_SCOPE")
        if local and (
            result["evidence"]
            or result["minute"] % 5 == 0
            or result["expiry"] == s.day
            and result["minute"] >= 840
        ):
            out["evidence"] = result["evidence"]
        if verify:
            packet = _unpack(step["evidence"], doc["blocks"])
            state, derived = reduce(s, state, packet, local=local)
            require(derived == result, "OBSERVATION_REPLAY_DIVERGED")
        out.update(
            status="OBSERVED",
            through_ms=clock,
            expiry=result["expiry"],
            strategies=result["strategies"],
            arbitration=result["arbitration"],
        )
        out["signals"].extend(result["signals"])
    else:
        if verify:
            require(state == doc["state"] and doc["checkpoint"] == digest(state), "CHECKPOINT_DIVERGED")
    require(len({o["signal_id"] for o in out["signals"]}) == len(out["signals"]), "DUPLICATE_SIGNAL")
    return out
