"""Read-only daily audit of the paper worker. Never repairs gaps or calls a broker."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path
from statistics import median
import time

from app.chart_data import IST
from app.db import get_db
from app.instruments import INSTRUMENT_KEYS
from app.premium_chain import load_book
from app.premium_forward import ARMS, MINUTE, SYMBOLS, report
from scripts.research.premium_compare import cash_check, summarize
from scripts.research.premium_sample import opening


def clock(stamp):
    return datetime.fromtimestamp(stamp / 1000, IST).isoformat(timespec="milliseconds") if stamp else None


def valid_quote(q):
    return (0 < q["quote_ms"] <= q["received_ms"] <= q["sampled_ms"] <= q["quote_ms"] + 5000
            and 0 < q["bid"] <= q["ask"] and min(q["ask_qty"], q["bid_qty"]) > 0)


def check_fill(row, quotes):
    """Independent reconciliation to the first eligible ask and triggering bid."""
    if row["state"] != "closed":
        return row["state"]
    decision = row["decision_ms"]
    gate = decision + MINUTE
    last = row["observed_ms"]
    if not decision <= last < gate:
        return "late_decision"
    contract = row["contract"]
    entered = False
    for q in quotes:
        received = q["received_ms"]
        if received <= last:
            continue
        if any(q.get(k) != contract.get(k) for k in ("instrument_key", "expiry", "strike", "option_type", "underlying_key")):
            return "identity_mismatch"
        if not valid_quote(q) or q["sampled_ms"] - last > 5000:
            return "unverifiable_gap"
        last = received
        bid = q["bid"]
        if not entered:
            if q["quote_ms"] < gate:
                if bid <= row["stop"] or bid >= row["target2"]:
                    return "crossed_in_wait"
                continue
            if (received > gate + 5000 or received != row["bought_ms"] or q["ask_qty"] < row["lot"]
                    or bid <= row["stop"] or q["ask"] != row["buy"] or q["ask"] > row["limit"]):
                return "entry_mismatch"
            entered = True
            continue
        reason = ("stop" if bid <= row["stop"] else "target" if bid >= row["target2"]
                  else "time" if q["quote_ms"] >= row["deadline_ms"] else None)
        if not reason:
            continue
        price = row["target2"] if reason == "target" else bid
        if (received != row["ended_ms"] or q["bid_qty"] < row["lot"] or reason != row["reason"]
                or price != row["sell"]):
            return "exit_mismatch"
        try:
            cash_check(dict(row, entry=row["buy"], exit=price))
        except ValueError:
            return "cost_mismatch"
        return "verified"
    return "missing_exit" if entered else "missing_entry"


async def verify(db, row):
    c = row["contract"]
    cursor = db.premium_forward_quotes.find(dict(
        day=row["day"], instrument_key=c["instrument_key"], expiry=c["expiry"],
        received_ms={"$gt": row["observed_ms"], "$lte": row["ended_ms"]})).sort("received_ms", 1)
    return check_fill(row, await cursor.to_list(length=None))


async def audit(db, day):
    start = opening(date.fromisoformat(day))
    status = await report(db, day)
    now = int(time.time() * 1000)
    data = dict(day=day, reviewed_ist=clock(now), worker=status["worker"], symbols={}, comparison={})
    verified = {name: [] for name in ARMS}
    for symbol in SYMBOLS:
        s = status["symbols"][symbol]
        minutes = await db.premium_forward_minutes.find(dict(symbol=symbol, day=day)).sort("decision_ms", 1).to_list(400)
        book = await load_book(db, symbol, day, start//1000, now, False)
        checks = Counter()
        for m in minutes:
            if m.get("phase") != "decision":
                continue
            for side in ("CE", "PE"):
                ranked = book.ranked(m["decision_ms"], side)
                leader = m["leaders"].get(side)
                if (ranked[0] if ranked else None) != leader:
                    checks["rank_disagrees"] += 1
                if leader:
                    checks["ranked_sides"] += 1
                    checks["zero_gamma_acceleration"] += leader["gamma_acceleration"] == 0
                    checks["bursts"] += bool(leader["burst"])
        query = dict(day=day, underlying_key=INSTRUMENT_KEYS[symbol], sampled_ms={"$lte": now})
        fields = dict.fromkeys(("instrument_key", "expiry", "quote_ms", "received_ms", "sampled_ms",
                                "bid", "ask", "bid_qty", "ask_qty"), 1)
        quotes = [q async for q in db.premium_forward_quotes.find(query, fields).sort("received_ms", 1)]
        valid = [q for q in quotes if valid_quote(q)]
        stats = dict(samples=len(quotes), invalid=len(quotes)-len(valid),
                     contracts=len({(q["instrument_key"], q["expiry"]) for q in valid}))
        if valid:
            stats.update(first_ist=clock(valid[0]["received_ms"]), last_ist=clock(valid[-1]["received_ms"]),
                         median_spread_bp=round(median((q["ask"]-q["bid"])*10000/q["ask"] for q in valid), 2),
                         median_frame_to_receipt_ms=median(q["received_ms"]-q["quote_ms"] for q in valid),
                         median_receipt_to_sample_ms=median(q["sampled_ms"]-q["received_ms"] for q in valid))
        records = []
        for name in ARMS:
            for row in s["arms"][name]:
                verdict = await verify(db, row) if row["state"] == "closed" else row["state"]
                records.append(dict(arm=name, fill_rule=row.get("fill_rule", "receipt-gates-1"),
                                    contract=row["contract"], decision_ist=clock(row["decision_ms"]),
                                    buy_ist=clock(row.get("bought_ms")), end_ist=clock(row.get("ended_ms")),
                                    state=row["state"], reason=row.get("reason"), audit=verdict,
                                    buy=row.get("buy"), sell=row.get("sell"), fees=row.get("fees"), net=row.get("net")))
                if verdict == "verified":
                    verified[name].append(dict(row, status="closed", exit_ms=row["ended_ms"]))
        data["symbols"][symbol] = dict(chain_count=s["chain_count"], usable_chain_count=s["usable_chain_count"],
                                       coverage=s["coverage"], ranks=dict(checks), quotes=stats,
                                       reference=s["reference"], summary=s["summary"], attempts=records)
    for name in ARMS:
        attempts = [r for x in data["symbols"].values() for r in x["attempts"] if r["arm"] == name]
        rows = verified[name]
        metrics = summarize(rows)
        data["comparison"][name] = dict(attempts=len(attempts), states=dict(Counter(r["state"] for r in attempts)),
                                       verified_closes=len(rows), net_inr=metrics["net"] if rows else None,
                                       expectancy_inr=metrics["expectancy"], profit_factor=metrics["profit_factor"],
                                       win_pct=metrics["win_pct"], realized_dd_inr=metrics["drawdown"] if rows else None)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = asyncio.run(audit(get_db(), args.day.isoformat()))
    args.output.write_text(json.dumps(result, allow_nan=False, indent=2) + "\n", encoding="utf8")
    print(result["reviewed_ist"], result["comparison"])
