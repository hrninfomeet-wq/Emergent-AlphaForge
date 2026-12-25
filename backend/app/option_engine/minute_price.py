"""Experimental closed-minute price results for already qualified directional levels.

The only output is a bounded in-memory chart projection. No changes to the
strategy checkpoint, consensus, order path or the five-minute decision.
"""
import asyncio
import logging
from datetime import datetime

from . import latency, market_inputs, path_regime
from .config import GRACE_MS, IST, MINUTE, Session
from .local_fields import MODE
from .market import MarketCut
from .strategies.s3_morning import _window
from .terms import MissingEvidence, require, stamp

log = logging.getLogger(__name__)
NAMES = ("S1", "S2", "S6")
DEADLINE = 20_000


def eligible(s, level, minute):
    event = level.event
    end = s.at(minute)
    return (event["symbol"] == s.symbol and event["session"] == s.day and event["strategy"] in NAMES
            and level.end == s.at(minute - minute % 5 + 5) and minute % 5 != 0
            and level.end - 5 * MINUTE <= level.start < end)


def price_result(s, level, minute, bars, observed, touched):
    """Evaluate a sealed close, not the most recent tick seen after that close."""
    e = level.event
    end = s.at(minute)
    require(eligible(s, level, minute) and end <= observed < end + DEADLINE, "INVALID_MINUTE_SCOPE")

    def read(key, tick):
        row = bars.get(key, [])
        _window(s, minute, row, key, 1, tick=tick)
        require(stamp(row[0]["received_ms"]) <= observed, "FUTURE_MINUTE")
        return row[0]

    price = read(e["contract_key"], level.tick)
    spot = read(s.index_key, None) if level.spot_range else None
    other = read(level.other + "|" + e["expiry"], level.tick) if level.ceiling else None
    if level.retest and end - MINUTE >= level.start and price["low"] <= level.minimum:
        # The first bar can include a low before the reference became available.
        touched = True
    valid = (price["close"] >= level.minimum and (not level.retest or touched)
             and (not other or other["close"] < level.ceiling)
             and (not spot or level.spot_range[0] < spot["close"] < level.spot_range[1]))
    return valid, touched, price["close"] / 100, spot["close"] / 100 if spot else None


class Early:
    """Use the first committed primary minute, then allow the sealed local supplement."""

    def __init__(self):
        self.ready = {}
        self.wake = asyncio.Event()
        self.rows = {}
        self.progress = {}
        self.touches = {}

    def notify(self, s, minute):
        self.ready[s.symbol] = (s.day, minute)
        self.wake.set()

    def visible(self, s, now):
        return [e for e in self.rows.values() if e["symbol"] == s.symbol and e["session"] == s.day
                and e["decision_ms"] <= now < e["valid_until_ms"]]

    def retire(self, s, mode, minute):
        if minute % 5 == 0:
            for key in list(self.rows):
                if key[0] == s.symbol and key[3] == mode and self.rows[key]["closed_minute_ms"] < s.at(minute):
                    self.rows.pop(key)

    def evaluate(self, s, minute, key, level, bars, now, regime, final):
        end = s.at(minute)
        old = self.rows.get(key)
        state = self.touches.get(key) == level.start
        try:
            valid, touched, premium, spot = price_result(s, level, minute, bars, now, state)
            if touched:
                self.touches[key] = level.start
            reason = level.condition if valid else "PRICE_CLOSE_FAILED"
        except (MissingEvidence, KeyError, ValueError, TypeError, ArithmeticError, AttributeError):
            if not final:
                return False
            valid, premium, spot, reason = False, None, None, "EARLY_DATA_GAP"
            self.touches.pop(key, None)
        self.progress[key] = end
        if not valid and not (old and old["kind"] == "early" and old["valid_until_ms"] > now):
            return False
        kind = "early" if valid else "invalidated"
        details = dict(trigger=level.minimum / 100, premium_basis="Closed 1m premium",
                       regime_state=regime["state"], efficiency_pct=regime["efficiency_pct"])
        self.rows[key] = dict(level.event, id=":".join(("minute", *key, str(minute), kind)),
                              kind=kind, reason=reason, closed_minute_ms=end, decision_ms=now,
                              observed_ms=now, valid_until_ms=min(end + MINUTE, level.end) + DEADLINE,
                              premium=premium, spot=spot, details=details)
        # Time the last required input. REST bars have no provider frame clock.
        latest = {}
        if premium is not None:
            keys = [level.event["contract_key"]]
            if level.spot_range:
                keys.append(s.index_key)
            if level.ceiling:
                keys.append(level.other + "|" + level.event["expiry"])
            latest = max((bars[k][0] for k in keys), key=lambda r: stamp(r["received_ms"]))
        latency.produced(self.rows[key], feed_ms=stamp(latest.get("frame_ms")) or None,
                         received_ms=stamp(latest.get("received_ms")) or None)
        return True

    async def poll(self, owner, clock):
        now = clock()
        levels = owner.preview.levels
        for key in set(self.progress) | set(self.rows) | set(self.touches):
            if key not in levels or self.rows.get(key, {}).get("valid_until_ms", now+1) <= now:
                self.rows.pop(key, None)
                if key not in levels:
                    self.touches.pop(key, None)
                    self.progress.pop(key, None)
        if not levels or not market_inputs.market_inputs():
            return
        local = datetime.fromtimestamp(now / 1000, IST)
        day, minute, offset = local.date().isoformat(), local.hour * 60 + local.minute, now % MINUTE
        if not minute % 5 or offset >= DEADLINE:
            return
        final = offset >= GRACE_MS + 250
        for symbol in {k[0] for k in levels if k[2] in NAMES}:
            if not final and self.ready.get(symbol) != (day, minute):
                continue
            s = Session(symbol, day)
            pending = [(k, l) for k, l in levels.items() if eligible(s, l, minute)
                       and self.progress.get(k) != s.at(minute)]
            if not pending:
                continue
            self.ready.pop(symbol, None)
            try:
                await asyncio.wait_for(self._read(owner, s, minute, pending, final, clock), 1.5)
            except Exception as exc:
                log.warning("ASTRA %s minute preview unavailable (%s)", symbol, type(exc).__name__)

    async def _read(self, owner, s, minute, pending, final, clock):
        from .live_view import _regime_bars

        book = owner.books.get(s.symbol)
        if not book or book["session"] != s.day:
            return
        received = clock()
        candles = await _regime_bars(owner.db, s, min(received, s.at(minute)+GRACE_MS))
        regime = path_regime.classify(s, candles, minute, received)
        changed = False
        for mode in ("strict", MODE):
            items = [(k, l) for k, l in pending if k[3] == mode and l.event["expiry"] == book["expiry"]]
            if not items:
                continue
            cut = MarketCut(owner.db, s, minute, book)
            if mode == MODE and final:
                cut.local = {}
            keys = {l.event["contract_key"] for _, l in items}
            keys.update(l.other + "|" + cut.expiry for _, l in items if l.ceiling)
            if any(l.spot_range for _, l in items):
                keys.add(s.index_key)
            try:
                bars = (await market_inputs.MinuteSeries.read(cut, sorted(keys), start=minute-1)).complete()
            except MissingEvidence:
                bars = {}
            now = clock()
            for k, level in items:
                if owner.preview.levels.get(k) is level and now < s.at(minute) + DEADLINE:
                    changed |= self.evaluate(s, minute, k, level, bars, now, regime, final)
        if changed:
            owner.preview.commits[s.symbol] = (s.day, clock())
            owner.sequence += 1
