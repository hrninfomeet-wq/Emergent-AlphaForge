"""Read-only paired spot diagnostics, fixed horizons and date split. Print aggregates only."""

import json
import os
from collections import defaultdict
from datetime import datetime
from itertools import groupby

from pymongo import MongoClient

from app.nse_calendar import is_trading_day
from app.option_engine.config import IST, MINUTE, Session
from app.option_engine.path_regime import measure
from app.option_engine.s3_spot import original_minutes
from app.option_engine.terms import paise


def revised(s, docs):
    result = {}
    for row in docs:
        i, offset = divmod(row["ts"] - s.at(0), MINUTE)
        o, h, low, c = [paise(row.get(k)) for k in ("open", "high", "low", "close")]
        if not offset and 0 < low <= min(o, c) <= max(o, c) <= h and row.get("bar_status", "final") == "final":
            result[i+1] = dict(open=o, close=c) if i+1 not in result else None
    return result


def score(series, acc):
    last = {}
    for m in range(570, 896):
        rows = [series.get(t) for t in range(m-14, m+6)]
        if not all(rows):
            continue
        start = rows[0]["open"]
        price = [row["close"] for row in rows[:15]]
        mid, close = price[9], price[-1]
        baseline = 1 if start < mid < close else -1 if start > mid > close else 0
        new, _ = measure(start, price)
        change = 10000 * (rows[-1]["close"] - close) / close
        for name, sign in (("v1", baseline), ("v2", new)):
            for step in (1, 5):
                if m % step:
                    continue
                key = (step, name)
                row = acc[key]
                row[0] += 1
                if sign:
                    row[1] += 1
                    row[2] += int(sign * change > 0)
                    row[3] += sign * change
                if key in last and last[key][0] == m-step:
                    row[4] += 1
                    row[5] += int(sign != last[key][1])
                last[key] = (m, sign)


def study(db, symbol):
    a = Session(symbol, "2024-11-25").at(0)
    b = Session(symbol, "2026-12-25").at(0)
    tables = defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0.0, 0, 0]))
    cursor = db.candles_1m.find({"instrument":symbol, "ts":{"$gte":a, "$lt":b}}).sort("ts",1)
    for day, docs in groupby(cursor, lambda r: datetime.fromtimestamp(r["ts"]/1000, IST).date().isoformat()):
        s = Session(symbol, day)
        if not is_trading_day(day) or not s.regular:
            continue
        docs = list(docs)
        part = "recent" if day >= "2026-09-01" else "earlier"
        score(revised(s,docs), tables[("revised", part)])
        score(original_minutes(s, docs, 555, 900), tables[("original",part)])
    for (basis, period), results in sorted(tables.items()):
        for (step, version), (n, calls, correct, signed, comparisons, changes) in sorted(results.items()):
            print(json.dumps(dict(symbol=symbol, basis=basis, period=period, grid=step, version=version,
                                  windows=n, trends=calls, wins=correct, signed_sum=signed,
                                  comparisons=comparisons, changes=changes)),flush=True)


if __name__ == "__main__":
    with MongoClient(os.environ["MONGO_URL"], serverSelectionTimeoutMS=3000) as client:
        for index in ("NIFTY", "SENSEX"):
            study(client[os.getenv("DB_NAME","alphaforge")], index)
