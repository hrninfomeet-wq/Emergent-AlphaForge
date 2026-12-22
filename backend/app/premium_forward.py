"""Prospective option-study comparison. Only market data and local research collections."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from datetime import datetime
from statistics import median

from pymongo import ReturnDocument, UpdateOne

from app.chart_data import IST, get_chart_data_service
from app.chart_premium_flow import FlowSource, current_tape, find_plans, terms_match
from app.db import get_db
from app.instruments import INSTRUMENT_KEYS, UNDERLYING_META, contract_identity_key
from app.live_option_universe import _next_expiry
from app.premium_chain import ChainBook, load_book
from app.premium_chart import FIRST_DECISION, LAST_DECISION, _prefix, cost, pullbacks
from app.premium_flow import FIRST, LAST, SQUARE, chop_test
from app.session_spec import SESSION_OPEN_MIN, session_spec
from app.shadow_market import _stream_quote

log = logging.getLogger(__name__)
VERSION = "premium-forward-1"
FILL_RULE = "stream-gates-3"
SYMBOLS = ("NIFTY", "SENSEX")
ARMS = ("original", "flow", "flow_chop")
MINUTE = 60_000


def quote_step(row, quote, now):
    """Sampled paper execution. No invented fills over a gap, no stale ask reuse."""
    if row["state"] not in ("pending", "open"):
        return {}
    entry_at = row["decision_ms"] + MINUTE
    if now - row["last_ms"] > 5000:
        return dict(state="unknown", reason="quote_gap", ended_ms=now)
    if (not quote or not row["last_ms"] < quote["received_ms"] <= now
            or quote["quote_ms"] > quote["received_ms"] or now - quote["quote_ms"] > 5000):
        return {}
    stamp = quote["received_ms"]
    bid = quote["bid"]
    update = dict(last_ms=stamp)
    if row["state"] == "pending":
        # The local clock can lead the feed clock by seconds. A pre-gate
        # frame delivered after the gate is still a wait observation. It can
        # invalidate a setup but cannot fill it or create a false data gap.
        if quote["quote_ms"] < entry_at:
            if bid <= row["stop"] or bid >= row["target2"]:
                update.update(state="missed", reason="invalidated", ended_ms=stamp)
        elif stamp > entry_at + 5000:
            update.update(state="unknown", reason="entry_gap", ended_ms=stamp)
        elif bid <= row["stop"] or quote["ask"] > row["limit"]:
            update.update(state="missed", reason="limit", ended_ms=stamp)
        elif quote["ask_qty"] < row["lot"]:
            update.update(state="unknown", reason="ask_depth", ended_ms=stamp)
        else:
            update.update(state="open", buy=quote["ask"], bought_ms=stamp)
    else:
        reason = ("stop" if bid <= row["stop"] else "target" if bid >= row["target2"]
                  else "time" if quote["quote_ms"] >= row["deadline_ms"] else None)
        if reason and quote["bid_qty"] < row["lot"]:
            update.update(state="unknown", reason="bid_depth", ended_ms=stamp)
        elif reason:
            sell = min(bid, row["target2"]) if reason == "target" else bid
            fees = cost(row["symbol"], row["buy"], sell, row["lot"], stamp)
            update.update(state="closed", reason=reason, sell=sell, ended_ms=stamp,
                          fees=fees, net=round((sell-row["buy"])*row["lot"]-fees, 2))
    return update


def apply_frames(row, frames, now, *, loss_reason=None):
    """Apply one contract's new observations in arrival order, stopping at a terminal state."""
    if loss_reason:
        return dict(state="unknown", reason=loss_reason, ended_ms=now)
    update = {}
    for frame in frames:
        update.update(quote_step({**row, **update}, frame, now))
        if update.get("state") in {"missed", "unknown", "closed"}:
            return update
    if not update:
        return quote_step(row, None, now)
    return update


def candidate(day, symbol, arm, plan, observed, start):
    c = plan["contract"]
    side = c["option_type"]
    hour_limit = 345 if arm == "original" else SQUARE
    return dict(_id=f"{VERSION}:{day}:{symbol}:{arm}:{side}", day=day, symbol=symbol,
                arm=arm, fill_rule=FILL_RULE, contract=c, lot=c["lot_size"], state="pending", decision_ms=plan["decision_ms"],
                observed_ms=observed, last_ms=observed, limit=plan["entry"], stop=plan["stop"],
                target2=plan["target2"], plan=plan, deadline_ms=min((start+hour_limit*60)*1000,
                    plan["decision_ms"] + (1 + plan.get("horizon", 90))*MINUTE))


