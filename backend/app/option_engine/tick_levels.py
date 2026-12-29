"""Ordered bid observations for an immutable, dated signal. No trade or fill inference."""

from __future__ import annotations

from app.session_spec import OPTIONS, session_spec
from . import simulation
from .config import OPEN
from .expiry_data import _books
from .observation_store import digest
from .terms import paise, require, stamp

VERSION = "astra-tick-v1"
COLLECTION = "astra_bid_observations"
SILENCE_MS = 5000


def scope(s, e):
    p = e.get("plan") or {}
    token, expiry = e["instrument_key"], e["expiry"]
    tick, entry, floor = p.get("tick_paise"), paise(p.get("entry")), paise(p.get("stop"))
    close = s.at(session_spec(s.day, OPTIONS, index_expiry=expiry).close_min)
    require(
        e["kind"] == "signal"
        and e["signal_id"] == e["id"]
        and e["symbol"] == s.symbol
        and e["session"] == s.day
        and expiry >= s.day
        and e["strategy"] in simulation.FLOORS
        and e["side"] in ("CE", "PE")
        and token.startswith(s.study.segment + "|")
        and token.split("|", 1)[1].isdigit()
        and e["contract_key"] == token + "|" + expiry
        and paise(e["strike"])
        and s.at(OPEN) <= e["decision_ms"] < close
        and entry == paise(e["premium"])
        and isinstance(tick, int)
        and not isinstance(tick, bool)
        and tick > 0
        and 0 < floor < entry
        and entry % tick == floor % tick == 0,
        "UNVERIFIED_TERMS",
    )
    spec = {
        k: e[k]
        for k in (
            "id",
            "symbol",
            "session",
            "strategy",
            "mode",
            "decision_ms",
            "contract_key",
            "instrument_key",
            "strike",
            "side",
            "expiry",
        )
    }
    return dict(
        spec,
        tick_paise=tick,
        entry=entry,
        initial=floor,
        close=close,
        targets=[paise(target["price"]) for target in p["targets"]],
    )


def book_for(term, row):
    """A bid may change many times at the same last-trade timestamp."""
    token = term["instrument_key"]
    if (
        row.get("source") != "upstox_ws_v3"
        or row.get("mode") != "full"
        or row.get("instrument_key") != token
        or row.get("initial_snapshot") is not False
        or row.get("inferred_clock")
        or not row.get("stream_connection")
        or row.get("side", term["side"]) != term["side"]
        or row.get("expiry", term["expiry"]) != term["expiry"]
        or paise(row.get("strike", term["strike"])) != paise(term["strike"])
    ):
        return None
    received = stamp(row.get("ingest_ts"))
    book = _books([term], {token: row}).get(term["contract_key"])
    return simulation.quote(book, term, received, {}, entering=False)


def initial(spec, now):
    return dict(
        through_ms=now,
        samples=0,
        gaps=0,
        gap_reason=None,
        status="AWAITING_BID",
        floor=spec["initial"],
        stage=0,
        last=None,
        high=None,
        low=None,
        quote_ms=None,
        received_ms=None,
    )


