"""One bounded, observation-only consumer of the existing full quote stream.

Signal publication, feed handling, persistence and chart delivery run independently.
There is no bid archive, retrospective price substitution or execution client.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime

from app.session_spec import OPTIONS, session_spec
from .chart_levels import price_plan
from .config import IST, OPEN, STUDIES, Session, tick_watch_enabled
from .coordinator import now_ms
from .local_ws import LIMIT, RESERVE
from .intrabar import Previews
from .minute_price import Early
from .local_fields import MODE
from . import watch_rules
from .terms import require
from .tick_levels import COLLECTION, VERSION, SILENCE_MS, Track, book_for, scope

log = logging.getLogger(__name__)
_active = None
MAX_QUEUE = 8192


def needs_feed(stream, now):
    """Only a verified, still-open track can extend its own shared quote socket."""
    owner = _active
    if owner is None or owner.stream is not stream or not tick_watch_enabled():
        return False
    # The immutable track spec already carries the dated, contract-specific
    # close. A saved BID_GAP still needs the socket so fresh bids may resume.
    return any(
        item.active and item.spec["decision_ms"] <= now < item.spec["close"]
        for item in owner.tracks.values()
    )


def master(db, s, book):
    if _active is not None and _active.db is db:
        _active.books[s.symbol] = book


def preview_view(db, s, cutoff):
    owner = _active
    current = (owner is not None and owner.db is db and s.regular
               and s.at(OPEN) <= cutoff < s.at(900) and 0 <= now_ms() - cutoff <= SILENCE_MS)
    return dict(watch_stream=current, watch_events=owner.preview.snapshot(s, cutoff) if current else [],
                early_events=owner.early.visible(s, cutoff) if current else [])


def minute_ready(db, s, minute):
    if _active is not None and _active.db is db and minute % 5:
        _active.early.notify(s, minute)


def chart_changed(db, s):
    if _active is not None and _active.db is db:
        _active.preview.commits[s.symbol] = (s.day, now_ms())
        _active.sequence += 1


def pinned(db, s, state, events):
    owner = _active
    if owner is None or owner.db is not db:
        return
    try:
        sides = {e["side"] for e in events if e["kind"] == "signal"}
        owner.preview.replace(s, "S5", "strict", list(watch_rules.pinned(s, state)), now_ms(), sides)
        owner.index()
    except Exception as exc:
        log.warning("ASTRA S5 preview unavailable (%s)", type(exc).__name__)


async def sealed(db, s, packet, result, states, local):
    """Notify chart readers after durable publication, never from an intrabar transition."""
    owner = _active
    if owner is None or owner.db is not db:
        return
    chart_changed(db, s)
    mode = MODE if local else "strict"
    try:
        owner.early.retire(s, mode, packet["minute"])
        for name, frame in packet["inputs"].items():
            if name == "S5" or frame == "AWAITING_5M":
                continue
            sides = {o["side"] for o in result["signals"] if o["strategy"] == name}
            levels = []
            if name in states and isinstance(frame, dict):
                try:
                    levels = await asyncio.to_thread(
                        lambda: list(watch_rules.shared(s, name, states[name], packet, local))
                    )
                except (ValueError, TypeError, IndexError, KeyError, AttributeError, ArithmeticError) as exc:
                    log.debug("ASTRA %s preview unavailable (%s)", name, type(exc).__name__)
            owner.preview.replace(s, name, mode, levels, now_ms(), sides)
        owner.index()
    except Exception as exc:
        log.warning("ASTRA preview deferred (%s)", type(exc).__name__)


def confirmed(db, s, events, book=None):
    """Synchronous, post-commit notification. Never wait for an optional consumer."""
    owner = _active
    if owner is None or owner.db is not db:
        return
    for raw in events:
        if raw.get("kind") != "signal":
            continue
        try:
            owner.add(s, raw, book or owner.books.get(s.symbol), now_ms())
        except Exception as exc:
            owner.retry[s.symbol] = 0
            log.warning("ASTRA bid registration deferred for %s (%s)", s.symbol, type(exc).__name__)


class Watch:
    def __init__(self, db, stream):
        self.db, self.stream = db, stream
        self.books, self.tracks, self.by_token = {}, {}, {}
        self.queue = self.connection = self.lease = None
        self.leased = set()
        self.retry = {}
        self.reconcile_day = {}
        self.next_lease = 0
        self.sequence = 0
        self.last_check = 0
        self.lease_changed = asyncio.Event()
        self.preview = Previews()
        self.early = Early()

    def index(self):
        buckets = {}
        for item in self.tracks.values():
            if item.active:
                buckets.setdefault(item.spec["instrument_key"], []).append(item)
        for token in self.preview.tokens():
            buckets.setdefault(token, [])
        if buckets and self.queue is None:
            self.queue = self.stream.subscribe(max_queue=MAX_QUEUE, instrument_keys=buckets)
        elif not buckets and self.queue is not None:
            self.stream.unsubscribe(self.queue)
            self.queue = None
        elif self.queue is not None and buckets.keys() != self.by_token.keys():
            self.stream.update_subscriber_keys(self.queue, buckets)
        if buckets.keys() != self.by_token.keys():
            self.lease_changed.set()
        self.by_token = buckets
        self.sequence += 1

    def add(self, s, raw, book, now):
        if raw["id"] in self.tracks:
            return
        require(
            book
            and book["session"] == s.day
            and book["symbol"] == s.symbol
            and book["expiry"] == raw["expiry"],
            "NO_CURRENT_MASTER",
        )
        event = dict(raw)
        if event["strategy"] == "S5":
            event.update(
                contract_key=raw["evidence"]["contract_key"],
                mode="strict",
                signal_id=raw["id"],
                details={"premium_basis": "Closed option candle"},
            )
        terms = [t for t in book["terms"] if t["contract_key"] == event["contract_key"]]
        event["plan"] = price_plan(s, event, terms, book["known_ms"])
        spec = scope(s, event)
        require(spec["decision_ms"] <= now < spec["close"], "NOT_CURRENT_SESSION")
        self.tracks[event["id"]] = Track(spec, now)
        self.index()

    def interrupt(self, now, reason):
        self.preview.gap(now)
        for items in self.by_token.values():
            for item in items:
                item.gap(now, reason)
        self.sequence += 1

    def drain(self, now):
        """Process in delivery order, never select just the last bid in a batch."""
        q = self.queue
        if q is None:
            return
        if q.dropped_count:
            self.interrupt(now, "QUEUE_OVERFLOW")
            q.dropped_count = 0
        retire = False
        for _ in range(min(256, q.qsize())):
            row = q.get_nowait()
            q.task_done()
            if self.preview.levels:
                try:
                    self.preview.accept(row, now)
                except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
                    # A malformed preview cannot suppress the confirmed bid lifecycle.
                    self.preview.gap(now)
            for item in self.by_token.get(row.get("instrument_key"), ()):
                if not item.active:
                    continue
                try:
                    item.apply(book_for(item.spec, row), now)
                except Exception:
                    item.gap(now, "INVALID_BOOK")
                retire |= not item.active
                self.sequence += 1
        if retire:
            self.index()

    def check(self, now):
        if self.preview.check(now):
            self.index()
        if not self.by_token:
            self.connection = None
            return
        status = self.stream.status()
        current = (status.get("session_id"), status.get("reconnect_count"))
        connected = status.get("connected") and status.get("mode") == "full"
        if not connected:
            self.preview.gap(now)
        if self.connection is not None and current != self.connection:
            self.interrupt(now, "RECONNECT")
        self.connection = current
        retire = False
        for items in self.by_token.values():
            for item in items:
                if now >= item.spec["close"]:
                    item.close(now)
                    retire = True
                elif (
                    not connected
                    or now - (item.state["received_ms"] or item.spec["decision_ms"]) > SILENCE_MS
                ):
                    if item.state["status"] != "BID_GAP":
                        item.gap(now, "DISCONNECTED" if not connected else "QUOTE_SILENCE")
                        self.sequence += 1
        if retire:
            self.index()

    async def lease_once(self, now):
        # Hold the union across indices. A changed shortlist must never evict
        # a confirmed contract or take over another consumer's subscription.
        wanted = set(self.by_token)
        if self.lease and not wanted:
            lease, self.lease, self.leased = self.lease, None, set()
            await self.stream.release_quote_batch(lease)
            return
        if not wanted or now < self.next_lease:
            return
        status = self.stream.status()
        if not status.get("connected") or status.get("mode") != "full":
            return
        present = set(status["instrument_keys"])
        if self.leased == wanted and wanted <= present:
            return
        self.next_lease = now + 2000
        priority = lambda key: (not self.by_token[key], key)
        additions = sorted(wanted - present, key=priority)[: max(0, LIMIT - RESERVE - len(present))]
        desired = set(sorted((wanted & present) | set(additions), key=priority)[:200])
        if not desired or (desired == self.leased and desired <= present):
            return
        new = await self.stream.acquire_quote_batch(sorted(desired))
        old, self.lease, self.leased = self.lease, new, desired
        if old:
            await self.stream.release_quote_batch(old)

    async def save(self, now, *, force=False):
        for key, item in list(self.tracks.items()):
            if item.dirty and (force or item.urgent or now - item.saved_ms >= 3000):
                try:
                    await asyncio.wait_for(item.flush(self.db, now), 2)
                    if force and item.dirty:
                        await asyncio.wait_for(item.flush(self.db, now), 2)
                except Exception as exc:
                    log.warning("ASTRA bid checkpoint deferred (%s)", type(exc).__name__)
            if not item.active and not item.dirty and now >= item.spec["close"] + 60_000:
                self.tracks.pop(key, None)
                self.sequence += 1

    async def restore(self, s, now):
        """Recover only verified IDs and their compact states. Never replay mutable quotes."""
        from .live_view import load as read

        view = await read(self.db, s, now, include_ticks=False, session_scope=False)
        specs = {}
        for event in view["events"]:
            if (
                event["kind"] == "signal"
                and event["id"] not in self.tracks
                and event.get("plan", {}).get("tick_paise")
            ):
                try:
                    spec = scope(s, event)
                except (ValueError, KeyError, TypeError):
                    log.warning("ASTRA refused incomplete %s bid terms", s.symbol)
                    continue
                if now < spec["close"]:
                    specs[spec["id"]] = spec
        docs = await _saved(self.db, specs)
        for key, spec in specs.items():
            if key in self.tracks:
                continue
            doc = docs.get(VERSION + ":" + key)
            try:
                item = Track.restore(spec, doc) if doc else Track(spec, now)
                require(item.state["through_ms"] <= now, "FUTURE_CHECKPOINT")
            except (ValueError, TypeError, KeyError):
                log.warning("ASTRA refused invalid %s bid checkpoint", s.symbol)
                continue
            item.gap(now, "RESTART" if doc else "UNOBSERVED_INTERVAL")
            self.tracks[key] = item
        if specs:
            self.index()

    async def reconcile(self, now):
        day = datetime.fromtimestamp(now / 1000, IST).date().isoformat()
        for symbol in STUDIES:
            s = Session(symbol, day)
            if self.reconcile_day.get(symbol) != day:
                self.reconcile_day[symbol] = day
                self.retry[symbol] = 0
                if self.books.get(symbol, {}).get("session") != day:
                    self.books.pop(symbol, None)
            if not (
                s.regular
                and s.at(OPEN) <= now < s.at(session_spec(day, OPTIONS).close_min)
                and now >= self.retry[symbol]
            ):
                continue
            # Clean operation uses the post-commit hooks. Periodic recovery
            # covers an ambiguous journal acknowledgement without reading all
            # research receipts on every minute boundary.
            self.retry[symbol] = now + 300_000
            try:
                await asyncio.wait_for(self.restore(s, now), 8)
            except Exception as exc:
                self.retry[symbol] = now + 15_000
                log.warning("ASTRA %s bid recovery deferred (%s)", symbol, type(exc).__name__)

    async def loop(self, fn, period, wake=None):
        while tick_watch_enabled():
            try:
                if wake is not None:
                    wake.clear()
                await fn(now_ms())
            except Exception as exc:
                log.warning("ASTRA bid %s deferred (%s)", fn.__name__, type(exc).__name__)
                await asyncio.sleep(1)
            if wake is not None:
                try:
                    await asyncio.wait_for(wake.wait(), period)
                except TimeoutError:
                    pass
            else:
                await asyncio.sleep(period)

    async def closed_prices(self, now):
        await self.early.poll(self, now_ms)

    async def consume(self):
        while tick_watch_enabled():
            try:
                now = now_ms()
                self.drain(now)
                if self.last_check + 500 <= now:
                    self.check(now)
                    self.last_check = now
                await asyncio.sleep(
                    0 if self.queue and not self.queue.empty() else 0.015 if self.by_token else 0.1
                )
            except Exception as exc:
                log.warning("ASTRA bid stream interrupted (%s)", type(exc).__name__)
                self.interrupt(now_ms(), "WATCH_INTERRUPTED")
                await asyncio.sleep(1)

    async def shutdown(self):
        if self.queue is not None:
            while self.queue and not self.queue.empty():
                self.drain(now_ms())
            if self.queue is not None:
                self.stream.unsubscribe(self.queue)
            self.queue = None
        if self.lease:
            await self.stream.release_quote_batch(self.lease)
            self.lease = None
        self.interrupt(now_ms(), "SHUTDOWN")
        await self.save(now_ms(), force=True)


async def run(db, stream):
    global _active
    owner = _active = Watch(db, stream)
    tasks = [
        asyncio.create_task(job)
        for job in (
            owner.consume(),
            owner.loop(owner.closed_prices, 0.25, owner.early.wake),
            owner.loop(owner.save, 0.2),
            owner.loop(owner.lease_once, 0.5, owner.lease_changed),
            owner.loop(owner.reconcile, 5),
        )
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        _active = None
        for job in tasks:
            job.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await asyncio.wait_for(owner.shutdown(), 4)
        except Exception as exc:
            log.warning("ASTRA bid shutdown interrupted (%s)", type(exc).__name__)


async def _saved(db, keys):
    if not keys:
        return {}
    ids = [VERSION + ":" + key for key in keys]
    rows = await db[COLLECTION].find({"_id": {"$in": ids}}).to_list(length=len(ids))
    return {row["_id"]: row for row in rows}


async def load(db, s, signals, cutoff):
    owner = _active if _active is not None and _active.db is db else None
    missing, updates = {}, {}
    for event in signals:
        key = event["id"]
        if event["decision_ms"] > cutoff or not event.get("plan", {}).get("tick_paise"):
            continue
        try:
            p = scope(s, event)
            item = owner.tracks.get(key) if owner else None
            if item:
                require(item.spec == p, "SIGNAL_CHANGED")
                updates[key] = item.view(cutoff)
            else:
                missing[key] = p
        except (KeyError, TypeError, ValueError):
            updates[key] = {"status": "UNAVAILABLE"}
    try:
        docs = await asyncio.wait_for(_saved(db, missing), 2)
    except Exception:
        updates.update({key: {"status": "UNAVAILABLE"} for key in missing})
        return updates
    for key, spec in missing.items():
        if VERSION + ":" + key not in docs:
            continue
        try:
            restored = Track.restore(spec, docs[VERSION + ":" + key])
            updates[key] = restored.view(cutoff)
        except (KeyError, TypeError, ValueError, IndexError):
            updates[key] = {"status": "UNAVAILABLE"}
    return updates


async def messages(db, s, *, session_scope=False):
    """UI coalescing only. Slow clients never backpressure the receiver."""
    from . import session_strategies
    schedule, scope_minute = (), None
    last, heartbeat = None, 0
    while tick_watch_enabled():
        now = now_ms()
        if now >= s.at(1440):
            return
        if session_scope and scope_minute != now // 60000:
            # Read once per minute, outside the receiver. An empty snapshot
            # also clears a watch whose strategy was just paused.
            schedule, _ = await session_strategies.read(db, s)
            scope_minute, last = now // 60000, None
        owner = _active
        if owner is not None and owner.db is db and (
            last != (owner.sequence, owner.preview.generation)
            or (owner.preview.events and now - heartbeat >= 2000)
        ):
            last = (owner.sequence, owner.preview.generation)
            rows = {
                key: item.view(now)
                for key, item in owner.tracks.items()
                if item.spec["symbol"] == s.symbol
                and item.spec["session"] == s.day
                and item.spec["decision_ms"] <= now
                and (not schedule or session_strategies.include(schedule, item.spec))
            }
            day, stamp = owner.preview.commits.get(s.symbol, (None, None))
            body = dict(symbol=s.symbol, session=s.day, as_of_ms=now, tick_updates=rows,
                        watch_events=session_strategies.previews(schedule, owner.preview.snapshot(s, now), now),
                        receipt_ms=stamp if day == s.day else None)
            yield "data: " + json.dumps(body, separators=(",", ":"), allow_nan=False) + "\n\n"
            heartbeat = now
        elif now - heartbeat >= 15000:
            yield ": keepalive\n\n"
            heartbeat = now
        await asyncio.sleep(0.05 if owner and owner.preview.levels else 0.25)
