"""Roll index price events into closed minutes and isolate incomplete observations."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import pandas as pd

from app.candle_versions import LIVE_SOURCE
from app.instruments import INSTRUMENT_KEYS
from app.session_spec import session_spec

log = logging.getLogger(__name__)

IST_OFFSET = timedelta(hours=5, minutes=30)
# A liquid index feed normally emits every second. A prolonged silence cannot
# distinguish an unchanged index from a broken stream. Reconcile those minutes.
MAX_FEED_GAP_MS = 15_000
MAX_FUTURE_SKEW_MS = 2_000

# Reverse map: WS instrument_key -> internal underlying name
_WS_KEY_TO_INSTRUMENT: Dict[str, str] = {v: k for k, v in INSTRUMENT_KEYS.items()}


def minute_floor_ms(ts_ms: int) -> int:
    """Return the millisecond timestamp of the start of the minute containing ts_ms."""
    return int(ts_ms) // 60_000 * 60_000


def _ist_datetime_str(ts_ms: int) -> str:
    dt_utc = datetime.fromtimestamp(int(ts_ms) / 1000, tz=timezone.utc)
    ist = dt_utc + IST_OFFSET
    return ist.strftime("%Y-%m-%d %H:%M:%S")


def _ist_session_date(ts_ms: int) -> str:
    dt_utc = datetime.fromtimestamp(int(ts_ms) / 1000, tz=timezone.utc)
    ist = dt_utc + IST_OFFSET
    return ist.strftime("%Y-%m-%d")


def _ist_time_str(ts_ms: int) -> str:
    dt_utc = datetime.fromtimestamp(int(ts_ms) / 1000, tz=timezone.utc)
    ist = dt_utc + IST_OFFSET
    return ist.strftime("%H:%M")


def _is_regular_index_session_ts(ts_ms: int) -> bool:
    """True when a tick belongs to a regular index market minute."""
    dt_utc = datetime.fromtimestamp(int(ts_ms) / 1000, tz=timezone.utc)
    ist = dt_utc + IST_OFFSET
    iso = ist.strftime("%Y-%m-%d")
    minute = ist.hour * 60 + ist.minute
    spec = session_spec(iso)
    return spec.expected_candles > 0 and spec.contains(minute)


class LiveCandleRoller:
    """Aggregates streaming ticks into 1m OHLC bars and persists them to candles_1m.

    The class is deliberately small. Caller responsibilities:
      - Provide a stream-manager-compatible subscribe() returning an asyncio.Queue
      - Provide a db_factory returning the Mongo db handle
      - Call start() once at app startup; stop() at shutdown.
    """

    def __init__(
        self,
        *,
        stream_manager: Any,
        db_factory: Any,
        persister: Any,
    ):
        self._stream_manager = stream_manager
        self._db_factory = db_factory
        self._persister = persister  # async fn: (instrument, df, db) -> dict
        self._task: Optional[asyncio.Task] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._queue: Optional[asyncio.Queue] = None
        # Per-instrument current minute bucket
        self._buckets: Dict[str, Dict[str, Any]] = {}
        self._watermarks: dict[str, int] = {}
        self._connections: dict[str, str] = {}
        self._drop_through: dict[str, int] = {}
        self._snapshot_through: dict[str, int] = {}
        self._clock_through: dict[str, int] = {}
        self._queue_drops = 0
        self._started_ms = 0
        self._pending: dict[tuple[str, int, str], dict] = {}
        self._next_retry = 0.0
        self._late_repair: dict[str, set[int]] = {}
        # A latest-value notification keeps chart observers off the persistence path.
        self.forming_event = asyncio.Event()
        # Stats for /api/live-candles/status
        self._stats: Dict[str, Any] = {
            "running": False,
            "started_at": None,
            "ticks_seen": 0,
            "ticks_used": 0,
            "ticks_dropped": 0,
            "bars_flushed": 0,
            "partial_bars": 0,
            "late_ticks": 0,
            "queue_drops": 0,
            "last_flush_at": None,
            "last_error": None,
            "active_buckets": 0,
        }

    def status(self) -> Dict[str, Any]:
        return {
            **self._stats,
            "active_buckets": len(self._buckets),
            "pending_writes": len(self._pending),
            "current_buckets": [
                {
                    "instrument": inst,
                    "ts": b["ts"],
                    "ist_time": _ist_time_str(b["ts"]),
                    "open": b["open"],
                    "high": b["high"],
                    "low": b["low"],
                    "close": b["close"],
                    "tick_count": b["tick_count"],
                }
                for inst, b in self._buckets.items()
            ],
        }


    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stop_event = asyncio.Event()
        self._stats["running"] = True
        self._stats["started_at"] = datetime.now(timezone.utc).isoformat()
        self._stats["last_error"] = None
        # Subscribe BEFORE the task runs so any tick pushed right after start()
        # is delivered. Subscribing inside the task body would race the producer.
        self._started_ms = int(time.time() * 1000)
        self._connections.clear()
        self._watermarks.clear()
        self._drop_through.clear()
        self._snapshot_through.clear()
        self._clock_through.clear()
        self._late_repair.clear()
        self._queue_drops = 0
        self._queue = self._stream_manager.subscribe(max_queue=512, instrument_keys=_WS_KEY_TO_INSTRUMENT)
        self._task = asyncio.create_task(self._run(), name="live-candle-roller")
        log.info("Live candle roller started")

    async def stop(self) -> None:
        if self._stop_event:
            self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        # Flush any buckets that survived
        try:
            await self._flush_all_buckets("shutdown")
            await self._retry_pending(force=True)
        except Exception as exc:
            log.warning("flush on shutdown failed: %s", exc)
        self._stats["running"] = False
        log.info("Live candle roller stopped")

    async def _run(self) -> None:
        """Main loop: pull ticks from the stream subscriber, route into minute buckets."""
        assert self._stop_event is not None
        queue = self._queue
        next_stale_check = 0.0
        try:
            while not self._stop_event.is_set():
                await self._retry_pending()
                if time.monotonic() >= next_stale_check:
                    await self._maybe_flush_stale_buckets()
                    next_stale_check = time.monotonic() + 5
                try:
                    tick = await asyncio.wait_for(queue.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    continue
                except asyncio.CancelledError:
                    raise
                try:
                    await self._handle_tick(tick)
                except Exception as exc:
                    self._stats["last_error"] = str(exc)[:240]
                    log.exception("live candle roller failed on tick: %s", exc)
        except asyncio.CancelledError:
            return
        finally:
            try:
                self._stream_manager.unsubscribe(queue)
            except Exception:
                pass

    def forming_bar(self, instrument: str):
        """Current unconfirmed minute, copied for in-process chart observers."""
        bar = self._buckets.get(instrument)
        return dict(bar) if bar else None

    async def _handle_tick(self, tick: Dict[str, Any]) -> None:
        self._stats["ticks_seen"] += 1
        instrument = _WS_KEY_TO_INSTRUMENT.get(tick.get("instrument_key"))
        try:
            price = float(tick.get("last_price"))
            frame_ms = int(tick.get("received_ts") or tick.get("ts"))
            ingest_ms = int(tick.get("ingest_ts") or frame_ms)
            valid = instrument and math.isfinite(price) and price > 0 and 0 < frame_ms < 32_503_680_000_000
        except (ValueError, TypeError, OverflowError):
            valid = False
        if not valid:
            self._stats["ticks_dropped"] += 1
            return

        existing = self._buckets.get(instrument)
        watermark = self._watermarks.get(instrument, 0)
        connection = tick.get("stream_connection")
        reconnected = bool(connection and self._connections.get(instrument) not in (None, connection))
        if connection:
            self._connections[instrument] = connection
        drops = getattr(self._queue, "dropped_count", 0)
        if drops > self._queue_drops:
            self._stats["queue_drops"] += drops - self._queue_drops
            self._queue_drops = drops
            for name in _WS_KEY_TO_INSTRUMENT.values():
                self._drop_through[name] = minute_floor_ms(int(time.time() * 1000))
            for bar in self._buckets.values():
                bar["bar_reason"] = "queue_drop"

        if reconnected and existing:
            existing["bar_reason"] = "reconnect"
        if frame_ms > ingest_ms + MAX_FUTURE_SKEW_MS:
            self._stats["ticks_dropped"] += 1
            return
        if tick.get("initial_snapshot"):
            bucket_ts = minute_floor_ms(frame_ms)
            self._snapshot_through[instrument] = bucket_ts
            if existing and bucket_ts == existing["ts"]:
                existing["bar_reason"] = "subscription_snapshot"
            self._stats["ticks_dropped"] += 1
            return

        # Upstox currentTs is the envelope clock. A price stamped :59 can be
        # delivered at :00.058 in the next minute. Only the first *price*
        # of the new minute seals the old one. Keep receipt clocks for safety.
        ts_ms = frame_ms
        if instrument in ("NIFTY", "SENSEX") and tick.get("source") == LIVE_SOURCE:
            event = tick.get("ts")
            if (tick.get("inferred_clock") or not tick.get("received_ts")
                    or not isinstance(event, int) or isinstance(event, bool)
                    or not 0 < event <= frame_ms):
                # Never use an inferred boundary as a rollover or a fresh price.
                if existing:
                    existing["bar_reason"] = "unproven_clock"
                self._clock_through[instrument] = max(
                    self._clock_through.get(instrument, 0), minute_floor_ms(frame_ms))
                self._stats["ticks_dropped"] += 1
                return
            ts_ms = event
        bucket_ts = minute_floor_ms(ts_ms)
        # Once a minute has closed, never turn a late quote into a new minute.
        if bucket_ts < minute_floor_ms(watermark) or (watermark and not existing and bucket_ts <= minute_floor_ms(watermark)):
            self._stats["late_ticks"] += 1
            if ts_ms >= watermark - 86_400_000 and _is_regular_index_session_ts(ts_ms):
                repaired = self._late_repair.setdefault(instrument, set())
                if bucket_ts not in repaired:
                    repaired.add(bucket_ts)
                    # Bound deduplication to the current session's recent minutes.
                    repaired.intersection_update({t for t in repaired if t >= watermark - 86_400_000})
                    pending = self._pending.get((instrument, bucket_ts, "bar"))
                    if pending is not None:
                        # A failed or unacknowledged close was invalidated before
                        # its retry. Keep it out of the canonical series as well.
                        pending.update(bar_status="partial", bar_reason="late_tick")
                    late = {"ts": bucket_ts, "open": price, "high": price, "low": price,
                            "close": price, "bar_reason": "late_tick"}
                    await self._flush_bucket(instrument, late, reason="late_tick")
            return

        reason = ""
        if bucket_ts <= self._drop_through.get(instrument, 0):
            reason = "queue_drop"
        elif bucket_ts <= self._clock_through.get(instrument, 0):
            reason = "unproven_clock"
        elif bucket_ts <= self._snapshot_through.get(instrument, 0):
            reason = "subscription_snapshot"
        elif ingest_ms - ts_ms > MAX_FEED_GAP_MS:
            reason = "delayed_frame"
        elif reconnected:
            reason = "reconnect"
        elif watermark and ts_ms - watermark > MAX_FEED_GAP_MS:
            reason = "feed_gap"
        if existing and reason:
            existing["bar_reason"] = reason
        if existing and bucket_ts > existing["ts"]:
            await self._flush_bucket(instrument, existing, reason="rollover")
            existing = None

        if not _is_regular_index_session_ts(ts_ms):
            self._stats["ticks_dropped"] += 1
            return
        if existing is None:
            connected = max(self._started_ms, int(tick.get("stream_connected_ms") or 0))
            if not watermark or _ist_session_date(watermark) != _ist_session_date(ts_ms):
                # At session open, the overnight silence is expected. A late
                # first observation or mid-minute subscription is still partial.
                if reason == "feed_gap":
                    reason = ""
                if connected > bucket_ts or ts_ms - bucket_ts > MAX_FEED_GAP_MS:
                    reason = reason or "partial_start"
            elif connected > bucket_ts:
                reason = reason or "partial_start"
            self._buckets[instrument] = {
                "ts": bucket_ts, "open": price, "high": price, "low": price, "close": price,
                "tick_count": 1, "first_tick_ts": ts_ms, "last_tick_ts": ts_ms,
                "bar_reason": reason, "bar_status": "forming",
            }
        else:
            existing["high"] = max(existing["high"], price)
            existing["low"] = min(existing["low"], price)
            if ts_ms < existing["first_tick_ts"]:
                existing["open"] = price
                existing["first_tick_ts"] = ts_ms
            if ts_ms >= existing["last_tick_ts"]:
                existing["close"] = price
                existing["last_tick_ts"] = ts_ms
            existing["tick_count"] += 1
        self._watermarks[instrument] = max(ts_ms, watermark)
        self._stats["ticks_used"] += 1
        self.forming_event.set()

    async def _maybe_flush_stale_buckets(self) -> None:
        """Quarantine stalled buckets after minute end plus a 30-second grace."""
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        for instrument, bucket in list(self._buckets.items()):
            if now_ms - bucket["ts"] >= 90_000:  # 1 minute + 30s grace
                await self._flush_bucket(instrument, bucket, reason="stale")

    async def _flush_bucket(self, instrument: str, bucket: Dict[str, Any], *, reason: str) -> None:
        """Keep failed writes available for retry as the live bucket moves forward."""
        status = "final" if reason == "rollover" and not bucket.get("bar_reason") else "partial"
        ts = bucket["ts"]
        key = instrument, ts, "late" if reason == "late_tick" else "bar"
        self._pending[key] = {
            **{k: bucket[k] for k in ("ts", "open", "high", "low", "close")},
            "volume": 0, "datetime": _ist_datetime_str(ts), "ist_time": _ist_time_str(ts),
            "session_date": _ist_session_date(ts), "instrument": instrument,
            "bar_status": status, "bar_reason": bucket.get("bar_reason") or reason,
        }
        if self._buckets.get(instrument) is bucket:
            del self._buckets[instrument]
            self.forming_event.set()
        await self._write_pending(key)

    async def _write_pending(self, key):
        row = self._pending[key]
        until_close = row["ts"] + 60_000 - int(time.time() * 1000)
        if row["bar_status"] == "final" and until_close > 0:
            # The broker frame clock may lead the local clock at a boundary.
            self._next_retry = time.monotonic() + until_close / 1000
            return
        try:
            df = pd.DataFrame([row])
            df.attrs["bar_source"] = LIVE_SOURCE
            await self._persister(row["instrument"], df, self._db_factory())
            del self._pending[key]
            self._stats["bars_flushed" if row["bar_status"] == "final" else "partial_bars"] += 1
            self._stats["last_flush_at"] = datetime.now(timezone.utc).isoformat()
        except Exception as exc:
            self._next_retry = time.monotonic() + 5
            self._stats["last_error"] = f"flush failed: {str(exc)[:200]}"
            log.exception("Live candle write pending for %s", key)

    async def _retry_pending(self, *, force=False):
        if self._pending and (force or time.monotonic() >= self._next_retry):
            keys = list(self._pending)
            for key in keys if force else keys[:8]:
                await self._write_pending(key)
                if key in self._pending and not force:
                    break

    async def _flush_all_buckets(self, reason: str) -> None:
        for instrument, bucket in list(self._buckets.items()):
            await self._flush_bucket(instrument, bucket, reason=reason)
