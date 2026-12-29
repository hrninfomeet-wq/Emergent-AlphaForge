"""Index CTS observations and cash settlement. Nothing here is an executable quote.

Upstox LTPC has no finality flag. A normal-close status or the passage of
15:30 cannot turn a cached indicative observation into a clearing price.
Only expiry-matched official records enter the final store.
"""
from __future__ import annotations

import math
import time
from collections import deque
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.instruments import INSTRUMENT_KEYS
from app.session_spec import CAS_REVISED_ISO, IST, OPTIONS, index_contract_closed, session_spec

SYMBOLS = {key: symbol for symbol, key in INSTRUMENT_KEYS.items()}
SEGMENTS = {symbol: key.split("_")[0] + "_FO" for key, symbol in SYMBOLS.items()}
INDICATIVE_MAX_AGE_MS = 60_000


def now_ms():
    return time.time_ns() // 1_000_000


def ist_day(ms):
    return datetime.fromtimestamp(ms / 1000, IST).date().isoformat()


def cutoff_ms(day):
    spec = session_spec(day, OPTIONS, index_expiry=day)
    return int(datetime.fromisoformat(day).replace(tzinfo=IST).timestamp()) * 1000 + spec.close_min * 60000


def applies(symbol, day):
    try:
        return (isinstance(symbol, str) and symbol in SEGMENTS and isinstance(day, str) and day >= CAS_REVISED_ISO
                and date.fromisoformat(day).isoformat() == day
                and session_spec(day, OPTIONS, index_expiry=day).expected_candles > 0)
    except ValueError:
        return False


def positive(value):
    try:
        n = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return False
    return n.is_finite() and n > 0 and math.isfinite(float(n))


def final_record(symbol, day, price, received_ms, source):
    if (not applies(symbol, day) or not positive(price) or received_ms < cutoff_ms(day)
            or source != SEGMENTS[symbol][:3] + "_bhavcopy"):
        raise ValueError("Invalid index settlement, date, source or availability")
    return dict(symbol=symbol, segment=SEGMENTS[symbol], expiry=day, status="final",
                cts_vwap=float(price), source=source, available_at_ms=received_ms,
                cutoff_ms=cutoff_ms(day), trading_closed=True, reason=None)


def settlement_value(record, strike, side):
    """Cash per unit. A confirmed OTM zero is different from an unpriced leg."""
    if (not record or record.get("status") != "final" or side not in ("CE", "PE")
            or not positive(strike) or not positive(record.get("cts_vwap"))):
        return None
    diff = Decimal(str(record["cts_vwap"])) - Decimal(str(strike))
    return float(max(Decimal(0), diff if side == "CE" else -diff))


class SettlementBook:
    """Hot read path for chain, chart and risk. Preserve provider and receipt clocks."""

    def __init__(self):
        self.finals = {}
        self.observations = {}
        self.statuses = {}
        self.watched = set()
        self.pending = deque(maxlen=10000)

    def restore(self, record):
        # Re-validate durable input and derive segment and cutoff locally.
        if record.get("status") == "final":
            row = final_record(record["symbol"], record["expiry"], record["cts_vwap"],
                               record["available_at_ms"], record["source"])
            self.finals[row["symbol"], row["expiry"]] = row

    async def ingest(self, events):
        for e in events:
            received = e["ingest_ts"]
            if e["kind"] == "expiring_index_status":
                segment, changed = e["segment"], e["updated_ms"]
                day = ist_day(received)
                if (segment in SEGMENTS.values() and day >= CAS_REVISED_ISO
                        and cutoff_ms(day) <= changed <= received
                        and changed < cutoff_ms(day) + 15 * 60_000
                        and changed >= self.statuses.get(segment, {}).get("updated_ms", 0)):
                    self.statuses[segment] = dict(status=e["status"], updated_ms=changed,
                                                   available_at_ms=received)
                continue
            symbol = SYMBOLS.get(e.get("instrument_key"))
            provider = e.get("provider_ms")
            if (not symbol or not provider or not positive(e.get("cts_vwap"))
                    or not 0 <= received - provider <= INDICATIVE_MAX_AGE_MS):
                continue
            day = ist_day(provider)
            if not applies(symbol, day) or day != ist_day(received):
                continue
            close = cutoff_ms(day)
            if not close - 30 * 60_000 <= provider < close + 15 * 60_000:
                continue
            # Only changed receipts or one refresh per second. Never backdate
            # samples to the minute open. Drop late reversals and duplicate frames.
            entries = self.observations.setdefault((symbol, day), deque(maxlen=7200))
            if entries and (provider <= entries[-1]["provider_ms"] or (
                    (received >= close) == entries[-1]["trading_closed"]
                    and e["cts_vwap"] == entries[-1]["cts_vwap"]
                    and received - entries[-1]["available_at_ms"] < 1000)):
                continue
            row = dict(symbol=symbol, segment=SEGMENTS[symbol], expiry=day, status="indicative",
                       cts_vwap=e["cts_vwap"], source="upstox_ws_v3", provider_ms=provider,
                       available_at_ms=received, cutoff_ms=close, trading_closed=received >= close,
                       reason="Pending official confirmation." if received >= close else None)
            entries.append(row)
            if e.get("persist"):
                self.pending.append(row)
            for key in list(self.observations):
                if key[1] < day:
                    del self.observations[key]

    def reference(self, symbol, expiry, at_ms=None):
        at = now_ms() if at_ms is None else at_ms
        day = ist_day(at)
        out = dict(symbol=symbol, expiry=expiry, segment=SEGMENTS.get(symbol),
                   status="not_applicable", cts_vwap=None, available_at_ms=None, cutoff_ms=None,
                   trading_closed=False, source=None, reason=None)
        if not applies(symbol, expiry):
            return out
        out.update(cutoff_ms=cutoff_ms(expiry), trading_closed=index_contract_closed(at, expiry))
        if day < expiry:
            return out
        if day == expiry:
            self.watched.add((symbol, expiry))
        out.update(status="missing", reason="Awaiting official expiry settlement." if out["trading_closed"]
                   else "No fresh CTS VWAP for this expiry.")
        status = self.statuses.get(out["segment"])
        if (status and ist_day(status["updated_ms"]) == expiry
                and status["available_at_ms"] <= at < out["cutoff_ms"] + 15 * 60_000):
            out["expiring_index_status"] = dict(status)
        final = self.finals.get((symbol, expiry))
        if final and final["available_at_ms"] <= at:
            out.update(final)
        elif day == expiry:
            for row in reversed(self.observations.get((symbol, expiry), ())):
                if row["available_at_ms"] <= at:
                    if (at - row["provider_ms"] <= INDICATIVE_MAX_AGE_MS
                            and (not out["trading_closed"] or row["trading_closed"])):
                        out.update(row)
                    break
        return out


book = SettlementBook()


def analysis_with_settlement(payload, symbol):
    """Refresh after the price cache, without mutating its rows."""
    options = payload.get("options") or {}
    reference = book.reference(symbol, options.get("expiry"))
    if reference["status"] == "not_applicable":
        return payload
    rows = [{**row, **{side.lower() + "_settlement_value": settlement_value(reference, row.get("strike"), side)
                      for side in ("CE", "PE")}} for row in options.get("chain", [])]
    return {**payload, "options": {**options, "chain": rows}, "settlement": reference}
