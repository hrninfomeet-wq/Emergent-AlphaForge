"""Opt-in prospective NIFTY S5 inputs. No signals, orders, or shared journal writes."""
from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from datetime import date, datetime, time as wall_time, timedelta, timezone
from urllib.parse import urlencode

from app.candle_versions import asof_candle
from app.chain_snapshot import normalize_chain_response
from app.instruments import AUX_INSTRUMENT_KEYS, INSTRUMENT_KEYS, contract_identity_key
from app.session_spec import OPTIONS, session_spec
from app.shadow_market import _broker, _closed_bars, _market_get

log = logging.getLogger(__name__)
FLAG = "ALPHAFORGE_S5_CAPTURE"
VERSION = "nifty-s5-inputs-v1"
COLLECTION = "astra_s5_capture"
SYMBOL = "NIFTY"
IST = timezone(timedelta(hours=5, minutes=30))
MINUTE = 60_000
PREP_MINUTE = 9 * 60 + 17
PREP_CUTOFF_SECONDS = 100  # 09:18:40, before the candidate bar opens
OPEN_MINUTE = 9 * 60 + 20
END_MINUTE = 14 * 60
ARRIVAL_MS = 10_000
QUOTE_MAX_AGE_MS = 5_000
VIX_MAX_AGE_MS = 5 * MINUTE
MAX_PER_SIDE = 10
PRICE_BUFFER = (25.0, 125.0)  # Broader than S5's research band; not an entry rule.
REFERENCE_MID = 62.5


def enabled() -> bool:
    return os.environ.get(FLAG, "").strip() == "1"


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def at(day: str, minute: int) -> int:
    base = datetime.combine(date.fromisoformat(day), wall_time(), tzinfo=IST)
    return int((base + timedelta(minutes=minute)).timestamp() * 1000)


def regular_session(day: str) -> bool:
    spec = session_spec(day, OPTIONS)
    return spec.expected_candles > 0 and spec.open_min == 555 and spec.close_min > END_MINUTE


def positive(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value > 0)


