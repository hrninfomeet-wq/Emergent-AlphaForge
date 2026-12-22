"""Rebuild the frozen opening study from local candles. No broker or database writes."""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "docs/signal-lab"
sys.path.insert(0, str(ROOT / "backend"))

from app.instruments import UNDERLYING_META, contract_identity_key
from app.nse_calendar import trading_days_in_range
from app.opening_study import (MINUTE, SYMBOLS, VERSION, decision, opening_ms, positive,
                               preceding_session, valid_bar)
from app.premium_chart import cost, tick
from app.session_spec import session_spec
from app.strategies.plugins.dte_opening_shock_breakout import DTEOpeningShockBreakout

START, END = "2024-11-25", "2026-12-17"
DAYS = [d for d in trading_days_in_range(START, END)
        if session_spec(d).open_min == 555 and session_spec(d).expected_candles == 375]
ARMS = ("confirmed", "follow", "fade", "shock")
FIELDS = dict.fromkeys(("ts", "open", "high", "low", "close", "bar_status",
                        "repair_pending_ms", "bar_end_ms"), 1)
FIELDS["_id"] = 0
SHOCK = DTEOpeningShockBreakout()


def partition(day):
    if day < "2026-01-01":
        return "development"
    return "validation" if day < "2026-06-01" else "final"


def terms(db, symbol, expiry, strike, side):
    query = dict(underlying=symbol, expiry_date=expiry, strike=strike, side=side)
    keys = set()
    for r in db.option_contracts.find(query, {"instrument_key": 1, "lot_size": 1}):
        key = r["instrument_key"]
        if not identity_ok(key, symbol, expiry):
            return None
        keys.add((contract_identity_key(key, expiry), r.get("lot_size")))
    if len(keys) != 1:
        return None
    identity, lot = keys.pop()
    if type(lot) is not int or lot < 1:
        return None
    return query, identity, lot


def identity_ok(key, symbol, expiry):
    parts = str(key).split("|")
    prefix = "NSE_FO" if symbol == "NIFTY" else "BSE_FO"
    return (len(parts) in (2, 3) and parts[0] == prefix and parts[1].isdigit()
            and (len(parts) == 2 or contract_identity_key(key, parts[2]) == contract_identity_key(key, expiry)))


def price(symbol, day, bars, lot, slip, delay=0):
    # 0 = signal minute. 1 = full minute of latency. 2 = entry at open.
    if len(bars) < 13 + delay or None in bars[2+delay:13+delay]:
        return None
    buy = tick(bars[2+delay]["open"] * (1+slip), True)
    sell = tick(bars[12+delay]["open"] * (1-slip))
    fees = cost(symbol, buy, sell, lot, day)
    return dict(buy=buy, sell=sell, fees=fees, net=round((sell-buy)*lot-fees, 2))


def simulate(db, row):
    symbol, day, expiry = row["symbol"], row["day"], row["expiry"]
    contract = terms(db, symbol, expiry, row["strike"], row["side"])
    if not contract:
        return dict(row, state="missing_contract")
    query, key, lot = contract
    result = dict(row, lot=lot, contract=key)
    start = opening_ms(day) + row["minute"]*MINUTE
    raw = db.options_1m.find(dict(query, ts={"$gte": start, "$lt": start+14*MINUTE}),
                            dict(FIELDS, volume=1, instrument_key=1, contract_key=1, bar_end_ts=1))
    slots = defaultdict(list)
    for bar in raw:
        slots[bar["ts"]].append(bar)
    bars = []
    for i in range(14):
        stamp = start+i*MINUTE
        choices = slots[stamp]
        r = choices[0] if len(choices) == 1 else None
        ok = (valid_bar(r, stamp) and positive(r.get("volume")) and r["volume"] >= lot
              and r.get("bar_end_ts", stamp+MINUTE) == stamp+MINUTE
              and identity_ok(r.get("instrument_key"), symbol, expiry)
              and contract_identity_key(r["instrument_key"], expiry) == key
              and r.get("contract_key") in (None, key))
        bars.append(r if ok else None)
    if not bars[0]:
        return dict(result, state="missing_signal_minute")
    base = price(symbol, day, bars, lot, .004)
    if not base:
        return dict(result, state="unresolved")
    stress = price(symbol, day, bars, lot, .008)
    delayed = price(symbol, day, bars, lot, .004, 1)
    return dict(result, state="closed", **base, stress=stress["net"],
                delayed=delayed["net"] if delayed else None)


