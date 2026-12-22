"""Forward paper plans. The only writes are to the chart research collections."""

from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from app.bar_events import subscribe_bar_closes
from app.candle_versions import asof_candle
from app import mtf_resumption as resumption
from app import mtf_regime as adaptive
from app.shadow_comparison import VERSION as HTF_VERSION, compare, qualify
from app.shadow_context import ShadowContextStore, plan_context
from app.shadow_derivatives import observe as observe_derivatives
from app.shadow_inputs import SessionInputs, StageLatency
from app.shadow_market import BREADTH_CAPTURE_MS
from app.shadow_setups import FiveMinuteCache

from app.forward_validation import POLICY
from app.option_costs import cost_config_for_exchange, round_trip_charges
from app.option_flow import IST
from app.session_spec import SPOT, session_spec
from app.shadow_evidence import CONTROL, MODEL_WINDOW, SETUP, VERSION, build_evidence, collecting, opportunity
from app.shadow_feedback import apply_feedback, feedback_profile, review
from app.shadow_evidence import split_expiry_routes

logger = logging.getLogger(__name__)
MINUTE = 60_000
SYMBOLS = ("NIFTY", "SENSEX")
DAY_LOSS = 2_000  # Default simulation-only budget on the research account.
OPEN_RISK = 2_000
ENTRY_CUTOFF = 14 * 60 + 50
SQUARE = 15 * 60
MAX_QUOTE_AGE = 5_000
MAX_BLIND_MS = 30_000


