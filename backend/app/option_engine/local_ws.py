"""Small, current-expiry WS viewer. A field's arrival and observed change are different facts."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from pymongo.errors import DuplicateKeyError

from .config import GRACE_MS, IST, MINUTE, OPEN, Session, broad_coverage, local_enabled, timing_grace
from .coordinator import now_ms
from .local_fields import AGE, GRACE, MAX_LAG, MODE, VERSION, limits, numeric
from .market import BOOKS, MAX_TERMS, discard_after
from .policy import WINDOWS
from .terms import require, stamp

log = logging.getLogger(__name__)
RESERVE = 200
BATCH = 200
LIMIT = 1500
SEAL_MS = 1000


def boundaries(s, expiry):
    # Include S2's first comparison point. S4 takes its own post-close book.
    times = [s.at(m) for m in range(570, WINDOWS["S1"][1], 5)]
    if expiry == s.day:
        times.extend(s.at(m) + GRACE_MS for m in range(*WINDOWS["S4"]))
    return sorted(times)


class Tracker:
    """Memory bounded by listed contracts. No prices, historical ticks or raw depth retained."""

    def __init__(self, s, book):
        self.s, self.expiry, self.known = s, book["expiry"], stamp(book["known_ms"])
        self.policy = GRACE if timing_grace() else None
        self.ages, self.lag = limits(self.policy)
        self.book = book
        self.start = max(s.at(OPEN), self.known)
        self.times = boundaries(s, self.expiry)
        self.sealed = 0
        require(
            s.regular
            and book["session"] == s.day
            and book["symbol"] == s.symbol
            and s.day <= self.expiry
            and s.at(0) <= self.known < s.at(1440)
            and 0 < len(book["terms"]) <= MAX_TERMS,
            "INVALID_LOCAL_MASTER",
        )
        self.keys = {}
        self.sides = {}
        self.subscribed = 0
        for t in book["terms"]:
            token, key = t["instrument_key"], t["contract_key"]
            require(
                t["symbol"] == s.symbol
                and t["expiry"] == self.expiry
                and token.startswith(s.study.segment + "|")
                and token.split("|", 1)[1].isdigit()
                and key == token + "|" + self.expiry
                and token not in self.keys,
                "INVALID_LOCAL_CONTRACT",
            )
            self.keys[token] = key
            self.sides[key] = t["side"]
        self.gap()

    def gap(self):
        self.connection = None
        self.last = {}
        self.fields = {name: {} for name in AGE}
        self.oi_runs = {}

    def _clear(self, key):
        for rows in self.fields.values():
            rows.pop(key, None)

    def push(self, tick):
        key = self.keys.get(tick.get("instrument_key"))
        if not key:
            return
        seen, frame = stamp(tick.get("ingest_ts")), stamp(tick.get("received_ts"))
        cid, start = tick.get("stream_connection"), stamp(tick.get("stream_connected_ms"))
        if self.connection and (cid, start) != self.connection:
            # A new connection invalidates the whole index, even if its first frame
            # is a snapshot for a different strike. Never return to an older run.
            if not isinstance(cid, str) or not cid or start < self.connection[1]:
                self._clear(key)
                return
            self.gap()
        if (
            not self.start <= seen <= self.times[-1]
            or seen <= self.sealed
            or not 0 < start <= seen
            or not isinstance(cid, str)
            or not cid
            or tick.get("source") != "upstox_ws_v3"
            or tick.get("mode") != "full"
            or tick.get("initial_snapshot") is not False
            or tick.get("inferred_clock")
            or tick.get("contract_key", key) != key
            or tick.get("expiry_date", self.expiry) != self.expiry
            or not seen - self.lag <= frame <= seen
        ):
            self._clear(key)
            return
        if self.connection is None:
            self.connection = cid, start
        greeks = tick.get("option_greeks")
        oi = numeric("oi", tick.get("open_interest"))
        delta = numeric("delta", greeks.get("delta") if isinstance(greeks, dict) else None)
        observation = (seen, frame, oi, delta)
        previous = self.last.get(key)
        if previous:
            if previous == observation:
                return
            if seen <= previous[0] or frame <= previous[1]:
                self._clear(key)
                return
        self.last[key] = observation
        for field, value in (("oi", oi), ("delta", delta)):
            rows = self.fields[field]
            old = rows.get(key)
            if value is None:
                rows.pop(key, None)
                continue
            if old and seen - old["seen_ms"] > self.ages[field]:
                old = None
            rows[key] = dict(
                field=field,
                value=value,
                contract_key=key,
                timestamp_source=MODE,
                connection=cid,
                stream_connected_ms=start,
                frame_ms=frame,
                seen_ms=seen,
                first_ms=old["first_ms"] if old else seen,
                changed_ms=(seen if old["value"] != value else old["changed_ms"]) if old else None,
                feed_continuous=bool(old),
            )
            if self.policy:
                rows[key]["timing_policy"] = self.policy

    def snapshot(self, cutoff):
        summary = dict(as_of_ms=cutoff, listed=len(self.keys), continuous=False, subscribed=self.subscribed)
        if self.policy:
            summary["timing_policy"] = self.policy
        for side in ("CE", "PE"):
            summary["listed_" + side.lower()] = sum(v == side for v in self.sides.values())
        sample = {}
        for name, records in self.fields.items():
            rows = {
                key: row for key, row in records.items() if cutoff - self.ages[name] <= row["seen_ms"] <= cutoff
            }
            changes = [row["changed_ms"] for row in rows.values() if row["changed_ms"] is not None]
            summary[name + "_seen"] = len(rows)
            summary[name + "_changed"] = len(changes)
            summary["last_" + name + "_seen_ms"] = max((r["seen_ms"] for r in rows.values()), default=None)
            summary["last_" + name + "_change_ms"] = max(changes, default=None)
            sample[name] = {k: v for k, v in rows.items() if v["feed_continuous"]}
            if self.policy:
                summary[name + "_grace"] = sum(
                    cutoff - v["seen_ms"] > AGE[name] or v["seen_ms"] - v["frame_ms"] > MAX_LAG
                    for v in sample[name].values()
                )
            for side in ("CE", "PE"):
                # Count distinct, repeated field publications separately from first sightings.
                summary[name + "_" + side.lower()] = sum(self.sides[k] == side for k in sample[name])
            summary["continuous"] |= bool(sample[name])
        return dict(summary=summary, **sample)


def _id(s, expiry, cutoff):
    return f"{VERSION}:{s.symbol}:{s.day}:{expiry}:{cutoff}"


async def seal(db, tracker, cutoff, clock=now_ms):
    now, s = clock(), tracker.s
    if (
        not local_enabled()
        or cutoff not in tracker.times
        or not cutoff <= now <= cutoff + SEAL_MS
        or cutoff <= tracker.sealed
        or tracker.start > cutoff
    ):
        return False
    tracker.sealed = cutoff
    sample = tracker.snapshot(cutoff)
    runs = None
    if cutoff % MINUTE == 0:
        # Keep just the continuity identifiers, never a second price/OI tape.
        runs = {
            k: (v["connection"], v["stream_connected_ms"], v["first_ms"]) for k, v in sample["oi"].items()
        }
        earlier = tracker.oi_runs.get(cutoff - 15 * MINUTE, {})
        sample["summary"]["oi_pairs"] = sum(earlier.get(k) == v for k, v in runs.items())
    try:
        await db[BOOKS].insert_one(
            dict(
                _id=_id(s, tracker.expiry, cutoff),
                mode=MODE,
                symbol=s.symbol,
                session=s.day,
                expiry=tracker.expiry,
                master_ms=tracker.known,
                cutoff=cutoff,
                sealed_ms=now,
                astra_discard_after=discard_after(s, tracker.expiry),
                **sample,
            )
        )
        if runs is not None:
            tracker.oi_runs = {t: v for t, v in tracker.oi_runs.items() if t > cutoff - 15 * MINUTE}
            tracker.oi_runs[cutoff] = runs
        return True
    except DuplicateKeyError:
        return False


async def read(cut, now, *, clock=None):
    """One immutable sample per decision boundary. No later read, strict or HTTP fallback."""
    s = cut.s

    async def sample(at):
        query = {"_id": _id(s, cut.expiry, at)}
        row = await cut.db[BOOKS].find_one(query)
        # S4 can wake 250 ms after the cut. Only wait for that immutable
        # boundary to be committed. Neither strict nor the field cutoff moves.
        if not row and clock and at == cut.now and now < at + SEAL_MS:
            delay = (at + SEAL_MS + 50 - clock()) / 1000
            if 0 < delay <= 1.05:
                await asyncio.sleep(delay)
            row = await cut.db[BOOKS].find_one(query)
        if not row:
            return {}
        require(
            row["mode"] == MODE
            and (row["symbol"], row["session"], row["expiry"]) == (s.symbol, s.day, cut.expiry)
            and row["master_ms"] == cut.master_ms
            and row["cutoff"] == row["summary"]["as_of_ms"] == at
            and at <= stamp(row["sealed_ms"]) <= min(at + SEAL_MS, clock() if clock else now)
            and row["summary"]["listed"] == len(cut.terms),
            "INVALID_LOCAL_RECEIPT",
        )
        return row

    current, prior, expiry = {}, {}, {}
    if cut.minute % 5 == 0 and cut.minute < WINDOWS["S1"][1]:
        current = await sample(cut.end)
        if WINDOWS["S2"][0] <= cut.minute < WINDOWS["S2"][1]:
            prior = await sample(cut.end - 15 * MINUTE)
    if cut.expiry == s.day and cut.minute in range(*WINDOWS["S4"]):
        expiry = await sample(cut.now)
    return dict(current=current, prior=prior, expiry=expiry)


async def _drain(db, stream, tracker, queue, clock):
    drops = queue.dropped_count
    status = stream.status()
    session = status.get("session_id"), status.get("reconnect_count")
    connection = tracker.connection
    for cutoff in tracker.times:
        if cutoff <= clock():
            continue
        while local_enabled():
            # Freeze before consuming any post-cut tick, even when the queue is saturated.
            wait = (cutoff - clock()) / 1000
            tick = None
            if wait > 0:
                try:
                    tick = await asyncio.wait_for(queue.get(), min(wait, 1.0))
                except asyncio.TimeoutError:
                    pass
            if drops != queue.dropped_count:
                tracker.gap()
                drops = queue.dropped_count
                while not queue.empty():
                    queue.get_nowait()
                tick = None
            idle = tick is None
            if idle and not queue.empty():
                tick = queue.get_nowait()
            while tick is not None and stamp(tick.get("ingest_ts")) <= cutoff:
                tracker.push(tick)
                tick = None if queue.empty() else queue.get_nowait()
            due = clock() >= cutoff
            if idle or due or tracker.connection != connection:
                status = stream.status()
                require(status.get("connected") and status.get("mode") == "full", "LOCAL_DISCONNECTED")
                current = status.get("session_id"), status.get("reconnect_count")
                # A reconnect can finish between polls without publishing this index. Even
                # a different queued socket may predate the latest restart. Start fresh.
                if current != session:
                    tracker.gap()
                    tick = None
                    while not queue.empty():
                        queue.get_nowait()
                session, connection = current, tracker.connection
            if due:
                tracker.subscribed = len(tracker.keys.keys() & set(status.get("instrument_keys", ())))
                await seal(db, tracker, cutoff, clock)
                if tick is not None:
                    tracker.push(tick)
                break
            if tick is not None:  # Ingestion time in the future relative to our own clock.
                tracker.gap()
        else:
            return


async def _wanted(db, tracker, now):
    """Scope temporary subscriptions independently of signal eligibility."""
    from .market_inputs import anchor, nearest

    s = tracker.s
    if broad_coverage():
        return set(tracker.keys)
    if tracker.known > s.at(OPEN) or now >= s.at(WINDOWS["S1"][1]):
        # Mid-session startup cannot reconstruct the open. S4 already owns its book viewer.
        return set()
    manifest = await db.astra_directional_manifest.find_one(
        {
            "_id": f"{s.symbol}:{s.day}",
            "expiry": tracker.expiry,
            "symbol": s.symbol,
            "session": s.day,
            "schema": "astra-manifest-v1",
            "known_ms": {"$gte": s.at(0), "$lte": s.at(OPEN)},
            "cycle.expiry": tracker.expiry,
        },
        {"_id": 1},
    )
    if manifest:
        return set(tracker.keys)
    spot = await anchor(db, s, now)
    if not spot and now < s.at(570):
        return None  # The spot feed may still be starting up. Retry before the first cut.
    selected = nearest(tracker.book, spot, 41)
    return {token for token, key in tracker.keys.items() if key in selected}


async def watch(db, stream, tracker, clock=now_ms):
    """Temporary viewers only. Do not configure, persist, start or stop the upstream connection."""
    if not local_enabled() or not tracker.start <= clock() < tracker.times[-1]:
        return
    status = stream.status()
    if not status.get("connected") or status.get("mode") != "full":
        return
    keys = await _wanted(db, tracker, clock())
    if keys is None:
        return
    leases = []
    try:
        # Reserve capacity for regular consumers. Prefer the active strikes
        # under pressure, keeping every listed term in the ranking denominator.
        existing = set(status["instrument_keys"])
        remaining = max(0, LIMIT - RESERVE - len(existing))
        if broad_coverage() and len(keys - existing) > remaining:
            from .market_inputs import anchor

            spot = await anchor(db, tracker.s, clock())
            if spot:
                by_distance = sorted(
                    tracker.book["terms"],
                    key=lambda t: (abs(t["strike_paise"] - spot), t["strike_paise"], t["side"]),
                )
                pending = [t["instrument_key"] for t in by_distance if t["instrument_key"] not in existing]
                keys = set(pending[:remaining]) | (keys & existing)
            else:
                keys &= existing
        if len(set(status["instrument_keys"]) | keys) <= LIMIT - RESERVE:
            ordered = sorted(keys)
            for pos in range(0, len(ordered), BATCH):
                batch = ordered[pos : pos + BATCH]
                if len(set(stream.status()["instrument_keys"]) | set(batch)) > LIMIT - RESERVE:
                    break
                leases.append(await asyncio.wait_for(stream.acquire_quote_batch(batch), 3))
        # Reserve option coverage first. A failed optional viewer cannot tear down the
        # OI/delta viewer or change its denominator, persistent keys, or tick filter.
        from .config import market_inputs
        if market_inputs():
            from .market_inputs import _manifest, support_tokens
            try:
                manifest = await asyncio.wait_for(_manifest(db, tracker.s, tracker.expiry), 0.5)
                support = support_tokens(tracker.s, tracker.book, manifest)
                existing = set(stream.status().get("instrument_keys", ()))
                if len(existing | support.keys()) <= LIMIT - RESERVE:
                    leases.append(await asyncio.wait_for(stream.acquire_quote_batch(sorted(support)), 2))
            except Exception as exc:
                log.warning("ASTRA %s optional support viewer unavailable (%s)", tracker.s.key, type(exc).__name__)
        tracker.subscribed = len(tracker.keys.keys() & set(stream.status().get("instrument_keys", ())))
        # This filter is process-local. It also sees independently owned chart and expiry viewers.
        queue = stream.subscribe(max_queue=8192, instrument_keys=set(tracker.keys))
        try:
            await _drain(db, stream, tracker, queue, clock)
        finally:
            stream.unsubscribe(queue)
    finally:
        for lease in reversed(leases):
            try:
                await stream.release_quote_batch(lease)
            except Exception as exc:
                log.warning("ASTRA local viewer release failed (%s)", type(exc).__name__)


async def run(db, stream, symbol):
    while local_enabled():
        now = now_ms()
        s = Session(symbol, datetime.fromtimestamp(now / 1000, IST).date().isoformat())
        if s.regular and s.at(OPEN) <= now < s.at(WINDOWS["S4"][1]):
            try:
                book = await db[BOOKS].find_one({"_id": f"market-v1:{symbol}:{s.day}"})
                if book:
                    await watch(db, stream, Tracker(s, book))
            except Exception as exc:
                log.warning("ASTRA %s local viewer interrupted (%s)", symbol, type(exc).__name__)
        await asyncio.sleep(10)
