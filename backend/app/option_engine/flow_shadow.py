"""Post-decision ASTRA diagnostics. No network feeds, votes, orders or chart events."""

import asyncio
import logging
from collections import defaultdict, deque
from datetime import datetime
from statistics import median

from app.chain_snapshot import CHAIN_SOURCE

from . import flow_features as pressure, latency
from .config import IST, MINUTE, OPEN, STUDIES, Session, tick_watch_enabled
from .market import BOOKS
from .terms import MissingEvidence, paise, require, stamp

log = logging.getLogger(__name__)
COLLECTION = "astra_flow_shadow_v1"
KINDS = ("setup", "armed", "watch", "early", "shadow", "signal")


def _pair(s, event, master):
    """Resolve the original option, never pick a new side or re-centre on ATM."""
    at, c = event["decision_ms"], event["contract"]
    token, side, exp = c["instrument_key"], c["side"], c["expiry"]
    require(s.at(OPEN) <= at < s.at(16*60) and side in ("CE", "PE") and paise(c["strike"])
            and isinstance(exp, str) and exp >= s.day and isinstance(token, str)
            and token.startswith(s.study.segment + "|") and token.split("|", 1)[1].isdigit()
            and c["contract_key"] == token + "|" + exp, "INVALID_CANDIDATE")
    require(master and master["session"] == s.day and master["symbol"] == s.symbol
            and master["expiry"] == exp and s.at(0) <= stamp(master["known_ms"]) <= at,
            "NO_DATED_MASTER")
    legs = [t for t in master["terms"] if t["strike"] == c["strike"]]
    opposite = "PE" if side == "CE" else "CE"
    require(len(legs) == 2 and {t["side"] for t in legs} == {side, opposite}
            and all(t["symbol"] == s.symbol and t["expiry"] == exp
                    and t["instrument_key"].startswith(s.study.segment+"|")
                    and t["contract_key"] == t["instrument_key"] + "|" + exp
                    and t["strike_paise"] == paise(c["strike"])
                    and type(t["lot_size"]) is int and t["lot_size"] > 0 for t in legs),
            "UNVERIFIED_PAIR")
    own, other = sorted(legs, key=lambda t: t["side"] != side)
    require(own["instrument_key"] == token != other["instrument_key"]
            and other["instrument_key"].split("|", 1)[1].isdigit()
            and own["lot_size"] == other["lot_size"], "CONTRACT_MISMATCH")
    return other["instrument_key"], own["lot_size"]


def premium(s, c, at, snapshots):
    """Flow v2 cadence. Use the prior signed delta to explain the subsequent move."""
    rows = sorted((r for r in snapshots if 0 < stamp(r.get("received_at_ms")) <= at),
                  key=lambda r: r["received_at_ms"])[-3:]
    require(len(rows) == 3 and all(pressure.usable_chain(r, s.symbol, s.day) and r["source"] == CHAIN_SOURCE
            and r["expiry_date"] == c["expiry"] for r in rows), "CHAIN_GAP")
    require(at - rows[-1]["captured_at_ms"] <= 90_000 and all(
        30_000 <= b["captured_at_ms"] - a["captured_at_ms"] <= 90_000
        for a, b in zip(rows, rows[1:])), "CHAIN_CADENCE")
    legs = []
    for r in rows:
        matches = [x.get(c["side"].lower()) for x in r["strikes"] if x.get("strike") == c["strike"]]
        require(len(matches) == 1 and matches[0] and matches[0].get("instrument_key") == c["instrument_key"]
                and pressure.positive(matches[0].get("ltp")), "CHAIN_CONTRACT_GAP")
        legs.append(matches[0])
    delta = legs[-2].get("delta")
    if "delta_ms" in legs[-2]:
        require(s.at(OPEN) <= stamp(legs[-2]["delta_ms"]) <= rows[-2]["received_at_ms"],
                "INVALID_DELTA_CLOCK")
    require(pressure.number(delta) and 0 < delta * (1 if c["side"] == "CE" else -1) <= 1, "NO_SIGNED_DELTA")
    change = legs[-1]["ltp"] - legs[-2]["ltp"]
    move = rows[-1]["spot"] - rows[-2]["spot"]
    implied = move * delta
    return dict(state="OBSERVED", source="chain_snapshot", received_ms=[r["received_at_ms"] for r in rows],
                age_ms=at - rows[-1]["received_at_ms"], prior_delta=delta, spot_change=round(move, 4),
                premium_change=round(change, 4), change_bp=round(10000*change/legs[-2]["ltp"], 2),
                implied_change=round(implied, 6), excess=round(change - implied, 6),
                outpaced=change > max(implied, .01*legs[-2]["ltp"]))