class Forward:
    def __init__(self, db, manager):
        self.db, self.manager = db, manager
        self.service = get_chart_data_service()
        self.source = FlowSource()
        self.near = {}
        self.lease = None
        self.keys = set()
        self.last_sample = {}
        self.active_feeds = {}
        self.unsaved = set()

    def sync_feeds(self, active):
        # Local fan-out only. The existing quote batch owns the broker subscription.
        for key in self.active_feeds.keys() - active:
            self.manager.unsubscribe(self.active_feeds.pop(key))
        for key in active - self.active_feeds.keys():
            self.active_feeds[key] = self.manager.subscribe(max_queue=256, instrument_keys=[key])

    async def baseline_reference(self, day, symbol, spot, start):
        # Keep the first observed 09:29 candle close, including across restarts.
        # A history repair must not silently move the comparator to another strike.
        index = {"_id": f"{VERSION}:{day}:{symbol}"}
        ref = await self.db.premium_forward_refs.find_one(index)
        if ref:
            return ref
        if _prefix(spot[:15], start, option=False) != 15:
            return None
        expiry = await _next_expiry(self.db, symbol, day)
        if not expiry:
            return None
        close = spot[14]["close"]
        step = UNDERLYING_META[symbol]["strike_step"]
        ref = dict(day=day, symbol=symbol, expiry=expiry, close=close, strike=int(close/step+.5)*step,
                   observed_ms=int(time.time()*1000), candle_end_ms=(start+15*60)*1000)
        return await self.db.premium_forward_refs.find_one_and_update(
            index, {"$setOnInsert": ref}, upsert=True, return_document=ReturnDocument.AFTER)

    async def decide(self, day, symbol, start, count):
        cutoff = (start + count*60)*1000
        # Refresh tape subscriptions independently of REST candle availability.
        book = await load_book(self.db, symbol, day, start, cutoff, True)
        latest = book.rows[-1] if book.rows and cutoff-book.rows[-1]["captured_at_ms"] <= 90000 else None
        step = UNDERLYING_META[symbol]["strike_step"]
        expiry = latest["expiry_date"] if latest else None
        self.near[symbol] = {leg["instrument_key"]: dict(instrument_key=leg["instrument_key"],
                             strike=r["strike"], option_type=side, expiry=expiry, underlying_key=INSTRUMENT_KEYS[symbol])
                             for r in latest["strikes"] if abs(r["strike"]-latest["spot"]) <= 2.5*step
                             for side in ("CE","PE") if (leg := r.get(side.lower())) and leg.get("instrument_key")} if latest else {}
        if count < 15 or count > LAST+1:
            return dict(phase="collection", chain_ms=latest["received_at_ms"] if latest else None)
        inputs = await self.source.read(self.db, self.service, symbol, day, start, count, True, time.time, book=book)
        spot = inputs[0]
        ref = await self.baseline_reference(day, symbol, spot, start)
        if count <= FIRST:
            return dict(phase="warmup", chain_ms=latest["received_at_ms"] if latest else None)
        if _prefix(spot, start, option=False) != count:
            return "missing_spot"
        try:
            plans, leaders, missing, _, _ = await find_plans(self.db, self.service, symbol, start, count, None,
                                                            True, inputs, time.time)
        except Exception:
            log.exception("Flow option tape unavailable for %s", symbol)
            plans, leaders, missing = [], {}, True
        proposals = []
        audit = dict(leaders=leaders, gap=missing, chain_ms=latest["received_at_ms"] if latest else None,
                     spot=[b["close"] for b in spot[-31:]], filters={}, original={})
        for p in plans:
            side = p["contract"]["option_type"]
            guard = chop_test(spot, side)
            audit["filters"][side] = guard
            proposals.append(("flow", p))
            if guard["allow"]:
                proposals.append(("flow_chop", p))
        # Original v1 is evaluated on the same 09:30 ATM convention as the warehouse study.
        i = count-1
        if FIRST_DECISION <= i <= LAST_DECISION and (i-FIRST_DECISION) % 5 == 0:
            for side in ("CE", "PE"):
                if not ref:
                    audit["original"][side] = "missing_reference"
                    continue
                atm, expiry = ref["strike"], ref["expiry"]
                term = await self.db.option_contracts.find_one(dict(underlying=symbol, strike=atm,
                    side=side, expiry_date=expiry), {"instrument_key": 1})
                if not term:
                    audit["original"][side] = "missing_terms"
                    continue
                key = "|".join(term["instrument_key"].split("|")[:2])
                quote = dict(kind="option", instrument_key=key, expiry=expiry, strike=atm, option_type=side,
                             underlying_key=INSTRUMENT_KEYS[symbol])
                try:
                    contract, bars = await current_tape(self.service, key, start, count, time.time, quote)
                    if (not terms_match(contract, quote) or _prefix(bars, start, option=True) != count
                            or type(contract.get("lot_size")) is not int or contract["lot_size"] <= 0):
                        raise ValueError("incomplete")
                    setup = dict(pullbacks(bars, spot, side, contract["lot_size"],
                                           contract_identity_key(key, expiry))).get(i)
                except Exception:
                    audit["original"][side] = "missing_tape"
                    continue
                audit["original"][side] = dict(strike=atm, key=key, signal=bool(setup))
                if setup:
                    proposals.append(("original", dict(setup, contract=contract)))
        observed = int(time.time()*1000)
        if observed >= cutoff+MINUTE:
            return "late"
        audit.update(phase="decision", observed_ms=observed, proposed=[arm for arm, _ in proposals],
                     candidates=[candidate(day, symbol, arm, p, observed, start) for arm, p in proposals])
        return audit

    async def record(self, day, symbol, start, count):
        stamp = (start+count*60)*1000
        index = {"_id": f"{VERSION}:{symbol}:{stamp}"}
        minutes = self.db.premium_forward_minutes
        data = await minutes.find_one(index)
        if data is None:
            try:
                data = await self.decide(day, symbol, start, count)
            except Exception:
                log.exception("Premium comparison failed for %s", symbol)
                data = "feed_error"
            if isinstance(data, str):
                data = dict(error=data)
            data.update(day=day, symbol=symbol, decision_ms=stamp)
            data = await minutes.find_one_and_update(index, {"$setOnInsert": data},
                                                      upsert=True, return_document=ReturnDocument.AFTER)
        # If interrupted between the two writes, recover only the original
        # candidates. Never rescore a recorded no-trade minute on revised data.
        for row in data.get("candidates", []):
            await self.db.premium_forward_trades.update_one({"_id": row["_id"]}, {"$setOnInsert": row}, upsert=True)

    async def monitor(self, day):
        rows = await self.db.premium_forward_trades.find(
            {"day": day, "state": {"$in": ["pending", "open"]}}).to_list(length=20)
        watch = {k: c for near in self.near.values() for k, c in near.items()}
        oldest = {}
        for row in rows:
            key = row["contract"]["instrument_key"]
            watch[key] = row["contract"]
            oldest[key] = min(oldest.get(key, row["last_ms"]), row["last_ms"])
        self.sync_feeds(set(oldest))
        self.unsaved.intersection_update(r["_id"] for r in rows)
        if self.keys != set(watch):
            lease = await self.manager.acquire_quote_batch(list(watch)) if watch else None
            old, self.lease, self.keys = self.lease, lease, set(watch)
            if old:
                await self.manager.release_quote_batch(old)
        now = int(time.time()*1000)
        quotes, writes, lost = {}, [], {}
        for key, c in watch.items():
            feed = self.active_feeds.get(key)
            ticks = []
            if feed is not None:
                if feed.dropped_count:
                    lost[key] = "stream_overflow"
                while not feed.empty():
                    ticks.append(feed.get_nowait())
            # An active queue already contains the latest frame. Never replace
            # the first ask at the boundary with the last ask in this poll.
            if not ticks:
                ticks.append(self.manager.latest_tick_for(key))
            seen = {}
            for tick in ticks:
                if not tick or tick.get("initial_snapshot"):
                    continue
                q = _stream_quote(tick, c, now)
                if not q:
                    continue
                stamp = q["received_ms"]
                if stamp in seen:
                    if seen[stamp] != q:
                        lost[key] = "ambiguous_receipt"
                    continue
                seen[stamp] = q
                quotes.setdefault(key, []).append(q)
                if key not in oldest and now-self.last_sample.get(key, 0) < 5000:
                    continue
                if key in oldest and stamp <= oldest[key]:
                    continue
                uid = f"{day}:{key}:{c['expiry']}:{stamp}"
                writes.append(UpdateOne({"_id": uid}, {"$setOnInsert": dict(q, day=day, sampled_ms=now)}, upsert=True))
                self.last_sample[key] = now
        # After draining a queue, a failed persistence step must never allow a
        # later quote to silently replace an unrecorded crossing.
        outstanding = {r["_id"] for r in rows}
        try:
            if writes:
                await self.db.premium_forward_quotes.bulk_write(writes, ordered=False)
            for row in rows:
                key = row["contract"]["instrument_key"]
                reason = "recording_gap" if row["_id"] in self.unsaved else lost.get(key)
                change = apply_frames(row, quotes.get(key, ()), now, loss_reason=reason)
                if change:
                    await self.db.premium_forward_trades.update_one(
                        {"_id": row["_id"], "last_ms": row["last_ms"]}, {"$set": change})
                outstanding.remove(row["_id"])
        finally:
            self.unsaved.update(outstanding)
        return len(watch), len(quotes)

    async def run(self):
        last, day, task = None, None, None
        db = self.db
        try:
            while True:
                try:
                    now = datetime.now(IST)
                    current = now.date().isoformat()
                    spec = session_spec(current)
                    minute = now.hour*60 + now.minute - SESSION_OPEN_MIN
                    enabled = (spec.open_min == SESSION_OPEN_MIN and spec.expected_candles > SQUARE
                               and 0 <= minute <= SQUARE+1)
                    if current != day:
                        self.near.clear()
                        day = current
                        await db.premium_forward_trades.update_many(
                            {"day": {"$lt": day}, "state": {"$in": ["pending", "open"]}},
                            {"$set": {"state": "unknown", "reason": "session_ended"}})
                    if enabled:
                        if task and task.done():
                            finished, task = task, None
                            finished.result()
                        if minute and now.second >= 28 and last != (day, minute) and not task:
                            last = day, minute
                            start = int(now.replace(hour=9, minute=15, second=0, microsecond=0).timestamp())
                            task = asyncio.gather(*(self.record(day, s, start, minute) for s in SYMBOLS))
                        watched, fresh = await self.monitor(day)
                    else:
                        self.sync_feeds(set())
                        if self.lease:
                            await self.manager.release_quote_batch(self.lease)
                            self.lease, self.keys = None, set()
                        watched = fresh = 0
                    if not enabled or now.second % 5 == 0 or not last:
                        await db.premium_forward_status.update_one({"_id": VERSION}, {"$set": dict(
                            at_ms=int(now.timestamp()*1000), day=day, active=enabled, watched=watched, fresh=fresh)}, upsert=True)
                    await asyncio.sleep(.25 if self.active_feeds else 1 if enabled else 15)
                except Exception:
                    log.exception("Premium forward sampler failed")
                    await asyncio.sleep(3)
        finally:
            self.sync_feeds(set())
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if self.lease:
                await self.manager.release_quote_batch(self.lease)


