"""Offline long-premium simulation. All monetary state is in integer paise."""

from __future__ import annotations

from app.option_costs import cost_config_for_exchange, round_trip_charges
from app.session_spec import index_contract_closed
from .config import MINUTE
from .policy import VERSION, blocked
from .terms import require

FLOORS = dict(S1=82, S2=80, S3=65, S4=50, S5=65, S6=80)


def quote(book, term, now, cfg, entering=True):
    # An order cannot use even a fresh pre-close book once the individual
    # contract has stopped trading. Leave an unfilled exit visible as open.
    if index_contract_closed(now, term.get("expiry")):
        return None
    if not isinstance(book, dict) or not all(
        type(book.get(k)) is int and 0 < book[k] <= 10**14
        for k in ("bid_paise", "ask_paise", "bid_qty", "ask_qty", "quote_ms", "received_ms")
    ):
        return None
    bid, ask = book["bid_paise"], book["ask_paise"]
    if any(
        book.get(k, term[k]) != term[k]
        for k in ("instrument_key", "contract_key", "side", "expiry", "strike")
    ):
        return None
    tick = term["tick_paise"]
    if not (
        now - 2000 <= book["quote_ms"] <= book["received_ms"] <= now
        and bid <= ask
        and not bid % tick
        and not ask % tick
    ):
        return None
    if entering and (ask - bid) * 100 > bid * cfg["max_spread_pct"]:
        return None
    return book


def charges(symbol, cfg, entry, sale, qty, now, first=True):
    costs = cost_config_for_exchange("BFO" if symbol == "SENSEX" else "NFO")
    # One buy brokerage on the first disposal only. Each subsequent exit pays one sell.
    costs.brokerage_per_order = cfg["brokerage"] if first else cfg["brokerage"] / 2
    result = round_trip_charges(
        entry_premium=entry / 100, exit_premium=sale / 100, quantity=qty, cfg=costs, exit_ts=now
    )
    return round(result["total_charges"] * 100)


