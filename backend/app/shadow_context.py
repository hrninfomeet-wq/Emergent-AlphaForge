"""Causal daily and hourly index context for forward chart observations.

The session seed fixes the historical warehouse inputs visible at warm-up.
Native daily reference candles are captured separately so a late correction
or restored broker connection cannot change an earlier decision's context.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from math import isfinite
from time import time
from urllib.parse import quote

import pandas as pd
from pymongo import ReturnDocument

from app.candle_versions import asof_candle
from app.cpr import cpr_levels
from app.indicators import atr, detect_swing_points
from app.market_analysis import classify_trend
from app.session_spec import LEGACY_SESSION_CANDLES, session_spec
from app.shadow_setups import IST, MINUTE

VERSION = "htf_v1"
HOUR = 60 * MINUTE
OHLC = ("open", "high", "low", "close")
LEVELS = ("cpr_p", "cpr_tc", "cpr_bc", "R1", "S1", "R2", "S2")
TREND_BARS = 5
SEED_DAYS = 8
DAILY_TOLERANCE = 0.05  # points; report the actual vendor/warehouse deltas as well


def _midnight(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=IST).timestamp() * 1000)


def _prior_sessions(day):
    cursor = date.fromisoformat(day)
    days = []
    while len(days) < SEED_DAYS:
        cursor -= timedelta(days=1)
        if session_spec(cursor.isoformat()).expected_candles:
            days.append(cursor.isoformat())
    return days[::-1]


def _valid(bar):
    if not isinstance(bar, dict):
        return False
    values = [bar.get(k) for k in OHLC]
    if not all(isinstance(v, (float, int)) and not isinstance(v, bool) and isfinite(v) and v > 0 for v in values):
        return False
    o, h, l, c = values
    return l <= min(o, c) <= max(o, c) <= h


def _index_minutes(rows, as_of_ms, *, archive):
    by_ts = {}
    for raw in rows:
        bar = asof_candle(raw, as_of_ms, allow_legacy=archive)
        if bar is None:
            continue
        ts = bar.get("ts")
        if not isinstance(ts, int) or ts % MINUTE or ts + MINUTE > as_of_ms:
            continue
        if bar.get("bar_end_ms", ts + MINUTE) != ts + MINUTE:
            continue
        # A duplicate (even if individually valid) is ambiguous.
        by_ts[ts] = bar if ts not in by_ts and _valid(bar) else None
    return by_ts


def _block(index, start, length):
    end = start + length * MINUTE
    rows = [index.get(stamp) for stamp in range(start, end, MINUTE)]
    if not all(rows):
        return None
    return dict(open=rows[0]["open"], high=max(r["high"] for r in rows),
                low=min(r["low"] for r in rows), close=rows[-1]["close"], end_ms=end,
                legacy_minutes=sum(r.get("bar_status") is None for r in rows),
                available_ms=max(end, max(r.get("available_ms") or 0 for r in rows)))


def _hours(day, index, as_of_ms):
    spec = session_spec(day)
    start = _midnight(day) + spec.open_min * MINUTE
    stop = _midnight(day) + (spec.cas_start_min or spec.close_min) * MINUTE
    return [_block(index, edge - HOUR, 60) for edge in range(start + HOUR, min(stop, as_of_ms) + 1, HOUR)]


def build_seed(day, rows, as_of_ms):
    """Fix a compact history from preceding calendar sessions, including genuine gaps."""
    index = _index_minutes(rows, as_of_ms, archive=True)
    days = _prior_sessions(day)
    daily, hours = {}, []
    for prior in days:
        spec = session_spec(prior)
        if spec.expected_candles != LEGACY_SESSION_CANDLES:
            hours.clear()
            continue
        start = _midnight(prior) + spec.open_min * MINUTE
        bar = _block(index, start, spec.expected_candles)
        if bar:
            daily[prior] = bar
        for hour in _hours(prior, index, as_of_ms):
            if hour is None:
                hours.clear()
            else:
                hours.append(dict(hour, session=prior))
    return dict(version=VERSION, session=day, available_ms=as_of_ms, days=days,
                daily_bars=daily, hours=hours)


def _missing(reason, **extra):
    return dict(status="unavailable", reason=reason, bias=None, **extra)


def _daily(seed, reference):
    prior = seed["days"][-1]
    archived = seed["daily_bars"]
    base = dict(session=prior, levels={}, source="warehouse_1m", reconciliation="unverified",
                tolerance_points=DAILY_TOLERANCE,
                available_ms=seed["available_ms"])
    if prior not in archived:
        return _missing("prior_session_incomplete", **base)
    last = archived[prior]
    base.update(warehouse_ohlc={field: last[field] for field in OHLC},
                prior_open=last["open"], prior_high=last["high"], prior_low=last["low"],
                legacy_minutes=last["legacy_minutes"],
                prior_close=last["close"], end_ms=last["end_ms"])
    refs = reference.get("bars", {}) if reference else {}
    if not _valid(refs.get(prior)):
        return _missing("daily_reference_unavailable", **base)
    base.update(available_ms=max(base["available_ms"], reference["available_ms"]),
                reference_ohlc={field: refs[prior][field] for field in OHLC},
                reference_source="upstox_native_1d")
    verified = []
    for day in reversed(seed["days"]):
        if day not in archived or not _valid(refs.get(day)):
            break
        deltas = {f: round(archived[day][f] - refs[day][f], 6) for f in OHLC}
        mismatches = [k for k, delta in deltas.items() if abs(delta) > DAILY_TOLERANCE]
        if day == prior:
            base["reference_deltas"] = deltas
            base["mismatch_fields"] = mismatches
        if mismatches:
            if day == prior:
                base["reconciliation"] = "mismatch"
                return _missing("daily_reference_mismatch", **base)
            break
        verified.append(archived[day])
    base["reconciliation"] = "matched"
    base["source"] = "warehouse_1m+upstox_native_1d"
    # Supply an empty current-session row so the existing shifted CPR helper
    # publishes only yesterday's values onto today's session.
    frame = pd.DataFrame([dict(last, session_date=prior), dict(session_date=seed["session"])])
    pivots = cpr_levels(frame).iloc[-1]
    base["levels"] = {key: float(pivots[key]) for key in LEVELS}
    base["trend_samples"] = min(TREND_BARS, len(verified))
    closes = [bar["close"] for bar in reversed(verified[:TREND_BARS])]
    bias = classify_trend(closes) if len(closes) == TREND_BARS else None
    return dict(base, status="ready", reason=None if bias else "daily_trend_warming", bias=bias)


def _hourly(bars, day, seeded_ms):
    if not bars:
        return _missing("hour_missing_or_incomplete", previous_session=False)
    last = bars[-1]
    frame = detect_swing_points(pd.DataFrame(bars))
    last_atr = atr(frame).iloc[-1]
    fields = {}
    # Require the entire configured trailing window for a confirmed swing.
    for kind in ("high", "low"):
        confirmed = frame.iloc[10:].loc[lambda x: x["is_swing_" + kind]]
        fields["swing_" + kind] = float(confirmed[kind].iloc[-1]) if not confirmed.empty else None
        fields["swing_" + kind + "_end_ms"] = int(confirmed.end_ms.iloc[-1]) if not confirmed.empty else None
    n = min(TREND_BARS, len(bars))
    return dict(status="ready", reason=None if n == TREND_BARS else "hourly_trend_warming",
                source="archive_grid_1m_session_hours" if last["legacy_minutes"] else "final_1m_session_hours",
                legacy_minutes=last["legacy_minutes"], archive_hours=sum(bool(b["legacy_minutes"]) for b in bars),
                session=last["session"], previous_session=last["session"] != day,
                end_ms=last["end_ms"], available_ms=max(seeded_ms, max(r["available_ms"] for r in bars)),
                bias=classify_trend(frame.close.tail(n).tolist()) if n == TREND_BARS else None,
                trend_samples=n, atr=float(last_atr) if pd.notna(last_atr) else None, **fields)


def plan_context(snapshot, side, entry_spot, invalid_spot):
    """Attach signed spot risk and distance to the first level on the trade's path."""
    daily, hourly = snapshot["daily"], snapshot["hourly"]
    direction = {"CE": 1, "PE": -1}.get(side, 0)
    result = dict(snapshot, alignment="unknown", barrier_side={1: "resistance", -1: "support"}.get(direction),
                  nearest_level=None, room_r=None, anchor_level=None, anchor_r=None,
                  room_status="incomplete_context")
    if not direction or not all(isinstance(x, (float, int)) and isfinite(x) and x > 0 for x in (entry_spot, invalid_spot)):
        return dict(result, room_status="invalid_risk")
    risk = direction * (entry_spot - invalid_spot)
    if risk <= 0:
        return dict(result, room_status="invalid_risk")
    wanted = "up" if direction == 1 else "down"
    verified_daily = daily["status"] == "ready" and daily.get("reconciliation") == "matched"
    biases = [daily.get("bias") if verified_daily else None, hourly.get("bias") if hourly["status"] == "ready" else None]
    if len(biases) == 2 and all(b in {"up", "down", "flat"} for b in biases):
        opposite = "down" if direction == 1 else "up"
        result["alignment"] = "mixed"
        if biases.count(wanted) == 2:
            result["alignment"] = "aligned"
        elif biases.count(opposite) == 2:
            result["alignment"] = "opposed"
    levels = {}
    if verified_daily:
        levels.update({k: daily.get(k) for k in ("prior_high", "prior_low", "prior_close")})
        levels.update(daily.get("levels", {}))
    if hourly["status"] == "ready":
        levels.update({k: hourly.get(k) for k in ("swing_high", "swing_low")})
    ahead = [(direction * (v - entry_spot), name, v) for name, v in levels.items()
             if v is not None and direction * (v - entry_spot) >= 0]
    behind = [(direction * (entry_spot - v), name, v) for name, v in levels.items()
              if v is not None and direction * (entry_spot - v) >= 0]
    if behind:
        distance, name, price = min(behind)
        result.update(anchor_level=dict(name=name, price=price), anchor_r=distance / risk)
    covered = verified_daily and hourly["status"] == "ready" and all(
        hourly.get(k) is not None for k in ("swing_high", "swing_low"))
    if ahead:
        distance, name, price = min(ahead)
        result.update(nearest_level=dict(name=name, price=price), room_r=distance / risk)
    if covered:
        result["room_status"] = "known" if ahead else "no_level_ahead"
    return result


