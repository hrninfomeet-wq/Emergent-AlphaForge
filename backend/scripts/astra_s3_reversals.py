"""Offline DTE0 failed-breakout and wick-sweep replay. No writes to MongoDB.

Pass the previous history root, the unchanged compression days.json and a new
output directory. Prices and P&L in paise. Checkpoints contain no raw candle tape.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
from statistics import mean, median

import numpy as np
from pymongo import MongoClient

from app.option_engine import market_regime
from app.option_engine.config import GRACE_MS, MINUTE, OPEN, Session
from app.option_engine.strategies import s3_compression as base, s3_reversals as rule
from app.option_engine.terms import MissingEvidence, require, stamp
from scripts import astra_history_expiry as market, astra_history_price as price
from scripts import astra_s3_compression as pricing
from scripts.astra_s3_morning import SPLIT, bar
from scripts.astra_s3_regime import recorded

CUTS = range(base.FIRST, base.LAST+1, 5)
VETOES = {"NO_OPPOSITE_WEAKNESS", "NO_PREMIUM_STRENGTH"}
LEDGER_SHA = "c81818652a44629f44c5b438cbeb64360c0eadb5c3994f103e6fd3a913e28430"


def timed_match(db, s, m, spot, width=16):
    """Require all original index bars, including the earlier strike anchor."""
    require(16 <= width <= 2 * market_regime.WINDOW, "INVALID_RECEIPT_WINDOW")
    docs = list(db.candles_1m.find(dict(instrument=s.symbol,
        ts={"$gte":s.at(m-width), "$lt":s.at(m)})))
    first_end = m - width + market_regime.WINDOW
    rows = recorded(s, docs, first_end)
    rows.extend(r for r in recorded(s, docs, m) if r["end_ms"] > s.at(first_end))
    expected = {s.at(i) for i in range(m-width+1, m+1)}
    if len(rows) != width or {row["end_ms"] for row in rows} != expected:
        return "MISSING_CLOCK"
    for row in rows:
        if not row["end_ms"] <= row["received_ms"] <= row["end_ms"] + GRACE_MS:
            return "MISSING_CLOCK"
        minute = (row["end_ms"] - s.at(0)) // MINUTE
        if tuple(row[k] for k in ("open","high","low","close")) != spot.get(minute):
            return "DIFFERENT_VERSION"
    return "INDEX_VERIFIED"


def first_candidate(db, root, s, m, setup, anchor, terms, paths, model=rule):
    """No post-decision values are passed to the signal rules."""
    pair = base.pin(s, m, anchor, terms, s.at(OPEN))
    series = {}
    for term in pair.values():
        key = term["contract_key"]
        if key not in paths:
            meta = dict(term, expiry=s.day, strike=term["strike_paise"]/100)
            paths[key] = price.series(db, root, meta, s)
        path = paths[key]
        series[key] = [bar(s, i+1, key, path[i]) for i in range(m-15, m) if i in path]
    return pair, model.confirm(s, m, setup, pair, series)


def warehouse_clocks(db, s, m, keys):
    """Necessary clock coverage of the warehouse fallback, never proof of a fill."""
    required = {(key, s.at(i)) for key in keys for i in range(m-15, m)}
    # Match the warehouse's partial (contract_key, ts) index instead of scanning the tape.
    query = dict(contract_key={"$in": keys, "$exists": True, "$type": "string"},
                 ts={"$gte": s.at(m-15), "$lt": s.at(m)})
    rows = db.options_1m.find(query, {"contract_key": 1, "ts": 1, "last_retrieved_at": 1})
    timely = set()
    for row in rows:
        end = row["ts"] + MINUTE
        if end <= stamp(row.get("last_retrieved_at")) <= end + GRACE_MS:
            timely.add((row["contract_key"], row["ts"]))
    return len(required & timely)


def price_event(db, s, m, spot, pair, candidate, paths, width=16):
    t = pair[candidate["side"]]
    path = paths[t["contract_key"]]
    keys = [v["contract_key"] for v in pair.values()]
    event = dict(t, family=candidate["family"], strategy="S3", symbol=s.symbol, day=s.day,
                 expiry=s.day, minute=m, strike=t["strike_paise"]/100, decision_ms=s.at(m)+GRACE_MS,
                 level_paise=candidate["level_paise"], activity=candidate["context"]["activity"],
                 structural_stop_paise=candidate["floor_paise"], premium_paise=path[m-1][3],
                 pair_keys=keys, warehouse_timely=warehouse_clocks(db, s, m, keys),
                 index_versions=timed_match(db, s, m, spot, width),
                 books=pricing.archive(db, s, m, pair, candidate))
    return pricing.score(s, event, path)


def replay(db, history, s, model=rule, original=None):
    require(s.regular, "IRREGULAR_SESSION")
    if original is None:
        spot = market.rows(db, s, s.symbol, history)
        candles = {i: bar(s, i, s.index_key, row) for i, row in spot.items()}
    else:
        candles = original(db, s)
        spot = {i: tuple(row[k] for k in ("open","high","low","close")) for i,row in candles.items()}
    root = history / "evaluation"
    terms = list(market.ladder(db, s, root).values())
    paths = {}
    arms = {k:dict(event=None, counts=Counter(), gaps=Counter(), patterns=[])
            for k in model.FAMILIES}
    for m in CUTS:
        try:
            window = [candles[i] for i in range(m-model.LOOKBACK+1, m+1) if i in candles]
            setup = model.pattern(s, m, window, s.at(m)+GRACE_MS)
        except MissingEvidence as exc:
            for arm in arms.values():
                if not arm["event"]:
                    arm["gaps"]["SPOT_"+str(exc)] += 1
            continue
        if not setup:
            continue
        arm = arms[setup["family"]]
        # Independent spot diagnostic only. Index candles are keyed by end minute.
        move = None
        if m+2 in spot and m+12 in spot:
            sign = 1 if setup["side"] == "CE" else -1
            move = sign*10000*(spot[m+12][0]/spot[m+2][0]-1)
        arm["patterns"].append(move)
        if arm["event"]:
            continue
        try:
            require(m-15 in spot, "MISSING_ANCHOR")
            anchor = candles[m-15]
            pair, candidate = first_candidate(db, root, s, m, setup, anchor, terms, paths, model)
        except MissingEvidence as exc:
            reason = str(exc)
            arm["counts" if reason in VETOES else "gaps"][reason] += 1
            continue
        # An unpriced path or bad archive book still consumes this arm's first setup.
        arm["event"] = price_event(db, s, m, spot, pair, candidate, paths, max(16, model.LOOKBACK))
        arm["counts"]["SETUP"] += 1
    return dict(symbol=s.symbol, day=s.day, arms=arms)


def comparable(arm):
    """Only a completely observed no-setup earns zero. Incomplete sessions are unknown."""
    e = arm["event"]
    if arm["gaps"] or (e and e["state"] != "PRICED"):
        return None
    return e["net"] if e else 0


def compression_arm(baseline, d):
    ref = baseline[d["day"], d["symbol"]]
    return dict(event=ref["event"], gaps=ref["counts"].get("MISSING_BARS", 0))


def common_panel(days, baseline, model=rule):
    """All candidates and the baseline must have known outcomes on the same dates."""
    names = (*model.FAMILIES, "compression")
    totals = {k: dict(trades=0, net=0) for k in names}
    count = 0
    for d in days:
        arms = dict(d["arms"], compression=compression_arm(baseline, d))
        values = {k: comparable(arms[k]) for k in names}
        if None in values.values():
            continue
        count += 1
        for k in names:
            totals[k]["trades"] += int(bool(arms[k]["event"]))
            totals[k]["net"] += values[k]
    return dict(sessions=count, results=totals)


def comparison(days, name, baseline, draws=10000):
    """Matched expiry P&L. Reuse paired weeks for cash and predecessor comparisons."""
    weeks = defaultdict(lambda: [0,0,0])
    entered = [0,0]
    for d in days:
        a, b = d["arms"][name], compression_arm(baseline, d)
        left, right = comparable(a), comparable(b)
        if left is None or right is None:
            continue
        row = weeks[date.fromisoformat(d["day"]).isocalendar()[:2]]
        row[0] += 1
        row[1] += left
        row[2] += right
        entered[0] += int(bool(a["event"]))
        entered[1] += int(bool(b["event"]))
    if not weeks:
        return dict(sessions=0)
    blocks = np.array([weeks[k] for k in sorted(weeks)], dtype=np.int64)
    n, candidate, control = map(int, blocks.sum(axis=0))
    result = dict(sessions=n, weeks=len(weeks), trades=entered[0], baseline_trades=entered[1],
                  net=candidate, baseline_net=control, difference=candidate-control)
    if draws:
        rng = np.random.default_rng(20261225)
        samples = blocks[rng.integers(len(blocks), size=(draws, len(blocks)))].sum(axis=1)
        def interval(x):
            # Four planned contrasts. Bonferroni adjustment of a 5% family error target.
            return np.quantile(x/samples[:,0], [0.00625,0.99375]).round(2).tolist()
        result.update(vs_cash=interval(samples[:,1]), vs_compression=interval(samples[:,1]-samples[:,2]))
    return result


def spot_summary(values):
    observed = [x for x in values if x is not None]
    return dict(patterns=len(values), observed=len(observed), positive=sum(v>0 for v in observed),
                mean_bp=mean(observed) if observed else None, median_bp=median(observed) if observed else None)


def score_rows(days, name):
    arms = [d["arms"][name] for d in days]
    events = [a["event"] for a in arms if a["event"]]
    priced = [e for e in events if e["state"] == "PRICED"]
    complete = [a["event"] for a in arms if a["event"] and comparable(a) is not None]
    delayed = [e for e in priced if e["delayed"]["state"] == "PRICED"]
    monthly = Counter()
    total = high = dd = 0
    for e in priced:
        total += e["net"]
        high = max(high, total)
        dd = max(dd, high-total)
        monthly[e["day"][:7]] += e["net"]
    digest = "\n".join(f"{e['day']},{e['symbol']},{e['minute']},{e['contract_key']}" for e in events)
    return dict(**price.summary(events), sessions=len(days), drawdown=dd,
                gross=sum(e["net"]+e["fees"]+2*e["tick_paise"]*e["lot_size"] for e in priced),
                net_ex_best=total-max((e["net"] for e in priced), default=0),
                best_month=monthly.most_common(1), net_ex_best_month=total-max(monthly.values(),default=0),
                reasons=dict(Counter(e["reason"] for e in priced)),
                signal_sha256=hashlib.sha256(digest.encode()).hexdigest(),
                gap_sessions=sum(bool(a["gaps"]) for a in arms),
                gaps=dict(sum((Counter(a["gaps"]) for a in arms),Counter())),
                clean=price.summary(complete), delayed_n=len(delayed),
                delayed_base=sum(e["net"] for e in delayed),
                delayed_net=sum(e["delayed"]["net"] for e in delayed),
                archived_pairs=sum("PAIR_OBSERVED" in e["books"].values() for e in events),
                warehouse_complete=sum(e["warehouse_timely"] == 30 for e in events),
                index_versions=dict(Counter(e["index_versions"] for e in events)),
                spot_all=spot_summary([v for a in arms for v in a["patterns"]]),
                spot_first=spot_summary([a["patterns"][0] for a in arms if a["patterns"]]))


def report(days, baseline, model=rule):
    samples = defaultdict(list)
    for d in days:
        when, symbol = date.fromisoformat(d["day"]), d["symbol"]
        period = "earlier" if d["day"] < SPLIT else "later"
        for key in ("all", period, symbol, symbol+"/"+period, f"{when.year}-Q{(when.month-1)//3+1}"):
            samples[key].append(d)
        if not d["day"].startswith("2026-10"):
            samples["no_october"].append(d)
            samples[period+"/no_october"].append(d)
    groups = {}
    for name in model.FAMILIES:
        groups[name] = {k:dict(score_rows(v, name), matched=comparison(
            v, name, baseline, draws=10000 if k=="all" else 0)) for k,v in samples.items()}
    return dict(version=model.VERSION, regime=market_regime.VERSION, units="paise except basis points",
                split=SPLIT, cuts=len(CUTS)*len(days), baseline_sha256=LEDGER_SHA,
                observation_only=True, groups=groups,
                common={k: common_panel(samples[k], baseline, model) for k in ("all","NIFTY","SENSEX")})


def export(days, folder):
    columns = ("day","symbol","family","minute","side","strike","contract_key","lot_size",
               "index_versions","warehouse_timely","prior_gap","book_pair","state","first","last","reason",
               "entry","exit","fees","net","net_stress","delay_state","delay_net")
    with (folder/"setups.csv").open("x", newline="", encoding="utf-8-sig") as output:
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for d in days:
            for arm in d["arms"].values():
                e = arm["event"]
                if e:
                    writer.writerow(dict(e, prior_gap=bool(arm["gaps"]),
                                         book_pair="PAIR_OBSERVED" in e["books"].values(),
                                         delay_state=e["delayed"]["state"], delay_net=e["delayed"].get("net")))


def main(model=rule, description=__doc__, original_spot=None):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("history", type=Path)
    parser.add_argument("compression", type=Path)
    parser.add_argument("output", type=Path)
    if original_spot:
        parser.add_argument("--revised-history", action="store_true",
                            help="Reproduce the earlier latest-OHLC diagnostic, never a live decision.")
    args = parser.parse_args()
    use_original = original_spot if not getattr(args, "revised_history", False) else None
    data = args.compression.read_bytes()
    require(hashlib.sha256(data).hexdigest() == LEDGER_SHA, "BASELINE_DRIFT")
    original = json.loads(data)
    baseline = {(d["day"], d["symbol"]): d for d in original}
    dates = [(r["day"], r["symbol"]) for r in json.loads((args.history/"expiry/summary.json").read_bytes())]
    require(len(baseline) == len(original) == len(dates) == 218 and sorted(dates) == sorted(baseline),
            "SESSION_DRIFT")
    args.output.mkdir(parents=True, exist_ok=False)
    days = []
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, serverSelectionTimeoutMS=3000) as client:
        for day, symbol in sorted(dates):
            days.append(replay(client.alphaforge, args.history, Session(symbol, day), model, use_original))
            if len(days) % 20 == 0:
                market.write(args.output/"days.json", days)
                print(len(days), "sessions", flush=True)
    market.write(args.output/"days.json", days)
    export(days, args.output)
    results = report(days, baseline, model)
    if original_spot:
        results["index_source"] = "ORIGINAL_PER_MINUTE" if use_original else "REVISED_HISTORY"
        if use_original:
            # The prior ledger used revised index bars. Do not mix its outcomes
            # with clock-verified decisions or turn missing history into cash.
            results.pop("common")
            for group in results["groups"].values():
                for row in group.values():
                    row.pop("matched")
    market.write(args.output/"summary.json", results)
    for name, groups in results["groups"].items():
        for key in ("all", "NIFTY", "SENSEX", "earlier", "later"):
            row = groups[key]
            print(name, key, row["signals"], row["priced"], row["wins"], row["net"], row["net_stress"])


if __name__ == "__main__":
    main()