def shock_signal(day, symbol, bars, previous):
    # Native plugin trigger. Keep its previous-minute-close convention and
    # compare entries at equal holding time, not its normal spot stops/targets.
    prior = preceding_session(day)
    expected = opening_ms(prior) + 374 * MINUTE
    if not valid_bar(previous, expected):
        return "missing_prior_minute", None
    start = opening_ms(day)
    rows = [dict(previous, ist_time="15:29", session_date=prior)]
    for i, bar in enumerate(bars[:334]):
        if not valid_bar(bar, start+i*MINUTE):
            break
        rows.append(dict(bar, session_date=day, ist_time=f"{(555+i)//60:02d}:{(555+i)%60:02d}"))
    frame = pd.DataFrame(rows)
    params = SHOCK.default_params()
    ctx = SHOCK.session_precompute(frame, params)
    info = ctx["_dte_opening_shock_breakout"].get(day) or {}
    i = info.get("first_cross_i")
    if i is None:
        return ("no_break" if len(rows) == 335 else "incomplete_spot"), None
    signal = SHOCK.evaluate(frame.iloc[i], frame.iloc[i-1], params, dict(ctx, i=i))
    if signal.direction not in ("CE", "PE"):
        return "no_break", None
    step = UNDERLYING_META[symbol]["strike_step"]
    strike = int(rows[i]["close"]/step + .5)*step
    return "trigger", dict(minute=i-1, strike=strike, side=signal.direction)


def collect(db, daily):
    ledger, decisions = [], {}
    counters = {s: {"opening": Counter(), "shock": Counter()} for s in SYMBOLS}
    for day in DAYS:
        start = opening_ms(day)
        series = {s: list(db.candles_1m.find(
            dict(instrument=s, ts={"$gte": start, "$lt": start+334*MINUTE}), FIELDS
        ).sort("ts", 1)) for s in SYMBOLS}
        decisions[day] = {}
        for s in SYMBOLS:
            front = db.option_contracts.find_one(
                dict(underlying=s, expiry_date={"$gte": day}), {"expiry_date": 1},
                sort=[("expiry_date", 1)])
            expiry = front["expiry_date"] if front else None
            obs = decision(day, s, series, daily[s], expiry)
            decisions[day][s] = obs
            counters[s]["opening"][obs["reason"]] += 1
            if obs["dte"] is None:
                counters[s]["shock"]["missing_expiry"] += 1
                continue
            common = dict(day=day, symbol=s, expiry=expiry, dte=obs["dte"])
            if obs["gap_side"]:
                sides = {"follow": obs["gap_side"], "fade": "PE" if obs["gap_side"] == "CE" else "CE"}
                for name, side in sides.items():
                    trade = simulate(db, dict(common, strategy=name, minute=4, strike=obs["strike"], side=side))
                    ledger.append(trade)
                    if obs["side"] == side:
                        ledger.append(dict(trade, strategy="confirmed", regime=obs["regime"]))
                        obs["result"] = {k: trade.get(k) for k in ("state", "buy", "sell", "fees", "lot", "net")}
            last = opening_ms(preceding_session(day)) + 374*MINUTE
            prior = db.candles_1m.find_one(dict(instrument=s, ts=last), FIELDS)
            reason, setup = shock_signal(day, s, series[s], prior)
            counters[s]["shock"][reason] += 1
            if setup:
                ledger.append(simulate(db, dict(common, strategy="shock", **setup)))
    return ledger, decisions, counters


