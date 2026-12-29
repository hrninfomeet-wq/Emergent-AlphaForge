"""Capture Upstox's completed opening-ATM option candles for the flow warehouse."""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta
from urllib.parse import quote

from app import upstox_client
from app.db import get_db
from app.instruments import INSTRUMENT_KEYS, UNDERLYING_META, contract_identity_key
from app.option_candles import candles_to_df
from app.option_flow import IST, SIDES, atm_strike, nearest_upcoming_expiry
from app.option_warehouse_jobs import persist_option_candles_bulk
from app.session_spec import OPTIONS, session_spec

log = logging.getLogger(__name__)
EXCHANGES = {"NIFTY": "NSE_FO", "SENSEX": "BSE_FO"}


def _active_pair(contracts, instrument, day, strike):
    """Require both legs at the nearest listed expiry, even on expiry day."""
    book = [c for c in contracts if c.get("underlying") == instrument
            and c.get("underlying_key") == INSTRUMENT_KEYS[instrument]]
    expiry = nearest_upcoming_expiry(day, [c.get("expiry_date") for c in book])
    pair = {}
    for row in book:
        side = row.get("side")
        if row.get("expiry_date") != expiry or row.get("strike") != strike or side not in SIDES:
            continue
        key = str(row.get("instrument_key") or "")
        parts = key.split("|")
        if len(parts) != 2 or parts[0] != EXCHANGES[instrument] or not parts[1]:
            raise ValueError("Unexpected active option contract key")
        if side in pair and pair[side]["instrument_key"] != key:
            raise ValueError("Ambiguous option contract identity")
        pair[side] = row
    if len(pair) != 2 or pair["CE"]["instrument_key"] == pair["PE"]["instrument_key"]:
        raise ValueError("Opening ATM call/put pair missing from active contract master")
    return pair


def _closed_rows(payload, opened, through):
    candles = (payload.get("data") or {}).get("candles")
    if not isinstance(candles, list):
        raise ValueError("Missing intraday candle list")
    rows = {}
    conflicts = set()
    for raw in candles:
        if not isinstance(raw, (list, tuple)) or len(raw) < 7:
            continue
        try:
            dt = datetime.fromisoformat(raw[0])
        except (TypeError, ValueError):
            continue
        if dt.tzinfo is None or dt.second or dt.microsecond or not opened <= dt < through:
            continue
        values = raw[1:7]
        if any(type(x) not in (float, int) or not math.isfinite(x) for x in values):
            continue
        o, h, l, c, volume, oi = values
        if not 0 < l <= min(o, c) <= max(o, c) <= h or volume < 0 or oi < 0:
            continue
        stamp = int(dt.timestamp() * 1000)
        if stamp in rows and rows[stamp][1:7] != raw[1:7]:
            conflicts.add(stamp)
        rows[stamp] = raw
    for stamp in conflicts:
        rows.pop(stamp)
    return rows


async def _remember_pair(db, pair, fetched_at):
    # An existing master row may have richer lot/metadata/provenance. Only
    # insert absent identities. A conflicting legacy token hits the unique
    # index instead of relabelling history.
    for contract in pair.values():
        identity = {k: contract[k] for k in ("instrument_key", "underlying", "expiry_date", "strike", "side")}
        doc = {**contract, "contract_key": contract_identity_key(contract["instrument_key"], contract["expiry_date"]),
               "master_snapshot_at": fetched_at, "first_seen_at": fetched_at, "last_synced_at": fetched_at}
        await db.option_contracts.update_one(identity, {"$setOnInsert": doc}, upsert=True)


class IntradayOptionCapture:
    """One instance per backend. The GET returns a session snapshot on every poll.

    Remember only successfully persisted candles, by contract and minute. A late
    minute or correction is included even when newer bars have already arrived.
    """
    def __init__(self, *, db=None, clock=None):
        self._db = db
        self._clock = clock or (lambda: datetime.now(IST))
        self._lock = asyncio.Lock()
        self._day = None
        self._last_minute = None
        self._pairs = {}
        self._saved = {}

    async def _capture_index(self, db, instrument, opened, through):
        anchor = await db.candles_1m.find_one(
            {"instrument": instrument, "ts": int(opened.timestamp() * 1000)},
            {"_id": 0, "close": 1})
        close = (anchor or {}).get("close")
        if type(close) not in (int, float) or not math.isfinite(close) or close <= 0:
            return {"status": "waiting_for_opening_spot_candle"}
        strike = atm_strike(close, UNDERLYING_META[instrument]["strike_step"])
        cached = self._pairs.get(instrument)
        if cached is None or cached[0] != strike:
            # A stale local master can miss the *entire* nearest expiry. Resolve
            # from the broker's active book once, then store just the two legs.
            book = await upstox_client.fetch_option_contracts(instrument)
            pair = _active_pair(book, instrument, self._day, strike)
            await _remember_pair(db, pair, self._clock())
            self._pairs[instrument] = (strike, pair)
        else:
            pair = cached[1]
        result = {}
        for side in SIDES:
            contract = pair[side]
            key = contract["instrument_key"]
            try:
                url = (upstox_client._base_url().rstrip("/") + "/v3/historical-candle/intraday/"
                       + quote(key, safe="") + "/minutes/1")
                payload = await upstox_client._authenticated_get(url)
                session = session_spec(self._day, OPTIONS, index_expiry=contract["expiry_date"])
                close_at = opened + timedelta(minutes=session.close_min - session.open_min)
                rows = _closed_rows(payload, opened, min(through, close_at))
                saved = self._saved.setdefault(key, {})
                changed = [r for ts, r in rows.items() if saved.get(ts) != tuple(r[1:7])]
                if changed:
                    frame = candles_to_df(changed, instrument_key=key, contract=contract)
                    frame["source_endpoint"] = "intraday-candle-v3"
                    await persist_option_candles_bulk(
                        db, frame, retrieval_run_id=f"intraday-atm:{instrument}:{self._day}",
                        verify_identity=True)
                    saved.update((ts, tuple(r[1:7])) for ts, r in rows.items())
                result[side] = {"available": len(rows), "written": len(changed)}
            except Exception as exc:
                # Still collect the other leg. Uncommitted rows are retried
                # from the full-day response on the next poll.
                log.warning("ATM candle capture %s %s: %s", instrument, side, type(exc).__name__)
                result[side] = {"error": type(exc).__name__}
        return result

    async def refresh(self):
        async with self._lock:
            now = self._clock().astimezone(IST)
            day = now.date().isoformat()
            spec = session_spec(day, OPTIONS)
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            opened = midnight + timedelta(minutes=spec.open_min)
            closed = midnight + timedelta(minutes=spec.close_min)
            # Only scheduled sessions with known hours. Allow a delayed final
            # candle to arrive during the ten minutes following the close.
            if (spec.expected_candles != spec.close_min - spec.open_min
                    or not opened + timedelta(minutes=1) <= now < closed + timedelta(minutes=10)):
                return {"status": "outside_session"}
            if self._day != day:
                self._day = day
                self._pairs.clear()
                self._saved.clear()
            minute = now.replace(second=0, microsecond=0)
            if self._last_minute == minute:
                return {"status": "already_polled"}
            self._last_minute = minute
            db = self._db if self._db is not None else get_db()
            result = {}
            for instrument in EXCHANGES:
                try:
                    result[instrument] = await self._capture_index(db, instrument, opened, min(minute, closed))
                except Exception as exc:
                    log.warning("ATM contract capture %s: %s", instrument, type(exc).__name__)
                    result[instrument] = {"error": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
            return result