def liquidity(s, token, opposite, lot, at, ticks):
    """Thirty seconds of the same underlying and option pair on one connection."""
    windows = []
    connection = None
    for name, key in (("SPOT", s.index_key), ("OPTION", token), ("OPPOSITE", opposite)):
        frames = pressure.window(ticks, key, at, connection, spot=name == "SPOT")
        require(frames and all(r.get("initial_snapshot") is False and r.get("mode") == "full"
                and not r.get("inferred_clock") and not r.get("incomplete_depth")
                and 0 < stamp(r.get("stream_connected_ms")) <= r["received_ts"]
                and r["stream_connected_ms"] == frames[0]["stream_connected_ms"]
                and ("stored_at" not in r or r["ingest_ts"] <= stamp(r["stored_at"]) <= at)
                for r in frames),
                name + "_WINDOW_GAP")
        connection = frames[-1]["stream_connection"]
        windows.append(frames)
    stamps = [w[-1]["received_ts"] for w in windows]
    require(max(stamps) - min(stamps) <= 1500 and
            len({w[-1]["stream_connected_ms"] for w in windows}) == 1, "UNSYNCED_BOOKS")
    _, own, other = windows
    bid, ask, bq, aq = pressure.book(own[-1])
    spread = ask - bid
    past = pressure.book(pressure.asof(own, at-20_000))[1]
    bids = [pressure.book(pressure.asof(own, at-ms))[0] for ms in (0, 2000, 4000)]
    opposing_bid = pressure.book(pressure.asof(other, at-20_000))[0]
    current, opposing = ([r for r in w if r["ingest_ts"] >= at-10_000] for w in (own, other))
    depths = [v for r in current if (v := pressure.depth(r)) is not None]
    return dict(state="OBSERVED", frames=[len(w) for w in windows], frame_ms=stamps,
                age_ms=at-min(stamps), bid=bid, ask=ask, spread_bp=round(10000*spread/ask, 2),
                bid_lot=bq >= lot, ask_lot=aq >= lot,
                bid_holding=min(bids) > past and bid-past >= max(spread, .0025*ask) and bid >= bids[-1],
                opposite_fading=pressure.book(other[-1])[1] < opposing_bid,
                pressure=round(pressure.imbalance(current), 4),
                opposing_pressure=round(pressure.imbalance(opposing), 4),
                depth=round(median(depths), 4) if len(depths) >= 5 else None)


async def _premium(db, s, c, at):
    # Indexed by instrument, expiry, ts. Keep only the selected strike.
    query = dict(instrument=s.symbol, expiry_date=c["expiry"], session_date=s.day,
                 ts={"$gte": at-330_000, "$lte": at}, received_at_ms={"$lte": at})
    project = dict.fromkeys(("instrument", "underlying_key", "expiry_date", "session_date", "source",
                             "ts", "received_at_ms", "captured_at_ms", "requested_expiry_date", "spot"), 1)
    project["strikes"] = {"$filter": {"input": "$strikes", "as": "leg",
                                      "cond": {"$eq": ["$$leg.strike", c["strike"]]}}}
    rows = await db.chain_snapshots.aggregate([
        {"$match": query}, {"$sort": {"received_at_ms": -1}}, {"$limit": 3}, {"$project": project}
    ], maxTimeMS=900).to_list(length=3)
    return premium(s, c, at, rows)


