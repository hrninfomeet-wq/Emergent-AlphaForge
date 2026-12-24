"""Score two pre-specified S4 alternatives with real bars and explicitly simulated books."""

import argparse
from collections import Counter
import json
from pathlib import Path

from pymongo import MongoClient

from app.option_engine import expiry_data
from app.option_engine.config import Session, GRACE_MS, OPEN
from app.option_engine.strategies import s4_range as rule
from app.option_engine.terms import MissingEvidence
from scripts import astra_history_expiry as data
from scripts import astra_history_price as price

SPLIT = "2026-09-01"


def bar(s, m, key, prices, volume=None):
    o, high, low, close = prices
    # Mongo stores provider quantities as doubles. Match the live parser's whole-unit check.
    if isinstance(volume, float) and volume.is_integer():
        volume = int(volume)
    return dict(key=key, end_ms=s.at(m), received_ms=s.at(m), final=True,
                open=o, high=high, low=low, close=close, volume=volume)


def check_archive(db, s, minute, t):
    result = {}
    for source, ticks in data.archived(db, s, minute, {t["instrument_key"]}):
        book = expiry_data._books([dict(t, expiry=s.day)], ticks).get(t["contract_key"])
        try:
            rule.expiry._book(t, book, s.at(minute)+GRACE_MS)
            result[source] = "OBSERVED"
        except MissingEvidence as exc:
            result[source] = str(exc)
    return result


def run_day(db, root, s):
    prices = None
    terms = list(data.ladder(db, s, root).values())
    spot = {m: bar(s, m, s.index_key, p) for m, p in data.rows(db, s, s.symbol, root).items()
            if rule.START < m < rule.STOP}
    rows, seen, counts = [], set(), Counter()
    for m in range(rule.RANGE_END+2, rule.STOP):
        try:
            setup = rule.pattern(s, m, spot)
            if not setup:
                counts["NO_BREAK"] += 1
                continue
            label = setup["rule"]
            counts[label] += 1
            t = rule.select(s, m, setup, terms, s.at(OPEN))
        except MissingEvidence as exc:
            counts[str(exc)] += 1
            continue
        if prices is None:
            prices = data.option_rows(db, s, {t["contract_key"]:t for t in terms}, root)
        key = t["contract_key"]
        r = prices.get(m, {}).get(key)
        if not r:
            counts[label + "/MISSING_PREMIUM"] += 1
            continue
        option = bar(s, m, key, r[:4], r[4])
        tick, qty, c = t["tick_paise"], t["lot_size"], r[3]
        for width in (1, 2):
            if (label, width) in seen:
                continue
            # A hypothetical synchronous book. Real archived clocks are tested independently.
            book = dict(contract_key=key, bid_paise=c-width*tick, ask_paise=c+width*tick,
                        bid_qty=qty, ask_qty=qty, received_ms=s.at(m)+GRACE_MS, quote_ms=s.at(m)+GRACE_MS)
            try:
                floor = rule.confirm(s, m, t, option, book)
            except MissingEvidence as exc:
                counts[f"{label}/{width}/{exc}"] += 1
                continue
            seen.add((label, width))
            e = dict(**t, strategy="S4", symbol=s.symbol, day=s.day, expiry=s.day, variant=label,
                     strike=t["strike_paise"]/100, decision_ms=s.at(m)+GRACE_MS, minute=m, model_ticks=width,
                     premium_paise=c, structural_stop_paise=floor)
            path = price.series(db, root, e, s)
            rows.append(dict(**e, **price.outcome(e, s, path), ten_minute=price.outcome(e, s, path, 10),
                             archive=check_archive(db, s, m, t)))
    return dict(symbol=s.symbol, day=s.day, counters=dict(counts), events=rows)


def summarize(events):
    b = price.summary(events)
    net = [e["net"] for e in events if "net" in e]
    capped = price.summary([e["ten_minute"] for e in events])
    capped["without_best"] = capped["net"]-capped["best"] if capped["priced"] else None
    paired = [e for e in events if "net" in e and "net" in e["ten_minute"]]
    b.update(ten_minute=capped, paired=len(paired),
             paired_delta=sum(e["ten_minute"]["net"]-e["net"] for e in paired),
             without_best=sum(net)-max(net) if net else None,
             quote_checks={src: dict(Counter(e["archive"][src] for e in events))
                           for src in ("ticks", "tick_archive")})
    return b


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    file = args.out / "range-days.json"
    days = json.loads(file.read_text()) if args.resume and file.exists() else {}
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, serverSelectionTimeoutMS=3000) as client:
        baseline = json.loads((args.inputs/"expiry/summary.json").read_text())
        for i, item in enumerate(baseline, 1):
            s = Session(item["symbol"], item["day"])
            if s.key not in days:
                days[s.key] = run_day(client.alphaforge, args.inputs, s)
            if i % 20 == 0:
                data.write(file, days)
                print(i, flush=True)
    data.write(file, days)
    assert len(days) == len(baseline)
    events = [e for day in days.values() for e in day["events"]]
    totals = {}
    for label in (rule.CONTINUE, rule.REJECT):
        for width in (1, 2):
            for sym in ("NIFTY", "SENSEX", "ALL"):
                group = [e for e in events if e["variant"] == label and e["model_ticks"] == width
                         and sym in (e["symbol"], "ALL")]
                for period, subset in (("all", group), ("early", [e for e in group if e["day"]<SPLIT]),
                                       ("later", [e for e in group if e["day"]>=SPLIT])):
                    totals[f"{label}-{width}-{sym}-{period}"] = summarize(subset)
    data.write(args.out/"range-results.json", dict(dates=len(days), units="paise", groups=totals))
    print(len(days), "dates", len(events), "across both book models")


if __name__ == "__main__":
    main()
