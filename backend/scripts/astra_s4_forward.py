"""Read one same-session S4 rejection checkpoint. Never subscribe, persist, alert or order.

Run inside the backend with --session YYYY-MM-DD --symbol NIFTY or SENSEX.
All prices, charges and nets are integer paise. Times are IST minute numbers
or absolute epoch milliseconds. The bar comparator and the sampled-book
scenario are independent simulations. Neither establishes a fill.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import datetime
import json
import os
import time

from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import PyMongoError

from app.candle_versions import LIVE_SOURCE, asof_candle
from app.nse_calendar import is_trading_day
from app.option_engine import config, expiry_data, market, market_inputs, quote_window, simulation
from app.option_engine.config import GRACE_MS, IST, MINUTE, Session
from app.option_engine.strategies import expiry, s4_range as rule
from app.option_engine.terms import MissingEvidence, require, stamp
from scripts.astra_history_price import outcome

VERSION = "s4-rejection-10m-v1"
FIRST = rule.RANGE_END + 2
HOLD = 10
LAST_BAR = rule.STOP + HOLD + 1
VETO = {"NO_PREMIUM_CONFIRMATION", "OVER_BUDGET", "BELOW_STOP"}


def context(s, now):
    sealed = (now - s.at(0) - GRACE_MS) // MINUTE
    cuts = max(0, min(rule.STOP, sealed + 1) - FIRST)
    if now < s.at(rule.START):
        phase = "PREFLIGHT"
    elif sealed < FIRST:
        phase = "RANGE"
    elif sealed < rule.STOP - 1:
        phase = "SCANNING"
    elif sealed < LAST_BAR:
        phase = "FOLLOW_UP"
    else:
        phase = "FINAL"
    return dict(version=VERSION, symbol=s.symbol, session=s.day, checked_ms=now,
                phase=phase, observation_only=True, last_sealed_minute=min(sealed, LAST_BAR),
                total_cuts=rule.STOP-FIRST, expected=cuts, observed=0, complete=0,
                reasons={}, signal=None, flags=dict(market_inputs=config.market_inputs(),
                    quote_window=config.expiry_books(), local_ws=config.local_enabled()))


class Receipts:
    """Check source timestamps at every boundary even during restart recovery."""

    def __init__(self, db, s, master):
        self.db, self.s, self.master = db, s, master

    def cut(self, minute):
        cut = market.MarketCut(self.db, self.s, minute, self.master)
        cut.local = {}  # Permit sealed local WS bars only when explicitly enabled by the app.
        return cut

    async def spot(self, through):
        if through <= rule.START:
            return {}
        key = self.s.index_key
        try:
            series = await market_inputs.MinuteSeries.read(self.cut(through), [key], start=rule.START)
            slots = series.slots[key]
        except MissingEvidence:
            slots = {}
        # Malformed later receipts can invalidate a batch read, including the WS
        # supplement. Never allow a later failure to erase a prior observation.
        spot, holes = {}, {}
        for m in range(rule.START+1, through+1):
            end = self.s.at(m)
            if end in slots:
                spot[m] = slots[end]
                continue
            try:
                one = await market_inputs.MinuteSeries.read(self.cut(m), [key], start=m-1)
                if end in one.slots[key]:
                    spot[m] = one.slots[key][end]
                else:
                    # The optional WS supplement can suppress validation errors.
                    # A malformed or late receipt is not a demonstrably empty slot.
                    ws = await market_inputs.prefixes(self.cut(m), [key], start=m-1,
                                                      sparse=True, _ws=True)
                    if not ws.get(key):
                        holes[end-MINUTE] = m
            except MissingEvidence:
                pass  # pattern() reports each cut missing this required minute
        if holes:
            spot.update(await self._warehouse(holes))
        return spot

    async def _warehouse(self, holes):
        """Read only missing spot slots. Preserve each original WS version and arrival clock."""
        s = self.s
        query = {"instrument": s.symbol, "ts": {"$in": sorted(holes)}}
        limit = 2*len(holes)
        try:
            docs = await self.db.candles_1m.find(query, max_time_ms=1200).to_list(length=limit+1)
        except (PyMongoError, TimeoutError, OSError):
            return {}
        if len(docs) > limit:
            return {}
        counts = Counter(stamp(doc.get("ts")) for doc in docs)
        result = {}
        for doc in docs:
            start = stamp(doc.get("ts"))
            if start not in holes or counts[start] != 1:
                continue
            end = start+MINUTE
            try:
                bar = asof_candle(doc, end+GRACE_MS)
                require(bar and bar.get("instrument") == s.symbol and bar.get("ts") == start
                        and doc.get("instrument_key", s.index_key) == s.index_key
                        and bar.get("bar_source") == LIVE_SOURCE and bar.get("bar_status") == "final"
                        and stamp(bar.get("bar_end_ms")) == end == stamp(doc.get("bar_end_ts", end))
                        and end <= stamp(bar.get("available_ms")) <= end+GRACE_MS,
                        "INVALID_SPOT_VERSION")
                row = market._minute(s.index_key, bar, end, stamp(bar["available_ms"]))
                result[holes[start]] = dict(row, source="candles_1m/"+LIVE_SOURCE,
                                            revision=bar.get("bar_revision"))
            except (TypeError, ValueError, AttributeError, ArithmeticError, KeyError):
                continue
        return result

    async def premium(self, term, m):
        key = term["contract_key"]
        rows = (await self.cut(m).option_bars([key], start=m-1)).get(key, [])
        require(len(rows) == 1, "MISSING_PREMIUM")
        row = rows[0]
        end = self.s.at(m)
        require(row["key"] == key and row["final"] is True and row["end_ms"] == end
                and end <= stamp(row["received_ms"]) <= end+GRACE_MS, "INVALID_PREMIUM_CLOCK")
        prices = tuple(row[k] for k in ("open", "high", "low", "close"))
        o, high, low, c = prices
        require(expiry._positive(*prices, row["volume"]) and low <= min(o, c) <= max(o, c) <= high
                and all(v % term["tick_paise"] == 0 for v in prices), "INVALID_PREMIUM")
        return row

    async def book(self, term, m):
        cut = self.cut(m)
        ticks = await expiry_data._ticks(cut, {term["instrument_key"]}, cut.now)
        books = expiry_data._books([dict(term, expiry=self.s.day)], ticks)
        book = books.get(term["contract_key"])
        if book:
            # Only book price, size, identity and clocks are used by this rule.
            return {k: v for k, v in book.items() if k not in ("oi", "oi_ms")}

    async def probe(self, m):
        """Show receipt availability separately from the presence of a dated master."""
        if m <= config.OPEN or self.master["known_ms"] > self.s.at(m-1):
            return dict(state="NOT_YET_SAMPLED")
        cut = self.cut(m)
        series = await market_inputs.MinuteSeries.read(cut, [self.s.index_key], start=m-1)
        bar = series.slots[self.s.index_key].get(cut.end)
        probe = dict(minute=m, spot_received_ms=bar["received_ms"] if bar else None,
                     state="SPOT_READY" if bar else "SPOT_GAP")
        if m >= expiry.FILTER:
            quotes, watched = await quote_window.cached(cut, {expiry_data.VIX}, self.s.at(expiry.FILTER))
            probe.update(filter_window_present=bool(watched), filter_tick_present=bool(quotes))
        return probe


async def quote_path(source, term, signal, through):
    """Ask at next minute +10s, then one bid per minute. Any gap blocks the result."""
    s, tick, qty = source.s, term["tick_paise"], term["lot_size"]
    first = signal["minute"]+1
    limit = first+HOLD
    path = dict(state="PENDING_ENTRY", first=first, cap=limit, observations=0)
    for m in range(first, min(through, limit)+1):
        now = s.at(m)+GRACE_MS
        try:
            book = expiry._book(term, await source.book(term, m), now)
        except MissingEvidence as exc:
            return dict(path, state="ENTRY_UNPRICED" if m == first else "EXIT_PATH_GAP",
                        missing_minute=m, reason=str(exc))
        path["observations"] += 1
        if m == first:
            entry = book["ask_paise"]+tick
            stop = simulation.stop(dict(strategy="S4", structure=signal["floor_paise"],
                                        tick_paise=tick), entry)
            path.update(offer=book, stop=stop)
            if entry*qty > rule.BUDGET or not 0 < stop < book["bid_paise"]:
                return dict(path, state="INVALID_STOP_OR_BUDGET")
            path.update(state="TRACKING_BIDS", entry=entry)
            continue
        if book["bid_paise"] <= stop or m == limit:
            sale = book["bid_paise"]-tick
            if sale <= 0:
                return dict(path, state="EXIT_UNPRICED", last=m)
            fees = simulation.charges(s.symbol, {"brokerage": 20}, entry, sale, qty, now)
            return dict(path, state="SIMULATED_BOOKS", last=m, exit_bid=book, exit=sale, fees=fees,
                        net=(sale-entry)*qty-fees, reason="STOP" if book["bid_paise"] <= stop else "TIME")
    return path


def values(row):
    return tuple(row[k] for k in ("open", "high", "low", "close", "volume"))


async def candle_path(source, term, signal, confirmation, through):
    """Reproduce the research outcome on final, timely bars only. No OHLC fill assertion."""
    m = signal["minute"]
    e = dict(strategy="S4", decision_ms=signal["decision_ms"], tick_paise=term["tick_paise"],
             lot_size=term["lot_size"], premium_paise=confirmation["close"],
             structural_stop_paise=signal["floor_paise"])
    bars = {m-1: values(confirmation)}
    if through < m+2:
        return dict(state="PENDING_ENTRY")
    for end in range(m+2, min(m+HOLD+2, through)+1):
        try:
            bars[end-1] = values(await source.premium(term, end))
        except MissingEvidence as exc:
            return dict(state="ENTRY_UNPRICED" if end == m+2 else "PATH_GAP",
                        missing_end=end, reason=str(exc))
        result = outcome(e, source.s, bars, horizon=HOLD)
        if result["state"] != "PATH_GAP":
            return result
    return dict(state="PENDING_EXIT")


async def scan(report, source):
    s, master = source.s, source.master
    end = report["last_sealed_minute"]
    spot = await source.spot(min(end, rule.STOP-1))
    recovered = sorted(m for m, r in spot.items() if r.get("source") == "candles_1m/"+LIVE_SOURCE)
    report["spot"] = dict(observed=len(spot), expected=max(0, min(end, rule.STOP-1)-rule.START),
                          warehouse_recovered=len(recovered), warehouse_minutes=recovered,
                          range_observed=sum(m <= rule.RANGE_END for m in spot))
    reasons = Counter()
    report["reasons"] = reasons
    opportunities = []
    report["rejections"] = opportunities
    chosen = None
    for m in range(FIRST, FIRST+report["expected"]):
        try:
            setup = rule.pattern(s, m, spot)
        except MissingEvidence as exc:
            reasons[str(exc)] += 1
            continue
        report["observed"] += 1
        if not setup or setup["rule"] != rule.REJECT:
            reasons["NO_REJECTION"] += 1
            report["complete"] += 1
            continue
        if chosen:
            reasons["ALREADY_SELECTED"] += 1
            report["complete"] += 1
            continue
        item = dict(minute=m, side=setup["side"])
        opportunities.append(item)
        book = None
        try:
            term = rule.select(s, m, setup, master["terms"], master["known_ms"])
            item["contract_key"] = term["contract_key"]
            premium = await source.premium(term, m)
            book = await source.book(term, m) if premium["close"] > premium["open"] else None
            floor = rule.confirm(s, m, term, premium, book)
        except MissingEvidence as exc:
            item["reason"] = str(exc)
            reasons[str(exc)] += 1
            # A genuinely wide book is a veto. Missing bid/ask fields are a data gap.
            known_book = (str(exc) == "UNUSABLE_BOOK" and book is not None
                          and expiry._positive(*(book.get(k) for k in
                              ("ask_paise", "bid_paise", "ask_qty", "bid_qty")))
                          and book["ask_paise"] >= book["bid_paise"]
                          and not (book["ask_paise"] % term["tick_paise"]
                                   or book["bid_paise"] % term["tick_paise"])
                          and s.at(m)+GRACE_MS-1000 <= stamp(book["quote_ms"])
                          <= stamp(book["received_ms"]) <= s.at(m)+GRACE_MS)
            report["complete"] += int(str(exc) in VETO or known_book)
            continue
        item["reason"] = "REJECTION_OBSERVED"
        reasons[item["reason"]] += 1
        report["complete"] += 1
        report["signal"] = dict(**setup, minute=m, decision_ms=s.at(m)+GRACE_MS,
                                contract_key=term["contract_key"], strike_paise=term["strike_paise"],
                                lot=term["lot_size"], floor_paise=floor, book=book,
                                spot_received_ms=spot[m]["received_ms"],
                                spot_source=spot[m].get("source", market_inputs.SOURCE),
                                spot_revision=spot[m].get("revision"),
                                premium_received_ms=premium["received_ms"],
                                premium_paise=premium["close"], earlier_gap=report["complete"] < m-FIRST+1)
        chosen = term, premium
    if chosen:
        term, premium = chosen
        report["quote_path"] = await quote_path(source, term, report["signal"], end)
        report["bar_comparator"] = await candle_path(source, term, report["signal"], premium, end)
        report["status"] = "OBSERVED_AFTER_GAP" if report["signal"]["earlier_gap"] else "OBSERVED"
    elif report["expected"] > report["complete"]:
        report["status"] = "INCOMPLETE_COVERAGE"
    elif report["expected"] == report["total_cuts"]:
        report["status"] = "NO_ELIGIBLE_REJECTION" if opportunities else "NO_SETUP"
    elif report["expected"]:
        report["status"] = "SCANNING"
    else:
        report["status"] = "RANGE_FORMING" if len(spot) == report["spot"]["expected"] else "RANGE_GAP"
    return report


async def checkpoint(db, s, now):
    report = context(s, now)
    try:
        require(datetime.fromtimestamp(now/1000, IST).date().isoformat() == s.day, "WRONG_SESSION_DATE")
        require(is_trading_day(s.day) and s.regular, "NOT_REGULAR_SESSION")
        require(report["flags"]["market_inputs"] and report["flags"]["quote_window"], "INPUTS_DISABLED")
        master = await db[market.BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"}, max_time_ms=1500)
        require(master, "NO_MASTER")
        report["expiry"] = master["expiry"]
        require(master["expiry"] == s.day, "NOT_EXPIRY_DAY")
        require(master["symbol"] == s.symbol and master["session"] == s.day
                and s.at(0) <= stamp(master["known_ms"]) <= min(now, s.at(rule.START)), "INVALID_MASTER")
        expiry._master(s, dict(terms=master["terms"], master_ms=master["known_ms"], universe_complete=True), now)
        report["terms"] = len(master["terms"])
        source = Receipts(db, s, master)
        if report["phase"] == "PREFLIGHT":
            report["probe"] = await source.probe(report["last_sealed_minute"])
            return dict(report, status="MASTER_READY")
        return await scan(report, source)
    except MissingEvidence as exc:
        return dict(report, status=str(exc))


async def run(s, now):
    db = AsyncIOMotorClient(os.environ["MONGO_URL"], retryWrites=False,
                            serverSelectionTimeoutMS=2000, socketTimeoutMS=2500)
    try:
        return await asyncio.wait_for(checkpoint(db[os.environ["DB_NAME"]], s, now), timeout=12)
    finally:
        db.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--session", required=True)
    p.add_argument("--symbol", choices=sorted(config.STUDIES), required=True)
    args = p.parse_args()
    s = Session(args.symbol, args.session)
    now = time.time_ns()//1_000_000
    try:
        report = asyncio.run(run(s, now))
        print(json.dumps(report, allow_nan=False, separators=(",", ":")))
    except (PyMongoError, TimeoutError, OSError, KeyError, ValueError, TypeError, ArithmeticError,
            IndexError, AttributeError) as exc:
        print(json.dumps(dict(context(s, now), status="CHECK_FAILED", error=type(exc).__name__)))
        raise SystemExit(2)


if __name__ == "__main__":
    main()