# Keep only fields consumed by liquidity. Full normalized feed rows also hold
# quotes, bars, Greeks and depth prices for hundreds of unrelated contracts.
_FIELDS = ("source", "mode", "initial_snapshot", "stream_connection", "stream_connected_ms",
           "received_ts", "inferred_clock", "incomplete_depth", "last_price",
           "best_bid_price", "best_ask_price", "best_bid_quantity", "best_ask_quantity")
_ABSENT = object()
_MAX_FRAMES = 131_072


def _compact(r):
    levels = (r.get("market_depth") or [])[:5]
    depth = tuple(q.get(k) for q in levels for k in ("bid_quantity", "ask_quantity"))
    return tuple(r.get(k) for k in _FIELDS), r.get("stored_at", _ABSENT), depth


def _expand(key, ts, packed):
    values, stored, depth = packed
    row = dict(zip(_FIELDS, values), instrument_key=key, ingest_ts=ts)
    if stored is not _ABSENT:
        row["stored_at"] = stored
    row["market_depth"] = [dict(bid_quantity=b, ask_quantity=a) for b, a in zip(depth[::2], depth[1::2])]
    return row


class Tape:
    """Passive local subscriber, including non-persisted chart and study leases."""

    def __init__(self, queue):
        self.queue = queue
        self.frames = deque(maxlen=_MAX_FRAMES)
        self.by_key = defaultdict(deque)
        self.lost_until = 0

    def _evict(self):
        ts, key = self.frames.popleft()
        rows = self.by_key[key]
        rows.popleft()
        if not rows:
            del self.by_key[key]
        return ts

    def drain(self, now):
        q = self.queue
        if q.dropped_count:
            self.frames.clear()
            self.by_key.clear()
            self.lost_until = now + 35_000
            q.dropped_count = 0
        for _ in range(min(q.qsize(), 512)):
            r = q.get_nowait()
            q.task_done()
            key = r.get("instrument_key")
            ts = r.get("ingest_ts")
            if not isinstance(key, str) or not stamp(ts) or not isinstance(ts, int):
                self.lost_until = now + 35_000
                continue
            try:
                packed = _compact(r)
            except (TypeError, AttributeError, KeyError):
                self.lost_until = now + 35_000
                continue
            if len(self.frames) == self.frames.maxlen:
                self.lost_until = max(self.lost_until, self._evict() + 35_000)
            self.frames.append((ts, key))
            self.by_key[key].append((ts, packed))
        while self.frames and self.frames[0][0] < now - 75_000:
            self._evict()

    async def sample(self, s, c, opposite, lot, at):
        # A single full-feed packet can exceed a 512-row consumer batch.
        # Catch up once, bounded by the existing subscription queue.
        for _ in range(8):
            self.drain(latency.now_ms())
            if self.queue.empty():
                break
            await asyncio.sleep(0)
        require(at > self.lost_until and self.queue.empty() and not self.queue.dropped_count,
                "BUFFER_INTERRUPTED")
        require(self.frames and self.frames[0][0] <= at-30_000, "BUFFER_WARMUP")
        keys = {s.index_key, c["instrument_key"], opposite}
        ticks = [_expand(key, ts, packed) for key in keys for ts, packed in self.by_key.get(key, ())
                 if at-35_000 <= ts <= at]
        return liquidity(s, c["instrument_key"], opposite, lot, at, ticks)

    async def consume(self):
        while tick_watch_enabled():
            self.drain(latency.now_ms())
            await asyncio.sleep(0 if not self.queue.empty() else .1)


async def _read(work):
    try:
        return await asyncio.wait_for(work, timeout=2)
    except MissingEvidence as exc:
        return dict(state=str(exc))
    except Exception:
        return dict(state="READ_ERROR")