class Track:
    def __init__(self, spec, now):
        self.spec = spec
        self.key = VERSION + ":" + spec["id"]
        self.state = initial(spec, now)
        self.changes = []
        self.revision = self.persisted = 0
        self.dirty = self.urgent = True
        self.saved_ms = 0
        self.pending = None

    @property
    def active(self):
        return self.state["status"] not in ("STOP_TOUCHED", "CLOSED")

    def gap(self, now, reason):
        st = self.state
        if not self.active or st["status"] == "BID_GAP":
            return
        now = min(now, self.spec["close"])
        st.update(
            status="BID_GAP",
            gap_reason=reason,
            gaps=st["gaps"] + 1,
            through_ms=max(st["through_ms"], now),
            gap_ms=max(st["through_ms"], now),
        )
        self.dirty = self.urgent = True

    def close(self, now):
        if self.active and now >= self.spec["close"]:
            if self.spec["close"] - (self.state["received_ms"] or self.spec["decision_ms"]) > SILENCE_MS:
                self.gap(self.spec["close"], "END_UNOBSERVED")
            # An overnight suspension cannot move the end of yesterday's
            # observation into today's journal or hide yesterday's final range.
            self.state.update(status="CLOSED", through_ms=max(self.spec["close"], self.state["through_ms"]))
            self.dirty = self.urgent = True

    def apply(self, q, now):
        if not self.active:
            return
        p, st = self.spec, self.state
        # drain() runs before the periodic close sweep. A queued frame must
        # never become a new post-close target or stop decision.
        if now >= p["close"]:
            self.close(now)
            return
        if not q:
            self.gap(now, "INVALID_BOOK")
            return
        bid, frame, seen = q["bid_paise"], q["quote_ms"], q["received_ms"]
        if frame <= p["decision_ms"] or seen >= p["close"]:
            return
        if (
            frame > seen
            or seen > now
            or now - seen > SILENCE_MS
            or frame < (st["quote_ms"] or 0)
            or seen < (st["received_ms"] or 0)
        ):
            self.gap(now, "OUT_OF_ORDER")
            return
        if (frame, bid) == (st["quote_ms"], st["last"]):
            return
        if seen - (st["received_ms"] or p["decision_ms"]) > SILENCE_MS:
            self.gap(now, "QUOTE_SILENCE")
        if st["status"] == "BID_GAP":
            st["resumed_ms"] = max(now, st["through_ms"])
        # Preserve receipt order even when two frames share a millisecond.
        st.update(
            samples=st["samples"] + 1,
            through_ms=max(now, st["through_ms"]),
            last=bid,
            high=max(st["high"] or bid, bid),
            low=min(st["low"] or bid, bid),
            quote_ms=frame,
            received_ms=seen,
            status="OBSERVING",
        )
        self.dirty = True
        if not st.get("first"):
            st["first"] = [st["through_ms"], bid, frame, seen, st["gaps"]]
            self.urgent = True

        def mark(kind, price):
            # Only threshold transitions survive the session, never the incoming tape.
            self.changes.append(
                [
                    st["through_ms"],
                    kind,
                    st["stage"],
                    price,
                    bid,
                    frame,
                    seen,
                    st["samples"],
                    st["high"],
                    st["low"],
                    st["gaps"],
                ]
            )
            self.urgent = True

        if bid <= st["floor"]:
            st["status"] = "STOP_TOUCHED"
            mark("stop", st["floor"])
            return
        floor = st["floor"]
        while st["stage"] < len(p["targets"]) and bid >= p["targets"][st["stage"]]:
            level = p["targets"][st["stage"]]
            st["stage"] += 1
            mark("target", level)
            floor = simulation.partial_floor(p["strategy"], p["entry"], p["tick_paise"], floor)
        floor = simulation.peak_trail(
            p["strategy"], p["entry"], st["high"], st["stage"], p["tick_paise"], floor
        )
        if floor > st["floor"]:
            st["floor"] = floor
            mark("trail", floor)

    async def flush(self, db, now):
        """One compact checkpoint per signal. Append material changes once under a revision fence."""
        # Cancellation during I/O leaves an ambiguous acknowledgement. Retry
        # the same frozen prefix even if more bids arrived during the outage.
        if self.pending is None:
            self.pending = self.state.copy(), len(self.changes)
        st, count = self.pending
        diff = self.changes[self.persisted : count]
        rev = self.revision + 1
        head = digest([self.spec, st, self.changes[:count], rev])
        update = {"$set": dict(version=VERSION, spec=self.spec, state=st, revision=rev, checksum=head)}
        if diff:
            update["$push"] = {"changes": {"$each": diff}}
        table = db[COLLECTION]
        cond = {"_id": self.key, "revision": self.revision if self.revision else {"$exists": False}}
        self.urgent = False
        try:
            result = await table.update_one(cond, update, upsert=not self.revision)
            require(result.modified_count or result.upserted_id, "TICK_FENCE")
        except Exception:
            # A timeout may follow an acknowledged write. Accept only the exact version.
            saved = await table.find_one({"_id": self.key}, {"checksum": 1})
            if not saved or saved.get("checksum") != head:
                raise
        self.revision, self.persisted, self.saved_ms = rev, count, now
        self.pending = None
        self.dirty = st != self.state or count != len(self.changes)
        self.urgent = self.dirty and (count != len(self.changes) or st["status"] != self.state["status"])

    @classmethod
    def restore(cls, spec, doc):
        item = cls(spec, spec["decision_ms"])
        st, changes, rev = doc["state"], doc.get("changes", []), doc["revision"]
        require(
            doc["_id"] == item.key
            and doc["version"] == VERSION
            and doc["spec"] == spec
            and doc["checksum"] == digest([spec, st, changes, rev]),
            "TICK_EVIDENCE_CHANGED",
        )
        item.state, item.changes, item.revision, item.persisted = st, changes, rev, len(changes)
        item.dirty = item.urgent = False
        item.saved_ms = st["through_ms"]
        return item

    def view(self, cutoff):
        p = self.spec
        st = self.state if self.state["through_ms"] <= cutoff else initial(p, p["decision_ms"])
        first = self.state.get("first")
        if st is not self.state and first and first[0] <= cutoff:
            at, bid, frame, seen, gaps = first
            st.update(
                status="OBSERVING",
                through_ms=at,
                last=bid,
                quote_ms=frame,
                received_ms=seen,
                samples=1,
                high=bid,
                low=bid,
                gaps=gaps,
            )
        events = []
        for i, row in enumerate(self.changes):
            at, kind, stage, level, bid, frame, seen, n, high, low, gaps = row
            if at > cutoff:
                break
            if st is not self.state:
                st.update(
                    status="STOP_TOUCHED" if kind == "stop" else "OBSERVING",
                    through_ms=at,
                    last=bid,
                    quote_ms=frame,
                    received_ms=seen,
                    samples=n,
                    high=high,
                    low=low,
                    gaps=gaps,
                )
            events.append(
                dict(
                    id=f"{p['id']}:tick:{i+1}",
                    kind=kind,
                    stage=stage,
                    decision_ms=at,
                    quote_ms=frame,
                    received_ms=seen,
                    price=level / 100,
                    bid=bid / 100,
                )
            )
        status = st["status"]
        gaps, reason = st["gaps"], st["gap_reason"]
        if st is not self.state and self.state.get("gap_ms", cutoff + 1) <= cutoff:
            gaps, reason = self.state["gaps"], self.state["gap_reason"]
            if self.state["gap_ms"] >= st["through_ms"] and not (
                self.state["gap_ms"] <= self.state.get("resumed_ms", 0) <= cutoff
            ):
                status = "BID_GAP"
                st["through_ms"] = self.state["gap_ms"]
        if cutoff >= p["close"] and status != "STOP_TOUCHED":
            if self.state["through_ms"] < p["close"] - SILENCE_MS and self.state["status"] != "BID_GAP":
                gaps, reason = gaps + 1, "END_UNOBSERVED"
            status = "CLOSED"
        return dict(
            signal_id=p["id"],
            contract_key=p["contract_key"],
            status=status,
            active=status not in ("CLOSED", "STOP_TOUCHED"),
            through_ms=st["through_ms"],
            samples=st["samples"],
            gaps=gaps,
            gap_reason=reason,
            quote_ms=st["quote_ms"],
            received_ms=st["received_ms"],
            last_bid=st["last"] / 100 if st["last"] else None,
            high_bid=st["high"] / 100 if st["high"] else None,
            low_bid=st["low"] / 100 if st["low"] else None,
            mfe=max(0, (st["high"] or 0) - p["entry"]) / 100 if st["samples"] else None,
            mae=max(0, p["entry"] - (st["low"] or p["entry"])) / 100 if st["samples"] else None,
            events=events,
        )
