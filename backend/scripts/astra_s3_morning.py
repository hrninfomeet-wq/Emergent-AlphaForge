"""Backtest the frozen S3 morning hypotheses using existing, dated evidence only.

Usage from the repository root (with backend on PYTHONPATH):
python -m scripts.astra_s3_morning DATED_STUDY OUTPUT
"""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path

from pymongo import MongoClient

from app.option_engine import expiry_data
from app.option_engine.config import Session, OPEN, GRACE_MS
from app.option_engine.strategies import s3_morning as rule
from app.option_engine.terms import MissingEvidence, require
from scripts import astra_history_expiry as market, astra_history_price as pricing

SPLIT = "2026-09-01"


def bar(s, minute, key, row):
    o, high, low, close = row[:4]
    volume = row[4] if len(row) == 5 else None
    if type(volume) is float and volume.is_integer():
        volume = int(volume)
    return dict(key=key, end_ms=s.at(minute), received_ms=s.at(minute), final=True, open=o,
                high=high, low=low, close=close, volume=volume)


def archives(db, s, m, term, floor):
    result = {}
    for source, ticks in market.archived(db, s, m, {term["instrument_key"]}):
        book = expiry_data._books([dict(term, expiry=s.day)], ticks).get(term["contract_key"])
        try:
            rule.gate(term, floor, book, s.at(m) + GRACE_MS)
            result[source] = "BOOK_OBSERVED"
        except MissingEvidence as exc:
            result[source] = str(exc)
    return result


def delayed(event, s, path):
    """Move only the pricing clock by a minute. Preserve the requested leg and signal floor."""
    m = event["minute"]
    if m not in path:
        return dict(state="WAIT_GAP")
    # The pricing helper verifies the preceding full bar against this checksum.
    # It never uses that bar to change the signal, quantity or structural stop.
    request = dict(event, decision_ms=s.at(m + 1) + GRACE_MS, premium_paise=path[m][3])
    return pricing.outcome(request, s, path, rule.HORIZON)


def replay(db, base, s):
    spot = {i: bar(s, i, s.index_key, r) for i, r in market.rows(db, s, s.symbol, base).items()
            if i <= rule.LAST}
    folder = base / "evaluation"   # morning-only subset from the prior discovery check
    terms = list(market.ladder(db, s, folder).values())
    counts, events, paths = Counter(), {}, {}
    for m in range(rule.FIRST, rule.LAST+1, 5):
        try:
            setup = rule.pattern(s, m, [spot[i] for i in range(m-29, m+1) if i in spot])
        except MissingEvidence as exc:
            counts["spot/" + str(exc)] += 1
            continue
        if setup is None:
            counts["NO_PATTERN"] += 1
            continue
        name = setup["variant"]
        if name in events:
            counts[name + "/ALREADY_TRIGGERED"] += 1
            continue
        try:
            t = rule.contract(s, m, setup, terms, s.at(OPEN))
            key = t["contract_key"]
            event = dict(setup, **t, strategy="S3", symbol=s.symbol, expiry=s.day, day=s.day,
                         minute=m, strike=t["strike_paise"] / 100, decision_ms=s.at(m)+GRACE_MS)
            if key not in paths:
                paths[key] = pricing.series(db, folder, event, s)
            path = paths[key]
            bars = [bar(s, i+1, key, path[i]) for i in range(m-5, m) if i in path]
            stop = rule.premium(s, m, t, bars)
        except MissingEvidence as exc:
            counts[name + "/" + str(exc)] += 1
            continue
        event.update(structural_stop_paise=stop, premium_paise=path[m-1][3])
        checked = archives(db, s, m, t, stop)
        events[name] = dict(**event, **pricing.outcome(event, s, path, rule.HORIZON),
                            delayed=delayed(event, s, path), books=checked)
        counts[name + "/SETUP"] += 1
    require(sum(counts.values()) == (rule.LAST - rule.FIRST)//5 + 1, "CHECKPOINT_MISMATCH")
    return dict(symbol=s.symbol, day=s.day, counts=counts, events=events)


def result(signals):
    report = pricing.summary(signals)
    if report["priced"]:
        report["net_ex_best"] = report["net"] - report["best"]
        report["stress_ex_best"] = report["net_stress"] - max(r["net_stress"] for r in signals
                                                              if r["state"] == "PRICED")
    else:
        report.update(net_ex_best=None, stress_ex_best=None)
    return report


def summarize(days):
    groups = {}
    for name in rule.VARIANTS:
        for symbol in ("NIFTY", "SENSEX", "both"):
            for period in ("all", "earlier", "later"):
                sample = [d for d in days if symbol in ("both", d["symbol"])
                          and period in ("all", "earlier" if d["day"] < SPLIT else "later")]
                rows = [d["events"][name] for d in sample if name in d["events"]]
                counters = sum((Counter(d["counts"]) for d in sample), Counter())
                measures = {k[len(name)+1:]: v for k, v in counters.items() if k.startswith(name + "/")}
                missing = sum(v for k, v in counters.items() if k.startswith("spot/"))
                matched = [e for e in rows if e["state"] == e["delayed"]["state"] == "PRICED"]
                books = {k: Counter(e["books"][k] for e in rows) for k in ("ticks", "tick_archive")}
                groups[f"{name}/{symbol}/{period}"] = dict(
                    dates=len(sample), checks=sum(counters.values()), incomplete_spot=missing,
                    patterns=measures, **result(rows), delayed=result([e["delayed"] for e in rows]),
                    paired=dict(n=len(matched), base=sum(e["net"] for e in matched),
                                delayed=sum(e["delayed"]["net"] for e in matched)), books=books)
    return dict(units="paise", split=SPLIT, groups=groups, assumptions=[
        "Dated listed ladder as of open and 5 paise option tick. Historical clocks assumed at bar close.",
        "Candle setups only. Each arm independent. Archived decision quotes audited separately.",
        "One lot, following complete minute open, dated costs and one adverse tick each side.",
        "Stress changes friction at fixed exits. Delay independently moves entry one minute later.",
        "No fit or holdout claim. Unpriced attempts do not contribute to net P&L."])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    dates = [(r["symbol"], r["day"]) for r in json.loads((args.base / "expiry/summary.json").read_text())]
    require(len(set(dates)) == len(dates) and all(date.fromisoformat(d).isoformat() == d for _, d in dates),
            "INVALID_EXPIRIES")
    days = []
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, serverSelectionTimeoutMS=3000) as client:
        for sym, day in sorted(dates, key=lambda r: (r[1], r[0])):
            days.append(replay(client.alphaforge, args.base, Session(sym, day)))
            if len(days) % 20 == 0:
                market.write(args.output / "days.json", days)
                print(len(days), "sessions", flush=True)
    market.write(args.output / "days.json", days)
    report = summarize(days)
    market.write(args.output / "summary.json", report)
    for name, group in report["groups"].items():
        print(name, group["dates"], group["signals"], group["priced"], group["wins"],
              group["net"], group["net_stress"], group.get("net_ex_best"), group["delayed"]["net"])


if __name__ == "__main__":
    main()
