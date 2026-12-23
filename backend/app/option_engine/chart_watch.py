"""Optional ASTRA chart evidence. Sample existing books after the raw journal commits.

Only price observations. Never manufacture transactions, use candle highs for bid
touches or fetch missing history. An interrupted sample is a gap.
"""

import asyncio
import logging

from . import expiry_data, simulation
from .capture import _until
from .config import GRACE_MS, SHARED_JOURNAL
from .local_fields import MODE
from .observation_store import digest
from .observer import identity
from .shadow_inputs import _ticks
from .terms import paise, require, stamp

VERSION = "astra-chart-watch-v1"
MAX_KEYS = 32
log = logging.getLogger(__name__)


def key(s, local):
    return f"{VERSION}:{identity(s, local=local)}"


class LiveBids:
    """One passive window per index, shared by both observation sources.

    The full feed includes temporary viewers whose ticks never reach the
    warehouse. Freeze only monitored keys before a later update can replace
    them. subscribe() is an in-process queue, never an upstream lease.
    """

    def __init__(self, stream):
        self.stream = stream
        self.scope = self.cutoff = None
        self.keys = set()
        self.watched, self.ticks = set(), {}

    def register(self, s, expiry, keys):
        if self.scope != (s.key, expiry):
            self.scope = s.key, expiry
            self.keys.clear()
        self.keys.update(keys)

    async def sample(self, s, book, minute, clock, sleep=asyncio.sleep):
        self.cutoff, self.watched, self.ticks = None, set(), {}
        if not book or not self.keys or self.scope != (s.key, book.get("expiry")):
            return
        at = s.at(minute) + GRACE_MS
        try:
            tokens = {t["instrument_key"] for t in book["terms"] if t["contract_key"] in self.keys}
            require(0 < len(tokens) <= MAX_KEYS * 2, "INVALID_CHART_SCOPE")
            await _until(at - 2500, clock, sleep)
            self.cutoff, self.watched = at, tokens
            before = self.stream.status()
            if clock() >= at - 2000 or not before.get("connected") or before.get("mode") != "full":
                return
            queue = self.stream.subscribe(max_queue=1024, instrument_keys=tokens)
            try:
                await _until(at, clock, sleep)
            finally:
                self.stream.unsubscribe(queue)
            after = self.stream.status()
            if (
                queue.dropped_count
                or not after.get("connected")
                or any(before.get(k) != after.get(k) for k in ("session_id", "reconnect_count", "mode"))
            ):
                return
            rows = [queue.get_nowait() for _ in range(queue.qsize())]
            rows = [r for r in rows if stamp(r.get("ingest_ts")) <= at]
            sockets = {r.get("stream_connection") for r in rows}
            if len(sockets) != 1 or not all(sockets):
                return
            # Keep only one validated tick per token until the decision commits.
            self.ticks = {
                key: {k: v for k, v in tick.items() if k in expiry_data.FIELDS}
                for key, tick in expiry_data.latest(rows, tokens, at).items()
            }
        except Exception as exc:
            log.warning("ASTRA %s bid window unavailable (%s)", s.symbol, type(exc).__name__)


async def record(db, s, source, book, inputs, clock, *, local, window=None):
    """One compact sample per watched contract per minute, shared by matching IDs."""
    scope = key(s, local)
    collection = db[SHARED_JOURNAL]
    old = await collection.find_one({"_id": scope}, {"head": 1, "keys": 1, "minute": 1, "expiry": 1})
    raw = source["result"]
    minute, front = raw["minute"], raw["expiry"]
    if not front or (old and (old["minute"] >= minute or old["expiry"] != front)):
        return False
    keys = list(old["keys"]) if old else []
    prior = set(keys)
    starts = {}
    for offer in sorted(raw["signals"], key=lambda o: o["signal_id"]):
        cid = offer["contract_key"]
        if cid not in keys and len(keys) < MAX_KEYS:
            keys.append(cid)
        if cid in keys:
            starts[offer["signal_id"]] = cid
    if not keys:
        return False
    at = s.at(minute) + GRACE_MS
    bids = {}
    if (
        prior
        and book
        and (book["symbol"], book["session"], book["expiry"]) == (s.symbol, s.day, front)
        and s.at(0) <= stamp(book.get("known_ms")) <= at
    ):
        terms = [
            t
            for t in book["terms"]
            if t["contract_key"] in prior
            and t["expiry"] == front
            and t["contract_key"] == t["instrument_key"] + "|" + front
        ]
        require(len({t["contract_key"] for t in terms}) == len(terms), "AMBIGUOUS_BOOK")
        # Prefer the cut's own sealed expiry book. Query only unwatched-by-expiry keys.
        books = {}
        for arm in ("S3", "S4"):
            frame = inputs.get(arm)
            if isinstance(frame, dict) and frame.get("received_ms") == at and frame.get("expiry") == front:
                books.update(frame.get("books", {}))
        missing = [t for t in terms if t["contract_key"] not in books]
        if missing and window and window.scope == (s.key, front) and window.cutoff == at:
            books.update(expiry_data._books(missing, window.ticks))
            # A missing, interrupted or invalid watched quote is a gap. Do
            # not substitute another version from the mutable tick archive.
            missing = [t for t in missing if t["instrument_key"] not in window.watched]
        if missing:
            ticks = await _ticks(db, {t["instrument_key"] for t in missing}, at)
            books.update(expiry_data._books(missing, ticks))
        for term in terms:
            cid = term["contract_key"]
            q = simulation.quote(books.get(cid), term, at, {}, entering=False)
            if q and q["contract_key"] == cid:
                bids[cid] = [q["bid_paise"], q["quote_ms"], q["received_ms"]]
    when = clock()
    require(at <= raw["decision_ms"] <= when < s.at(minute + 1), "LATE_CHART_SAMPLE")
    row = dict(minute=minute, recorded_ms=when, bids=bids, starts=starts)
    head = old["head"] if old else scope
    new_head = digest([head, source["checksum"], row])
    change = {
        "$set": dict(expiry=front, keys=keys, minute=minute, head=new_head),
        "$push": {"rows": dict(row, head=new_head)},
    }
    write = await collection.update_one(
        {"_id": scope, "head": head if old else {"$exists": False}}, change, upsert=not old
    )
    committed = bool(write.modified_count or write.upserted_id)
    if committed and window:
        window.register(s, front, keys)
    return committed