async def run():
    from app.runtime import upstox_stream_manager
    db = get_db()
    await db.premium_forward_minutes.create_index([("day", 1), ("symbol", 1), ("decision_ms", 1)])
    await db.premium_forward_quotes.create_index([("day", 1), ("instrument_key", 1), ("received_ms", 1)])
    await db.premium_forward_quotes.create_index([("day", 1), ("underlying_key", 1), ("received_ms", -1)])
    await db.premium_forward_trades.create_index([("day", 1), ("state", 1)])
    await Forward(db, upstox_stream_manager).run()


def decision_coverage(day, minutes, now_ms):
    """Account for absent rows too. Do not call a still-open minute a data gap."""
    spec = session_spec(day)
    start = int(datetime.fromisoformat(day).replace(hour=9, minute=15, tzinfo=IST).timestamp()*1000)
    records = {m["decision_ms"]: m for m in minutes if m["decision_ms"] <= now_ms}
    elapsed = (now_ms-start)//MINUTE
    # A decision can be observed until just before the next minute.
    end = min(LAST+1, elapsed if start+elapsed*MINUTE in records else elapsed-1)
    if spec.open_min != SESSION_OPEN_MIN or spec.expected_candles <= SQUARE:
        end = 0
    outcomes, original = Counter(), Counter()
    absent = []
    ranked = bursts = pullbacks_checked = 0
    for count in range(FIRST+1, end+1):
        stamp = start+count*MINUTE
        m = records.get(stamp, {})
        slot = FIRST_DECISION <= count-1 <= LAST_DECISION and (count-1-FIRST_DECISION) % 5 == 0
        if slot:
            # The original needs spot and the dated ATM option, never a ranked chain.
            checks = m.get("original", {})
            for side in ("CE", "PE"):
                entry = checks.get(side)
                original["evaluated" if isinstance(entry, dict) else entry or m.get("error") or "absent"] += 1
        leaders = m.get("leaders", {})
        burst = any(q.get("burst") for q in leaders.values())
        if not m:
            absent.append(stamp)
            reason = "absent"
        elif m.get("error"):
            reason = m["error"]
        elif not m.get("chain_ms"):
            reason = "no_fresh_chain"
        elif not leaders:
            reason = "no_ranked_leg"
        else:
            ranked += 1
            bursts += int(burst)
            pullbacks_checked += int(slot and not m.get("gap"))
            if m.get("filters"):
                reason = "proposed"
            elif m.get("gap"):
                reason = "incomplete_option_data"
            elif not (slot or burst):
                reason = "no_burst_outside_pullback"
            else:
                reason = "no_setup"
        outcomes[reason] += 1
    return dict(due=sum(outcomes.values()), absent=len(absent), first_absent_ms=absent[0] if absent else None,
                last_absent_ms=absent[-1] if absent else None, outcomes=dict(outcomes),
                ranked_minutes=ranked, burst_minutes=bursts, ranked_pullback_minutes=pullbacks_checked,
                original_side_checks=dict(original), original_sides_due=sum(original.values()))