async def measure(db, event, tape):
    s = Session(event["symbol"], event["session"])
    at, c = event["decision_ms"], event["contract"]
    result = {k: event[k] for k in ("session", "symbol", "event_id", "kind", "mode", "strategy",
                                    "decision_ms", "available_ms", "contract")}
    result.update(_id=event["event_id"], observation_only=True, expires_at=event["expires_at"])
    try:
        master = await db[BOOKS].find_one(
            {"_id": f"market-v1:{s.symbol}:{s.day}"},
            {"symbol": 1, "session": 1, "expiry": 1, "known_ms": 1,
             "terms": {"$filter": {"input": "$terms", "as": "leg",
                                   "cond": {"$eq": ["$$leg.strike", c["strike"]]}}}},
            max_time_ms=900)
        opposite, lot = _pair(s, event, master)
    except (MissingEvidence, KeyError, TypeError, AttributeError, IndexError) as exc:
        state = str(exc) if isinstance(exc, MissingEvidence) else "INVALID_CONTRACT"
        return dict(result, premium=dict(state=state), book=dict(state=state))
    result.update(opposite=opposite, lot=lot, master_ms=master["known_ms"])
    result["premium"], result["book"] = await asyncio.gather(
        _read(_premium(db, s, c, at)), _read(tape.sample(s, c, opposite, lot, at)))
    return result


def candidates(day, **extra):
    return dict(session=day, stage="producer", kind={"$in": list(KINDS)}, **extra)


async def observe(db, now, seen, tape):
    """The existing producer ledger doubles as a short, restart-safe work queue."""
    day = datetime.fromtimestamp(now / 1000, IST).date().isoformat()
    s = Session("NIFTY", day)
    if not s.at(OPEN) <= now <= s.at(16*60) or not s.regular:
        return
    # Leave a short settlement delay for already ingested ticks. No input
    # first observed after decision_ms is admissible, even on a restart.
    query = candidates(day, symbol={"$in": list(STUDIES)},
                       available_ms={"$gte": now-2*MINUTE, "$lte": now-1500})
    # Exclude completed cases before bounding work so a WATCH burst cannot
    # permanently hide later decisions. Give confirmed signals first access.
    for key, seen_at in list(seen.items()):
        if seen_at < now-2*MINUTE:
            del seen[key]
    query["event_id"] = {"$nin": list(seen)}
    events = []
    for kinds in (["signal"], [k for k in KINDS if k != "signal"]):
        query["kind"] = {"$in": kinds}
        events.extend(await db[latency.COLLECTION].find(query).max_time_ms(900).sort(
            [("available_ms", 1), ("_id", 1)]).limit(64).to_list(length=64))
    collection = db[COLLECTION]
    for event in events:
        key = event["event_id"]
        if key in seen or event["_id"] != "event:" + key:
            continue
        try:
            if not await collection.find_one({"_id": key}, {"_id": 1}, max_time_ms=800):
                row = await asyncio.wait_for(measure(db, event, tape), 4)
                row["measured_ms"] = latency.now_ms()
                await collection.update_one({"_id": key}, {"$setOnInsert": row}, upsert=True)
            seen[key] = event["available_ms"]
        except Exception:
            log.warning("ASTRA flow shadow sample unavailable for %s", key)
        await asyncio.sleep(0)


async def _worker(db, tape):
    """Optional consumer only. Never awaited by the feed, signal or HTTP paths."""
    ready, seen = False, {}
    while tick_watch_enabled():
        try:
            if not ready:
                await db[COLLECTION].create_index("expires_at", expireAfterSeconds=0)
                await db[COLLECTION].create_index([("session", 1), ("symbol", 1)])
                await db[latency.COLLECTION].create_index(
                    [("session", 1), ("stage", 1), ("available_ms", 1)],
                    partialFilterExpression={"stage": "producer"})
                ready = True
            await observe(db, latency.now_ms(), seen, tape)
        except Exception:
            log.warning("ASTRA flow shadow storage unavailable")
            await asyncio.sleep(10)
        await asyncio.sleep(4)


async def run(db, stream):
    while tick_watch_enabled():
        try:
            queue = stream.subscribe(max_queue=4096)
            try:
                tape = Tape(queue)
                async with asyncio.TaskGroup() as group:
                    group.create_task(tape.consume())
                    group.create_task(_worker(db, tape))
            finally:
                stream.unsubscribe(queue)
        except Exception:
            log.warning("ASTRA flow shadow consumer interrupted")
            await asyncio.sleep(10)
