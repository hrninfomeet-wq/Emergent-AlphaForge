"""Reconcile timed fills against independent Mongo reads on the matched ATM sample."""

from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
import argparse, json, collections
from datetime import datetime, timedelta, timezone
from pymongo import MongoClient

MIN = 60000
IST = timezone(timedelta(hours=5, minutes=30))


def check(db, r):
    tranche = r["lot"]
    spread = D(str(r["spread"]))

    def quote(raw, ask=False):
        return (D(str(raw)) * (1 + spread if ask else 1 - spread) * 20).to_integral_value(
            rounding=ROUND_CEILING if ask else ROUND_FLOOR
        ) / 20

    buy, sell, stop, target, net, fees = (
        D(str(r[k])) for k in ("entry", "exit", "stop", "target2", "net", "fees")
    )
    start, end, decision = (r[k] for k in ("entry_ms", "exit_ms", "decision_ms"))
    local = datetime.fromtimestamp(start / 1000, IST)
    assert local.date().isoformat() == r["day"] <= r["expiry"] and decision + MIN == start <= end
    where = dict(underlying=r["symbol"], side=r["side"], strike=r["strike"], expiry_date=r["expiry"])
    terms = list(db.option_contracts.find(where))
    assert terms and all(
        t["lot_size"] == tranche and t["instrument_key"].split("|")[:2] == r["contract"].split("|")[:2]
        for t in terms
    )
    bars = list(db.options_1m.find({**where, "ts": {"$gte": decision - MIN, "$lte": end}}).sort("ts", 1))
    assert [b["ts"] for b in bars] == list(range(decision - MIN, end + 1, MIN))
    assert all(
        b["volume"] > 0 and b["instrument_key"].split("|")[:2] == r["contract"].split("|")[:2]
        for b in bars
    )
    assert stop < quote(bars[1]["low"]) <= quote(bars[1]["high"]) < target
    assert (
        stop
        < quote(bars[2]["open"])
        < buy
        == quote(bars[2]["open"], True)
        <= (D(str(bars[0]["close"])) * D("1.004") * 20).to_integral_value(rounding=ROUND_CEILING) / 20
    )
    assert (buy - stop) * tranche <= 2000
    square = 345
    decision_index = (decision // MIN - int(local.replace(hour=9, minute=15).timestamp()) // 60) - 1
    if r["model"] in ("baseline", "guarded"):
        assert decision_index in range(169, 315, 5)
        horizon = 90
    else:
        assert r["model"] in ("balanced", "strict")
        horizon = 12 if r["day"] == r["expiry"] or decision_index < 75 else 25
    assert r.get("horizon", horizon) == horizon
    until = min(
        int(local.replace(hour=9, minute=15).timestamp() * 1000) + square * MIN, start + horizon * MIN
    )
    assert end <= until
    for bar in bars[2:]:
        bid = quote(bar["open"])
        if bar["ts"] == until or bid <= stop:
            price = bid
        elif bid >= target:
            price = target
        elif quote(bar["low"]) <= stop:
            price = stop
        elif quote(bar["high"]) >= target:
            price = target
        else:
            continue
        assert bar["ts"] == end and price == sell
        break
    else:
        raise AssertionError("no executable exit")
    rate = D(".0003553" if r["symbol"] == "NIFTY" else ".000325")
    tax = D(".001" if r["day"] < "2026-04-01" else ".0015")
    total = tranche * (tax * sell + D(".00003") * buy + D("1.18") * (buy + sell) * (rate + D(".000001")))
    assert total.quantize(D(".01")) == fees and (sell - buy) * tranche - fees == net


def verify(db, rows, results):
    groups = collections.defaultdict(list)
    checks = collections.Counter()
    keys = collections.defaultdict(set)
    for r in rows:
        tag = f"{r['model']}_{round(r['spread']*10000)}bp"
        identity = (r["symbol"], r["day"], r["side"], r["strike"], r["expiry"], r["lot"], r["contract"])
        assert identity not in keys[tag]
        keys[tag].add(identity)
        groups[tag, r["period"]].append(r)
        if r["period"] != "development":
            groups[tag, "oos"].append(r)
            groups[tag, r["day"][:7]].append(r)
        if r["status"] == "closed":
            check(db, r)
            checks[tag] += 1
    assert keys and set(keys) == set(results)
    assert all(ids == keys["baseline_40bp"] for ids in keys.values())
    assert set(groups) == {(tag, period) for tag, sections in results.items() for period in sections}
    for (tag, period), group in groups.items():
        for name, metrics in results[tag][period].items():
            symbol, _, regime = name.partition("_")
            subset = [
                r
                for r in group
                if symbol in ("all", r["symbol"]) and (not regime or regime == r["regime"])
            ]
            closed = [r for r in subset if r["status"] == "closed"]
            assert metrics["statuses"] == collections.Counter(r["status"] for r in subset)
            assert metrics["trades"] == len(closed)
            assert metrics["sessions"] == len({r["day"] for r in subset})
            changes = collections.defaultdict(D)
            for r in closed:
                changes[r["exit_ms"]] += D(str(r["net"]))
            curve = [D(0)]
            for stamp in sorted(changes):
                curve.append(curve[-1] + changes[stamp])
            assert curve[-1] == D(str(metrics["net"]))
            assert max(max(curve[: i + 1]) - v for i, v in enumerate(curve)) == D(
                str(metrics["drawdown"])
            )
    return checks


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to retain verification assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trades")
    parser.add_argument("report")
    args = parser.parse_args()
    with open(args.report, encoding="utf8") as source:
        results = json.load(source)["results"]
    with MongoClient(serverSelectionTimeoutMS=3000) as client, open(
        args.trades, encoding="utf8"
    ) as trades:
        checks = verify(client.alphaforge, (json.loads(line) for line in trades), results)
    print("Mongo reconciled", sum(checks.values()), json.dumps(checks))