def stamp(value):
    if isinstance(value, datetime):
        return int((value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp() * 1000)
    return int(value) if positive(value) else None


def listed_terms(rows, day: str, cutoff: int):
    """Return the first eligible weekly expiry after today, using knowledge at cutoff."""
    eligible = []
    for r in rows:
        seen = stamp(r.get("first_seen_at"))
        expiry = r.get("expiry_date")
        if not seen or seen > cutoff or r.get("weekly") is not True or not isinstance(expiry, str):
            continue
        try:
            if date.fromisoformat(expiry).isoformat() != expiry or expiry <= day:
                continue
        except ValueError:
            continue
        eligible.append(r)
    expiry = min((r["expiry_date"] for r in eligible), default=None)
    return expiry, [r for r in eligible if r["expiry_date"] == expiry]


def capture_universe(chain, terms, expiry: str, day: str):
    """Freeze a bounded strip, preserving both missing contracts and truncation."""
    valid, duplicate = {}, set()
    keys = set()
    counts = {side: 0 for side in ("CE", "PE")}
    candidates = {side: [] for side in counts}
    chain_seen = {}
    if (chain.get("expiry_date") != expiry or chain.get("session_date") != day
            or chain.get("underlying_key") != INSTRUMENT_KEYS[SYMBOL]):
        return [], counts, counts.copy()
    for term in terms:
        key = term.get("instrument_key")
        side, strike, lot = term.get("side"), term.get("strike"), term.get("lot_size")
        if (not isinstance(key, str) or not key.startswith("NSE_FO|")
                or len(key.split("|")) != 2 or side not in counts
                or not positive(strike) or not positive(lot) or int(lot) != lot):
            continue
        if key in valid:
            duplicate.add(key)
        valid[key] = term
    for row in chain.get("strikes") or []:
        strike = row.get("strike")
        if not positive(strike):
            continue
        for side in counts:
            leg = row.get(side.lower()) or {}
            key, ltp = leg.get("instrument_key"), leg.get("ltp")
            if not isinstance(key, str) or not positive(ltp) or not PRICE_BUFFER[0] <= ltp <= PRICE_BUFFER[1]:
                continue
            chain_seen[key] = chain_seen.get(key, 0) + 1
            candidates[side].append((key, strike, ltp))
    unmatched = counts.copy()
    result = []
    for side, items in candidates.items():
        counts[side] = len(items)
        ranked = []
        for key, strike, ltp in items:
            term = valid.get(key)
            if (not term or key in duplicate or chain_seen[key] != 1 or term["side"] != side
                    or term["strike"] != strike or term["expiry_date"] != expiry or key in keys):
                unmatched[side] += 1
                continue
            ranked.append((abs(ltp - REFERENCE_MID), strike, key, ltp, term))
        for _, strike, key, ltp, term in sorted(ranked, key=lambda r: r[:3])[:MAX_PER_SIDE]:
            keys.add(key)
            result.append(dict(contract_id=contract_identity_key(key, expiry), instrument_key=key,
                               expiry=expiry, side=side, strike=strike, lot_size=int(term["lot_size"]),
                               master_first_seen_ms=stamp(term["first_seen_at"]), discovery_ltp=ltp))
    return result, counts, unmatched


def book_sample(tick, key: str, slot: int, recorded: int, *, vix=False):
    if not tick or tick.get("instrument_key") != key or tick.get("initial_snapshot"):
        return {"reason": "no_observed_quote"}
    provider, local = stamp(tick.get("received_ts")), stamp(tick.get("ingest_ts"))
    max_age = VIX_MAX_AGE_MS if vix else QUOTE_MAX_AGE_MS
    if (not provider or not local or not slot - max_age <= provider <= local <= recorded
            or provider > slot + ARRIVAL_MS or local > slot + ARRIVAL_MS):
        return {"reason": "missing_or_stale_quote_clock"}
    out = dict(provider_ms=provider, received_ms=local,
               tick_timestamp_ms=stamp(tick.get("ts")), source=tick.get("source"))
    if positive(tick.get("last_price")):
        out["last_price"] = tick["last_price"]
    if vix:
        return out if "last_price" in out else {"reason": "missing_vix_price"}
    b, a, bq, aq = (tick.get(k) for k in (
        "best_bid_price", "best_ask_price", "best_bid_quantity", "best_ask_quantity"))
    if not all(positive(x) for x in (b, a, bq, aq)) or a < b:
        return {**out, "reason": "missing_or_crossed_book"}
    return dict(out, bid=b, ask=a, bid_qty=bq, ask_qty=aq)


async def default_chain(expiry):
    query = urlencode({"instrument_key": INSTRUMENT_KEYS[SYMBOL], "expiry_date": expiry})
    return await _market_get("/v2/option/chain?" + query)


async def default_ohlc(keys):
    return await _broker("/v3/market-quote/ohlc", keys)


class Capture:
    def __init__(self, db, manager, *, clock=now_ms, sleep=asyncio.sleep,
                 fetch_chain=default_chain, fetch_ohlc=default_ohlc):
        self.db, self.manager = db, manager
        self.clock, self.sleep = clock, sleep
        self.fetch_chain, self.fetch_ohlc = fetch_chain, fetch_ohlc

    def identity(self, day, kind):
        return f"{VERSION}:{day}:{kind}"

    async def insert_once(self, day, kind, **fields):
        key = self.identity(day, kind)
        result = await asyncio.wait_for(self.db[COLLECTION].update_one(
            {"_id": key},
            {"$setOnInsert": dict(session=day, symbol=SYMBOL, kind=kind, version=VERSION,
                                  recorded_ms=self.clock(), **fields)},
            upsert=True,
        ), timeout=5.0)
        return result.upserted_id is not None

    async def wait_until(self, target):
        remaining = target - self.clock()
        if remaining > 0:
            await self.sleep(remaining / 1000)

    async def opening_bars(self, day, contracts):
        opening = at(day, OPEN_MINUTE)
        target, deadline = opening - MINUTE, opening + ARRIVAL_MS
        await self.wait_until(opening + 1_000)
        by_key = {c["instrument_key"]: c for c in contracts}
        found, errors = {}, []
        for attempt in range(2):
            waiting = set(by_key) - set(found)
            if not waiting or self.clock() >= deadline:
                break
            try:
                request_ms = self.clock()
                left = min(4.0, (deadline - request_ms) / 1000)
                if left <= 0:
                    break
                raw = await asyncio.wait_for(self.fetch_ohlc(waiting), timeout=left)
                received = self.clock()
                if received < request_ms or received > deadline:
                    errors.append("option_ohlc_arrived_late")
                    break
                normalized = _closed_bars(raw, waiting, target)
                for key, bar in normalized.items():
                    found[key] = dict(bar, requested_ms=request_ms, received_ms=received,
                                      source="upstox_prev_ohlc_i1")
            except Exception as exc:
                errors.append("option_ohlc_" + type(exc).__name__)
            if attempt == 0 and set(by_key) - set(found):
                await self.wait_until(opening + 5_000)
        rows = []
        for key, c in by_key.items():
            rows.append(dict(contract_id=c["contract_id"], bar=found.get(key),
                             reason=None if key in found else "no_traded_0919_bar_known_at_deadline"))
        return rows, errors

    async def opening_spot(self, day):
        opened, opening = at(day, 555), at(day, OPEN_MINUTE)
        deadline = min(self.clock(), opening + ARRIVAL_MS)
        cursor = self.db.candles_1m.find(
            {"instrument": SYMBOL, "ts": {"$gte": opened, "$lt": opening}},
            {"_id": 0, "ts": 1, "close": 1, "open": 1, "bar_status": 1,
             "bar_revision": 1, "available_ms": 1, "bar_history": 1, "repair_pending_ms": 1},
        )
        rows = await asyncio.wait_for(cursor.to_list(length=20), timeout=4.0)
        by_time = {}
        for r in rows:
            by_time.setdefault(r["ts"], []).append(r)
        result = []
        for t in range(opened, opening, MINUTE):
            candidates = by_time.get(t, [])
            bar = asof_candle(candidates[0], deadline) if len(candidates) == 1 else None
            result.append(dict(ts=t, bar=bar if bar and positive(bar.get("close")) else None))
        return result

    async def record_session(self, day):
        """One owner per day. No duplicate GETs or retrospective recovery on restart."""
        if not regular_session(day):
            return
        prep = at(day, PREP_MINUTE)
        end = at(day, END_MINUTE)
        cutoff = prep + PREP_CUTOFF_SECONDS * 1000
        if not prep <= self.clock() < end:
            return
        if not await self.insert_once(day, "claim", prep_deadline_ms=cutoff):
            return
        lease = None
        slots_written = 0
        outcome = "capture_interrupted"
        try:
            if self.clock() >= cutoff:
                outcome = "process_not_ready_before_opening_bar"
                return
            now = datetime.fromtimestamp(self.clock() / 1000, timezone.utc)
            cursor = self.db.option_contracts.find(
                {"underlying": SYMBOL, "weekly": True, "expiry_date": {"$gt": day},
                 "first_seen_at": {"$lte": now}},
                {"_id": 0, "instrument_key": 1, "expiry_date": 1, "side": 1,
                 "strike": 1, "lot_size": 1, "weekly": 1, "first_seen_at": 1},
            ).sort("expiry_date", 1).limit(2400)
            terms_rows = await asyncio.wait_for(cursor.to_list(length=2400), timeout=4.0)
            requested = self.clock()
            expiry, terms = listed_terms(terms_rows, day, requested)
            if not expiry:
                outcome = "no_known_weekly_expiry"
                return
            raw = await asyncio.wait_for(self.fetch_chain(expiry), timeout=4.0)
            received = self.clock()
            if not requested <= received <= cutoff or received - requested > ARRIVAL_MS:
                outcome = "discovery_chain_arrived_late"
                return
            # Remove rows with other expiry/underlying, rather than trusting the first metadata row.
            data = raw.get("data") if isinstance(raw, dict) else None
            rows = [r for r in data or [] if isinstance(r, dict)
                    and str(r.get("expiry", ""))[:10] == expiry
                    and r.get("underlying_key") == INSTRUMENT_KEYS[SYMBOL]]
            chain = normalize_chain_response({"data": rows}, instrument=SYMBOL,
                                             captured_ts_ms=requested, session_date=day)
            contracts, counts, unmatched = capture_universe(chain, terms, expiry, day)
            matched = {side: sum(c["side"] == side for c in contracts) for side in counts}
            await self.insert_once(day, "universe", expiry=expiry, chain_requested_ms=requested,
                                   chain_received_ms=received, spot=chain.get("spot"),
                                   contracts=contracts, candidates_in_buffer=counts,
                                   unmatched=unmatched, cap_excluded={
                                       side: counts[side] - unmatched[side] - matched[side] for side in counts
                                   }, discovery_band=list(PRICE_BUFFER))
            if not contracts:
                outcome = "no_exact_contracts_in_discovery_strip"
                return
            lease_error = None
            if self.clock() < cutoff:
                try:
                    seconds = min(5.0, (cutoff - self.clock()) / 1000)
                    lease = await asyncio.wait_for(
                        self.manager.acquire_quote_batch([c["instrument_key"] for c in contracts]), seconds
                    )
                except Exception as exc:
                    lease_error = type(exc).__name__
            else:
                lease_error = "lease_deadline_missed"
            option_bars, errors = await self.opening_bars(day, contracts)
            try:
                spot = await self.opening_spot(day)
            except Exception as exc:
                spot = []
                errors.append("spot_" + type(exc).__name__)
            counts_known = {side: sum(c['side'] == side and item['bar'] is not None
                                      for c, item in zip(contracts, option_bars)) for side in counts}
            await self.insert_once(day, "opening", expiry=expiry, option_bars=option_bars, spot_bars=spot,
                                   option_bars_known_by_side=counts_known,
                                   spot_bars_known=sum(item['bar'] is not None for item in spot),
                                   deadline_ms=at(day, OPEN_MINUTE) + ARRIVAL_MS,
                                   quote_lease_ok=lease is not None, quote_lease_error=lease_error,
                                   bar_read_errors=errors)
            # One sampled tape receipt per minute. No inferring continuous holds or fills.
            for slot in range(at(day, OPEN_MINUTE), end + 1, MINUTE):
                await self.wait_until(slot + 2_000)
                recorded = self.clock()
                if not slot <= recorded <= slot + ARRIVAL_MS:
                    continue
                quotes = {c["contract_id"]: book_sample(
                    self.manager.latest_tick_for(c["instrument_key"]), c["instrument_key"], slot, recorded
                ) for c in contracts}
                vix_key = AUX_INSTRUMENT_KEYS["INDIAVIX"]
                vix = book_sample(self.manager.latest_tick_for(vix_key), vix_key, slot, recorded, vix=True)
                if await self.insert_once(day, f"sample:{slot}", slot_ms=slot, sample_observed_ms=recorded,
                                          expiry=expiry, quotes=quotes, vix=vix):
                    slots_written += 1
            outcome = "completed_capture" if lease else "completed_without_quote_lease"
        except Exception as exc:
            outcome = "capture_" + type(exc).__name__
            log.warning("NIFTY S5 capture stopped: %s", type(exc).__name__)
        finally:
            release_error = None
            try:
                if lease is not None:
                    await asyncio.wait_for(self.manager.release_quote_batch(lease), timeout=5.0)
            except Exception as exc:
                release_error = type(exc).__name__
                log.warning("NIFTY S5 quote lease cleanup failed: %s", release_error)
            finally:
                # Missing slots remain visible; never synthesize rows after their deadlines.
                await self.insert_once(day, "end", outcome=outcome, sample_slots=slots_written,
                                       expected_slots=END_MINUTE - OPEN_MINUTE + 1,
                                       quote_release_error=release_error)

    async def run(self):
        last = None
        while True:
            try:
                current = self.clock()
                day = datetime.fromtimestamp(current / 1000, IST).date().isoformat()
                if last != day and at(day, PREP_MINUTE) <= current < at(day, END_MINUTE):
                    last = day
                    await self.record_session(day)
            except Exception as exc:
                # Independent observer: a capture error must not stop AlphaForge.
                log.warning("NIFTY S5 observer error: %s", type(exc).__name__)
            await self.sleep(2 if 0 <= self.clock() - at(day, PREP_MINUTE) < 180_000 else 15)

