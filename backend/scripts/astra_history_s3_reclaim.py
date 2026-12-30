"""Compare two shadow S3 close variants against dated expiry days, without downloads.

Reuse the earlier expiry study's read-only inputs. Persist compact counts and
individual simulated outcomes only. Books, receipt timing and master membership
are historical assumptions. Do not infer executable fills.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from pymongo import MongoClient

from app.option_engine import expiry_data
from app.option_engine.config import GRACE_MS, Session, STUDIES
from app.option_engine.strategies import expiry, s3_reclaim
from app.option_engine.terms import MissingEvidence, require
from scripts import astra_history_expiry as source
from scripts import astra_history_price as price

SPLIT = "2026-09-01"
VARIANTS = {"four_pivots": ("strict_candidate", "strict_stop_paise"),
            "pullback": ("candidate", "swing_stop_paise")}


def check_pair(db, s, minute, pair):
    """A missing decision book vetoes the pair. A hit still cannot establish a fill."""
    terms = [dict(t, expiry=s.day) for t in pair.values()]
    tokens = {t["instrument_key"] for t in terms}
    statuses = {}
    for collection, ticks in source.archived(db, s, minute, tokens):
        books = expiry_data._books(terms, ticks)
        try:
            for t in terms:
                expiry._book(t, books.get(t["contract_key"]), s.at(minute) + GRACE_MS)
            statuses[collection] = "PAIR_BOOKS_OBSERVED"
        except MissingEvidence as exc:
            statuses[collection] = str(exc)
    return statuses


def score(db, root, s, minute, term, stop, premium, pair):
    event = dict(strategy="S3", symbol=s.symbol, day=s.day, expiry=s.day,
                 decision_ms=s.at(minute), lot_size=term["lot_size"], tick_paise=term["tick_paise"],
                 strike=term["strike_paise"]/100, side=term["side"], instrument_key=term["instrument_key"],
                 contract_key=term["contract_key"], structural_stop_paise=stop, premium_paise=premium)
    bars = price.series(db, root, event, s)
    return dict(event, **price.outcome(event, s, bars), ten_minute=price.outcome(event, s, bars, 10),
                archived_pair=check_pair(db, s, minute, pair))


def replay(db, root, row):
    s = Session(row["symbol"], row["day"])
    result = dict(day=s.day, symbol=s.symbol, warm=0, pins=0, signals={v: [] for v in VARIANTS})
    require(s.regular, "IRREGULAR_SESSION")
    spot = source.rows(db, s, s.symbol, root)
    vix = source.rows(db, s, "INDIAVIX", root)
    try:
        op = source.opening(s, spot, vix)
        expiry._opening(s, "S3", op, s.at(expiry.START))
        require(vix[expiry.START][3] <= 1550, "VIX_VETO")
    except MissingEvidence as exc:
        return dict(result, opening=str(exc))
    result["opening"] = "PASS"
    terms = source.ladder(db, s, root)
    prices = source.option_rows(db, s, terms, root)
    previous, reasons = {}, Counter()
    for minute in range(expiry.START, expiry.STOP["S3"]):
        try:
            frame = source.proxy_frame(s, minute, spot, vix, op, terms, prices, 1)
            # Use only requests decided on the previous cut, never backfill a new strike.
            frame["bars"] = {k: frame["bars"][k] for k in s3_reclaim.watched(previous) & frame["bars"].keys()}
            state = s3_reclaim.evaluate(s, minute, frame, previous)
        except MissingEvidence as exc:
            state = dict(reason=str(exc))
        reasons[state["reason"]] += 1
        if "pair" not in state:
            result["terminal"] = state["reason"]
            break
        previous = state
        result["pins"] += int(state["reason"] == "PAIR_PINNED")
        result["warm"] += int(all(h.get("prior_volume") for h in state["history"].values()))
        for variant, (key, stop) in VARIANTS.items():
            signal = state.get(key)
            outcomes = result["signals"][variant]
            if signal and not any(t["side"] == signal["side"] for t in outcomes):
                cid = signal["contract_key"]
                require(cid in frame["bars"], "SIGNAL_WITHOUT_OBSERVED_BAR")
                outcomes.append(score(db, root, s, minute, terms[cid], state[stop],
                                      frame["bars"][cid]["close_paise"], state["pair"]))
    return dict(result, reasons=dict(reasons))


def summarize(days):
    def aggregate(events):
        return dict(**price.summary(events), ten_minute=price.summary([e["ten_minute"] for e in events]),
                    pair_books_observed=sum("PAIR_BOOKS_OBSERVED" in e["archived_pair"].values()
                                            for e in events))

    return dict(days=len(days), opening=dict(Counter(d["opening"] for d in days)),
                pinned=sum(d["pins"] > 0 for d in days), warm=sum(d["warm"] > 0 for d in days),
                warm_minutes=sum(d["warm"] for d in days),
                terminal=dict(Counter(d["terminal"] for d in days if "terminal" in d)),
                variants={v: aggregate([e for d in days for e in d["signals"][v]]) for v in VARIANTS})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Dated historical study input folder")
    parser.add_argument("output", type=Path, help="Separate compact output folder")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    source_rows = json.loads((args.root / "expiry/summary.json").read_text(encoding="utf-8"))
    by_day = {(r["symbol"], r["day"]): r for r in source_rows}
    require(len(by_day) == len(source_rows) and source_rows, "INVALID_DATE_LIST")
    days = []
    with MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3000, retryWrites=False) as client:
        for k in sorted(by_day):
            row = by_day[k]
            result = replay(client.alphaforge, args.root, row)
            prior = row["arms"].get("S3", {})
            require(result["opening"] == prior.get("filter", row.get("data_error")), "BASELINE_FILTER_CHANGED")
            result["prior_warm"] = prior.get("1", {}).get("warm_minutes", 0)
            result["prior_signals"] = len(prior.get("1", {}).get("signals", []))
            days.append(result)
            if len(days) % 25 == 0:
                source.write(args.output / "days.json", days)
                print(len(days), "expiry days screened", flush=True)
    source.write(args.output / "days.json", days)
    groups = {}
    for name, sample in (("all", days), ("earlier", [d for d in days if d["day"] < SPLIT]),
                         ("later", [d for d in days if d["day"] >= SPLIT])):
        groups[name] = {idx: summarize([d for d in sample if d["symbol"] == idx]) for idx in STUDIES}
        groups[name]["combined"] = summarize(sample)
    report = dict(version=s3_reclaim.VERSION, units="paise", split=SPLIT, groups=groups,
                  prior_warm_days=sum(d["prior_warm"] > 0 for d in days),
                  prior_signals=sum(d["prior_signals"] for d in days),
                  assumptions=["Only positive-volume final bars inside preceding watch set",
                               "Dated ladder assumed known. Book is close +/- one tick at one lot of depth",
                               "One setup per side, next full open, one adverse tick per side plus fees",
                               "Two-tick stress at same exits. No tick-level timing or fill evidence"])
    source.write(args.output / "summary.json", report)
    print(json.dumps(groups["all"]["combined"], indent=2))


if __name__ == "__main__":
    main()
