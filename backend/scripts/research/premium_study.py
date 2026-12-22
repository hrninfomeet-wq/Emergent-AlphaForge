"""Evaluate the same causal option-chart rule on a cached, date-split sample."""
import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from app import premium_chart as engine
from premium_sample import opening


def summarize(rows):
    closed = sorted((r for r in rows if r["status"] == "closed"), key=lambda r: r["exit_ms"])
    cumulative = peak = drawdown = 0
    net_by_day = defaultdict(int)
    for r in closed:
        net = round(r["net"] * 100)
        cumulative += net
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak - cumulative)
        net_by_day[r["day"]] += net
    assert sum(net_by_day.values()) == cumulative
    return dict(contracts=len(rows), counts=dict(Counter(r["status"] for r in rows)),
                sessions=len(net_by_day), wins=sum(r["net"] > 0 for r in closed),
                net=cumulative/100, drawdown=drawdown/100,
                net_ex_best_day=(cumulative-max(net_by_day.values(), default=0))/100,
                same_fills_stress=round(sum(r["net"]-.002*r["lot"]*(r["entry"]+r["exit"]) for r in closed), 2),
                wider_spread_net=round(sum(r["wider_net"] for r in rows), 2),
                wider_spread_closes=sum(r["wider_status"] == "closed" for r in rows))


def study(source, include_test):
    with gzip.open(source, "rt") as f:
        for line in f:
            r = json.loads(line)
            if r["period"] == "test" and not include_test:
                continue
            start = opening(date.fromisoformat(r["date"])) // 1000
            args = (r["bars"], r["spot"], start, 346, r["symbol"], r["side"], r["lot"], r["contract"])
            status, result = engine.evaluate(*args)
            wider, other = engine.evaluate(*args, spread=.006)
            yield dict(period=r["period"], day=r["date"], symbol=r["symbol"], side=r["side"],
                       strike=r["strike"], expiry=r["expiry"], contract=r["contract"], lot=r["lot"],
                       wider_status=wider, wider_net=(other or {}).get("net", 0),
                       **(result or {"status": status}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample")
    parser.add_argument("--include-test", action="store_true")
    parser.add_argument("--trades", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    rows = list(study(args.sample, args.include_test))
    args.trades.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf8")
    report = {"version": engine.VERSION, "rule_hash": hashlib.sha256(
        Path(engine.__file__).read_text(encoding="utf8").encode()).hexdigest()}
    for period in sorted(set(r["period"] for r in rows)):
        section = [r for r in rows if r["period"] == period]
        report[period] = {name: summarize([r for r in section if name in ("all", r["symbol"], r["side"])])
                          for name in ("all", "NIFTY", "SENSEX", "CE", "PE")}
        print(period, json.dumps(report[period]["all"]))
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