def quote_health(samples, now_ms):
    """Provider frame vs local arrival, separate from local sampling time.

    The difference also includes clock offset. It does not measure network latency.
    """
    gaps = [r["received_ms"]-r["quote_ms"] for r in samples if "quote_ms" in r]
    latest = max((r["received_ms"] for r in samples), default=None)
    return dict(sample_count=len(gaps), last_receipt_age_ms=now_ms-latest if latest is not None else None,
                median_frame_to_receipt_ms=median(gaps) if gaps else None,
                check_clock_or_feed=abs(median(gaps)) >= 2000 if gaps else None)


async def report(db, day):
    """Local read-only checkpoint. No market calls, backfilling or application orders."""
    result = {"version": VERSION, "fill_rule": FILL_RULE, "day": day, "worker": await db.premium_forward_status.find_one(
        {"_id": VERSION}, {"_id": 0}), "symbols": {}}
    if result["worker"]:
        age = int(time.time()*1000) - result["worker"]["at_ms"]
        result["worker"].update(age_seconds=round(age/1000, 1), healthy=0 <= age <= 45000)
    for symbol in SYMBOLS:
        key = INSTRUMENT_KEYS[symbol]
        chain_query = {"session_date": day, "instrument": symbol, "received_at_ms": {"$gt": 0}}
        # Same receipt validation as the ranker. Omit the large strike arrays.
        meta = {k: 1 for k in ("ts", "captured_at_ms", "received_at_ms", "expiry_date",
                               "requested_expiry_date", "instrument", "underlying_key", "spot", "session_date")}
        chains = await db.chain_snapshots.find(chain_query, meta).sort("ts", -1).to_list(length=400)
        usable = ChainBook(chains, symbol, day).rows
        recent = await db.premium_forward_quotes.find(
            {"day": day, "underlying_key": key}, {"received_ms": 1, "quote_ms": 1}
        ).sort("received_ms", -1).limit(100).to_list(length=100)
        query = {"day": day, "symbol": symbol}
        minutes = await db.premium_forward_minutes.find(query, {"_id": 0, "error": 1, "filters": 1,
            "gap": 1, "chain_ms": 1, "phase": 1, "original": 1, "leaders": 1, "decision_ms": 1}).to_list(length=400)
        now_ms = int(time.time()*1000)
        trades = await db.premium_forward_trades.find(query, {"_id": 0, "plan": 0}).to_list(length=12)
        arms = {arm: [r for r in trades if r["arm"] == arm] for arm in ARMS}
        summary = {}
        for arm, rows in arms.items():
            closed = [r["net"] for r in rows if r["state"] == "closed"]
            summary[arm] = dict(attempts=len(rows), closed=len(closed), wins=sum(n > 0 for n in closed),
                                net_inr=round(sum(closed), 2) if closed else None,
                                unknown=sum(r["state"] == "unknown" for r in rows),
                                missed=sum(r["state"] == "missed" for r in rows))
        result["symbols"][symbol] = dict(
            reference=await db.premium_forward_refs.find_one({"_id": f"{VERSION}:{day}:{symbol}"}, {"_id": 0}),
            chain_count=len(chains), usable_chain_count=len(usable),
            last_usable_chain_ms=usable[-1]["received_at_ms"] if usable else None,
            last_chain_ms=chains[0]["received_at_ms"] if chains else None,
            last_quote_ms=recent[0]["received_ms"] if recent else None,
            coverage=decision_coverage(day, minutes, now_ms), quote_health=quote_health(recent, now_ms),
            checks=sum(m.get("phase") == "decision" for m in minutes),
            errors=sum(bool(m.get("error") or m.get("gap") or any(isinstance(c, str)
                       for c in m.get("original", {}).values())) for m in minutes),
            missing_chain=sum("chain_ms" in m and not m["chain_ms"] for m in minutes),
            blocked=sum(not f["allow"] for m in minutes for f in m.get("filters", {}).values()),
            summary=summary, arms=arms)
    return result
