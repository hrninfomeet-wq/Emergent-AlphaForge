"""Read-only S5 sensitivity study, independent of the live ASTRA journals.

Run from the repository with PYTHONPATH=backend and DB_NAME set for the local
MongoDB mirror. --supplement accepts SYMBOL-YYYY-MM-DD.json files keyed by
dated contract with raw Upstox minute arrays. No provider calls, DB writes,
orders, account access or reconstructed receipts in the production journal.

The historical lane assumes timely availability of revised candles. It uses
the previous regular spot closing candle and 09:16 option closes as proxies
for the published previous close and the 09:17 discovery snapshot. Available
strikes can be sparse. The signed outputs are a separate one-lot experiment,
not the portfolio simulator. The recorded lane never uses these assumptions.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from pymongo import MongoClient

from app.dte import compute_dte
from app.instruments import canonical_instrument_key, contract_identity_key
from app.nse_calendar import trading_days_in_range
from app.option_engine import simulation
from app.option_engine.config import (
    COLLECTION, DISCOVERY, END, GRACE_MS, IST, MAX_PER_SIDE, MINUTE, OPEN,
    REFERENCE, SHARED_JOURNAL, SIDES, STUDIES, Session,
)
from app.option_engine.evidence import option_bar
from app.option_engine.observer import identity
from app.option_engine.policy import DEFAULTS
from app.option_engine.strategies.s5 import advance
from app.option_engine.terms import MissingEvidence, paise, require
from app.option_engine.tick_levels import book_for
from app.session_spec import SPOT, session_spec

TICK = 5  # paise, assumed in the absence of a dated tick file
EXIT = 910
MODE = "historical_bar_proxy"
POLICY = dict(strategy="S5", tick_paise=TICK, structure=0)
COSTS = dict(brokerage=20)


def shortlist(s, terms, closes):
    """09:16 traded closing prices only. Same rank and per-side cap as terms.freeze."""
    low, high = s.study.discovery_band
    chosen = []
    for side in SIDES:
        eligible = []
        for key, value in closes.items():
            if terms[key]["side"] == side and low <= value <= high:
                eligible.append(dict(terms[key], discovery_paise=value))
        require(eligible, f"NO_DISCOVERY_{side}")
        eligible.sort(key=lambda t: (abs(t["discovery_paise"] - s.study.midpoint),
                                      t["strike"], t["instrument_key"]))
        chosen.extend(eligible[:MAX_PER_SIDE])
    return chosen


def terms_for(s, rows):
    expiry = min((r["expiry_date"] for r in rows if r["expiry_date"] >= s.day), default=None)
    require(expiry, "MISSING_EXPIRY")
    dte = compute_dte(s.day, [expiry])
    require(dte is not None and dte >= 0, "INVALID_DTE")
    terms, legs = {}, {}
    for r in rows:
        if r["expiry_date"] != expiry:
            continue
        original = r["instrument_key"]
        token = canonical_instrument_key(original)
        key = r.get("contract_key", contract_identity_key(token, expiry))
        require(original == token or contract_identity_key(original) == key, "WRONG_TOKEN_EXPIRY")
        strike, side = r["strike"], r["side"]
        require(key == token + "|" + expiry and token.startswith(s.study.segment + "|")
                and token.split("|")[-1].isdigit() and side in SIDES and paise(strike)
                and r["underlying"] == s.symbol and r["underlying_key"] == s.index_key
                and type(r["lot_size"]) is int and r["lot_size"] > 0, "INVALID_TERM")
        term = dict(instrument_key=token, contract_key=key, expiry=expiry, dte=dte,
                    side=side, strike=strike, lot_size=r["lot_size"])
        require(terms.setdefault(key, term) == term and legs.setdefault((strike, side), key) == key,
                "AMBIGUOUS_TERM")
    return terms


def supplement(s, terms, folder):
    source = folder / f"{s.symbol}-{s.day}.json" if folder else None
    result = {}
    if not source or not source.is_file():
        return result
    content = json.loads(source.read_text(encoding="utf-8-sig"))
    for key, rows in content.items():
        require(key in terms, "UNKNOWN_EXTERNAL_TERM")
        term = terms[key]
        for row in rows:
            require(len(row) == 7, "BAD_EXTERNAL_ROW")
            t = datetime.fromisoformat(row[0])
            require(t.tzinfo and t.astimezone(IST).date().isoformat() == s.day
                    and not t.second and not t.microsecond, "BAD_EXTERNAL_TIME")
            ts = int(t.timestamp()) * 1000
            require((key, ts) not in result, "DUPLICATE_EXTERNAL_MINUTE")
            result[key, ts] = dict(contract_key=key, instrument_key=term["instrument_key"],
                                   expiry_date=term["expiry"], underlying=s.symbol, side=term["side"],
                                   strike=term["strike"], ts=ts, bar_end_ts=ts + MINUTE,
                                   open=row[1], high=row[2], low=row[3], close=row[4], volume=row[5])
    return result


class Minutes:
    def __init__(self, db, s, terms, extra):
        self.db, self.s, self.terms, self.extra = db, s, terms, extra
        self.matched, self.added, self.conflicts = set(), set(), set()
        self.off_grid = set()

    def load(self, keys, first, last):
        s = self.s
        keys = set(keys)
        expiry = self.terms[next(iter(keys))]["expiry"]
        suffix = date.fromisoformat(expiry).strftime("%d-%m-%Y")
        tokens = [self.terms[k]["instrument_key"] for k in keys]
        query = {"instrument_key": {"$in": tokens + [f"{x}|{suffix}" for x in tokens]},
                 "expiry_date": self.terms[next(iter(keys))]["expiry"], "underlying": s.symbol,
                 "ts": {"$gte": s.at(first), "$lte": s.at(last)}}
        # The contract_key index is partial. Use the ordinary instrument_key + ts index
        # and recheck all dated contract fields using the live option_bar validator.
        raw = {}
        for row in self.db.options_1m.find(query, {"_id": 0}).hint([("instrument_key", 1), ("ts", 1)]):
            token = row["instrument_key"]
            ident = contract_identity_key(token, expiry)
            require(row.get("contract_key", ident) == ident, "CONTRACT_IDENTITY_MISMATCH")
            row.update(instrument_key=canonical_instrument_key(token), contract_key=ident)
            k = (ident, row["ts"])
            require(k[0] in keys and k not in raw, "DUPLICATE_OR_WRONG_TERM")
            raw[k] = row
        for k, row in self.extra.items():
            if k[0] not in keys or not s.at(first) <= k[1] <= s.at(last):
                continue
            if k in raw:
                if any(raw[k].get(f) != row[f] for f in ("open", "high", "low", "close", "volume")):
                    self.conflicts.add(k)
                    del raw[k]
                else:
                    self.matched.add(k)
            else:
                self.added.add(k)
                raw[k] = row
        out = defaultdict(dict)
        for (key, ts), row in raw.items():
            require((ts - s.at(0)) % MINUTE == 0, "MISALIGNED_MINUTE")
            # Deliberate, in-memory publication assumption for the bar proxy only.
            proxy = dict(row, last_retrieved_at=ts + MINUTE + GRACE_MS, source_endpoint=MODE)
            try:
                bar = option_bar(s, self.terms[key], proxy, ts, ts + MINUTE + GRACE_MS)
            except MissingEvidence:
                continue
            prices = tuple(paise(row[k]) for k in ("open", "high", "low", "close"))
            minute = (ts - s.at(0)) // MINUTE
            if any(not p or p % TICK for p in prices):
                self.off_grid.add((key, ts))
                # Dropping one candidate can change the opening pair.
                if minute in (DISCOVERY-1, REFERENCE-1):
                    raise MissingEvidence("OFF_GRID_OPENING")
                continue
            out[key][minute] = (bar, prices)
        return out


def reference(s, minute, spots, data, keys):
    """Project the preceding candle into the unchanged ASTRA S5 reducer."""
    i = minute - 1
    now = s.at(minute) + GRACE_MS
    packet = dict(minute=minute, decision_ms=now, source=MODE)
    if not paise(spots.get(i)):
        return dict(packet, error="MISSING_SPOT")
    if any(i not in data.get(k, {}) for k in keys):
        return dict(packet, error="MISSING_TRADED_OPTION")
    return dict(packet, spot=dict(ts=s.at(i), close=spots[i], available_ms=now),
                bars=[data[k][i][0] for k in keys])


def price(s, minute, path, lot, ticks, *, high_first=False, horizon=None, failure_reference=None):
    """Wait one extra minute after the close. No fills at the preceding trigger.

    Conservative bar convention. The first complete following open is used for
    entry, low checks the previous stop, and a high-earned trail applies on the
    following bar. A touched stop exits at the next bar open. A data gap leaves
    the leg unpriced. No bar is inspected beyond the 15:10 exit open.
    The optional research failure rule is a new close decision. A bar starting
    at k arrives at k+1 plus grace and can only be sold at the k+2 full open.
    """
    first = minute + 1
    last = EXIT if horizon is None else min(first+horizon, EXIT)
    if first not in path or first >= last:
        return dict(state="ENTRY_UNPRICED", entry_minute=first)
    slip = ticks * TICK
    buy = path[first][0] + slip
    floor = simulation.stop(POLICY, buy)
    peak, reason = buy, None
    pending = None
    for m in range(first, last + 1):
        if m not in path:
            return dict(state="EXIT_PATH_GAP", entry_minute=first, missing_minute=m)
        opening, high, low, close = path[m]
        if pending == m and not reason:
            reason = "BREAKOUT_FAILED"
        if reason or m == last:
            sale = opening - slip
            if sale <= 0:
                return dict(state="EXIT_UNPRICED", entry_minute=first, missing_minute=m)
            fees = simulation.charges(s.symbol, COSTS, buy, sale, lot, s.at(m))
            gross = (sale - buy) * lot
            return dict(state="PRICED", entry_minute=first, exit_minute=m, entry_paise=buy,
                        exit_paise=sale, gross_paise=gross, fees_paise=fees, net_paise=gross-fees,
                        reason=reason or "TIME_EXIT")
        if low <= floor:
            reason = "STOP"
        else:
            peak = max(peak, high)
            floor = simulation.peak_trail("S5", buy, peak, 0, TICK, floor)
            if (low if high_first else close) <= floor:
                reason = "TRAIL_LOW" if high_first else "TRAIL_CLOSE"
            elif (failure_reference is not None and pending is None and floor < buy
                  and 2*close < 3*failure_reference and m+2 < last):
                pending = m+2
    raise AssertionError("Missing time exit")


def fixed_stress(s, result, lot):
    """One additional tick per side without moving the baseline stop or exit clock."""
    if result["state"] != "PRICED":
        return dict(result)
    buy, sale = result["entry_paise"] + TICK, result["exit_paise"] - TICK
    if sale <= 0:
        return dict(state="EXIT_UNPRICED")
    gross = (sale - buy) * lot
    fees = simulation.charges(s.symbol, COSTS, buy, sale, lot, s.at(result["exit_minute"]))
    return dict(result, entry_paise=buy, exit_paise=sale, gross_paise=gross,
                fees_paise=fees, net_paise=gross-fees)


def cooled(days):
    """Sensitivity to a single open index leg and 15-minute post-exit cooldown."""
    for day in days:
        ready = OPEN
        kept = []
        for r in day["signals"]:
            if r["minute"] < ready:
                continue
            kept.append(r)
            execution = r["base_cost"]
            if execution["state"] == "PRICED":
                ready = execution["exit_minute"] + DEFAULTS["cooldown_min"]
            elif execution["state"] == "EXIT_PATH_GAP":
                ready = EXIT
        yield dict(day, signals=kept)


def recorded_gate(db, s, e, lot):
    """Bound the three-second entry window from both completed journals.

    This measures matching offers only. No fill or realized return is implied.
    """
    minute = (e["decision_ms"] - s.at(0)) // MINUTE
    times = [e["decision_ms"]]
    for local in (False, True):
        doc = db[SHARED_JOURNAL].find_one({"_id": identity(s, local=local)},
                                         {"steps.result.minute": 1, "steps.result.decision_ms": 1}) or {}
        hits = [row["result"]["decision_ms"] for row in doc.get("steps", [])
                if row["result"]["minute"] == minute]
        if len(hits) != 1:
            return dict(state="NO_JOINT_MINUTE")
        times.extend(hits)
    cutoff = max(times)
    token = e["instrument_key"]
    term = dict(POLICY, instrument_key=token, contract_key=e["evidence"]["contract_key"],
                side=e["side"], expiry=e["expiry"], strike=e["strike"])
    rows = db.ticks.find({"instrument_key": token, "source": "upstox_ws_v3",
                          "received_ts": {"$gte": cutoff-2000, "$lte": cutoff+3000},
                          "ingest_ts": {"$lte": cutoff+3000}}).hint([("instrument_key", 1), ("ts", 1)])
    books = []
    for row in rows:
        q = book_for(term, row)
        if q:
            books.append(q)
    books.sort(key=lambda q: (q["received_ms"], q["quote_ms"]))
    initial = [q for q in books if q["received_ms"] <= cutoff]
    if (not initial or not simulation.quote(initial[-1], term, cutoff, DEFAULTS)
            or min(initial[-1]["bid_qty"], initial[-1]["ask_qty"]) < lot):
        return dict(state="NO_INITIAL_BOOK", asof=cutoff)
    ask = initial[-1]["ask_paise"]
    future = [q["ask_paise"] for q in books if q["quote_ms"] >= cutoff + DEFAULTS["delay_ms"]
              and q["ask_qty"] >= lot and simulation.quote(q, term, q["received_ms"], DEFAULTS)]
    limit = ask + (DEFAULTS["slippage_ticks"] + 2) * TICK
    state = ("NO_NEXT_BOOK" if not future else "OFFER_OBSERVED" if min(future)+TICK <= limit
             else "NO_OFFER_IN_LIMIT")
    return dict(state=state, asof=cutoff, initial_ask=ask, limit=limit, samples=len(future),
                lowest_later_ask=min(future, default=None))


def actual(db, s):
    journal = db[COLLECTION].find_one({"_id": s.key})
    if not journal:
        return None
    state = None
    signals = []
    for row in journal["steps"]:
        state, events = advance(s, state, row["packet"])
        require(events == row["events"], "JOURNAL_DIVERGENCE")
        for e in events:
            if e["kind"] == "signal":
                pin = state["pins"][e["side"]]
                signals.append(dict(id=e["id"], key=pin["contract_key"], premium=e["premium"],
                                    offer=recorded_gate(db, s, e, pin["lot_size"])))
    return dict(steps=len(journal["steps"]), signals=signals,
                pins={side: t["contract_key"] for side, t in state["pins"].items()})


def run_day(db, s, prior, listings, extra_dir):
    out = dict(symbol=s.symbol, day=s.day, signals=[], gaps=0, recorded=actual(db, s))
    data = None
    try:
        terms = terms_for(s, listings)
        front = next(iter(terms.values()))
        out.update(expiry=front["expiry"], dte=front["dte"], mode=MODE)
        close_ts = Session(s.symbol, prior).at(session_spec(prior, SPOT).close_min - 1)
        previous = db.candles_1m.find_one({"instrument": s.symbol, "ts": close_ts})
        spot = {r["ts"]: r for r in db.candles_1m.find(
            {"instrument": s.symbol, "ts": {"$gte": s.at(OPEN), "$lt": s.at(END)}})}
        require(previous and paise(previous.get("close")) and s.at(OPEN) in spot
                and paise(spot[s.at(OPEN)].get("open")), "MISSING_SPOT_GAP")
        prices = {m: spot.get(s.at(m), {}).get("close") for m in range(OPEN, END)}
        ctx = dict(index_key=s.index_key, open=spot[s.at(OPEN)]["open"], prior_close=previous["close"],
                   ts=s.at(OPEN), received_ms=s.at(OPEN+1))
        data = Minutes(db, s, terms, supplement(s, terms, extra_dir))
        start = DISCOVERY-1
        strip = data.load(terms, start, start)
        discovery = {k: rows[start][0]["close_paise"] for k, rows in strip.items()}
        out.update(discovery_bars=len(discovery), listed_terms=len(terms))
        selected = shortlist(s, terms, discovery)
        keys = [r["contract_key"] for r in selected]
        out["selected"] = len(keys)
        opening = data.load(keys, REFERENCE-1, REFERENCE-1)
        packet = reference(s, REFERENCE, prices, opening, keys)
        packet.update(context=ctx, universe=dict(contracts=selected, expiry=front["expiry"], dte=front["dte"]))
        state, events = advance(s, None, packet)
        if state["done"]:
            out["state"] = events[0]["reason"]
            return out
        pins = {side: t["contract_key"] for side, t in state["pins"].items()}
        out["pins"] = pins
        quotes = data.load(pins.values(), REFERENCE, EXIT)
        for minute in range(REFERENCE+1, END):
            packet = reference(s, minute, prices, quotes, pins.values())
            out["gaps"] += int("error" in packet)
            state, events = advance(s, state, packet)
            trades = [e for e in events if e["kind"] == "signal"]
            for e in trades:
                term = terms[pins[e["side"]]]
                path = {m: ohlc for m, (_, ohlc) in quotes[term["contract_key"]].items()}
                row = dict(id=e["id"], side=e["side"], strike=e["strike"], key=term["contract_key"],
                           minute=minute, base=e["base"], premium=e["premium"], lot=term["lot_size"])
                for scenario, ticks in (("base_cost", 1), ("dynamic_stress", 2), ("high_first", 1)):
                    row[scenario] = (price(s, minute, path, term["lot_size"], ticks,
                                           high_first=scenario == "high_first")
                                     if len(trades) == 1 else dict(state="SIDE_CONFLICT"))
                row["stress"] = fixed_stress(s, row["base_cost"], term["lot_size"])
                row["ten_minute"] = (price(s, minute, path, term["lot_size"], 1, horizon=10)
                                     if len(trades) == 1 else dict(state="SIDE_CONFLICT"))
                row["ten_minute_stress"] = fixed_stress(s, row["ten_minute"], term["lot_size"])
                out["signals"].append(row)
            if state["done"]:
                break
        out["state"] = "SIGNAL" if out["signals"] else "OBSERVED_GAPS" if out["gaps"] else "NO_CROSSING"
    except MissingEvidence as exc:
        out["state"] = str(exc)
    finally:
        if data:
            out["external"] = dict(added=len(data.added), matched=len(data.matched), conflicts=len(data.conflicts))
            out["off_grid_seen"] = len(data.off_grid)
    return out


def summarize(days):
    trades = [r for d in days for r in d["signals"]]
    totals = dict(sessions=len(days), pinned=sum("pins" in d for d in days),
                  complete=sum("pins" in d and not d["gaps"] for d in days),
                  reasons=dict(Counter(d["state"] for d in days)), triggers=len(trades))
    for name in ("base_cost", "stress", "dynamic_stress", "high_first", "ten_minute", "ten_minute_stress"):
        priced = [r[name] for r in trades if r[name]["state"] == "PRICED"]
        pnls = [x["net_paise"] for x in priced]
        total = peak = drawdown = 0
        for x in pnls:
            total += x
            peak = max(peak, total)
            drawdown = max(drawdown, peak-total)
        totals[name] = dict(priced=len(priced), wins=sum(x > 0 for x in pnls),
                            unpriced=dict(Counter(r[name]["state"] for r in trades if r[name]["state"] != "PRICED")),
                            gross=sum(x["gross_paise"] for x in priced)/100, fees=sum(x["fees_paise"] for x in priced)/100,
                            net=total/100, best=max(pnls, default=0)/100, worst=min(pnls, default=0)/100,
                            drawdown_by_signal_order=drawdown/100)
    return totals


def write(path, result):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False)+"\n", encoding="utf-8")
    temp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2026-09-01")
    parser.add_argument("--end", default="2026-12-24")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--supplement", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    first = date.fromisoformat(args.start)
    last = date.fromisoformat(args.end)
    require(first <= last, "INVALID_DATES")
    days = trading_days_in_range((first-timedelta(days=15)).isoformat(), args.end)
    require(days and days[0] < args.start, "MISSING_PRIOR_CALENDAR")
    with MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=2500,
                     retryWrites=False, socketTimeoutMS=15000) as client:
        db = client[os.environ["DB_NAME"]]
        for sym in STUDIES:
            listing = list(db.option_contracts.find({"underlying": sym, "expiry_date": {
                "$gte": args.start, "$lte": (last+timedelta(days=21)).isoformat()}}))
            require(listing, "NO_DATED_LISTINGS")
            if args.supplement:
                for path in args.supplement.glob(f"{sym}-*.terms.json"):
                    expiry = path.name[len(sym)+1:-len(".terms.json")]
                    for row in json.loads(path.read_text(encoding="utf-8-sig")):
                        require(row["expiry_date"] == expiry and row["underlying"] == sym, "WRONG_LISTING")
                        row.setdefault("underlying_key", Session(sym, expiry).index_key)
                        listing.append(row)
            results = []
            for prior, day in zip(days, days[1:]):
                if day < args.start:
                    continue
                s = Session(sym, day)
                if not s.regular:
                    continue
                row = run_day(db, s, prior, listing, args.supplement)
                write(args.output / f"{sym}-{day}.json", row)
                results.append(row)
            groups = {"all": results, "before_december": [r for r in results if r["day"] < "2026-12-01"],
                      "december": [r for r in results if r["day"] >= "2026-12-01"],
                      "cooled": list(cooled(results)),
                      "no_pair_gaps": [r for r in results if "pins" in r and not r["gaps"]]}
            for dte in sorted({r["dte"] for r in results if "dte" in r}):
                groups[f"DTE{dte}"] = [r for r in results if r.get("dte") == dte]
            report = {k: summarize(rows) for k, rows in groups.items()}
            write(args.output / f"{sym}-summary.json",
                  dict(mode=MODE, start=args.start, end=args.end, supplement=bool(args.supplement),
                       assumptions=dict(tick_paise=TICK, lots=1, brokerage_per_order_inr=COSTS["brokerage"],
                                        discovery="09:16 closing proxy", prior="last prior spot minute close",
                                        entry="first full minute open after decision", exit="next open after stop or 15:10",
                                        base_ticks_each_side=1, stress_ticks_each_side=2,
                                        stress="same exit clock", dynamic_stress="recompute stop and trail",
                                        units="session prices and fees in paise, summaries in INR"), groups=report))
            print(sym, report["all"], flush=True)


if __name__ == "__main__":
    main()
