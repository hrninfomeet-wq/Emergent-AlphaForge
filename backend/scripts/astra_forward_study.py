"""Closed-minute option research. Historical inputs sampled as available at bar end.
No broker calls, votes, Greek estimates, reconstructed quotes or inferred volume.
"""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache
import json
from pathlib import Path

from pymongo import MongoClient

from app.nse_calendar import trading_days_in_range
from app.option_engine import simulation
from app.option_engine.config import Session, MINUTE, OPEN
from app.option_engine.strategies import forward_trials as trials
from app.option_engine.terms import paise, require
from scripts.astra_history_directional import extra, timestamp
from scripts.astra_history_s5 import terms_for

EXIT = 910


def execute(s, minute, path, lot, tick, stop, target, delay=0):
    """Minute keys are end times. Decision m+10s. First full open m+1 is key m+2."""
    first = minute + 1 + delay
    if first + 1 not in path:
        return dict(state="ENTRY_GAP")
    buy = path[first + 1]["open"] + tick
    if not stop < buy < target:
        return dict(state="OUTSIDE_PLAN")
    reason = None
    for i in range(first, EXIT + 1):
        if i + 1 not in path:
            return dict(state="PATH_GAP")
        b = path[i + 1]
        if reason or i == EXIT:
            sale = b["open"] - tick
            if sale <= tick:
                return dict(state="EXIT_GAP")
            row = dict(state="PRICED", first=first, last=i, buy=buy, sale=sale, exit_reason=reason or "TIME")
            for slip, field in ((0, "net"), (tick, "stress")):
                entry, exit_price = buy + slip, sale - slip
                cost = simulation.charges(s.symbol, {"brokerage": 20}, entry, exit_price, lot, s.at(i))
                row[field] = (exit_price - entry) * lot - cost
            return row
        if b["low"] <= stop:
            reason = "STOP"
        elif b["high"] >= target:
            reason = "TARGET"
    raise AssertionError("no exit")


def spot_series(db, s):
    q = dict(instrument=s.symbol, ts={"$gte": s.at(OPEN), "$lt": s.at(870)})
    bars = {}
    for row in db.candles_1m.find(q, {"ts": 1, "open": 1, "high": 1, "low": 1, "close": 1}):
        m, rem = divmod(row["ts"] - s.at(0), MINUTE)
        require(not rem and m + 1 not in bars, "INVALID_INDEX_TIME")
        o, h, low, c = (paise(row[k]) for k in ("open", "high", "low", "close"))
        if 0 < low <= min(o, c) <= max(o, c) <= h:
            bars[m + 1] = dict(open=o, high=h, low=low, close=c, volume=0)
    return bars


def option_series(db, root, s, t):
    token, expiry = t["instrument_key"], t["expiry"]
    aliases = [token, token + "|" + date.fromisoformat(expiry).strftime("%d-%m-%Y")]
    query = dict(
        underlying=s.symbol,
        expiry_date=expiry,
        strike=t["strike"],
        side=t["side"],
        instrument_key={"$in": aliases},
        ts={"$gte": s.at(OPEN), "$lte": s.at(EXIT)},
    )
    raw = {}

    def add(ts, values):
        start, rem = divmod(ts - s.at(0), MINUTE)
        require(not rem and 0 <= start < 1440, "OPTION_TIME")
        if raw.setdefault(start + 1, values) != values:
            raw[start + 1] = None

    fields = ("open", "high", "low", "close", "volume")
    projection = dict.fromkeys((*fields, "ts", "contract_key", "bar_end_ts"), 1)
    for row in db.options_1m.find(query, projection):
        require(
            row.get("contract_key", t["contract_key"]) == t["contract_key"]
            and row.get("bar_end_ts", row["ts"] + MINUTE) == row["ts"] + MINUTE,
            "INVALID_CONTRACT",
        )
        add(row["ts"], tuple(row.get(k) for k in fields))
    for data in extra(root, s.symbol, s.day, True):
        for bar in data.get(t["contract_key"], []):
            add(timestamp(bar[0]), tuple(bar[1:6]))
    bars = {}
    for m, row in raw.items():
        if not row or not row[4] or row[4] <= 0:
            continue
        o, h, low, c = map(paise, row[:4])
        if 0 < low <= min(o, c) <= max(o, c) <= h and all(p % t["tick_paise"] == 0 for p in (o, h, low, c)):
            bars[m] = dict(open=o, high=h, low=low, close=c, volume=int(row[4]))
    return bars