def summarize(rows):
    closed = sorted((r for r in rows if r["state"] == "closed"),
                    key=lambda r: (r["day"], r["minute"], r["symbol"]))
    balance = peak = dd = 0
    daily = defaultdict(int)
    for r in closed:
        amount = round(100*r["net"])
        balance += amount
        peak = max(peak, balance)
        dd = max(dd, peak-balance)
        daily[r["day"]] += amount
    assert sum(daily.values()) == balance
    delayed = [r["delayed"] for r in closed if r["delayed"] is not None]
    return dict(attempts=len(rows), closed=len(closed), unresolved=len(rows)-len(closed),
                states=dict(Counter(r["state"] for r in rows)), wins=sum(r["net"] > 0 for r in closed),
                net=balance/100, drawdown=dd/100, ex_best=(balance-max(daily.values(), default=0))/100,
                stress=sum(round(100*r["stress"]) for r in closed)/100,
                delayed=sum(round(100*x) for x in delayed)/100 if len(delayed) == len(closed) else None)


def bounds(rows):
    # Circular five-session blocks sampled on the full calendar including zeros.
    days = [d for d in DAYS if partition(d) == "final"]
    net = defaultdict(int)
    for r in rows:
        if r["state"] == "closed":
            net[r["day"]] += round(100*r["net"])
    by_date = np.array([net[d] for d in days])
    rng = np.random.default_rng(181226)
    starts = rng.integers(len(days), size=(5000, (len(days)+4)//5, 1))
    indices = ((starts+np.arange(5)) % len(days)).reshape(5000, -1)[:, :len(days)]
    return np.round(np.quantile(by_date[indices].sum(axis=1)/100, [.025, .975]), 2).tolist()


def assessment(rows):
    groups = {p: [r for r in rows if partition(r["day"]) == p]
              for p in ("development", "validation", "final")}
    stats = {p: summarize(group) for p, group in groups.items()}
    final = stats["final"]
    interval = bounds(groups["final"]) if final["closed"] else [None, None]
    issues = []
    if final["closed"] < 30:
        issues.append("fewer than 30 closes")
    if final["unresolved"] or final["delayed"] is None:
        issues.append("incomplete pricing")
    if stats["validation"]["net"] <= 0:
        issues.append("validation not positive")
    if min(final["net"], final["stress"], final["delayed"] or 0, final["ex_best"]) <= 0:
        issues.append("final or stress test not positive")
    if (interval[0] or 0) <= 0:
        issues.append("uncertain lower bound")
    return dict(**stats, interval=interval, issues=issues)


def report(ledger):
    stats = {}
    for symbol in (*SYMBOLS, "both"):
        for arm in ARMS:
            group = [r for r in ledger if r["strategy"] == arm and symbol in ("both", r["symbol"])]
            stats[f"{symbol}/{arm}/all"] = assessment(group)
            if symbol != "both":
                for n in range(4):
                    rows = [r for r in group if min(3, r["dte"]) == n]
                    stats[f"{symbol}/{arm}/{n}"] = assessment(rows)
        for regime in ("continuation", "rejection"):
            rows = [r for r in ledger if r.get("regime") == regime and symbol in ("both", r["symbol"])]
            stats[f"{symbol}/{regime}/all"] = assessment(rows)
    return stats


def main():
    daily = {s: {} for s in SYMBOLS}
    with (DATA/"reference.csv").open(encoding="utf8") as f:
        for row in csv.DictReader(f):
            for s in SYMBOLS:
                daily[s][row["day"]] = dict(close=float(row[s]))
    assert all(preceding_session(day) in daily[s] for day in DAYS for s in SYMBOLS)
    with MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3000) as client:
        ledger, archive, coverage = collect(client.alphaforge, daily)
    columns = ("day symbol strategy minute regime side strike expiry lot dte contract "
               "state buy sell fees net stress delayed").split()
    with (DATA/"trades.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(ledger)
    evidence = dict(version=VERSION, first=DAYS[0], last=DAYS[-1],
                    counts=Counter(map(partition, DAYS)), coverage=coverage, stats=report(ledger))
    (DATA/"results.json").write_text(json.dumps(evidence, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print(evidence["counts"], coverage)
    for name in ARMS:
        print(name, evidence["stats"][f"both/{name}/all"])
    # The packaged read-only archive carries per-session results separately
    # from the prospective quote reconstruction used on later dates.
    dest = ROOT/"backend/app/opening_study_data.json"
    dest.write_text(json.dumps(dict(evidence, archive=archive), separators=(",", ":"),
                               allow_nan=False)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
