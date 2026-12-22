"""Independently reconcile every held-out fill to Mongo rows and decimal cash flows."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path

import numpy as np
from pymongo import MongoClient

IST = timezone(timedelta(hours=5, minutes=30))
MIN = 60000


def book(raw, ask=False):
    steps = D(str(raw)) * (D("1.004") if ask else D(".996")) * 20
    return steps.to_integral_value(rounding=ROUND_CEILING if ask else ROUND_FLOOR) / 20


def check(db, r):
    buy, sell, qty = D(str(r["entry"])), D(str(r["exit"])), r["lot"]
    start, end, decision = r["entry_ms"], r["exit_ms"], r["decision_ms"]
    local = datetime.fromtimestamp(start/1000, IST)
    day = local.date().isoformat()
    assert day == r["day"] <= r["expiry"] and start == decision + MIN and start <= end
    assert local.hour * 60 + local.minute in range(726, 872, 5)
    where = dict(underlying=r["symbol"], side=r["side"], strike=r["strike"], expiry_date=r["expiry"])
    terms = list(db.option_contracts.find(where))
    assert terms and all(t["lot_size"] == qty and t["instrument_key"].split("|")[:2] ==
                         r["contract"].split("|")[:2] for t in terms)
    square = int(local.replace(hour=15, minute=0).timestamp()*1000)
    bars = list(db.options_1m.find({**where, "ts": {"$gte": decision - MIN, "$lte": end}}).sort("ts", 1))
    assert [b["ts"] for b in bars] == list(range(decision-MIN, end+1, MIN))
    assert all(b["instrument_key"].split("|")[:2] == r["contract"].split("|")[:2]
               and b["volume"] > 0 for b in bars)
    stop, target = D(str(r["stop"])), D(str(r["target2"]))
    assert stop < book(bars[1]["low"]) <= book(bars[1]["high"]) < target
    assert stop < book(bars[2]["open"]) < buy == book(bars[2]["open"], True) <= book(bars[0]["close"], True)
    assert (buy-stop)*qty <= 2000
    until = min(square, start + 90 * MIN)
    exits = []
    for bar in bars[2:]:
        opening = book(bar["open"])
        if bar["ts"] == until or opening <= stop:
            exits.append((bar["ts"], opening))
        elif opening >= target:
            exits.append((bar["ts"], target))
        elif book(bar["low"]) <= stop:
            exits.append((bar["ts"], stop))
        elif book(bar["high"]) >= target:
            exits.append((bar["ts"], target))
    assert exits[0] == (end, sell)
    rate = D(".0003553" if r["symbol"] == "NIFTY" else ".000325")
    fees = qty * (D(".0015")*sell+D(".00003")*buy+D("1.18")*(buy+sell)*(rate+D(".000001")))
    assert fees.quantize(D(".01")) == D(str(r["fees"]))
    assert (sell-buy)*qty-fees.quantize(D(".01")) == D(str(r["net"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trades", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.trades.read_text().splitlines()]
    test = [r for r in rows if r["period"] == "test"]
    trades = sorted([r for r in test if r["status"] == "closed"], key=lambda r: r["exit_ms"])
    daily = defaultdict(int, {r["day"]: 0 for r in test})
    with MongoClient() as client:
        for trade in trades:
            check(client.alphaforge, trade)
            daily[trade["day"]] += round(trade["net"]*100)
    expected = json.loads(args.report.read_text())["test"]["all"]
    curve = np.cumsum([0] + [round(r["net"]*100) for r in trades])
    assert expected["counts"] == Counter(r["status"] for r in test)
    assert expected["net"] == sum(daily.values())/100 == curve[-1]/100
    assert expected["drawdown"] == max(np.maximum.accumulate(curve)-curve)/100
    rng = np.random.default_rng(20261207)
    draws = rng.choice(list(daily.values()), size=(20000,len(daily))).sum(axis=1) / 100
    print(len(trades), "fills matched. Net", curve[-1]/100, "drawdown", expected["drawdown"],
          "sessions", len(daily), "day bootstrap 95% range", np.quantile(draws,[.025,.975]).round(2))