def replay(db, root, s, expiry):
    spot = spot_series(db, s)
    docs = db.option_contracts.find(dict(underlying=s.symbol, expiry_date=expiry))
    terms = [
        dict(t, symbol=s.symbol, strike_paise=paise(t["strike"]), tick_paise=5)
        for t in terms_for(s, list(docs)).values()
    ]
    grouped = defaultdict(list)
    for t in terms:
        grouped[t["strike_paise"]].append(t)

    @lru_cache(maxsize=None)
    def pair_data(atm):
        return {t["contract_key"]: option_series(db, root, s, t) for t in grouped[atm]}

    rows, used, gaps = [], set(), Counter()
    for m in range(575, 871):
        if m not in spot:
            gaps["spot"] += 1
            break
        pending = [hit for hit in trials.triggers(m, spot, s.symbol) if hit[0] not in used]
        if not pending:
            continue
        atm = trials.nearest(terms, spot[m]["close"])
        opts = pair_data(atm) if atm is not None else {}
        if len(opts) != 2 or any(any(i not in b for i in range(m - 4, m + 1)) for b in opts.values()):
            for name, *_ in pending:
                gaps[name] += 1
            continue
        scoped = {k: {i: b[i] for i in range(m - 4, m + 1)} for k, b in opts.items()}
        for signal in trials.signals(m, spot, terms, scoped):
            name, key = signal["rule_id"], signal["contract_key"]
            (t,) = [term for term in grouped[atm] if term["contract_key"] == key]
            if name in used:
                continue
            used.add(name)
            args = (s, m, opts[key], t["lot_size"], t["tick_paise"], signal["stop"], signal["target"])
            rows.append(
                dict(
                    symbol=s.symbol,
                    day=s.day,
                    minute=m,
                    rising=s.symbol in trials._RISING[name],
                    lot=t["lot_size"],
                    earlier_gaps=gaps[name],
                    **signal,
                    **execute(*args),
                    delayed=execute(*args, delay=1)
                )
            )
    return dict(symbol=s.symbol, day=s.day, gaps=dict(gaps), rows=rows, spot_minutes=len(spot))


def metrics(rows):
    priced = [r for r in rows if r["state"] == "PRICED"]
    days = Counter()
    for r in priced:
        days[r["day"]] += r["net"]
    net = sum(days.values())
    late = [r["delayed"]["net"] for r in priced if r["delayed"]["state"] == "PRICED"]
    return dict(
        n=len(priced),
        attempts=len(rows),
        wins=sum(r["net"] > 0 for r in priced),
        net=net,
        stress=sum(r["stress"] for r in priced),
        late=sum(late),
        n_late=len(late),
        ex_best=net - max([0, *days.values()]),
        gaps=sum(bool(r["earlier_gaps"]) for r in priced),
    )


def run(start, end, root):
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, serverSelectionTimeoutMS=4000) as client:
        db = client.alphaforge
        tasks = []
        for sym in ("NIFTY", "SENSEX"):
            exp = sorted(db.option_contracts.distinct("expiry_date", dict(underlying=sym)))
            for day in trading_days_in_range(start, end):
                s = Session(sym, day)
                if s.regular:
                    tasks.append((db, root, s, next(x for x in exp if x >= day)))
        with ThreadPoolExecutor(max_workers=3) as pool:
            return list(pool.map(lambda t: replay(*t), tasks))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start")
    parser.add_argument("end")
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    require(not args.output.exists(), "CHOOSE_NEW_OUTPUT")
    data = run(args.start, args.end, args.history)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(data, f, allow_nan=False)
    for rule in trials.RULES:
        for sym in rule["symbols"]:
            print(
                rule["id"],
                sym,
                metrics(
                    [r for d in data if d["symbol"] == sym for r in d["rows"] if r["rule_id"] == rule["id"]]
                ),
            )


if __name__ == "__main__":
    main()
