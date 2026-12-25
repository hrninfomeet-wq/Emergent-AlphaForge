"""Bounded, ephemeral WATCH transitions. Only the sealed observers can confirm."""

from . import latency
from .terms import paise
from .tick_levels import SILENCE_MS

# On BSE options the exchange clock can lead the Upstox envelope by a
# fraction of a second. Only the preview can use envelope time in that case.
BSE_LEAD_MS = 1000


class Previews:
    def __init__(self):
        self.levels = {}
        self.events = {}
        self.prices = {}
        self.touched = set()
        self.connection = None
        self.connected_ms = 0
        self.start = 0
        self.generation = 0
        self.commits = {}

    def tokens(self):
        return {token for level in self.levels.values() for token in level.keys}

    def _invalidate(self, key, now, reason, premium=None, spot=None, *, feed_ms=None, received_ms=None):
        old = self.events.get(key)
        if old and old["kind"] == "watch":
            self.events[key] = dict(old, kind="invalidated", decision_ms=now, reason=reason,
                                    id=old["id"] + ":invalidated", premium=premium, spot=spot)
            self.generation += 1
            latency.produced(self.events[key], feed_ms=feed_ms, received_ms=received_ms)

    def replace(self, s, name, mode, levels, now, confirmed=()):
        """Replace one evidence lane after its next commit. Never recycle a prior trade."""
        prefix = (s.symbol, s.day, name, mode)
        for key in list(self.levels):
            if key[:4] == prefix:
                self.levels.pop(key)
                self.touched.discard(key)
                self._invalidate(key, now, "SETUP_EXPIRED")
        for key in list(self.events):
            if key[:4] == prefix and key[4] in confirmed:
                self.events.pop(key)
                self.generation += 1
        for level in levels:
            if level.end > now:
                self.levels[(*prefix, level.event["side"], level.token)] = level
        active = self.tokens()
        self.prices = {k: v for k, v in self.prices.items() if k in active}

    def gap(self, now):
        for key in self.levels:
            self._invalidate(key, now, "QUOTE_GAP")
        self.prices.clear()
        self.touched.clear()
        self.start = now

    def accept(self, row, now):
        token = row.get("instrument_key")
        relevant = [(k, level) for k, level in self.levels.items() if token in level.keys]
        if not relevant:
            return
        traded, frame, seen = (row.get(k) for k in ("ts", "received_ts", "ingest_ts"))
        price, conn = paise(row.get("last_price")), row.get("stream_connection")
        started = row.get("stream_connected_ms")
        lead = BSE_LEAD_MS if token.startswith("BSE_FO|") else 0
        if (row.get("source") != "upstox_ws_v3" or row.get("mode") != "full"
                or row.get("initial_snapshot") is not False or row.get("inferred_clock")
                or not isinstance(conn, str) or not conn or not price
                or not all(type(t) is int for t in (traded, frame, seen, started))
                or not 0 < started <= seen or started < self.connected_ms
                or not max(now - SILENCE_MS, self.start, started) <= min(frame, traded)
                or not frame <= seen <= now or traded > frame + lead):
            return
        if self.connection is not None and (self.connection, self.connected_ms) != (conn, started):
            self.gap(started)
        self.connection, self.connected_ms = conn, started
        previous = self.prices.get(token)
        if previous and (traded < previous[4] or frame < previous[1] or seen < previous[2]):
            return
        for key, level in relevant:
            e = level.event
            if token == level.token and (price % level.tick or row.get("side", e["side"]) != e["side"]
                    or row.get("expiry", e["expiry"]) != e["expiry"]
                    or row.get("expiry_date", e["expiry"]) != e["expiry"]
                    or row.get("contract_key", e["contract_key"]) != e["contract_key"]
                    or paise(row.get("strike", e["strike"])) != paise(e["strike"])):
                return
        self.prices[token] = (min(traded, frame), frame, seen, price, traded)
        for key, level in relevant:
            if now >= level.end or traded < level.start:
                continue
            trades = [self.prices.get(k) for k in level.keys]
            if any(p is None or p[0] < max(level.start, now - SILENCE_MS) for p in trades):
                continue
            premium, paired = trades[0][3], trades[-1][3]
            spot = paired / 100 if level.spot_range else None
            if level.retest and premium <= level.minimum:
                self.touched.add(key)
            valid = (premium >= level.minimum and (not level.retest or key in self.touched)
                     and (not level.ceiling or paired < level.ceiling)
                     and (not level.spot_range or level.spot_range[0] < paired < level.spot_range[1]))
            if not valid:
                self._invalidate(key, now, "PREMIUM_LOST_TRIGGER" if premium < level.minimum
                                 else "PAIR_CONDITION_LOST", premium / 100, spot,
                                 feed_ms=frame, received_ms=seen)
            elif self.events.get(key, {}).get("kind") != "watch":
                self.generation += 1
                self.events[key] = dict(
                    level.event, kind="watch", reason=level.condition, decision_ms=now,
                    id=":".join(("preview", *key, str(now), str(self.generation))),
                    premium=premium / 100, spot=spot, valid_until_ms=level.end,
                    details=dict(trigger=level.minimum / 100, premium_basis="Live option trade"),
                )
                latency.produced(self.events[key], feed_ms=frame, received_ms=seen)

    def check(self, now):
        expired = False
        for key, level in list(self.levels.items()):
            if now >= level.end + 20_000:
                self._invalidate(key, now, "SETUP_EXPIRED")
                self.levels.pop(key)
                self.touched.discard(key)
                expired = True
            elif now < level.end and not self.fresh(level, now):
                self._invalidate(key, now, "QUOTE_GAP")
                self.touched.discard(key)
        for key, event in list(self.events.items()):
            if event["kind"] == "invalidated" and now - event["decision_ms"] > 300_000:
                self.events.pop(key)
                self.generation += 1
        return expired

    def fresh(self, level, now):
        return all(k in self.prices and now - SILENCE_MS <= self.prices[k][0] <= now for k in level.keys)

    def snapshot(self, s, now):
        return [e for key, e in self.events.items() if key[:2] == (s.symbol, s.day)
                and e["decision_ms"] <= now
                and (e["kind"] == "invalidated" or key in self.levels and now < self.levels[key].end
                     and self.fresh(self.levels[key], now))]
