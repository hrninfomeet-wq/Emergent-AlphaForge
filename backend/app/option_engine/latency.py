"""Loss-tolerant, local ASTRA timings. No I/O or awaits in producer callbacks."""
import asyncio
import logging
import re
from collections import OrderedDict, deque
from datetime import datetime, timedelta, timezone
from time import time_ns

from pymongo import UpdateOne

from .config import MINUTE, tick_watch_enabled

COLLECTION = "astra_signal_latency_v1"
LIMIT = 8192
log = logging.getLogger(__name__)
_active = None


def now_ms():
    return time_ns() // 1_000_000


class Recorder:
    def __init__(self):
        self.queue = deque(maxlen=LIMIT)
        self.known = OrderedDict()
        self.dropped = 0

    def enqueue(self, key, row):
        if len(self.queue) == LIMIT:
            self.dropped += 1
        self.queue.append(dict(row, _id=key))

    def event(self, e, ack, *, feed_ms=None, received_ms=None, close=None):
        key = e["id"]
        if key in self.known:
            return
        decision = e["decision_ms"]
        if not 0 <= ack - decision <= 2 * MINUTE:
            return
        base = dict(session=e["session"], symbol=e["symbol"], event_id=key, strategy=e["strategy"],
                    mode=e.get("mode", "strict"), kind="setup" if e["kind"] == "opening" else e["kind"],
                    decision_ms=decision)
        row = dict(base, stage="producer", available_ms=ack, close_ms=e.get("closed_minute_ms", close),
                   feed_ms=feed_ms, received_ms=received_ms, reason=e.get("reason"))
        # Bound untrusted browser references per *real*, newly observed event.
        self.known[key] = (row, set())
        if len(self.known) > LIMIT:
            self.known.popitem(last=False)
        # Only the producer receipt carries the original contract. Client, route
        # and paint samples cannot request studies or override the chosen leg.
        contract = {k: e.get(k) for k in ("side", "strike", "expiry", "instrument_key", "variant")}
        evidence = e.get("evidence")
        contract["contract_key"] = e.get("contract_key") or (
            evidence.get("contract_key") if isinstance(evidence, dict) else None)
        self.enqueue("event:" + key, dict(row, contract=contract))

    def client(self, sample, now):
        if not isinstance(sample, dict) or not isinstance(sample.get("id"), str):
            return False
        found = self.known.get(sample["id"])
        if not found:
            return False
        event, seen = found
        source, page = sample.get("source"), sample.get("page")
        pane, stage = sample.get("pane"), sample.get("stage")
        opened, arrival, at = (sample.get(k) for k in ("opened", "arrival", "at"))
        if (source not in ("chart", "monitor") or pane not in ("index", "option")
                or stage not in ("receipt", "badge", "native_frame")
                or sample.get("timeframe") not in ("1m", "5m")
                or not isinstance(page, str) or not re.fullmatch(r"[a-zA-Z0-9-]{8,48}", page)
                or sample.get("symbol") != event["symbol"] or sample.get("session") != event["session"]
                or not all(type(t) is int for t in (opened, arrival, at))
                or not 0 <= opened <= at <= now or not event["available_ms"] <= arrival <= at
                or now - at > 60_000 or now - event["decision_ms"] > 5 * MINUTE
                or (stage == "receipt" and at != arrival)):
            return False
        suffix = ":".join((source, page, pane, stage, sample["timeframe"]))
        if suffix in seen or len(seen) >= 32:
            return False
        seen.add(suffix)
        self.enqueue("client:" + suffix + ":" + event["event_id"],
                     dict(event, stage=stage, source=source, page=page, pane=pane,
                          timeframe=sample["timeframe"], arrival_ms=arrival, at_ms=at,
                          opened_ms=opened, warm=opened <= event["decision_ms"]))
        return True

    async def flush(self, collection):
        batch = [self.queue.popleft() for _ in range(min(len(self.queue), 200))]
        if not batch:
            return
        try:
            ops = []
            for row in batch:
                expiry = datetime.fromisoformat(row["session"]).replace(tzinfo=timezone.utc) + timedelta(days=7)
                ops.append(UpdateOne({"_id": row["_id"]}, {"$setOnInsert": dict(row, expires_at=expiry)},
                                     upsert=True))
            await asyncio.wait_for(collection.bulk_write(ops, ordered=False), timeout=2)
        except Exception:
            # Never retry in the feed path or allow a diagnostic outage to stop ASTRA.
            self.dropped += len(batch)


def commit(s, lane, minute, decision_ms, events):
    try:
        if _active is not None:
            ack, end = now_ms(), s.at(minute)
            if not end <= decision_ms <= ack < end + 2 * MINUTE:
                return
            _active.enqueue(f"cut:{s.day}:{s.symbol}:{lane}:{minute}",
                            dict(stage="cut", session=s.day, symbol=s.symbol, lane=lane, close_ms=end,
                                 decision_ms=decision_ms, available_ms=ack, dropped=_active.dropped))
            for event in events:
                _active.event(event, ack, close=end)
    except Exception:
        if _active is not None:
            _active.dropped += 1


def produced(event, *, feed_ms=None, received_ms=None):
    try:
        if _active is not None:
            end = event["decision_ms"] // MINUTE * MINUTE if event["kind"] == "shadow" else None
            _active.event(event, now_ms(), feed_ms=feed_ms, received_ms=received_ms, close=end)
    except Exception:
        if _active is not None:
            _active.dropped += 1


def routed(result):
    """First live HTTP projection of a master winner. Distinct from generation or display."""
    try:
        key = (result.get("master") or {}).get("signal_id")
        if _active is not None and key in _active.known:
            event, seen = _active.known[key]
            if "route" not in seen:
                seen.add("route")
                _active.enqueue("route:" + key, dict(event, stage="route", route_ms=now_ms()))
    except Exception:
        if _active is not None:
            _active.dropped += 1


def accept(rows):
    if _active is None:
        return 0
    clock = now_ms()
    return sum(_active.client(row, clock) for row in rows)


async def run(db):
    global _active
    owner = Recorder()
    ready = False
    try:
        while tick_watch_enabled():
            try:
                collection = db[COLLECTION]
                if not ready:
                    await asyncio.wait_for(collection.create_index("expires_at", expireAfterSeconds=0), 5)
                    await asyncio.wait_for(collection.create_index([("session", 1), ("symbol", 1)]), 5)
                    _active, ready = owner, True
                await owner.flush(collection)
                await asyncio.sleep(0.5)
            except Exception:
                log.warning("ASTRA timing storage unavailable")
                await asyncio.sleep(30)
    finally:
        if _active is owner:
            _active = None