def now_ms():
    return time.time_ns() // 1_000_000


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def session_clock(stamp):
    local = datetime.fromtimestamp(stamp / 1000, IST)
    day = local.date().isoformat()
    midnight = int(local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    return day, midnight, session_spec(day, SPOT)


def observing_session(spec, minute):
    end = spec.cas_start_min if spec.has_cas else spec.close_min
    return spec.expected_candles == spec.close_min - spec.open_min and spec.open_min <= minute < end


def session_observation(stamp, midnight, spec, record):
    regular = spec.expected_candles > 0 and spec.expected_candles == spec.close_min - spec.open_min
    start = midnight + spec.open_min * MINUTE
    cutoff = midnight + ENTRY_CUTOFF * MINUTE
    closes = sorted({ts + MINUTE for ts in (record or {}).get("observed", [])
                     if start <= ts < stamp and ts + MINUTE <= stamp}) if regular else []
    # Only closes strictly before the cutoff can produce an entry decision.
    elapsed = max(0, (min(stamp, cutoff - 1) - start) // MINUTE) if regular else 0
    return {"first_close_ms": closes[0] if closes else None,
            "last_close_ms": closes[-1] if closes else None,
            "observed_closes": len(closes), "entry_observed_closes": sum(t < cutoff for t in closes),
            "entry_elapsed_closes": elapsed, "entry_cutoff_ms": cutoff if regular else None,
            "regular_session": regular}


def fresh(quote, stamp):
    if not isinstance(quote, dict) or quote.get("reason"):
        return False
    return (
        all(
            finite(quote.get(k)) and quote[k] > 0
            for k in ("bid", "ask", "bid_qty", "ask_qty", "quote_ms", "received_ms")
        )
        and quote["bid"] <= quote["ask"]
        and all(0 <= stamp - quote[k] <= MAX_QUOTE_AGE for k in ("quote_ms", "received_ms"))
    )


def charges(symbol, buy, sell, qty, stamp):
    return round_trip_charges(
        entry_premium=buy,
        exit_premium=sell,
        quantity=qty,
        cfg=cost_config_for_exchange("NFO" if symbol == "NIFTY" else "BFO"),
        exit_ts=datetime.fromtimestamp(stamp / 1000, IST),
    )["total_charges"]


def tick_price(value, tick, *, up=True):
    steps = math.ceil(value / tick - 1e-8) if up else math.floor(value / tick + 1e-8)
    return round(steps * tick, 6)


def quote_evidence(quote):
    fields = (
        "bid",
        "ask",
        "bid_qty",
        "ask_qty",
        "quote_ms",
        "received_ms",
        "provider_ms",
        "last_trade_ms",
        "quote_source",
    )
    return {key: quote[key] for key in fields if key in quote}


def make_plan(candidate, quote, stamp, day, symbol):
    """Quote at decision. Entry requires a later distinct executable observation."""
    if not fresh(quote, stamp):
        return {}, (quote or {}).get("reason") or "Waiting for a fresh two-sided option quote."
    if (
        not all(
            finite(quote.get(k)) and quote[k] > 0 for k in ("lot_size", "tick_size", "previous_low", "strike")
        )
        or not float(quote["lot_size"]).is_integer()
    ):
        return {}, "The contract terms or the previous completed option low are missing."
    if (
        not quote.get("instrument_key")
        or quote.get("side") != candidate["side"]
        or not str(quote["instrument_key"]).startswith("NSE_FO|" if symbol == "NIFTY" else "BSE_FO|")
    ):
        return {}, "Option contract identity mismatch."
    try:
        dte = (date.fromisoformat(quote["expiry"]) - date.fromisoformat(day)).days
    except (TypeError, KeyError, ValueError):
        return {}, "Unknown option expiry."
    target_expiry = resumption.target_expiry(symbol, day, candidate)
    if target_expiry is not None and quote["expiry"] != target_expiry:
        return {}, "The selected option does not match the requested paper expiry."
    if dte < 0 or (dte == 0 and target_expiry is None):
        return {}, "The selected paper contract must expire after this session."
    qty, tick = int(quote["lot_size"]), quote["tick_size"]
    cap = tick_price(quote["ask"] + tick, tick)
    stop = tick_price(quote["previous_low"], tick, up=False)
    risk = cap - stop
    spread = quote["ask"] - quote["bid"]
    if min(quote["ask_qty"], quote["bid_qty"]) < qty:
        return {}, "Insufficient displayed size for one lot."
    # Reject a stop inside quote noise and wide or locked-in-loss plans.
    if risk <= spread + tick or quote["bid"] <= stop or spread / quote["ask"] > 0.01:
        return {}, "Spread or stop distance leaves insufficient executable room."
    stressed = (risk + spread + tick) * qty + charges(symbol, cap, stop, qty, stamp)
    if stressed > OPEN_RISK or cap * qty > POLICY["capital"]:
        return {}, "One lot exceeds the simulated risk or cash budget."
    contract_fields = (
        "instrument_key",
        "expiry",
        "strike",
        "side",
        "lot_size",
        "tick_size",
        "master_published_ms",
        "master_observed_ms",
        "expiry_rollover",
        "front_expiry",
    )
    return {
        "contract": {k: quote[k] for k in contract_fields if k in quote},
        "entry_limit": cap,
        "stop": stop,
        "target": tick_price(cap + 1.5 * risk, tick),
        "quantity": qty,
        "risk_rupees": round(stressed, 2),
        "cash_rupees": round(cap * qty, 2),
        "entry_quote": {
            **quote_evidence(quote),
            **{k: quote[k] for k in ("previous_low", "previous_bar_ms", "inputs_received_ms") if k in quote},
        },
        "estimated_charges": charges(symbol, cap, cap, qty, stamp),
        "expires_ms": stamp + MINUTE,
        "dte": dte,
        "spread_fraction": spread / quote["ask"],
        "risk_fraction": risk / cap,
    }, None


def next_state(plan, quote, stamp, spot=None):
    """Return only the next durable change; a missing book can never certify a fill."""
    status = plan["status"]
    if status == "pending" and stamp >= plan["expires_ms"]:
        return {"status": "expired", "exit_reason": "Entry limit expired."}
    invalid = finite(spot) and (
        spot <= plan["invalid_spot"] if plan["side"] == "CE" else spot >= plan["invalid_spot"]
    )
    if status == "pending" and invalid:
        return {"status": "expired", "exit_reason": "Index invalidation before entry."}
    if status == "filled" and stamp - plan["last_seen_ms"] > MAX_BLIND_MS:
        return {
            "status": "unresolved",
            "exit_reason": "Missing quotes during the holding period.",
            "exit_ms": stamp,
        }
    latch = (
        {"exit_trigger": "Index invalidation"}
        if status == "filled" and invalid and not plan.get("exit_trigger")
        else None
    )
    if not fresh(quote, stamp) or any(
        quote.get(k) != plan["contract"].get(k) for k in ("instrument_key", "expiry", "strike", "side")
    ):
        return latch
    if quote["quote_ms"] <= plan.get("last_quote_ms", plan["entry_quote"]["quote_ms"]):
        return latch
    if status == "pending":
        if quote["quote_ms"] <= plan["decision_ms"] or quote["received_ms"] <= plan["decision_ms"]:
            return None
        if quote["bid"] <= plan["stop"]:
            return {"status": "expired", "exit_reason": "Stop invalidated before a paper fill."}
        if quote["ask"] > plan["entry_limit"] or quote["ask_qty"] < plan["quantity"]:
            return None
        px = quote["ask"]
        return {
            "status": "filled",
            "fill_price": px,
            "filled_ms": stamp,
            "target": tick_price(px + 1.5 * (px - plan["stop"]), plan["contract"]["tick_size"]),
            "last_seen_ms": stamp,
            "last_quote_ms": quote["quote_ms"],
            "fill_bid": quote["bid"],
            "fill_quote": quote_evidence(quote),
        }
    if status != "filled":
        return None
    bid = quote["bid"]
    update = {"last_seen_ms": stamp, "last_quote_ms": quote["quote_ms"]}
    if plan.get("delay_ask") is None and quote["quote_ms"] >= plan["filled_ms"] + 2_000:
        update["delay_ask"] = quote["ask"] if quote["ask_qty"] >= plan["quantity"] else None
    reason = plan.get("exit_trigger")
    if not reason:
        if bid <= plan["stop"]:
            reason = "Premium stop"
        elif bid >= plan["target"]:
            reason = "Premium target"
        elif invalid:
            reason = "Index invalidation"
        elif plan.get("exit_policy") == resumption.EXIT_POLICY and stamp >= plan["square_ms"]:
            reason = "Session exit"
        elif plan.get("exit_policy") != resumption.EXIT_POLICY and stamp >= min(
            plan["filled_ms"] + 10 * MINUTE, plan["square_ms"]
        ):
            reason = "Time exit"
    if not reason:
        return update
    # An exit trigger remains latched if the bid cannot absorb one exchange lot.
    update["exit_trigger"] = reason
    if quote["bid_qty"] < plan["quantity"]:
        if stamp > plan["square_ms"] + MINUTE:
            update.update(status="unresolved", exit_reason="No executable closing bid.", exit_ms=stamp)
        return update
    cost = charges(plan["symbol"], plan["fill_price"], bid, plan["quantity"], stamp)
    return {
        **update,
        "status": "closed",
        "exit_ms": stamp,
        "exit_reason": reason,
        "exit_price": bid,
        "exit_quote": quote_evidence(quote),
        "charges": cost,
        "net_rupees": round((bid - plan["fill_price"]) * plan["quantity"] - cost, 2),
        "stress_pending": True,
    }


class ShadowJournal:
    def __init__(self, db, market, *, clock=now_ms, forming=None, forming_event=None, daily_provider=None):
        self.db, self.market, self.clock = db, market, clock
        self.plans = db.chart_option_plans
        self.state = db.chart_option_state
        self.sessions = db.chart_option_sessions
        self.models = db.chart_option_models
        self.owner = uuid.uuid4().hex
        self.last_bar = {}
        self.resumption_last_bar = {}
        self.resumption_inputs = {}
        self.resumption_status = {}
        self.resumption_closes = {}
        self.adaptive_models = {}
        self.resumption_minutes = SessionInputs(db)
        self.inputs = SessionInputs(db)
        self.latency = StageLatency()
        self.context = ShadowContextStore(db, daily_provider=daily_provider, clock=clock)
        self.five_minute = {s: FiveMinuteCache() for s in SYMBOLS}
        self.comparisons = {}
        self.breadths = {}
        self.profiles = {}
        self.model_cache = {}
        self.feedback = {}
        self.forming = forming
        self.forming_event = forming_event
        self.references = {}
        self.reference_versions = {}
        self.missing_bar = {}
        self.patterns = {}
        self.pattern_signatures = {}
        self.spots = {}
        self.in_session = None
        self.tasks = []
        self.listeners = defaultdict(set)

    async def indexes(self):
        await self.plans.create_index([("symbol", 1), ("decision_ms", -1)])
        await self.plans.create_index([("status", 1), ("session", 1)])
        await self.plans.create_index("stress_pending", partialFilterExpression={"stress_pending": True})
        await self.db.chart_option_breadth_asof.create_index([("symbol", 1), ("session", 1)])
        await self.plans.create_index([("session", 1), ("symbol", 1), ("setup", 1)])
        await self.sessions.create_index([("symbol", 1), ("session", 1)])

    async def lease(self, stamp):
        try:
            r = await self.state.update_one(
                {"_id": "worker", "$or": [{"owner": self.owner}, {"until": {"$lte": stamp}}]},
                {"$set": {"owner": self.owner, "until": stamp + 120_000}},
                upsert=True,
            )
            return r.matched_count or r.upserted_id
        except DuplicateKeyError:
            return False

    def publish(self, symbol, event="journal", data=None):
        for queue in list(self.listeners[symbol]):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait((event, data or {"symbol": symbol, "refresh": True}))

    async def loop(self, fn, interval, wake=None):
        while True:
            try:
                await fn(self.clock())
            except Exception:
                logger.exception("Chart option research worker %s", fn.__name__)
            if wake is None or not self.in_session:
                await asyncio.sleep(interval)
                continue
            try:
                await asyncio.wait_for(wake.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass  # Check for stale data even when the stream falls silent.
            wake.clear()

    async def run(self):
        while True:
            try:
                await self.indexes()
                break
            except Exception:
                logger.exception("Chart option journal index initialization will retry")
                await asyncio.sleep(10)
        # Independent workers keep slow constituent retrieval and model fitting off the quote path.
        with subscribe_bar_closes() as closed:
            await self.run_workers(closed)

    async def run_workers(self, closed):
        self.tasks = [
            asyncio.create_task(self.loop(fn, sec))
            for fn, sec in (
                (self.advance, 1),
                (self.record, 5),
                (self.train, 60),
                (self.train_comparison, 60),
                (self.prime_context, 60),
                (self.decide_resumptions, 3),
                (self.train_adaptive, 60),
            )
        ]
        self.tasks.append(asyncio.create_task(self.loop(self.decide, 3, closed)))
        self.tasks.append(asyncio.create_task(self.loop(self.recognize, 1, self.forming_event)))
        try:
            await asyncio.gather(*self.tasks)
        finally:
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
            await self.state.delete_one({"_id": "worker", "owner": self.owner})

    async def record(self, stamp):
        if self.in_session:
            await self.market.record(stamp)

    async def prime_context(self, stamp):
        day, midnight, spec = session_clock(stamp)
        if not spec.expected_candles:
            return
        await asyncio.gather(*(self.context.prime(s, day) for s in SYMBOLS if self.context.needs_prime(s, day)),
                             *(self.profile(s, day, midnight) for s in SYMBOLS if (s,day) not in self.profiles))

    async def train_comparison(self, stamp):
        day, _, _ = session_clock(stamp)
        for symbol in SYMBOLS:
            key = (symbol, day)
            if key in self.comparisons:
                continue
            identity = f"{HTF_VERSION}:{symbol}:{day}"
            model = await self.models.find_one({"_id": identity})
            if model is None:
                history = await self.sessions.find(
                    {"session": {"$lt": day}, "comparison_complete": HTF_VERSION},
                    {"session": 1, "symbol": 1}).sort("session", -1).limit(2*MODEL_WINDOW).to_list(None)
                days = shared_session_dates(history)[-MODEL_WINDOW:]
                rows = await self.plans.find({
                    "session": {"$in": days}, "symbol": symbol, "policy_version": VERSION,
                    "challenger.version": HTF_VERSION}, {"_id": 0, **{k: 1 for k in (
                        "session", "setup", "status", "features", "net_rupees", "stress_net",
                        "challenger", "baseline_probability.eligible", "decision_ms", "exit_ms")}}).to_list(None) if days else []
                ordinary, rolled = split_expiry_routes(rows)
                summary, standalone = await asyncio.to_thread(compare, ordinary, days, day)
                bundle = {"summary": summary, "model": standalone}
                if rolled:
                    roll_summary, roll_model = await asyncio.to_thread(compare, rolled, days, day)
                    bundle["rollover"] = {"summary": roll_summary, "model": roll_model}
                model = await self.models.find_one_and_update({"_id": identity},
                    {"$setOnInsert": bundle}, upsert=True,
                    return_document=ReturnDocument.AFTER)
            self.comparisons = {k: v for k, v in self.comparisons.items() if k[1] == day}
            self.comparisons[key] = model
            self.publish(symbol)

    async def train_adaptive(self, stamp):
        day, _, spec = session_clock(stamp)
        if not spec.expected_candles:
            return
        await asyncio.gather(*(self.adaptive_profile(symbol, day) for symbol in SYMBOLS
                               if (symbol, day) not in self.adaptive_models))

    async def adaptive_profile(self, symbol, day):
        identity = f"{adaptive.VERSION}:{symbol}:{day}"
        model = await self.models.find_one({"_id": identity})
        if model is None:
            start = str(date.fromisoformat(day) - timedelta(days=45))
            _, start_ms, _, _ = resumption.session_bounds(start)
            _, cutoff_ms, _, _ = resumption.session_bounds(day)
            bars = await self.db.candles_1m.find(
                {"instrument": symbol, "ts": {"$gte": start_ms, "$lt": cutoff_ms}},
                {"_id": 0, "ts": 1, "close": 1, "bar_status": 1, "available_ms": 1, "bar_revision": 1,
                 "repair_pending_ms": 1, "bar_history.close": 1, "bar_history.available_ms": 1,
                 "bar_history.bar_status": 1, "bar_history.repair_pending_ms": 1, "bar_history.bar_revision": 1},
            ).sort("ts", 1).max_time_ms(5000).to_list(20_000)
            reference = await asyncio.to_thread(adaptive.build_reference, bars, cutoff_ms)
            prior = await self.plans.find(
                {"symbol": symbol, "session": {"$gte": start, "$lt": day}, "updated_ms": {"$lt": cutoff_ms},
                 "setup": {"$in": list(resumption.SETUPS)},
                 "adaptive_filter.version": adaptive.VERSION},
                {"_id": 0, "session": 1, "trigger_timeframe": 1, "target_expiry": 1, "features.expiry_rollover": 1,
                 "adaptive_filter.decision": 1, "status": 1, "net_rupees": 1},
            ).max_time_ms(5000).to_list(2000)
            model = await self.models.find_one_and_update({"_id": identity}, {"$setOnInsert": {
                **reference, "as_of": day, "comparison": adaptive.compare_outcomes(prior),
            }}, upsert=True, return_document=ReturnDocument.AFTER)
        self.adaptive_models = {k: v for k, v in self.adaptive_models.items() if k[1] == day}
        self.adaptive_models[(symbol, day)] = model
        self.publish(symbol)

    async def recognize(self, stamp):
        from app.shadow_setups import developing_pattern

        if not self.forming:
            return
        for symbol in SYMBOLS:
            if self.in_session:
                bar = self.forming(symbol)
                if bar and 0 <= stamp - bar.get("last_tick_ts", 0) <= MAX_QUOTE_AGE:
                    value = developing_pattern(bar, self.references.get(symbol, {}), stamp)
                else:
                    value = {
                        "status": "unavailable",
                        "patterns": [],
                        "reason": "Waiting for a fresh index tick.",
                    }
            else:
                value = {
                    "status": "unavailable",
                    "patterns": [],
                    "reason": "Outside the continuous paper session.",
                }
            signature = (
                value["status"],
                value.get("reason"),
                value.get("bar_ms"),
                tuple((p.get("pattern"), p.get("side"), p.get("level")) for p in value["patterns"]),
            )
            self.patterns[symbol] = value
            if signature != self.pattern_signatures.get(symbol):
                self.pattern_signatures[symbol] = signature
                self.publish(symbol, "pattern", {"symbol": symbol, "live_pattern": value})

    async def train(self, stamp):
        day, _, _ = session_clock(stamp)
        for symbol in SYMBOLS:
            key = f"{VERSION}:{symbol}:{day}"
            if key in self.model_cache:
                continue
            existing = await self.models.find_one({"_id": key})
            if existing:
                self.model_cache[key] = existing
                self.feedback[symbol] = existing.get("feedback", {})
                self.publish(symbol)
                continue
            history = (
                await self.sessions.find(
                    {"session": {"$lt": day}, "complete": True}, {"session": 1, "symbol": 1}
                )
                .sort("session", -1)
                .limit(1200)
                .to_list(1200)
            )
            counts = shared_session_dates(history)[-MODEL_WINDOW:]
            rows = []
            if len(counts) >= 80 + POLICY["min_forward_sessions"]:
                rows = await self.plans.find(
                    {
                        "symbol": symbol,
                        "policy_version": VERSION,
                        "session": {"$gte": min(counts), "$lt": day},
                        "setup": {"$in": [SETUP, CONTROL]},
                    },
                    {"_id": 0, "session": 1, "policy_version": 1, "setup": 1, "status": 1,
                     "features": 1, "net_rupees": 1, "stress_net": 1},
                ).to_list(None)
            prior = (
                await self.plans.find(
                    {
                        "symbol": symbol,
                        "setup": SETUP,
                        "policy_version": VERSION,
                        "session": {"$lt": day},
                        "status": "closed",
                    },
                    {
                        "status": 1,
                        "side": 1,
                        "regime": 1,
                        "net_rupees": 1,
                        "setup": 1,
                        "session": 1,
                        "policy_version": 1,
                        "review": 1,
                        "exit_reason": 1,
                        "features.expiry_rollover": 1,
                    },
                )
                .sort("decision_ms", -1)
                .limit(5000)
                .to_list(5000)
            )
            ordinary, rolled = split_expiry_routes(rows)
            base_prior, roll_prior = split_expiry_routes(prior)
            model = await asyncio.to_thread(build_evidence, ordinary, counts, day)
            model["feedback"] = await asyncio.to_thread(feedback_profile, base_prior, day)
            if rolled:
                rollover = await asyncio.to_thread(build_evidence, rolled, counts, day)
                rollover["feedback"] = await asyncio.to_thread(feedback_profile, roll_prior, day)
                model["rollover"] = rollover
            model = await self.models.find_one_and_update(
                {"_id": key}, {"$setOnInsert": model}, upsert=True, return_document=ReturnDocument.AFTER
            )
            self.feedback[symbol] = model["feedback"]
            self.model_cache = {k: v for k, v in self.model_cache.items() if k.endswith(day)}
            self.model_cache[key] = model
            self.publish(symbol)

    async def profile(self, symbol, day, midnight):
        key = (symbol, day)
        if key in self.profiles:
            return self.profiles[key]
        collection = self.db.chart_option_slot_profiles
        identity = f"{VERSION}:{symbol}:{day}"
        frozen = await collection.find_one({"_id": identity})
        if frozen:
            self.profiles[key] = {int(k): v for k,v in frozen["slots"].items()}
            return self.profiles[key]
        # Legacy prior-session candles are eligible only as a frozen historical reference.
        rows = (
            await self.db.candles_1m.find(
                {"instrument": symbol, "ts": {"$gte": midnight - 50 * 86_400_000, "$lt": midnight}},
                {"_id": 0},
            )
            .sort("ts", 1)
            .to_list(25_000)
        )
        observed = self.clock()
        visible = (asof_candle(r, observed, allow_legacy=True) for r in rows)
        table = await asyncio.to_thread(slot_profile, (r for r in visible if r))
        frozen = await collection.find_one_and_update({"_id": identity}, {"$setOnInsert": {
            "observed_ms": observed, "slots": {str(k): v for k,v in table.items()}}},
            upsert=True, return_document=ReturnDocument.AFTER)
        table = {int(k): v for k,v in frozen["slots"].items()}
        self.profiles = {k: v for k, v in self.profiles.items() if k[1] == day}
        self.profiles[key] = table
        return table

    async def decide(self, stamp):
        day, midnight, spec = session_clock(stamp)
        minute = (stamp - midnight) // MINUTE
        previous = self.in_session
        self.in_session = observing_session(spec, minute) and bool(await self.lease(stamp))
        if previous != self.in_session:
            for symbol in SYMBOLS:
                self.publish(symbol)
        if not self.in_session:
            return
        for symbol in SYMBOLS:
            try:
                await self.evaluate(symbol, day, midnight, spec.open_min, stamp)
            except Exception:
                logger.exception("Chart option decision unavailable for %s", symbol)

    async def evaluate(self, symbol, day, midnight, opening, stamp):
        from app.shadow_setups import evaluate_setups, pattern_reference

        start = midnight + opening * MINUTE
        bar_ms = stamp // MINUTE * MINUTE - MINUTE
        if bar_ms < start or self.last_bar.get(symbol) == bar_ms:
            return
        # A request received late belongs to its actual decision time. Never alert on a backfill.
        bucket_end = start + (bar_ms + MINUTE - start) // (5 * MINUTE) * 5 * MINUTE
        if bar_ms + MINUTE != bucket_end and stamp - bar_ms - MINUTE > 50_000:
            return
        rows = await self.inputs.through(symbol, day, start, bar_ms, stamp)
        if not rows:
            self.references.pop(symbol, None)
            self.spots.pop(symbol, None)
            if stamp >= bar_ms + MINUTE + MAX_QUOTE_AGE and self.missing_bar.get(symbol) != bar_ms:
                await self.state.update_one({"_id": symbol}, {"$set": {
                    "status": "waiting", "reason": "Waiting for a finalized or repaired index minute.",
                    "higher_timeframe": None, "regime": "UNKNOWN", "features": {}, "breadth": {},
                }}, upsert=True)
                self.missing_bar[symbol] = bar_ms
                self.publish(symbol)
            return
        self.spots[symbol] = (bar_ms + MINUTE, rows[-1]["close"])
        revisions = [r["bar_revision"] for r in rows]
        version_key = (bar_ms, revisions)
        if self.reference_versions.get(symbol) != version_key or symbol not in self.references:
            self.references[symbol] = await asyncio.to_thread(pattern_reference, rows, {})
            self.reference_versions[symbol] = version_key
        history = self.breadths.setdefault((symbol, day), {})
        self.breadths = {k: v for k, v in self.breadths.items() if k[1] == day}
        if bucket_end > start and bucket_end not in history:
            # Preserve the first decision's information set through corrections and restarts.
            # Never reconstruct a prior arm from constituents received after that decision.
            snapshots = self.db.chart_option_breadth_asof
            if not history:
                for old in await snapshots.find({"symbol": symbol, "session": day}).to_list(90):
                    history[old["end_ms"]] = old["snapshot"]
            if bucket_end not in history:
                snap = {"coverage": 0, "reason": "The bucket was not observed at its decision time."}
                if stamp - bucket_end < MINUTE:
                    snap = await self.market.breadth(symbol, day, bucket_end)
                    if (
                        bucket_end >= start + 10 * MINUTE
                        and snap.get("reason") == "aligned_breadth_unavailable"
                        and self.clock() - bucket_end < BREADTH_CAPTURE_MS
                    ):
                        return
                key = f"{symbol}:{bucket_end}"
                await snapshots.update_one(
                    {"_id": key},
                    {
                        "$setOnInsert": {
                            "symbol": symbol,
                            "session": day,
                            "end_ms": bucket_end,
                            "observed_ms": self.clock(),
                            "snapshot": snap,
                        }
                    },
                    upsert=True,
                )
                history[bucket_end] = (await snapshots.find_one({"_id": key}))["snapshot"]
        breadth = history.get(
            bucket_end, {"coverage": 0, "reason": "Waiting for a completed constituent bucket."}
        )
        profile = await self.profile(symbol, day, midnight)
        slot = int((bucket_end - start) // (5 * MINUTE)) - 1
        evaluation = await asyncio.to_thread(
            evaluate_setups, symbol, rows, dict(history), slot_median_bps=profile.get(slot),
            context_cache=self.five_minute[symbol]
        )
        reference = self.references[symbol]
        context_end = evaluation.get("features", {}).get("context_end_ms")
        if reference and context_end == bucket_end:
            reference.update(context_end_ms=context_end, regime_5m=evaluation["regime"])
        evaluated = self.clock()
        if evaluated >= bar_ms + 2 * MINUTE:
            return
        saved = await self.db.chart_option_decisions.find_one_and_update(
            {"_id": f"{VERSION}:{symbol}:{bar_ms}"}, {"$setOnInsert": {
                "symbol": symbol, "bar_ms": bar_ms, "session": day, "evaluated_ms": evaluated,
                "inputs_as_of_ms": stamp, "minute_revisions": revisions, "trigger_bar": rows[-1],
                "bar_revision": rows[-1]["bar_revision"], "available_ms": rows[-1]["available_ms"],
                "higher_timeframe": await self.context.context(symbol, day, rows, stamp),
                "evaluation": evaluation}}, upsert=True, return_document=ReturnDocument.AFTER)
        evaluation = saved["evaluation"]
        if evaluated < midnight + ENTRY_CUTOFF * MINUTE:
            await self.admit(symbol, day, midnight, bar_ms, saved["trigger_bar"], evaluation, saved)
        # Completeness is counted only for observations actually made on time.
        sess_id = f"{symbol}:{day}"
        await self.sessions.update_one(
            {"_id": sess_id},
            {"$set": {"symbol": symbol, "session": day}, "$addToSet": {"observed": bar_ms,
                                                                      "htf_v1_observed": bar_ms}},
            upsert=True,
        )
        if bar_ms == midnight + (ENTRY_CUTOFF - 1) * MINUTE:
            record = await self.sessions.find_one({"_id": sess_id})
            complete = set(range(start, bar_ms + 1, MINUTE)).issubset(record["observed"])
            await self.sessions.update_one({"_id": sess_id}, {"$set": {"complete": complete}})
            if set(range(start, bar_ms + 1, MINUTE)).issubset(record.get("htf_v1_observed", [])):
                await self.sessions.update_one({"_id": sess_id}, {"$set": {"comparison_complete": HTF_VERSION}})
        await self.state.update_one(
            {"_id": symbol},
            {
                "$set": {
                    "observed_through_ms": bar_ms + MINUTE,
                    "updated_ms": evaluated,
                    "status": evaluation["status"],
                    "reason": evaluation.get("reason"),
                    "regime": evaluation.get("regime"),
                    "breadth": breadth,
                    "features": evaluation.get("features", {}),
                    "higher_timeframe": saved["higher_timeframe"],
                }
            },
            upsert=True,
        )
        self.latency.add(symbol, day, bar_ms+MINUTE, saved["available_ms"], saved["evaluated_ms"])
        self.last_bar[symbol] = bar_ms
        self.publish(symbol)

    async def decide_resumptions(self, stamp):
        day, midnight, spec = session_clock(stamp)
        if not self.in_session or not observing_session(spec, (stamp - midnight) // MINUTE):
            return
        start = midnight + spec.open_min * MINUTE
        bar_ms = stamp // MINUTE * MINUTE - MINUTE
        await asyncio.gather(*(self.observe_resumption(symbol, day, midnight, start, bar_ms, stamp)
                               for symbol in SYMBOLS))

    async def observe_resumption(self, symbol, day, midnight, start, bar_ms, stamp):
        if self.resumption_last_bar.get(symbol) == bar_ms:
            return
        close = bar_ms + MINUTE
        if close < start + 60 * MINUTE or close >= midnight + ENTRY_CUTOFF * MINUTE:
            return
        try:
            rows = await self.resumption_minutes.through(symbol, day, start, bar_ms, stamp)
            if not rows:
                if stamp >= close + MAX_QUOTE_AGE:
                    await self.store_resumption_status(symbol, close, "waiting",
                                                       "Waiting for a finalized contiguous spot prefix.")
                return
            key = (symbol, day)
            self.resumption_inputs = {k: v for k, v in self.resumption_inputs.items() if k[1] == day}
            frozen = self.resumption_inputs.get(key)
            inputs = self.db.chart_option_resumption_inputs
            input_id = f"{resumption.SETUP_VERSION}:{symbol}:{day}"
            if frozen is None:
                frozen = await inputs.find_one({"_id": input_id})
            if frozen is None:
                history = []
                for prior_day in resumption.prior_session_dates(day):
                    _, prior_start, prior_end, _ = resumption.session_bounds(prior_day)
                    raw = await self.db.candles_1m.find({
                        "instrument": symbol, "ts": {"$gte": prior_start, "$lt": prior_end},
                    }).sort("ts", 1).to_list(400)
                    history.append([bar for row in raw if (bar := asof_candle(row, stamp)) is not None])
                if resumption.prior_daily_context(day, history) is None:
                    await self.store_resumption_status(symbol, close, "waiting", "Waiting for two complete prior spot sessions.")
                    self.resumption_last_bar[symbol] = bar_ms
                    return
                frozen = await inputs.find_one_and_update({"_id": input_id}, {"$setOnInsert": {
                    "symbol": symbol, "session": day, "history": history, "rows": [], "through_ms": start - MINUTE,
                }}, upsert=True, return_document=ReturnDocument.AFTER)
            # Once observed, later warehouse corrections cannot move a pending arm.
            if frozen["through_ms"] < bar_ms:
                delta = rows[len(frozen["rows"]):]
                result = await inputs.update_one({"_id": input_id, "through_ms": frozen["through_ms"]}, {
                    "$push": {"rows": {"$each": delta}},
                    "$set": {"through_ms": bar_ms},
                })
                if not result.modified_count:
                    self.resumption_inputs.pop(key, None)
                    return
                frozen["rows"].extend(delta)
                frozen["through_ms"] = bar_ms
            self.resumption_inputs[key] = frozen
            rows = frozen["rows"][:(bar_ms - start) // MINUTE + 1]
            if not rows or rows[-1]["ts"] != bar_ms or any(row["available_ms"] > stamp for row in rows):
                return
            observed = await asyncio.to_thread(resumption.evaluate_resumptions, symbol, rows, frozen["history"])
            evaluated = self.clock()
            if evaluated >= close + MINUTE:
                return
            collection = self.db.chart_option_resumption_decisions
            identity = {"_id": f"{resumption.SETUP_VERSION}:{symbol}:{bar_ms}"}
            profile = self.adaptive_models.get((symbol, day))
            candidates = [
                {**c, "adaptive_filter": adaptive.verdict(
                    profile, (close - start) // MINUTE, c["features"].get("path_efficiency_15m"), c["side"],
                )}
                for c in observed["candidates"] if c["signal_ms"] == close
            ]
            saved = await collection.find_one_and_update(identity, {"$setOnInsert": {
                "symbol": symbol, "session": day, "bar_ms": bar_ms, "evaluated_ms": evaluated,
                "inputs_as_of_ms": stamp, "available_ms": rows[-1]["available_ms"],
                "minute_revisions": [row["bar_revision"] for row in rows],
                "trigger_bar": rows[-1], "higher_timeframe": {},
                "evaluation": {**observed, "candidates": candidates},
            }}, upsert=True, return_document=ReturnDocument.AFTER)
            await self.admit(symbol, day, midnight, bar_ms, saved["trigger_bar"], saved["evaluation"], saved)
            await self.store_resumption_status(symbol, close, saved["evaluation"]["status"], saved["evaluation"]["reason"])
            self.resumption_last_bar[symbol] = bar_ms
        except Exception:
            logger.exception("Resumption paper observation unavailable for %s", symbol)

    async def store_resumption_status(self, symbol, close, status, reason):
        state = {
            "setup_version": resumption.SETUP_VERSION, "status": status,
            "reason": reason, "observed_through_ms": close,
        }
        if self.resumption_status.get(symbol) == state:
            return
        await self.state.update_one({"_id": symbol}, {"$set": {"resumption_research": state}}, upsert=True)
        self.resumption_status[symbol] = state
        self.publish(symbol)

    async def admit(self, symbol, day, midnight, bar_ms, bar, evaluation, saved):
        candidates = evaluation["candidates"]
        sides = {c["side"] for c in candidates if c["kind"] == "candidate"}
        quotes = {}
        for c in candidates:
            experiment = c["kind"] == "experiment"
            version = c["setup_version"] if experiment else VERSION
            target_expiry = resumption.target_expiry(symbol, day, c)
            sid = f"{version}:{symbol}:{bar_ms}:{c['setup']}:{c['side']}"
            if await self.plans.find_one({"_id": sid}, {"_id": 1}):
                continue
            quote_key = (version, c["side"], target_expiry)
            if quote_key not in quotes:
                identity = {"_id": f"{version}:{symbol}:{bar_ms}:{c['side']}"}
                if target_expiry is not None:
                    identity["_id"] += ":" + target_expiry
                collection = self.db.chart_option_quote_decisions
                observation = await collection.find_one(identity)
                if observation is None:
                    expiry_kwargs = {"target_expiry": target_expiry} if target_expiry is not None else {}
                    quote = await self.market.option(symbol, c["side"], bar["close"], self.clock(), **expiry_kwargs) or {}
                    decision_ms = self.clock()
                    surface = None if experiment else await self.derivatives(symbol, quote, decision_ms)
                    observation = await collection.find_one_and_update(identity, {"$setOnInsert": {
                        "quote": quote, "decision_ms": decision_ms, "derivatives": surface,
                    }}, upsert=True, return_document=ReturnDocument.AFTER)
                quotes[quote_key] = observation
            observation = quotes[quote_key]
            stamp, q = observation["decision_ms"], observation["quote"]
            values, blocker = make_plan(c, q, stamp, day, symbol)
            if values:
                values["expires_ms"] = min(values["expires_ms"], midnight + ENTRY_CUTOFF * MINUTE)
            if self.clock() >= min(bar_ms + 2 * MINUTE, midnight + ENTRY_CUTOFF * MINUTE):
                blocker = "The opportunity expired while collecting its option quote."
            if len(sides) > 1 and c["kind"] == "candidate":
                blocker = "Conflicting directions on this index."
            levels = ("entry_spot", "invalid_spot", "target_spot")
            if not all(finite(c.get(k)) and c[k] > 0 for k in levels):
                blocker = "Missing index risk levels."
            features = {
                **evaluation.get("features", {}),
                **c.get("features", {}),
                "minutes_from_open": (bar_ms - midnight) // MINUTE - 555,
            }
            features["range_ratio"] = features.get("slot_range_ratio")
            features["expiry_rollover"] = q.get("expiry_rollover") is True
            features["breadth_aligned"] = features.get("breadth_up" if c["side"] == "CE" else "breadth_down")
            features["body_ratio"] = (
                abs(bar["close"] - bar["open"]) / (bar["high"] - bar["low"])
                if bar["high"] > bar["low"]
                else 0.0
            )
            features.update(
                {k: values.pop(k) for k in ("risk_fraction", "spread_fraction", "dte") if k in values}
            )
            if not blocker and c["kind"] in {"candidate", "experiment"}:
                blocker = await self.risk_block(day, symbol, values, experiment=c["setup"]) if experiment else (
                    await self.risk_block(day, symbol, values)
                )
            doc = {
                **c,
                **values,
                "id": sid,
                "symbol": symbol,
                "session": day,
                "policy_version": version,
                "features": features,
                "regime": evaluation.get("regime"),
                "bar_ms": bar_ms,
                "decision_ms": stamp,
                "updated_ms": stamp,
                "square_ms": midnight + SQUARE * MINUTE,
                "status": "blocked" if blocker else "pending",
                "blocker": blocker,
                "revision": 0,
            }
            if "contract" not in doc and q.get("instrument_key") and q.get("side") == c["side"]:
                doc["contract"] = {k: q[k] for k in ("instrument_key", "expiry", "side", "strike", "tick_size",
                                                       "lot_size", "expiry_rollover", "front_expiry") if k in q}
            if q.get("previous_bar_ms") is not None:
                doc["option_candle"] = {
                    "expected_ms": q["previous_bar_ms"],
                    "source": q.get("previous_bar_source"),
                    "fallback_attempted": q.get("previous_bar_fallback", False),
                }
            if experiment:
                if target_expiry is not None:
                    doc["target_expiry"] = target_expiry
                doc["probability"] = collecting(blocker or "Unvalidated research-only paper observation.")
                doc["timing"] = {"bar_close_ms": c["signal_ms"], "available_ms": saved["available_ms"],
                                 "evaluated_ms": saved["evaluated_ms"], "decision_ms": stamp}
                doc["events"] = [{"status": doc["status"], "at_ms": stamp}]
                write = await self.plans.update_one({"_id": sid}, {"$setOnInsert": doc}, upsert=True)
                if write.upserted_id:
                    self.publish(symbol)
                continue
            model = self.model_cache.get(f"{VERSION}:{symbol}:{day}")
            trial = self.comparisons.get((symbol, day), {})
            if features["expiry_rollover"]:
                model = (model or {}).get("rollover") or collecting("Collecting expiry-rollover paper outcomes.")
                trial = trial.get("rollover", {})
            snapshot = plan_context(saved["higher_timeframe"], c["side"], c["entry_spot"], c["invalid_spot"])
            doc["higher_timeframe"] = snapshot
            doc["challenger"] = qualify(snapshot, c)
            doc["derivatives"] = observation["derivatives"]
            doc["timing"] = {"bar_close_ms": bar_ms+MINUTE, "available_ms": saved["available_ms"],
                             "evaluated_ms": saved["evaluated_ms"], "decision_ms": stamp}
            doc["probability"] = (
                collecting(blocker)
                if blocker
                else apply_feedback(opportunity(model, doc), doc, (model or {}).get("feedback"))
            )
            doc["baseline_probability"] = doc["probability"]
            validated = trial.get("summary", {}).get("by_setup", {}).get(c["setup"], {}).get("eligible")
            doc["alert_policy_version"] = VERSION
            if validated and doc["probability"]["eligible"]:
                decision = doc["challenger"]["decision"]
                if decision == "skip":
                    doc["alert_policy_version"] = HTF_VERSION
                    doc["probability"] = collecting("Validated higher-timeframe filter withheld this alert.")
                elif decision == "take":
                    probability = opportunity(trial["model"], doc)
                    if probability["eligible"]:
                        doc["probability"] = probability
                        doc["alert_policy_version"] = HTF_VERSION
            doc["events"] = [{"status": doc["status"], "at_ms": stamp}]
            write = await self.plans.update_one({"_id": sid}, {"$setOnInsert": doc}, upsert=True)
            if write.upserted_id and doc["probability"]["eligible"] and not blocker:
                self.publish(symbol, "opportunity", doc)

    async def derivatives(self, symbol, quote, stamp):
        from app.shadow_derivatives import unavailable
        try:
            return await asyncio.wait_for(observe_derivatives(self.db, getattr(self.market, "tick_lookup", None),
                                          symbol, quote, stamp), timeout=.15)
        except Exception as exc:
            logger.debug("Derivative observation unavailable for %s: %s", symbol, type(exc).__name__)
            return unavailable(quote.get("instrument_key"), stamp)

    async def risk_block(self, day, symbol, values, *, experiment=None):
        lane = {"kind": "experiment", "setup": experiment, "symbol": symbol} if experiment else {"kind": "candidate"}
        active = await self.plans.find(
            {**lane, "status": {"$in": ["pending", "filled"]}},
            {"risk_rupees": 1, "cash_rupees": 1, "symbol": 1},
        ).to_list(None)
        if any(r["symbol"] == symbol for r in active):
            return "Another paper plan is active on this index."
        if sum(r["risk_rupees"] for r in active) + values["risk_rupees"] > OPEN_RISK:
            return "Shared NIFTY and SENSEX paper risk limit reached."
        if sum(r["cash_rupees"] for r in active) + values["cash_rupees"] > POLICY["capital"]:
            return "Shared paper capital is committed."
        closed = await self.plans.find(
            {**lane, "session": day, "status": {"$in": ["closed", "unresolved"]}},
            {"status": 1, "net_rupees": 1},
        ).to_list(None)
        if any(r["status"] == "unresolved" for r in closed):
            return "A paper exit price is unknown for this session."
        if (
            sum(r["net_rupees"] for r in closed)
            - sum(r["risk_rupees"] for r in active)
            - values["risk_rupees"]
            < -DAY_LOSS
        ):
            return "Daily paper loss budget reached."
        return None

    async def resumption_spot(self, symbol, stamp):
        """Most recent minute close, independent of entry admission and forming prices."""
        close = stamp // MINUTE * MINUTE
        cached = self.resumption_closes.get(symbol)
        if cached and cached[0] == close and cached[2] <= stamp:
            return cached[:2]
        try:
            raw = await self.db.candles_1m.find_one({"instrument": symbol, "ts": close - MINUTE})
        except Exception:
            logger.exception("Finalized resumption spot unavailable for %s", symbol)
            return 0, None
        bar = asof_candle(raw or {}, stamp)
        if bar and finite(bar.get("close")) and bar["close"] > 0:
            self.resumption_closes[symbol] = (close, bar["close"], bar["available_ms"])
            return close, bar["close"]
        return 0, None

    async def advance(self, stamp):
        # On restart, also settle missed expirations and mark interrupted fills unresolved.
        if not self.in_session and stamp - getattr(self, "last_offhours", 0) < MINUTE:
            return
        self.last_offhours = stamp
        if not self.in_session and not await self.lease(stamp):
            return
        open_rows = (
            await self.plans.find(
                {"$or": [{"status": {"$in": ["pending", "filled"]}}, {"stress_pending": True}]}
            )
            .sort("decision_ms", 1)
            .limit(200)
            .to_list(200)
        )
        keys = set()
        for row in open_rows:
            expired = row["status"] == "pending" and stamp >= row["expires_ms"]
            blind = row["status"] == "filled" and stamp - row["last_seen_ms"] > MAX_BLIND_MS
            late_stress = row.get("stress_pending") and stamp - row["exit_ms"] > MAX_BLIND_MS
            if not (expired or blind or late_stress):
                keys.add(row["contract"]["instrument_key"])
        quotes = await self.market.quotes(keys, self.clock()) if keys else {}
        for row in open_rows:
            key = row["contract"]["instrument_key"]
            q, tick = quotes.get(key, {}), self.clock()
            if row.get("stress_pending"):
                update = None
                if tick - row["exit_ms"] > MAX_BLIND_MS:
                    update = {"stress_pending": False}
                elif (
                    fresh(q, tick)
                    and q.get("instrument_key") == key
                    and q["quote_ms"] >= row["exit_ms"] + 2000
                    and q["bid_qty"] >= row["quantity"]
                ):
                    stress = None
                    if row.get("delay_ask") is not None:
                        buy = max(row["fill_price"], row["delay_ask"])
                        sell = max(
                            0,
                            min(row["exit_price"], q["bid"])
                            - (row["entry_quote"]["ask"] - row["entry_quote"]["bid"]),
                        )
                        stress = round(
                            (sell - buy) * row["quantity"]
                            - charges(row["symbol"], buy, sell, row["quantity"], tick),
                            2,
                        )
                        if buy > row["entry_limit"]:
                            stress = min(0, row["net_rupees"])
                    update = {"stress_net": stress, "stress_pending": False}
            else:
                if row.get("exit_policy") == resumption.EXIT_POLICY:
                    st, spot = await self.resumption_spot(row["symbol"], tick)
                    tick = self.clock()
                    if st < row["signal_ms"]:
                        spot = None
                else:
                    st, spot = self.spots.get(row["symbol"], (0, None))
                    forming = self.forming(row["symbol"]) if self.forming else None
                    if forming and 0 <= tick - forming.get("last_tick_ts", 0) <= MAX_QUOTE_AGE:
                        st, spot = forming["last_tick_ts"], forming.get("close")
                update = next_state(row, q, tick, spot if tick - st < MINUTE else None)
            if update:
                outcome = review(row, update)
                if outcome:
                    update["review"] = outcome
                change = {"$set": {**update, "updated_ms": tick}, "$inc": {"revision": 1}}
                if "status" in update:
                    change["$push"] = {
                        "events": {
                            "status": update["status"],
                            "at_ms": tick,
                            "reason": update.get("exit_reason"),
                        }
                    }
                res = await self.plans.update_one({"_id": row["_id"], "revision": row["revision"]}, change)
                if res.modified_count and "status" in update:
                    self.publish(row["symbol"])

    async def snapshot(self, symbol, limit, before=None):
        query = {"symbol": symbol}
        if before is not None:
            query["decision_ms"] = {"$lt": before}
        rows = (
            await self.plans.find(query, {"_id": 0})
            .sort([("decision_ms", -1), ("id", 1)])
            .limit(limit + 1)
            .to_list(limit + 1)
        )
        more = len(rows) > limit
        if more:
            cutoff = rows[limit - 1]["decision_ms"]
            rows = [r for r in rows if r["decision_ms"] > cutoff]
            rows.extend(
                await self.plans.find({"symbol": symbol, "decision_ms": cutoff}, {"_id": 0})
                .sort("id", 1)
                .to_list(None)
            )
        state = await self.state.find_one({"_id": symbol}, {"_id": 0}) or {}
        stamp = self.clock()
        day, midnight, spec = session_clock(stamp)
        minute = (stamp - midnight) // MINUTE
        current = observing_session(spec, minute)
        session_record = await self.sessions.find_one({"_id": f"{symbol}:{day}"}, {"observed": 1})
        if (state.get("observed_through_ms") or 0) < midnight:
            state.update(observed_through_ms=None, updated_ms=None, higher_timeframe=None,
                         regime="UNKNOWN", features={}, breadth={})
        if not current:
            state.update(
                status="outside_session", reason="Paper observation resumes in the next regular session."
            )
        elif stamp - (state.get("updated_ms") or 0) > 2 * MINUTE:
            state.update(status="waiting", reason="Waiting for fresh completed index candles.",
                         higher_timeframe=None, regime="UNKNOWN", features={}, breadth={})
        if (state.get("higher_timeframe") or {}).get("as_of_ms", 0) < midnight:
            state["higher_timeframe"] = None
        research = state.get("resumption_research") or {}
        if current and minute >= ENTRY_CUTOFF:
            state["resumption_research"] = {
                "setup_version": resumption.SETUP_VERSION, "status": "closed",
                "reason": "The paper entry window closed at 14:50 IST.",
                "observed_through_ms": research.get("observed_through_ms"),
            }
        elif not current or stamp - (research.get("observed_through_ms") or 0) > 2 * MINUTE:
            state["resumption_research"] = {
                "setup_version": resumption.SETUP_VERSION, "status": "waiting",
                "reason": ("Paper observation resumes in the next regular session." if not current
                           else "Waiting for fresh finalized minutes and a completed session-aligned hour."),
                "observed_through_ms": None,
            }
        if target_expiry := resumption.study_expiry(symbol, day):
            state["resumption_research"]["target_expiry"] = target_expiry
        if adaptive_model := self.adaptive_models.get((symbol, day)):
            state["resumption_research"]["adaptive_filter"] = {
                "version": adaptive.VERSION, "reference_sessions": len(adaptive_model["days"]),
                "comparison": adaptive_model["comparison"], "as_of": day,
            }
        model = self.model_cache.get(f"{VERSION}:{symbol}:{day}") or {}
        summary = {k: model[k] for k in ("eligible", "sessions", "as_of", "reason") if k in model}
        return {
            **state,
            "symbol": symbol,
            "current_session": day,
            "session_observation": session_observation(stamp, midnight, spec, session_record),
            "as_of_ms": stamp,
            "items": rows,
            "models": summary,
            "latency": self.latency.snapshot(symbol, day),
            "comparison": self.comparisons.get((symbol, day), {}).get("summary"),
            "live_pattern": self.patterns.get(symbol),
            "feedback": self.feedback.get(symbol),
            "has_more": more,
            "next_before": rows[-1]["decision_ms"] if more and rows else None,
        }


def shared_session_dates(history):
    symbols = defaultdict(set)
    for r in history:
        symbols[r["session"]].add(r["symbol"])
    return sorted(d for d, seen in symbols.items() if set(SYMBOLS) <= seen)


def slot_profile(rows):
    by_day = defaultdict(dict)
    for row in rows:
        local = datetime.fromtimestamp(row["ts"] / 1000, IST)
        minute = local.hour * 60 + local.minute - 555
        if 0 <= minute < 360 and row["ts"] % MINUTE == 0:
            by_day[local.date()][minute] = row
    complete = [day for day, mins in sorted(by_day.items()) if len(mins) == 360][-20:]
    if len(complete) < 10:
        return {}
    result = {}
    for start in range(0, 360, 5):
        ranges = []
        for day in complete:
            bars = [by_day[day][m] for m in range(start, start + 5)]
            if all(all(finite(b.get(k)) and b[k] > 0 for k in ("open", "high", "low")) for b in bars):
                ranges.append(
                    (max(b["high"] for b in bars) - min(b["low"] for b in bars)) * 10000 / bars[0]["open"]
                )
        if len(ranges) >= 10:
            result[start // 5] = median(ranges)
    return result
