"""Offline comparison of a frozen, first-opportunity S3 filter and its baseline.

Use the existing history directory and the original compression days.json. Print
aggregates only. No API requests, subscriptions, settings or journal writes.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
from statistics import mean, median

from pymongo import MongoClient

from app.candle_versions import asof_candle
from app.option_engine import market_regime
from app.option_engine.config import GRACE_MS, MINUTE, Session
from app.option_engine.market import _minute
from app.option_engine.strategies import s3_compression as s3
from app.option_engine.terms import MissingEvidence, require, stamp
from scripts import astra_history_expiry as market, astra_history_price as price
from scripts.astra_s3_adaptation import totals, weekly_intervals
from scripts.astra_s3_compression import score
from scripts.astra_s3_morning import SPLIT, bar


def proxy(s, minute, spot):
    """Only closed spot candles at the cut. Missing receipt clocks are modelled here only."""
    return [bar(s, i, s.index_key, spot[i])
            for i in range(minute-market_regime.WINDOW+1, minute+1) if i in spot]


def recorded(s, docs, minute):
    """Reconstruct the original finalized versions, separate from historical OHLC."""
    rows = []
    for doc in docs:
        start = stamp(doc.get("ts"))
        end = start+MINUTE
        if not s.at(minute-market_regime.WINDOW) <= start < s.at(minute):
            continue
        row = asof_candle(doc, end+GRACE_MS)
        if (not row or row.get("instrument") != s.symbol or row.get("bar_status") != "final"
                or doc.get("instrument_key", s.index_key) != s.index_key
                or stamp(row.get("bar_end_ms", end)) != end):
            continue
        try:
            rows.append(_minute(s.index_key, row, end, stamp(row.get("available_ms"))))
        except MissingEvidence:
            continue
    return rows


def confirmed_prices(db, root, s, event):
    """Rerun both the baseline and the delayed path before attributing P&L."""
    m = event["minute"]
    require(event["symbol"] == s.symbol and event["day"] == event["expiry"] == s.day
            and event["strategy"] == "S3" and event["decision_ms"] == s.at(m)+GRACE_MS
            and event["first"] == m+1 and event["state"] == "PRICED", "UNEXPECTED_SETUP")
    path = price.series(db, root / "evaluation", event, s)
    # Pass input fields only. A stored result must not fill a missing output.
    meta = {k: event[k] for k in ("strategy", "minute", "decision_ms", "tick_paise",
                                  "lot_size", "structural_stop_paise", "premium_paise")}
    result = score(s, meta, path)
    require(result["state"] == "PRICED" and all(event[k] == v for k,v in result.items()),
            "REPLAY_MISMATCH")


def index_check(s, spot):
    """Disjoint decisions across all sampled expiries, independent of option setup selection."""
    for m in range(s3.FIRST, s3.LAST+1, market_regime.WINDOW):
        context = market_regime.classify(s, proxy(s, m, spot), m, s.at(m)+GRACE_MS)
        follows = None
        selected = context["structure"] == "HELD_BREAK" and context["activity"] == "EXPANDING"
        # Spot keys denote candle ends. Compare opens at m+1 and m+11 after classification.
        if selected and m+2 in spot and m+12 in spot:
            sign = 1 if context["break_direction"] == "UP" else -1
            follows = sign*10000*(spot[m+12][0] / spot[m+2][0] - 1)
        yield dict(symbol=s.symbol, day=s.day, structure=context["structure"],
                   activity=context["activity"], selected=selected, signed_bp=follows)


def evaluate(db, root, days):
    sessions = [(d["day"], d["symbol"]) for d in days]
    require(sessions and sessions == sorted(set(sessions)), "INVALID_CHRONOLOGY")
    events, checks = [], []
    for d in days:
        s = Session(d["symbol"], d["day"])
        e = d["event"]
        require(s.regular and d["counts"].get("SETUP", 0) == int(bool(e))
                and sum(d["counts"].values()) == (s3.LAST-s3.FIRST)//5+1, "INVALID_SESSION")
        spot = market.rows(db, s, s.symbol, root)
        if e:
            m = e["minute"]
            candles = proxy(s, m, spot)
            cut = s.at(m)+GRACE_MS
            decision = s3.regime_check(s, m, e["side"], candles, cut)
            require(decision["context"] == market_regime.master_view(s, candles, m, cut)["market"],
                    "CONTEXT_DRIFT")
            docs = db.candles_1m.find({"instrument": s.symbol,
                "ts": {"$gte": s.at(m-market_regime.WINDOW), "$lt": s.at(m)}})
            timed = s3.regime_check(s, m, e["side"], recorded(s, docs, m), cut)
            confirmed_prices(db, root, s, e)
            events.append(dict(e, baseline=True, filtered=decision["eligible"],
                               reason_code=decision["reason"], recorded=timed["reason"],
                               complete=not d["counts"].get("MISSING_BARS")))
        checks.extend(index_check(s, spot))
    return events, checks


def stats(rows, policy):
    active = [r for r in rows if r[policy]]
    running = peak = drawdown = 0
    for r in active:
        running += r["net"]
        peak = max(peak, running)
        drawdown = max(drawdown, peak-running)
    dates = "\n".join(r["day"] for r in active)
    return dict(totals(rows, policy), stops=sum(r["reason"] == "STOP" for r in active),
                drawdown=drawdown, dates_sha256=hashlib.sha256(dates.encode()).hexdigest())


def spot_stats(checks):
    signed = [r["signed_bp"] for r in checks if r["signed_bp"] is not None]
    return dict(cuts=len(checks), states=dict(Counter(r["structure"] for r in checks)),
                activity=dict(Counter(r["activity"] for r in checks)),
                selected=sum(r["selected"] for r in checks), observed=len(signed),
                positive=sum(x > 0 for x in signed), mean_bp=mean(signed) if signed else None,
                median_bp=median(signed) if signed else None)


def groups(rows):
    samples = defaultdict(list)
    for r in rows:
        day = r["day"]
        period = "earlier" if day < SPLIT else "later"
        for key in ("all", period, r["symbol"], period+"/"+r["symbol"]):
            samples[key].append(r)
        if not day.startswith("2026-10"):
            samples["no_october"].append(r)
            samples[period+"/no_october"].append(r)
        if "side" in r:
            if r["complete"]:
                samples["complete"].append(r)
            if not (day.startswith("2026-10") and r["side"] == "PE"):
                samples["no_october_puts"].append(r)
                samples[period+"/no_october_puts"].append(r)
            when = date.fromisoformat(day)
            samples[f"{when.year}-Q{(when.month-1)//3+1}"].append(r)
    return samples


def report(days, events, checks):
    require(len(events) == sum(bool(d["event"]) for d in days), "OUTCOME_COUNT")
    samples = groups(events)
    scored = {k: {p: stats(v, p) for p in ("baseline", "filtered")} for k,v in samples.items()}
    return dict(version=market_regime.VERSION, observation_only=True, money="paise",
                basis="Historical prices assumed available at candle close. No fill inference.",
                sessions=len(days), sessions_with_gaps=sum("MISSING_BARS" in d["counts"] for d in days),
                split=SPLIT, decisions=dict(Counter(r["reason_code"] for r in events)),
                recorded_spot_decisions=dict(Counter(r["recorded"] for r in events)),
                scored=scored, independent_spot={k: spot_stats(v) for k,v in groups(checks).items()},
                weekly_intervals={k: weekly_intervals(samples[k], "filtered")
                                  for k in ("all", "earlier", "later", "complete", "no_october_puts")})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("history", type=Path)
    p.add_argument("ledger", type=Path)
    p.add_argument("--expect-sha256")
    args = p.parse_args()
    data = args.ledger.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    require(not args.expect_sha256 or digest == args.expect_sha256.lower(), "LEDGER_CHANGED")
    days = json.loads(data)
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False,
                     serverSelectionTimeoutMS=3000) as client:
        events, checks = evaluate(client.alphaforge, args.history, days)
    output = report(days, events, checks)
    print(json.dumps(dict(output, ledger_sha256=digest), allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
