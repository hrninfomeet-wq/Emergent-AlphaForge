"""Optional minute observer. Read sealed evidence, with capture separately gated."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from . import evidence
from .capture import _until
from .config import (END, GRACE_MS, IST, MINUTE, REFERENCE, STUDIES, Session, audit_enabled,
                     capturing, enabled, shared_enabled)
from .kernel import AUDIT
from .journal import append, checkpoint
from .terms import MissingEvidence, require

log = logging.getLogger(__name__)


def now_ms():
    return time.time_ns() // 1_000_000


def due(s: Session, now: int) -> int | None:
    if not s.regular or now < s.at(REFERENCE) + GRACE_MS or now >= s.at(1440):
        return None
    if now >= s.at(END):
        return END
    return (now - GRACE_MS - s.at(0)) // MINUTE


async def _collect(db, s, state, packet):
    minute = packet["minute"]
    packet["source"] = "shortlist" if capturing() else "warehouse"
    if state and state["source"] != packet["source"]:
        raise MissingEvidence("INPUT_MODE_CHANGED")
    coverage = packet["coverage"] = {"spot": "UNKNOWN", "options": "UNKNOWN"}
    if not state:
        coverage.update(discovery="UNKNOWN", opening="UNKNOWN")
        if minute != REFERENCE:
            return
        try:
            if packet["source"] == "shortlist":
                from .capture import PLAN, receipt
                packet["universe"] = (await receipt(db, s, PLAN))["universe"]
            else:
                packet["universe"] = await evidence.discovery(db, s)
        except MissingEvidence as exc:
            coverage["discovery"] = str(exc)
            raise
        coverage["discovery"] = "VALID"
        terms = packet["universe"]["contracts"]
    else:
        terms = list(state["pins"].values())
    batch = None
    if packet["source"] == "shortlist":
        from .capture import receipt
        batch = await receipt(db, s, minute)
        expected_index = (state or packet["universe"]).get("batch_index", False)
        require(batch.get("batch_index", False) == expected_index, "INPUT_MODE_CHANGED")
        packet["capture"] = {**batch["coverage"], "id": batch["_id"], "sealed_ms": batch["sealed_ms"]}
        if minute == REFERENCE and batch["coverage"]["failed"]:
            # Existing ticks store the last trade per timestamp without a
            # gap-free exchange sequence or an independently dated trade ID.
            packet["capture"]["fallback"] = "TICK_TAPE_UNPROVEN"
            packet["capture"]["attempts"] = batch["attempts"]
    if not state:
        try:
            packet["context"] = await evidence.opening_context(db, s)
        except MissingEvidence as exc:
            coverage["opening"] = str(exc)
            raise
        coverage["opening"] = "VALID"
    try:
        await evidence.minute_evidence(db, s, terms, minute, packet, batch=batch)
    except MissingEvidence:
        # Only after the primary worker seals its result can the shared reader run.
        # Never wait for a second source while holding the provider lease.
        from . import s5_continuity
        if state and batch and s5_continuity.enabled() and s5_continuity.eligible(s, minute, terms, batch):
            try:
                result = await asyncio.wait_for(s5_continuity.recover(db, s, minute, terms, packet), 0.75)
            except Exception as exc:
                packet["capture"]["recovery_skip"] = (str(exc) if isinstance(exc, MissingEvidence)
                                                      else "PAIR_READ_UNAVAILABLE")
            else:
                packet.update(result)
                return
        raise


async def observe_once(db, s: Session, clock=now_ms) -> bool:
    """Seal at most one new minute. Never backfill a missed admission on restart."""
    if not enabled():
        return False
    now = clock()
    minute = due(s, now)
    if minute is None:
        return False
    state = await checkpoint(db, s)
    if state and (state["done"] or minute <= state["last"]):
        return False
    if not state and minute == END:
        return False  # An after-hours restart has no observation to close.
    packet = {"minute": minute}
    # Pin the audit mode on first write. Restarts use the same reducer.
    if ("kernel" in state if state else audit_enabled() and not shared_enabled()):
        packet["kernel_version"] = AUDIT
    if not state and not shared_enabled():
        # Optional reconciliation metadata has no vote in the independent study.
        try:
            packet["manifest"] = await asyncio.wait_for(evidence.recorder_manifest(db, s, now), 1)
        except Exception:
            packet["manifest"] = {"status": "READ_UNAVAILABLE"}
    if minute < END:
        try:
            await asyncio.wait_for(_collect(db, s, state, packet), timeout=4)
        except MissingEvidence as exc:
            packet["error"] = str(exc)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            packet["error"] = "MALFORMED_MARKET_DATA"
        except Exception:
            log.exception("Observation data unavailable for %s", s.key)
            packet["error"] = "MARKET_READ_FAILED"
    packet["decision_ms"] = clock()
    if packet["decision_ms"] < now or packet["decision_ms"] >= s.at(1440) or not enabled():
        return False
    return await append(db, s, state, packet)


async def _watch(db, symbol):
    while enabled():
        try:
            s = Session(symbol, datetime.now(IST).date().isoformat())
            await asyncio.wait_for(observe_once(db, s), timeout=8)
        except Exception:
            log.exception("Observation checkpoint failed for %s", symbol)
            await asyncio.sleep(2)
            continue
        # Wake on the next sealed minute, or the exact 14:00 boundary.
        now = now_ms()
        delay = MINUTE - (now - GRACE_MS) % MINUTE
        if now < s.at(END):
            delay = min(delay, s.at(END) - now)
        await _until(now + max(50, delay), now_ms, asyncio.sleep)


async def run(db):
    if enabled():
        workers = [_watch(db, symbol) for symbol in STUDIES]
        if capturing():
            from .capture import MarketData, watch
            reader = MarketData()
            workers.extend(watch(db, symbol, reader) for symbol in STUDIES)
        await asyncio.gather(*workers)
