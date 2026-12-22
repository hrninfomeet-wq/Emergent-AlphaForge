"""Independent scalar check against Mongo. Run with the project's Python."""
import csv
from datetime import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from pathlib import Path
import sys

from pymongo import MongoClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))
from app.nse_calendar import trading_days_in_range

D = Decimal
TICK = D(".05")


def value(x):
    return D(str(x))


def net(day, symbol, lot, entry, exit_price, bp):
    slip = D(bp)/10000
    buy = (entry*(1+slip)/TICK).to_integral_value(ROUND_CEILING)*TICK
    sell = (exit_price*(1-slip)/TICK).to_integral_value(ROUND_FLOOR)*TICK
    txn = D(".0003553" if symbol == "NIFTY" else ".000325")
    tax = D(".001" if day < "2026-04-01" else ".0015")
    charges = (sell*tax + buy*D(".00003") + (buy+sell)*(txn+D(".000001"))*D("1.18"))*lot
    fees = charges.quantize(D(".01"))
    return buy, sell, fees, (sell-buy)*lot-fees


def run(db):
    with (HERE/"reference.csv").open() as f:
        daily = {r["day"]: r for r in csv.DictReader(f)}
    with (HERE/"trades.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if r["strategy"] == "confirmed"]
    indexed = {(r["day"], r["symbol"]): r for r in rows}
    assert len(rows) == len(indexed) > 0
    days = trading_days_in_range("2024-11-22", "2026-12-17")
    checks = 0
    total = D(0)
    for previous, today in zip(days, days[1:]):
        start = int(datetime.fromisoformat(today+"T09:15:00+05:30").timestamp()*1000)
        times = [start+i*60000 for i in range(5)]
        markets = {}
        for symbol in ("NIFTY", "SENSEX"):
            candles = list(db.candles_1m.find({"instrument": symbol, "ts": {"$in": times}}).sort("ts", 1))
            if [x["ts"] for x in candles] == times:
                markets[symbol] = candles
        if len(markets) != 2:
            continue
        for symbol, peer, step in (("NIFTY", "SENSEX", 50), ("SENSEX", "NIFTY", 100)):
            bars, other = markets[symbol], markets[peer]
            close = D(daily[previous][symbol])
            gap = value(bars[0]["open"])-close
            last = value(bars[-1]["close"])
            if abs(gap)*10000 < 30*close:
                continue
            if last > max(value(x["high"]) for x in bars[:3]) and other[-1]["close"] > other[0]["open"]:
                side = "CE"
            elif last < min(value(x["low"]) for x in bars[:3]) and other[-1]["close"] < other[0]["open"]:
                side = "PE"
            else:
                continue
            r = indexed.pop((today, symbol))
            assert r["side"] == side and r["minute"] == "4"
            follows = (gap > 0) == (side == "CE")
            assert r["regime"] == ("continuation" if follows else "rejection")
            strike = int((last/step).to_integral_value(ROUND_HALF_UP))*step
            assert strike == int(r["strike"])
            expiry = db.option_contracts.find_one(
                {"underlying": symbol, "expiry_date": {"$gte": today}}, sort=[("expiry_date", 1)]
            )["expiry_date"]
            assert expiry == r["expiry"]
            assert len(trading_days_in_range(today, expiry))-1 == int(r["dte"])
            if r["state"] != "closed":
                continue
            terms = dict(underlying=symbol, strike=strike, side=side, expiry_date=expiry)
            contracts = {(x["instrument_key"].split("|")[1], x["lot_size"])
                         for x in db.option_contracts.find(terms)}
            assert len(contracts) == 1
            token, lot = contracts.pop()
            assert lot == int(r["lot"]) and token == r["contract"].split("|")[1]
            points = {}
            for i in (4, 6, 7, 16, 17):
                c = db.options_1m.find_one(dict(terms, ts=start+i*60000))
                if i == 17 and not r["delayed"]:
                    continue
                assert c and c["volume"] >= lot and c["instrument_key"].split("|")[1] == token
                points[i] = value(c["open"])
            amounts = net(today, symbol, lot, points[6], points[16], 40)
            assert amounts == tuple(D(r[k]) for k in ("buy", "sell", "fees", "net")), (today, symbol, amounts, r)
            assert net(today, symbol, lot, points[6], points[16], 80)[3] == D(r["stress"])
            if r["delayed"]:
                assert net(today, symbol, lot, points[7], points[17], 40)[3] == D(r["delayed"])
            checks += 1
            total += amounts[3]
    assert checks and not indexed, indexed
    print(f"{len(rows)} candidate decisions, {checks} closed, independently priced net INR {total}")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Verification requires assertions enabled")
    with MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3000) as client:
        run(client.alphaforge)