async def upstox_daily_reference(symbol, start_day, end_day):
    """Request native historical daily candles, independent of chart warehouse merging."""
    from app.chart_data import _broker_bars, _default_get
    from app.upstox_client import INSTRUMENT_KEYS, _base_url
    instrument = quote(INSTRUMENT_KEYS[symbol], safe="")
    url = f"{_base_url().rstrip('/')}/v3/historical-candle/{instrument}/days/1/{end_day}/{start_day}"
    rows, _ = _broker_bars(await _default_get(url), "1d", False, (_midnight(end_day) // 1000) + 86400)
    return {datetime.fromtimestamp(r["time"], IST).date().isoformat(): {k: r[k] for k in OHLC} for r in rows}


def _with_age(component, stamp):
    output = dict(component)
    for field in ("end_ms", "swing_high_end_ms", "swing_low_end_ms"):
        if component.get(field) is not None:
            output[field.replace("end_ms", "age_ms")] = stamp - component[field]
    return output


class ShadowContextStore:
    """One bounded history read per symbol/session. Broker IO is exclusive to prime()."""

    def __init__(self, db, daily_provider=None, clock=None):
        self.db = db
        self.daily_provider = daily_provider
        self.clock = clock if clock is not None else lambda: int(time() * 1000)
        self.seeds = {}
        self.references = {}
        self.retry_ms = {}
        self.locks = {}
        self.hour_cache = {}
        self.block_cache = {}
        self.daily_cache = {}

    def needs_prime(self, symbol, day):
        key = (symbol, day)
        return key not in self.seeds or (self.daily_provider is not None and key not in self.references
                                         and self.clock() >= self.retry_ms.get(key, 0))

    async def prime(self, symbol, day):
        if symbol not in ("NIFTY", "SENSEX") or session_spec(day).expected_candles != LEGACY_SESSION_CANDLES:
            return
        key = (symbol, day)
        lock = self.locks.setdefault(key, asyncio.Lock())
        async with lock:
            if not self.needs_prime(symbol, day):
                return
            # Limit memory to the active session for each underlying.
            for table in (self.seeds, self.references, self.retry_ms, self.hour_cache, self.block_cache,
                          self.daily_cache, self.locks):
                for old in list(table):
                    if old[0] == symbol and old[1] != day:
                        del table[old]
            collection = self.db.chart_option_context_seeds
            seed_id = f"{VERSION}:{symbol}:{day}"
            if key not in self.seeds:
                seed = await collection.find_one({"_id": seed_id})
                if seed is None:
                    prior = _prior_sessions(day)
                    projection = {k: 1 for k in (*OHLC, "ts", "bar_history", "available_ms", "bar_status",
                                                  "bar_revision", "bar_source", "repair_pending_ms", "bar_end_ms")}
                    rows = await self.db.candles_1m.find(
                        {"instrument": symbol, "ts": {"$gte": _midnight(prior[0]), "$lt": _midnight(day)}},
                        projection).sort("ts", 1).to_list(length=(len(prior) + 4) * 1440)
                    seed = await asyncio.to_thread(build_seed, day, rows, self.clock())
                    seed = await collection.find_one_and_update({"_id": seed_id}, {"$setOnInsert": seed},
                                                                upsert=True, return_document=ReturnDocument.AFTER)
                self.seeds[key] = seed
                ref = await collection.find_one({"_id": seed_id + ":reference"})
                if ref:
                    self.references[key] = ref
            seed = self.seeds[key]
            # Reference outages leave hourly and baseline evaluations usable.
            # Retry only a missing fetch; freeze the first usable native prior-day record.
            if self.daily_provider is None or key in self.references or seed["days"][-1] not in seed["daily_bars"]:
                self.retry_ms[key] = float("inf")
                return
            self.retry_ms[key] = self.clock() + 5 * MINUTE
            try:
                refs = await asyncio.wait_for(self.daily_provider(symbol, seed["days"][0], seed["days"][-1]), 8)
            except Exception:
                return
            if not isinstance(refs, dict) or not _valid(refs.get(seed["days"][-1])):
                return
            ref = dict(bars={d: refs[d] for d in seed["days"] if _valid(refs.get(d))},
                       available_ms=self.clock())
            self.references[key] = await collection.find_one_and_update(
                {"_id": seed_id + ":reference"}, {"$setOnInsert": ref}, upsert=True, return_document=ReturnDocument.AFTER)

    def _current_hours(self, key, rows, as_of_ms):
        day = key[1]
        spec = session_spec(day)
        start = _midnight(day) + spec.open_min * MINUTE
        stop = _midnight(day) + (spec.cas_start_min or spec.close_min) * MINUTE
        count = max(0, (min(stop, as_of_ms) - start) // HOUR)
        if count == 0:
            return []
        groups = [[] for _ in range(count)]
        for row in rows:
            ts = row.get("ts")
            if isinstance(ts, int) and start <= ts < start + count * HOUR:
                groups[(ts-start) // HOUR].append(row)
        cache = self.block_cache.setdefault(key, {})
        blocks = []
        for hour, group in enumerate(groups):
            # Canonical write revisions and their history are immutable. Looking
            # behind a later version needs full point-in-time version selection.
            historical = any((r.get("available_ms") or 0) > as_of_ms for r in group)
            signature = None if historical else tuple(
                (r["ts"], r.get("bar_revision"), r.get("bar_status"), r.get("available_ms"), r.get("bar_end_ms"),
                 bool(r.get("repair_pending_ms") and r["repair_pending_ms"] <= as_of_ms),
                 r.get("open"), r.get("high"), r.get("low"), r.get("close")) for r in group)
            cached = cache.get(hour)
            if historical or cached is None or cached[0] != signature:
                index = _index_minutes(group, as_of_ms, archive=False)
                block = _block(index, start + hour * HOUR, 60)
                cached = (signature, block)
                if not historical:
                    cache[hour] = cached
            blocks.append(cached[1])
        return blocks

    async def context(self, symbol, day, rows, as_of_ms):
        key = (symbol, day)
        seed = self.seeds.get(key)
        out = dict(version=VERSION, as_of_ms=as_of_ms)
        reason = None
        if symbol not in ("NIFTY", "SENSEX") or session_spec(day).expected_candles != LEGACY_SESSION_CANDLES:
            reason = "outside_regular_session"
        elif not seed or seed["available_ms"] > as_of_ms:
            reason = "history_warming"
        if reason:
            return dict(out, daily=_missing(reason), hourly=_missing(reason))
        ref = self.references.get(key)
        if ref and ref["available_ms"] > as_of_ms:
            ref = None
        ref_ms = ref["available_ms"] if ref else None
        cached = self.daily_cache.get(key)
        if cached is None or cached[0] != ref_ms:
            cached = (ref_ms, _daily(seed, ref))
            self.daily_cache[key] = cached
        out["daily"] = _with_age(cached[1], as_of_ms)
        # Only complete regular-session hours participate. Include revision
        # availability in the small aggregate key so replay and corrections
        # remain point-in-time, even inside a still-forming next hour.
        blocks = self._current_hours(key, rows, as_of_ms)
        signature = tuple(tuple(b.values()) if b is not None else None for b in blocks)
        cached = self.hour_cache.get(key)
        if cached is None or cached[0] != signature:
            bars = seed["hours"][:]
            for block in blocks:
                if block is None:
                    bars.clear()
                else:
                    bars.append(dict(block, session=day))
            cached = (signature, _hourly(bars, day, seed["available_ms"]))
            self.hour_cache[key] = cached
        out["hourly"] = _with_age(cached[1], as_of_ms)
        return out