def _track(s, signal, rows):
    """After a measured target touch, show conditional protection, never claim an exit."""
    plan = signal["plan"]
    tick = plan.get("tick_paise")
    if not tick or not plan["stop"]:
        return dict(status="UNVERIFIED_TERMS")
    entry, floor = paise(plan["entry"]), paise(plan["stop"])
    targets = [paise(t["price"]) for t in plan["targets"]]
    name, cid = signal["strategy"], signal["contract_key"]
    peak = stages = samples = gaps = 0
    previous = None
    status = "AWAITING_BID"
    events = []
    for row in rows:
        minute, when = row["minute"], row["recorded_ms"]
        if previous is None:
            if row["starts"].get(signal["id"]) == cid and signal["decision_ms"] <= when:
                previous = minute
            continue
        gaps += minute - previous - 1
        previous = minute
        if cid not in row["bids"]:
            gaps += 1
            status = "BID_GAP"
            continue
        bid, quote, received = row["bids"][cid]
        at = s.at(minute) + GRACE_MS
        require(
            signal["decision_ms"] < quote <= received <= at <= when
            and at - 2000 <= quote
            and bid > 0
            and bid % tick == 0,
            "INVALID_CHART_QUOTE",
        )
        samples += 1
        status = "OBSERVING"
        peak = max(peak, bid)

        def mark(kind, price, **details):
            events.append(
                dict(
                    id=f"{signal['id']}:watch:{minute}:{kind}:{stages}",
                    kind=kind,
                    decision_ms=when,
                    quote_ms=quote,
                    received_ms=received,
                    bid=bid / 100,
                    price=price / 100,
                    **details,
                )
            )

        if bid <= floor:
            mark("stop", floor)
            status = "STOP_TOUCHED"
            break
        next_floor = floor
        while stages < len(targets) and bid >= targets[stages]:
            stages += 1
            mark("target", targets[stages - 1], stage=stages)
            next_floor = simulation.partial_floor(name, entry, tick, next_floor)
        next_floor = simulation.peak_trail(name, entry, peak, stages, tick, next_floor)
        if next_floor > floor:
            floor = next_floor
            mark("trail", floor)
    return dict(
        status=status if previous is not None else "UNMATCHED",
        samples=samples,
        gaps=gaps,
        events=events,
        contract_key=cid,
        signal_id=signal["id"],
        through_ms=when if previous is not None else None,
    )


def project(s, raw, doc, signals, cutoff, *, local):
    scope = key(s, local)
    require(doc["_id"] == scope, "CHART_SCOPE")
    sources = {r["result"]["minute"]: r for r in raw["steps"] if r["result"]["decision_ms"] <= cutoff}
    rows, head = [], scope
    for item in doc["rows"]:
        if item["recorded_ms"] > cutoff:
            break
        row = dict(item)
        expected = row.pop("head")
        minute = row["minute"]
        step = sources[minute]
        source = step["result"]
        require(
            (not rows or minute > rows[-1]["minute"])
            and source["expiry"] == doc["expiry"]
            and source["decision_ms"] <= row["recorded_ms"] < s.at(minute + 1)
            and digest([source, step["evidence"]]) == step["checksum"],
            "CHART_EVIDENCE_CHANGED",
        )
        head = digest([head, step["checksum"], row])
        require(expected == head, "CHART_CHAIN_CHANGED")
        rows.append(row)
    else:
        require(head == doc["head"], "CHART_HEAD_CHANGED")
    return {e["id"]: _track(s, e, rows) for e in signals if e.get("plan") and e["expiry"] == doc["expiry"]}


async def load(db, s, signals, docs, cutoff):
    async def lane(raw, local):
        selected = [e for e in signals if e["mode"] == (MODE if local else "strict")]
        if not raw or not selected:
            return {}
        try:
            doc = await asyncio.wait_for(db[SHARED_JOURNAL].find_one({"_id": key(s, local)}), 1)
            if not doc:
                return {}
            return await asyncio.to_thread(project, s, raw, doc, selected, cutoff, local=local)
        except Exception:
            return {e["id"]: dict(status="UNAVAILABLE") for e in selected}

    strict, local = await asyncio.gather(lane(docs[0], False), lane(docs[1], True))
    return {**strict, **local}
