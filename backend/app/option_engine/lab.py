"""Bounded offline event stream. No worker, database or execution client."""

from __future__ import annotations

import hashlib
import json
from app.session_spec import OPTIONS, session_spec
from .config import (
    DISCOVERY,
    DISCOVERY_END,
    GRACE_MS,
    MAX_PER_SIDE,
    MINUTE,
    OPEN,
    REFERENCE,
    SIDES,
    Session,
)
from .policy import ARMS, PRIORITY, VERSION, classify, select, settings
from .simulation import Portfolio, quote
from .strategies import s5
from .terms import MissingEvidence, contract, front, paise, require

ORDER = ("config", "timer", "gap", "bar", "quote")
SCHEMA = "astra-tape-v1"


def digest(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def master(s, raw):
    known = raw["known_ms"]
    require(
        type(known) is int and s.at(0) <= known <= s.at(DISCOVERY) and raw.get("complete") is True,
        "INCOMPLETE_DATED_MASTER",
    )
    expiry, dte = front(
        s, [dict(underlying=s.symbol, expiry_date=d, first_seen_at=known) for d in raw["expiries"]], known
    )
    terms = {}
    seen = set()
    for item in raw["terms"]:
        require(
            item["expiry"] == expiry
            and item.get("dte", dte) == dte
            and item.get("symbol", s.symbol) == s.symbol
            and item.get("underlying", s.symbol) == s.symbol
            and all(
                type(item[k]) is int and 0 < item[k] <= 10**7
                for k in ("freeze_qty", "lot_size", "tick_paise")
            ),
            "NOT_CURRENT_TERMS",
        )
        row = contract(
            s,
            dict(
                item,
                underlying=s.symbol,
                underlying_key=s.index_key,
                expiry_date=expiry,
                first_seen_at=known,
                master_snapshot_at=known,
                source="current_option_contract",
            ),
            known,
            expiry,
            dte,
        )
        leg = (row["side"], paise(row["strike"]))
        require(
            leg not in seen
            and row["contract_key"] not in terms
            and row["contract_key"] == item["contract_key"],
            "DUPLICATE_CONTRACT",
        )
        seen.add(leg)
        terms[row["contract_key"]] = dict(
            row, tick_paise=item["tick_paise"], freeze_qty=item["freeze_qty"]
        )
    require(terms, "MISSING_TERMS")
    return expiry, terms


def match(terms, rows):
    for row in rows:
        t = terms.get(row["contract_key"])
        require(
            t
            and all(
                row.get(k, t[k]) == t[k]
                for k in ("instrument_key", "side", "expiry", "lot_size", "tick_paise", "dte")
            )
            and row.get("strike_paise", paise(row.get("strike"))) == paise(t["strike"]),
            "TERM_CHANGED",
        )


def observe(s, terms, shortlist, minute, now, frame, old):
    if old.get("done"):
        return old, [], []
    require(
        frame.get("source") == "shortlist" and frame["decision_ms"] == now and frame["minute"] == minute,
        "S5_FRAME_CLOCK",
    )
    if minute == REFERENCE:
        strip = frame["universe"]["contracts"]
        require(
            isinstance(shortlist, dict)
            and type(shortlist.get("received_ms")) is int
            and s.at(DISCOVERY) <= shortlist["received_ms"] <= s.at(0) + DISCOVERY_END,
            "SHORTLIST_NOT_FROZEN",
        )
        require(
            len(strip) == len(shortlist["keys"]) == MAX_PER_SIDE * len(SIDES)
            and all(sum(t["side"] == side for t in strip) == MAX_PER_SIDE for side in SIDES)
            and {t["contract_key"] for t in strip} == set(shortlist["keys"]),
            "INCOMPLETE_SHORTLIST",
        )
        match(terms, strip)
    for b in frame["bars"]:
        require(
            type(b.get("volume")) is int
            and b["volume"] > 0
            and b["close_paise"] % terms[b["contract_key"]]["tick_paise"] == 0,
            "MISSING_TRADED_BAR",
        )
    new, events = s5.advance(s, old, frame)
    offers = []
    for e in events:
        if e["kind"] == "signal":
            offers.append(
                dict(
                    contract_key=e["evidence"]["contract_key"],
                    side=e["side"],
                    source_id=e["id"],
                    reason=e["reason"],
                    reference=e["base"],
                    trigger=e["trigger"],
                    bar_close=e["premium"],
                    conviction_bps=10000,
                    structure=0,
                )
            )
    return new, offers, events


def adapter(name):
    # Lazy imports keep all research dependencies out of the A-C observer.
    if name in ("S3", "S4"):
        from .strategies.expiry import evaluate
    else:
        from .strategies.directional import evaluate
    return evaluate


class Lane:
    def __init__(self, s, raw, routing=None):
        self.routing = routing
        self.s = s
        self.expiry, self.terms = master(s, raw)
        self.known = raw["known_ms"]
        self.shortlist = raw.get("shortlist")
        self.states = {}
        self.regime = {}
        self.down = False
        self.frozen = None
        self.health = dict(
            symbol=s.symbol, expiry=self.expiry, expected=0, valid=0, gaps=0, stale=0, last_ms=None
        )

    def gap(self, port, now):
        if not self.down:
            self.health["gaps"] += 1
            port.log(self.s, now, "status", "FEED_GAP")
        self.down = True
        self.regime = {}
        for pin in self.states.get("S5", {}).get("pins", {}).values():
            pin["above"] = True
        self.states = {k: v for k, v in self.states.items() if k == "S5"}
        port.gap(self.s, now)

    def step(self, name, minute, now, frame, port, spot):
        s = self.s
        old = self.states.get(name, {})
        p = port.legs.get(s.symbol)
        try:
            require(isinstance(frame, dict), "NO_FRAME")
            if name == "S5":
                require(frame["spot"]["close"] == spot, "SPOT_MISMATCH")
                state, raw, observations = observe(s, self.terms, self.shortlist, minute, now, frame, old)
                self.states[name] = state
                for e in observations:
                    if e["kind"] != "signal":
                        port.log(
                            s,
                            now,
                            "rejected" if e["kind"] == "skip" else "status",
                            e["reason"],
                            dict(strategy=name, source_id=e["id"], side=e["side"]),
                        )
                return raw
            require("position" not in frame and frame["received_ms"] <= now, "INVALID_FRAME_CUT")
            match(self.terms, frame["terms"])
            if name in ("S3", "S4"):
                require(frame["spot_paise"] == paise(spot), "SPOT_MISMATCH")
            else:
                require(frame["bars"][s.index_key][-1]["close"] == paise(spot), "SPOT_MISMATCH")
            managing = p and p["strategy"] == name and "entry" in p
            if managing:
                frame = dict(
                    frame,
                    position=dict(
                        contract_key=p["contract_key"],
                        entry_paise=p["entry"],
                        stop_paise=p["floor"],
                        filled_ms=p["filled_ms"],
                        partial_filled=bool(p["sold"]),
                        bid_paise=p["bid"],
                        bid_ms=p["bid_ms"],
                        peak_paise=p["peak"],
                    ),
                )
            state = adapter(name)(name, s, minute, self.expiry, frame, old)
            self.states[name] = state
            if managing:
                port.protect(p, now, state)
            if state.get("candidate"):
                if name in ("S3", "S4"):
                    require(
                        now - frame["received_ms"] <= 3000
                        and now - frame["spot_ms"] <= 5000
                        and now - frame["vix_ms"] <= 5000,
                        "STALE_EXPIRY_EVIDENCE",
                    )
                return [
                    dict(
                        state["candidate"],
                        reason=state["reason"],
                        structure=max(
                            0, state.get("structural_stop_paise", state.get("swing_stop_paise", 0))
                        ),
                    )
                ]
            port.log(s, now, "status", state["reason"], dict(strategy=name))
        except (
            MissingEvidence,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            ArithmeticError,
        ) as exc:
            reason = str(exc) if isinstance(exc, MissingEvidence) else "INVALID_FRAME"
            port.log(s, now, "rejected", reason, dict(strategy=name))
            if name == "S5" and not old.get("done"):
                self.states[name] = s5.advance(
                    s, old, dict(minute=minute, decision_ms=now, error=reason)
                )[0]
            elif name != "S5":
                self.states.pop(name, None)
        return []

    def bar(self, row, port, now, minute, books):
        s = self.s
        require(now == s.at(minute) + GRACE_MS and minute >= REFERENCE, "INVALID_SEAL")
        try:
            r = classify(s, self.expiry, minute, now, row.get("regime"), self.regime)
            if r and "COMPRESSED_EXPIRY_PM" in r["flags"]:
                frozen = (r["evidence"]["frozen_ms"], r["evidence"]["frozen_range_bps"])
                if self.frozen is None:
                    self.frozen = frozen
                require(frozen == self.frozen, "FROZEN_RANGE_CHANGED")
            self.regime = r
        except MissingEvidence:
            self.regime = {}
        regime = dict(self.regime)
        if self.down:
            regime = {}
            self.regime = {}
        if not regime:
            port.log(s, now, "status", "UNKNOWN_REGIME")
        else:
            port.log(
                s,
                now,
                "status",
                "REGIME",
                flags=regime["flags"],
                cut_ms=regime["evidence"]["received_ms"],
                metrics=regime["evidence"],
            )
        offers = []
        inputs = row.get("inputs", {})
        require(isinstance(inputs, dict) and inputs.keys() <= set(ARMS), "UNKNOWN_ARM")
        spot = row.get("spot")
        spot_ok = (
            paise(spot) and type(row.get("spot_ms")) is int and s.at(minute) <= row["spot_ms"] <= now
        )
        for name in ARMS:
            active = port.legs.get(s.symbol, {}).get("strategy") == name
            if name not in port.cfg["enabled"] and not active:
                continue
            if (
                (name == "S5" and (minute > 840 or self.states.get(name, {}).get("done")))
                or (name in ("S1", "S2", "S6") and minute % 5)
                or (name in ("S3", "S4") and minute < 840)
            ):
                continue
            for candidate in self.step(name, minute, now, inputs.get(name), port, spot):
                term = self.terms.get(candidate["contract_key"])
                require(term and term["side"] == candidate["side"], "OFFER_OFF_MASTER")
                offers.append(dict(term, **candidate, strategy=name))
        def evidence_gate(o):
            if not spot_ok:
                return "STALE_SPOT"
            if not quote(books.get(o["contract_key"]), o, now, port.cfg):
                return "BOOK_UNAVAILABLE"

        regime, winner, suppressed = select(offers, minute, port.cfg, regime, evidence_gate)
        if self.routing is not None and offers:
            # Trace before portfolio checks. Selection alone cannot imply a fill or a signal.
            rejected = {id(o): reason for o, reason in suppressed}
            self.routing.append(dict(
                symbol=s.symbol, expiry=self.expiry, decision_ms=now, flags=regime.get("flags", []),
                priority=list(port.cfg.get("priority", PRIORITY)),
                decisions=[dict(strategy=o["strategy"], side=o["side"], contract_key=o["contract_key"],
                                source_id=o.get("source_id"), reason=rejected.get(id(o), "WOULD_SELECT"))
                           for o in offers],
            ))
        for o, reason in suppressed:
            port.log(s, now, "rejected", reason, o)
        if winner:
            winner["regime"] = regime
            port.admit(
                s,
                now,
                winner,
                books.get(winner["contract_key"]),
                regime,
                spot,
                [o["strategy"] for o, why in suppressed if why == "SAME_SIDE_CONFIRMATION"],
            )

    def market(self, row, port, now):
        kind = row["kind"]
        require(now >= self.known, "MASTER_NOT_AVAILABLE")
        h = self.health
        h["expected"] += 1
        h["last_ms"] = now
        if kind == "gap":
            self.gap(port, now)
            return
        books = row.get("books", {})
        require(isinstance(books, dict) and books.keys() <= self.terms.keys(), "OFF_MASTER_BOOK")
        good = bool(books) and all(
            quote(b, self.terms[k], now, port.cfg, False) for k, b in books.items()
        )
        if not port.update(self.s, now, books) or not good:
            h["stale"] += 1
        else:
            h["valid"] += 1
            if self.down:
                self.down = False
                port.log(self.s, now, "status", "FEED_RESTORED")
        if kind == "bar":
            self.bar(row, port, now, (now - self.s.at(0)) // MINUTE, books)


def replay(tape, patch=None, as_of_ms=None, checkpoint=None, *, shadow=False):
    require(type(shadow) is bool, "INVALID_SHADOW_SETTING")
    require(
        tape["schema"] == SCHEMA
        and type(tape.get("synthetic", False)) is bool
        and isinstance(tape["events"], list)
        and 0 < len(tape["events"]) <= 5000,
        "INVALID_TAPE",
    )
    day = tape["session"]
    cfg = settings(patch)
    port = Portfolio(cfg)
    routing = [] if shadow else None
    lanes = {sym: Lane(Session(sym, day), raw, routing) for sym, raw in sorted(tape["masters"].items())}
    require(lanes, "NO_MASTER")
    s = next(iter(lanes.values())).s
    require(s.regular and session_spec(day, OPTIONS).close_min >= 930, "NOT_REGULAR")
    cutoff = as_of_ms if as_of_ms is not None else s.at(930)
    require(type(cutoff) is int and s.at(0) <= cutoff < s.at(1440), "INVALID_CURSOR")
    events = {}
    last = 0
    for row in tape["events"]:
        now = row["decision_ms"]
        require(type(now) is int and s.at(OPEN) <= now <= s.at(930), "INVALID_CLOCK")
        if now > cutoff:
            continue
        kind, sym = row["kind"], row.get("symbol", "")
        require(
            kind in ORDER and (sym == "" if kind in ("timer", "config") else sym in lanes),
            "INVALID_EVENT",
        )
        key = (now, ORDER.index(kind), sym)
        if key in events:
            require(digest(events[key]) == digest(row), "CONFLICTING_DUPLICATE")
            continue
        require(now >= last, "OUT_OF_ORDER")
        last = now
        events[key] = row
    seed = digest([VERSION, SCHEMA, day, tape.get("synthetic", False), tape["masters"], cfg])

    def receipt(at):
        return dict(
            through_ms=at, digest=digest([seed, [events[k] for k in sorted(events) if at and k[0] <= at]])
        )

    if checkpoint is not None:
        at = checkpoint["through_ms"]
        require(
            (at is None or any(k[0] == at for k in events)) and receipt(at) == checkpoint,
            "CHECKPOINT_MISMATCH",
        )
    for key in sorted(events):
        now, _, sym = key
        row = events[key]
        if row["kind"] == "config":
            port.cfg = settings(row["settings"], port.cfg)
            port.log(s, now, "status", "CONFIG_CHANGED", config=digest(port.cfg))
        port.clock(now)
        if sym:
            lanes[sym].market(row, port, now)
        port.clock(now)
    return dict(
        version=VERSION,
        session=day,
        synthetic=tape.get("synthetic", False),
        verified=True,
        through_ms=last or None,
        checkpoint=receipt(last or None),
        settings=port.cfg,
        receipts=port.rows,
        health=[v.health for v in lanes.values()],
        summary=port.summary(),
        **({"routing": routing} if shadow else {}),
    )
