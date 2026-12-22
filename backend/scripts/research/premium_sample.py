"""Read-only, dated 09:30 ATM sample for the option chart experiment."""
from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter
from datetime import date, datetime, time, timedelta
from itertools import groupby

from pymongo import MongoClient

from app.chart_data import IST
from app.instruments import UNDERLYING_META, contract_identity_key
from app.session_spec import SESSION_OPEN_MIN, session_spec

START, END = date(2024, 12, 1), date(2026, 12, 4)
VALIDATION, TEST = "2026-04-01", "2026-08-03"
FIELDS = ("open", "high", "low", "close", "volume")


def opening(day):
    return int(datetime.combine(day, time(9, 15), IST).timestamp()) * 1000


def tape(cursor, identity=None):
    bars = []
    for ts, rows in groupby(cursor.sort("ts", 1), key=lambda r: r["ts"]):
        rows = list(rows)
        if len(rows) != 1 or ts % 60_000:
            continue
        row = rows[0]
        if identity and contract_identity_key(row.get("instrument_key"), row["expiry_date"]) != identity:
            continue
        if row.get("repair_pending_ms") or row.get("bar_status") not in (None, "final"):
            continue
        if (row.get("bar_end_ts") or ts + 60_000) > ts + 60_000:
            continue
        bars.append({"time": ts // 1000, **{k: row.get(k) for k in FIELDS}})
    return bars


def sessions(db, counts):
    fields = {"_id": 0, **dict.fromkeys((*FIELDS, "ts", "bar_status", "repair_pending_ms",
                                          "instrument_key", "expiry_date", "bar_end_ts"), 1)}
    for symbol in ("NIFTY", "SENSEX"):
        expiries = sorted(db.option_contracts.distinct("expiry_date", {"underlying": symbol}))
        step = UNDERLYING_META[symbol]["strike_step"]
        for offset in range((END - START).days + 1):
            day = START + timedelta(days=offset)
            iso = day.isoformat()
            spec = session_spec(iso)
            if not spec.expected_candles or spec.open_min != SESSION_OPEN_MIN or spec.close_min <= 900:
                continue
            period = "test" if iso >= TEST else "validation" if iso >= VALIDATION else "development"
            stats = counts.setdefault(f"{period}_{symbol}", Counter())
            stats["sessions"] += 1
            start = opening(day)
            times = {"$gte": start, "$lte": start + 345 * 60_000}
            def index(key):
                return tape(db.candles_1m.find({"instrument": key, "ts": times}, fields))
            spot = index(symbol)
            atm = next((b["close"] for b in spot if b["time"] == start // 1000 + 14 * 60), None)
            expiry = next((e for e in expiries if e >= iso), None)
            if not atm or not expiry or (date.fromisoformat(expiry) - day).days > 7:
                stats["no_reference"] += 1
                continue
            strike = int(atm / step + .5) * step
            vix = index("INDIAVIX")
            for side in ("CE", "PE"):
                query = {"underlying": symbol, "expiry_date": expiry, "side": side, "strike": strike}
                terms = list(db.option_contracts.find(query, {"instrument_key": 1, "lot_size": 1, "first_seen_at": 1}))
                # Plain and date-suffixed broker keys can name the same contract.
                unique = {(contract_identity_key(t["instrument_key"], expiry), t.get("lot_size"))
                          for t in terms}
                if len(unique) != 1 or not terms[0].get("lot_size"):
                    stats["no_terms"] += 1
                    continue
                term = terms[0]
                identity = contract_identity_key(term["instrument_key"], expiry)
                bars = tape(db.options_1m.find({**query, "ts": times}, fields), identity)
                if not bars:
                    stats["no_bars"] += 1
                    continue
                stats["contracts"] += 1
                stats["complete"] += int(len(bars) == 346)
                stats["vix_complete"] += int(len(vix) == 346)
                yield dict(period=period, date=iso, symbol=symbol, side=side, expiry=expiry, strike=strike,
                           contract=identity, lot=int(term["lot_size"]), bars=bars, spot=spot, vix=vix)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", help="Local gzip JSONL cache, outside the checkout")
    args = parser.parse_args()
    stats = {}
    with MongoClient() as client, gzip.open(args.output, "wt", compresslevel=1) as out:
        for sample in sessions(client.alphaforge, stats):
            out.write(json.dumps(sample, separators=(",", ":")) + "\n")
    print(json.dumps(stats, indent=2))
