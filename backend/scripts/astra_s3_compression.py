"""Single frozen, expiry-only paired premium compression test. Read-only local data."""
import argparse
from collections import Counter
import json
from pathlib import Path

from pymongo import MongoClient

from app.option_engine import expiry_data
from app.option_engine.config import Session, OPEN, GRACE_MS
from app.option_engine.strategies import s3_compression as rule
from app.option_engine.terms import MissingEvidence, require
from scripts import astra_history_expiry as market, astra_history_price as pricing
from scripts.astra_s3_morning import SPLIT, bar, result


def archive(db, s, m, pair, candidate):
    terms = [dict(t, expiry=s.day) for t in pair.values()]
    status = {}
    for name, ticks in market.archived(db, s, m, {t["instrument_key"] for t in terms}):
        try:
            rule.gate(pair, expiry_data._books(terms, ticks), candidate, s.at(m) + GRACE_MS)
            status[name] = "PAIR_OBSERVED"
        except MissingEvidence as exc:
            status[name] = str(exc)
    return status


def score(s, event, path):
    base = pricing.outcome(event, s, path, rule.HORIZON)
    m = event["minute"]
    late = dict(state="WAIT_GAP")
    if m in path:
        # Preserve the original floor and candidate. Only advance the reference
        # checksum read by the pricing helper and its simulated execution clock.
        wait = dict(event, decision_ms=s.at(m+1)+GRACE_MS, premium_paise=path[m][3])
        late = pricing.outcome(wait, s, path, rule.HORIZON)
    return dict(event, **base, delayed=late)


def replay(db, base, s):
    spot = {i: bar(s, i, s.index_key, r) for i, r in market.rows(db, s, s.symbol, base).items()
            if i <= rule.LAST}
    folder = base / "evaluation"
    terms = list(market.ladder(db, s, folder).values())
    counts, paths, event = Counter(), {}, None
    for m in range(rule.FIRST, rule.LAST+1, 5):
        if event:
            counts["AFTER_FIRST_SETUP"] += 1
            continue
        rows = [spot[i] for i in range(m-15, m+1) if i in spot]
        try:
            require(len(rows) == 16, "MISSING_SPOT")
            side = rule.direction(s, m, rows[1:])
            if not side:
                counts["NO_SPOT_BREAK"] += 1
                continue
            pair = rule.pin(s, m, rows[0], terms, s.at(OPEN))
            series = {}
            for t in pair.values():
                key = t["contract_key"]
                if key not in paths:
                    meta = dict(t, expiry=s.day, strike=t["strike_paise"]/100)
                    paths[key] = pricing.series(db, folder, meta, s)
                path = paths[key]
                series[key] = [bar(s, i+1, key, path[i]) for i in range(m-15, m) if i in path]
            candidate = rule.compression(s, m, side, pair, series)
        except MissingEvidence as exc:
            counts[str(exc)] += 1
            continue
        counts[candidate["reason"]] += 1
        if candidate["reason"] == "SETUP":
            t = pair[side]
            path = paths[t["contract_key"]]
            e = dict(t, strategy="S3", symbol=s.symbol, day=s.day, expiry=s.day, minute=m,
                     strike=t["strike_paise"]/100, decision_ms=s.at(m)+GRACE_MS,
                     structural_stop_paise=candidate["floor_paise"], premium_paise=path[m-1][3],
                     pair_keys=[v["contract_key"] for v in pair.values()],
                     books=archive(db, s, m, pair, candidate))
            event = score(s, e, path)
    require(sum(counts.values()) == (rule.LAST-rule.FIRST)//5+1, "CHECKPOINT_MISMATCH")
    return dict(symbol=s.symbol, day=s.day, counts=counts, event=event)


def summarize(days):
    groups = {}
    for symbol in ("NIFTY", "SENSEX", "both"):
        for period in ("all", "earlier", "later"):
            sample = [d for d in days if symbol in ("both", d["symbol"])
                      and period in ("all", "earlier" if d["day"] < SPLIT else "later")]
            rows = [d["event"] for d in sample if d["event"]]
            counts = sum((Counter(d["counts"]) for d in sample), Counter())
            matched = [e for e in rows if e["state"] == e["delayed"]["state"] == "PRICED"]
            books = {k: Counter(e["books"][k] for e in rows) for k in ("ticks", "tick_archive")}
            groups[f"{symbol}/{period}"] = dict(
                dates=len(sample), slots=sum(counts.values()), counts=counts, **result(rows),
                delayed=result([e["delayed"] for e in rows]),
                paired=dict(n=len(matched), base=sum(e["net"] for e in matched),
                            delayed=sum(e["delayed"]["net"] for e in matched)), books=books)
    return dict(units="paise", split=SPLIT, groups=groups, assumptions=[
        "Dated ladder assumed available at open, 5 paise tick. Traded candle times assumed at close.",
        "First paired setup per session. Both actual decision books audited separately. No fill claim.",
        "One lot, 10-minute cap, one adverse tick per side and dated fees.",
        "Two ticks at fixed exits. Additional one-minute entry delay scored separately."])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    dates = [(r["symbol"], r["day"]) for r in json.loads((args.base / "expiry/summary.json").read_text())]
    require(len(set(dates)) == len(dates) > 0, "INVALID_EXPIRIES")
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
