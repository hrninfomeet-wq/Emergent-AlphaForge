"""Read-only inventory and overlap audit. No summing P&L across backtests."""
import csv
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pymongo import MongoClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))
from app.dte import compute_dte
from app.nse_calendar import is_trading_day
from app.premium_trigger_dispatch import is_premium_trigger_strategy
from app.strategies.base import get_registry

IST = timezone(timedelta(hours=5, minutes=30))


@lru_cache(maxsize=None)
def bucket(day, expiry):
    if day > expiry or not is_trading_day(day) or not is_trading_day(expiry):
        return "unknown"
    distance = compute_dte(day, [expiry])
    if distance is None:
        return "unknown"
    return str(distance) if distance < 3 else "3+"


def audit(runs):
    counts = defaultdict(Counter)
    by_group = defaultdict(lambda: defaultdict(Counter))
    entries = defaultdict(set)
    rows = Counter()
    unique = set()
    for i, run in enumerate(runs):
        strategy = run["strategy_id"]
        symbol = run["instrument"]
        info = counts[strategy]
        info["runs"] += 1
        options = run.get("option_backtest") or {}
        metrics = options.get("metrics") or {}
        if not metrics.get("paired_trade_count"):
            continue
        info["paired_runs"] += 1
        if not (options.get("cost_config") or {}).get("enabled"):
            continue
        info["costs_enabled"] += 1
        trades = [t for t in options["trades"] if t["status"] == "PAIRED"]
        total = Decimal(str(metrics["total_option_pnl_value"]))
        if (len(trades) != metrics["paired_trade_count"] or
                sum(Decimal(str(t["option_pnl_value"])) for t in trades) != total):
            raise ValueError(f"Stored count or P&L mismatch for {strategy} {symbol}")
        info["positive_costed_runs"] += int(total > 0)
        for t in trades:
            ms = t["option_entry_ts"]
            day = datetime.fromtimestamp(ms / 1000, IST).date().isoformat()
            expiry = t["expiry_date"]
            key = (strategy, symbol, ms, expiry, t["strike"], t["side"])
            unique.add(key)
            labels = (("DTE", bucket(day, expiry)),
                      ("regime", (t.get("context") or {}).get("regime") or "unlabelled"))
            for axis, value in labels:
                group = (strategy, symbol, axis, value)
                by_group[group][i][day] += Decimal(str(t["option_pnl_value"]))
                entries[group].add(key)
                rows[group] += 1

    summary = []
    for group, per_run in sorted(by_group.items()):
        daily = list(per_run.values())
        summary.append((*group, len(daily), rows[group], len(entries[group]),
                        len(set().union(*daily)), sum(sum(x.values()) > 0 for x in daily),
                        sum(len(x) >= 30 and sum(x.values()) > max(0, max(x.values())) for x in daily)))
    return counts, summary, len(unique)


def write(name, fields, rows):
    with (HERE / name).open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(fields.split())
        w.writerows(rows)


def main():
    registry = get_registry()
    registry.auto_discover()
    fields = "runs paired_runs costs_enabled positive_costed_runs"
    projection = {"_id": 0, "instrument": 1, "strategy_id": 1,
                  "option_backtest.metrics": 1, "option_backtest.cost_config": 1}
    for name in "status option_entry_ts expiry_date strike side context.regime option_pnl_value".split():
        projection["option_backtest.trades." + name] = 1
    with MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3000) as client:
        counts, summary, distinct = audit(client.alphaforge.backtest_runs.find({}, projection))
    ids = [x["id"] for x in registry.list_all()]
    if set(counts) - set(ids) or any(registry.get(name) is None for name in ids):
        raise ValueError("Reconcile missing or unloaded strategies before publication")
    rows = [(name, "premium" if is_premium_trigger_strategy(registry.get(name)) else "spot",
             *(counts[name][k] for k in fields.split())) for name in ids]
    write("registry.csv", "strategy engine " + fields, rows)
    write("saved_groups.csv", "strategy symbol axis group runs paired_rows unique_entries "
          "distinct_dates positive_runs positive_without_best_day_on_30plus_dates", summary)
    print(len(ids), "strategies", *(sum(v[k] for v in counts.values()) for k in fields.split()))
    print(sum(r[5] for r in summary if r[2] == "DTE"), "rows,", distinct, "distinct entries")


if __name__ == "__main__":
    main()