def stop(o, price):
    tick = o["tick_paise"]
    return max(o["structure"], (price * FLOORS[o["strategy"]] + 100 * tick - 1) // (100 * tick) * tick)


def premium_target(p):
    """Next bid threshold in paise and share of original size in basis points."""
    name, entry, sold = p["strategy"], p["entry"], p["sold"]
    if name in ("S1", "S2") and not sold:
        unit = 10 * p["tick_paise"]
        rise = (12 if name == "S1" else 15) * (entry - p["floor"])
        return entry + (rise + unit - 1) // unit * p["tick_paise"], 5000
    if name == "S3" and not sold:
        return 2 * entry, 4000
    if name == "S4" and sold < 2:
        return (6 if sold else 3) * entry, 3300
    # S5 uses trailing protection. S6 waits for a structural signal.
    return None, 0


def target_fields(p):
    level, _ = premium_target(p)
    return {"target": level / 100} if level else {}


def peak_trail(name, entry, peak, stages, tick, floor):
    """Premium-only protection, rounded up to the dated tick. No fill or order side effects."""
    if name == "S5" and peak * 10 >= 14 * entry:
        floor = max(floor, entry, peak * 80 // 100 if peak * 10 >= 18 * entry else 0)
    elif name == "S3" and peak * 2 > 5 * entry:
        floor = max(floor, peak * 80 // 100)
    elif name == "S4" and stages >= 2:
        floor = max(floor, peak * 75 // 100)
    return (floor + tick - 1) // tick * tick


def partial_floor(name, entry, tick, floor):
    if name in ("S1", "S2", "S3"):
        return max(floor, entry + (2 * tick if name == "S1" else 0))
    return floor


def fresh_bid(p, now):
    if p["bid_ms"] and now - 2000 <= p["bid_ms"] <= now and not index_contract_closed(now, p.get("expiry")):
        return dict(bid=p["bid"] / 100, quote_ms=p["bid_ms"], received_ms=p["received_ms"])
    return {}


class Portfolio:
    def __init__(self, cfg):
        self.cfg = cfg
        self.legs, self.cooldown, self.rows = {}, {}, []
        self.net = self.fees = 0
        self.halted = False
        self.last_books = {}
        self.ids = set()
        self.used = set()

    def log(self, s, now, kind, reason, o=None, **more):
        o = o or {}
        arm, side = o.get("strategy"), o.get("side")
        key = f"{VERSION}:{s.symbol}:{s.day}:{now}:{arm or 'ALL'}:{side or 'ALL'}:{kind}"
        if key in self.ids:
            require(kind != "signal", "DUPLICATE_SIGNAL")
            key += f":{len(self.rows)}"
        self.ids.add(key)
        fields = {
            k: o[k]
            for k in (
                "signal_id",
                "contract_key",
                "instrument_key",
                "expiry",
                "strike",
                "source_id",
                "reference",
                "trigger",
                "bar_close",
                "dte",
            )
            if k in o
        }
        row = dict(
            id=key,
            symbol=s.symbol,
            strategy=arm,
            side=side,
            decision_ms=now,
            kind=kind,
            reason=reason,
            **fields,
            **more,
        )
        if kind == "signal":
            row["signal_id"] = key
        self.rows.append(row)
        return key

    @property
    def cap(self):
        return int(self.cfg["capital"] * self.cfg["daily_loss_pct"])

    def loss(self, reserve=False):
        loss = max(0, -self.net)
        for sym, p in self.legs.items():
            marked = 0
            if "entry" in p:
                marked = (p["entry"] - p["bid"]) * p["qty"] + charges(
                    sym,
                    p["cfg"],
                    p["entry"],
                    p["bid"],
                    p["qty"],
                    p["bid_ms"] or p["filled_ms"],
                    not p["sold"],
                )
            loss += max(p["reserved"] if reserve else 0, marked)
        return loss

    def marked(self, now):
        return all("entry" not in leg or fresh_bid(leg, now) for leg in self.legs.values())

    def size(self, s, now, o, book, vix):
        cfg = self.cfg
        if self.halted:
            return "DAILY_HALT"
        if (s.symbol, o["strategy"], o["side"]) in self.used:
            return "ATTEMPT_USED"
        if any("intent" in p for p in self.legs.values()):
            return "EXIT_UNRESOLVED"
        if s.symbol in self.legs or len(self.legs) >= cfg["max_positions"]:
            return "EXPOSURE_LIMIT"
        if now < self.cooldown.get(s.symbol, 0):
            return "COOLDOWN"
        if not self.marked(now):
            return "UNMARKED_RISK"
        tick, lot = o["tick_paise"], o["lot_size"]
        limit = book["ask_paise"] + (cfg["slippage_ticks"] + 2) * tick
        floor = stop(o, limit)
        if not 0 < floor < book["ask_paise"]:
            return "INVALID_STOP"
        capital = int(cfg["capital"] * 100)
        cash = capital + min(0, self.net) - sum(p["limit"] * p["qty"] for p in self.legs.values())
        if o["strategy"] == "S4":
            cash = min(cash, capital // 200)
        factor = 0.5 if vix > 2000 else 0.7 if vix > 1500 else 1
        remaining = self.cap - self.loss(reserve=True)
        budget = min(
            remaining, int(cfg["capital"] * cfg["risk_pct"] * factor * o["conviction_bps"] / 10000)
        )

        # Monotone search also accounts for fixed brokerage at the one-lot boundary.
        def risk(n):
            return (limit - max(0, floor - cfg["slippage_ticks"] * tick)) * n + charges(
                s.symbol, cfg, limit, limit, n, now
            )

        lo, hi = 0, min(book["ask_qty"], book["bid_qty"], o["freeze_qty"], cash // limit) // lot
        while hi > lo:
            mid = (lo + hi + 1) // 2
            if risk(mid * lot) <= budget:
                lo = mid
            else:
                hi = mid - 1
        if not lo:
            return "INSUFFICIENT_BUDGET_OR_DEPTH"
        qty = lo * lot
        o.update(
            limit=limit,
            qty=qty,
            initial=qty,
            reserved=risk(qty),
            cfg=cfg,
            requested=now,
            until=now + 3000,
            session=s,
            sold=0,
        )
        return None

    def admit(self, s, now, o, book, regime, spot, confirm):
        fresh = quote(book, o, now, self.cfg)
        reason = self.size(s, now, o, fresh, regime["vix"]) if fresh else "BOOK_UNAVAILABLE"
        if reason:
            self.log(s, now, "rejected", reason, o)
            return
        o["signal_id"] = self.log(
            s,
            now,
            "signal",
            o["reason"],
            o,
            spot=spot,
            premium=fresh["ask_paise"] / 100,
            stop=stop(o, fresh["ask_paise"]) / 100,
            qty=o["qty"],
            risk=o["reserved"] / 100,
            flags=regime["flags"],
            confirmations=confirm,
            vix_bps=regime["vix"],
            conviction_bps=o["conviction_bps"],
            received_ms=fresh["received_ms"],
            limit=o["limit"] / 100,
            bid=fresh["bid_paise"] / 100,
            quote_ms=fresh["quote_ms"],
        )
        self.legs[s.symbol] = o
        if o["strategy"] == "S3":
            self.used.add((s.symbol, o["strategy"], o["side"]))

    def intent(self, p, now, reason, portion=10000):
        if "intent" in p and (portion < 10000 or p["intent"][2] == p["qty"]):
            return
        qty = p["qty"] if portion == 10000 else p["initial"] * portion // 10000 // p["lot_size"] * p["lot_size"]
        if not qty:
            p["no_fraction"] = True
            self.log(p["session"], now, "status", "WHOLE_LOT_ONLY", p, **fresh_bid(p, now))
            return
        p["intent"] = (now, reason, qty)
        self.log(p["session"], now, "status", reason + "_PENDING", p, stop=p["stop"] / 100,
                 qty=qty, **fresh_bid(p, now))

    def clock(self, now):
        self.halted |= self.loss() >= self.cap
        for sym, p in list(self.legs.items()):
            s = p["session"]
            if "entry" not in p:
                reason = (
                    "DAILY_HALT"
                    if self.halted
                    else (
                        "QUOTE_TIMEOUT"
                        if now > p["until"]
                        else (blocked(p["strategy"], (now - s.at(0)) // MINUTE, self.cfg, p["regime"]))
                    )
                )
                if p["cfg"] != self.cfg:
                    reason = "CONFIG_CHANGED"
                if not reason and (
                    self.loss(reserve=True) > self.cap
                    or any("intent" in other for other in self.legs.values())
                ):
                    reason = "RISK_RECHECK"
                if reason:
                    self.log(s, now, "unfilled", reason, p)
                    del self.legs[sym]
                continue
            if self.halted:
                self.intent(p, now, "DAILY_HALT")
            elif now >= s.at(918 if p["strategy"] in ("S3", "S4") else 910):
                self.intent(p, now, "TIME_EXIT")

    def gap(self, s, now):
        p = self.legs.get(s.symbol)
        if p and "entry" not in p:
            self.log(s, now, "unfilled", "FEED_GAP", p)
            del self.legs[s.symbol]
        elif p:
            p["bid_ms"] = 0
            self.intent(p, now, "FEED_GAP")

    def update(self, s, now, books):
        self.clock(now)
        p = self.legs.get(s.symbol)
        if not p:
            return True
        key, cfg = p["contract_key"], p["cfg"]
        q = quote(books.get(key), p, now, cfg, "entry" not in p)
        if not q or q["quote_ms"] <= self.last_books.get(key, 0):
            return False
        qt, bid = q["quote_ms"], q["bid_paise"]
        self.last_books[key] = qt
        slip = cfg["slippage_ticks"] * p["tick_paise"]
        if "entry" not in p:
            price = q["ask_paise"] + slip
            if (
                qt < p["requested"] + cfg["delay_ms"]
                or price > p["limit"]
                or q["ask_qty"] < p["qty"]
                or price <= stop(p, price)
            ):
                return True
            # Another index can lose its mark during this entry's latency.
            if not self.marked(now):
                self.log(s, now, "unfilled", "UNMARKED_RISK", p)
                del self.legs[s.symbol]
                return True
            floor = stop(p, price)
            p.update(entry=price, filled_ms=now, floor=floor, stop=floor, peak=bid, trough=bid)
            self.log(
                s,
                now,
                "fill",
                "NEXT_ASK",
                p,
                premium=price / 100,
                stop=floor / 100,
                qty=p["qty"],
                quote_ms=qt,
                received_ms=q["received_ms"],
                **target_fields(p),
            )
        p.update(bid=bid, bid_ms=qt, received_ms=q["received_ms"],
                 peak=max(p["peak"], bid), trough=min(p["trough"], bid))
        self.clock(now)
        self.protect(p, now)
        if "intent" in p:
            at, reason, qty = p["intent"]
            if qt >= at + cfg["delay_ms"] and q["bid_qty"] >= qty and bid > slip:
                self.sell(p, now, bid - slip, qty, reason)
        return True

    def protect(self, p, now, hint=None):
        hint = hint or {}
        name, bid, entry, peak = p["strategy"], p["bid"], p["entry"], p["peak"]
        trail = max(p["stop"], hint.get("trail_paise", 0))
        evidence = fresh_bid(p, now)
        target, portion = premium_target(p)
        part = portion if target and evidence and bid >= target else 0
        if name == "S6":
            part = hint.get("partial_bps", 0)
        trail = peak_trail(name, entry, peak, p["sold"], p["tick_paise"], trail)
        if trail > p["stop"]:
            p["stop"] = trail
            self.log(p["session"], now, "status", "TRAIL_RAISED", p, stop=trail / 100, **evidence)
        if hint.get("exit_reason") or (evidence and bid <= p["stop"]):
            self.intent(p, now, hint.get("exit_reason") or "STOP")
        elif part and not p.get("no_fraction"):
            self.intent(p, now, "TARGET", part)

    def sell(self, p, now, price, qty, reason):
        s = p["session"]
        del p["intent"]
        fees = charges(s.symbol, p["cfg"], p["entry"], price, qty, now, not p["sold"])
        gross = (price - p["entry"]) * qty
        self.net += gross - fees
        self.fees += fees
        p["sold"] += 1
        p["qty"] -= qty
        if not p["qty"]:
            del self.legs[s.symbol]
            self.cooldown[s.symbol] = now + self.cfg["cooldown_min"] * MINUTE
        else:
            p["stop"] = partial_floor(p["strategy"], p["entry"], p["tick_paise"], p["stop"])
        self.log(
            s,
            now,
            "partial" if p["qty"] else "exit",
            reason,
            p,
            qty=qty,
            premium=price / 100,
            gross=gross / 100,
            charges=fees / 100,
            net=(gross - fees) / 100,
            quote_ms=p["bid_ms"],
            received_ms=p["received_ms"],
            remaining_qty=p["qty"],
            mfe=max(0, p["peak"] - p["entry"]) / 100,
            mae=min(0, p["trough"] - p["entry"]) / 100,
            held_ms=now - p["filled_ms"],
            stop=p["stop"] / 100,
            **(target_fields(p) if p["qty"] else {}),
        )
        # A delayed partial can fill below its newly tightened stop. Arm the
        # remainder now, but never use this same bid to also close it.
        if p["qty"] and p["bid"] <= p["stop"]:
            self.intent(p, now, "STOP")

    def summary(self):
        def count(kind):
            return sum(r["kind"] == kind for r in self.rows)

        return dict(
            signals=count("signal"),
            rejected=count("rejected"),
            filled=count("fill"),
            closed=count("exit"),
            gross=(self.net + self.fees) / 100,
            charges=self.fees / 100,
            net=self.net / 100,
            open=sum("entry" in p for p in self.legs.values()),
            pending=sum("entry" not in p for p in self.legs.values()),
            halted=self.halted,
        )
