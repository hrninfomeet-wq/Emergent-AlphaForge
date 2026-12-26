"""Separate one-lot outcomes for reconstructed ASTRA signals. Never a live fill model.

Assume the next full minute open, one adverse tick on each side, plus a
fixed-path two-tick sensitivity and dated fees. Evaluate each signal in
isolation to avoid attributing other strategies' cooldowns to that signal.
"""
import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from pymongo import MongoClient

from app.option_engine import simulation
from app.option_engine.config import IST, Session
from app.option_engine.terms import MissingEvidence, paise, require
from scripts.astra_history_exits import Management
from scripts.astra_history_expiry import write


def series(db, root, e, s):
    expiry, key = e["expiry"], e["instrument_key"]
    suffix = datetime.fromisoformat(expiry).strftime("%d-%m-%Y")
    require(s.day <= expiry and e["contract_key"] == key+"|"+expiry
            and key.startswith(s.study.segment+"|"), "WRONG_OPTION")
    aliases = [key, key+"|"+suffix]
    criteria = dict(underlying=s.symbol, expiry_date=expiry, instrument_key={"$in": aliases},
                    side=e["side"], strike=e["strike"])
    base = list(db.option_contracts.find(criteria, {"lot_size": 1}))
    require(base and all(t["lot_size"] == e["lot_size"] for t in base), "LOT_MISMATCH")
    result = {}

    def add(ts, prices, volume):
        m, err = divmod(ts - s.at(0), 60000)
        require(not err and 0 <= m < 1440, "WRONG_OPTION_TIME")
        o, h, low, c = map(paise, prices)
        row = (o, h, low, c, volume)
        if result.setdefault(m, row) != row:
            result[m] = None

    docs = db.options_1m.find(dict(criteria, ts={"$gte": s.at(0), "$lt": s.at(1440)}))
    for r in docs:
        require(r.get("contract_key", e["contract_key"]) == e["contract_key"], "INVALID_DATED_OPTION")
        add(r["ts"], [r[k] for k in ("open", "high", "low", "close")], r.get("volume"))
    source = root / "options" / f"{s.symbol}-{s.day}.json"
    if source.exists():
        for row in json.loads(source.read_text()).get(e["contract_key"], []):
            date = datetime.fromisoformat(row[0])
            require(date.utcoffset() == IST.utcoffset(None), "WRONG_ZONE")
            add(int(date.timestamp()*1000), row[1:5], row[5])
    return {m: r for m, r in result.items() if r and r[4] and r[4] > 0 and
            0 < r[2] <= min(r[0], r[3]) <= max(r[0], r[3]) <= r[1]
            and all(price % e["tick_paise"] == 0 for price in r[:4])}


def outcome(e, s, bars, horizon=None, *, manager=None, legacy=False):
    name, tick, lot = e["strategy"], e["tick_paise"], e["lot_size"]
    end = 918 if name in ("S3", "S4") else 910
    m = (e["decision_ms"] - s.at(0)) // 60000
    require(555 <= m < end, "INVALID_DECISION")
    if m-1 not in bars or bars[m-1][3] != e["premium_paise"]:
        return dict(state="REFERENCE_NOT_VERIFIED")
    first = m + 1
    if horizon:
        end = min(end, first + horizon)
    if first not in bars or first >= end:
        return dict(state="ENTRY_UNPRICED")
    entry = bars[first][0] + tick
    order = dict(strategy=name, structure=max(0, e["structural_stop_paise"]), tick_paise=tick)
    stop = simulation.stop(order, entry)
    if not 0 < stop < entry or name == "S4" and entry*lot > 250000:
        return dict(state="INVALID_STOP_OR_BUDGET")
    managed = name in ("S1", "S2", "S6") and not legacy
    require(not managed or manager is not None, "MISSING_EXIT_CONTEXT")
    reason, peak, checks, quiet = None, entry, 0, []
    for i in range(first, end+1):
        if i not in bars:
            return dict(state="PATH_GAP", missing_minute=i)
        o, high, low, close, _ = bars[i]
        if reason or i == end:
            if o <= 2*tick:
                return dict(state="EXIT_UNPRICED")
            amounts = {}
            for k, suffix in [(1, ""), (2, "_stress")]:
                buy = entry + (k-1)*tick
                sale = o - k*tick
                fees = simulation.charges(s.symbol, {"brokerage": 20}, buy, sale, lot, s.at(i))
                amounts["fees"+suffix] = fees
                amounts["net"+suffix] = (sale-buy)*lot-fees
            if managed:
                amounts["exit_checks"] = checks
                amounts["quiet_future_cuts"] = quiet
            return dict(state="PRICED", entry=entry, exit=o-tick, first=first, last=i,
                        stop=stop, reason=reason or "TIME", **amounts)
        # A resting stop touched in the preceding minute has already exited above.
        # A structural cut at i + 10 seconds can sell no earlier than open i+1.
        if managed and i > first and i % 5 == 0:
            try:
                reason = manager.check(i, first, entry, stop)
            except MissingEvidence as exc:
                # Explicit flat exchange minutes with zero trades cause no new hint
                # in the live adapter. The old stop remains active. Never fill a hole.
                if str(exc) != "NO_CURRENT_FUTURE_TRADES":
                    return dict(state="EXIT_INPUT_GAP", missing_minute=i, detail=str(exc), exit_checks=checks)
                quiet.append(i)
            else:
                checks += 1
            if reason:
                continue
        if low <= stop:
            reason = "STOP"
        else:
            peak = max(peak, high)
            stop = simulation.peak_trail(name, entry, peak, 0, tick, stop)
            if close <= stop:
                reason = "TRAIL_CLOSE"
    raise AssertionError("no exit")


def score_event(db, root, e):
    s = Session(e["symbol"], e["day"])
    bars = series(db, root, e, s)
    manager = None
    if e["strategy"] in ("S1", "S2", "S6"):
        reference = (e["decision_ms"] - s.at(0))//60000 - 1
        if reference not in bars or bars[reference][3] != e["premium_paise"]:
            gap = dict(state="REFERENCE_NOT_VERIFIED")
            return dict(e, **gap, ten_minute=gap)
        try:
            manager = Management(db, root, s, e)
        except MissingEvidence as exc:
            gap = dict(state="EXIT_INPUT_GAP", detail=str(exc))
            return dict(e, **gap, ten_minute=gap)
    record = dict(e)
    if manager:
        record["thesis"] = manager.thesis
    if "reason" in record:
        record["entry_reason"] = record.pop("reason")
    return dict(record, **outcome(e, s, bars, manager=manager),
                ten_minute=outcome(e, s, bars, 10, manager=manager))


def summary(rows):
    priced = [r for r in rows if r["state"] == "PRICED"]
    pnls = [r["net"] for r in priced]
    return dict(signals=len(rows), states=dict(Counter(r["state"] for r in rows)),
                priced=len(priced), wins=sum(p > 0 for p in pnls), net=sum(pnls),
                net_stress=sum(r["net_stress"] for r in priced),
                fees=sum(r["fees"] for r in priced), best=max(pnls, default=None),
                worst=min(pnls, default=None))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    args = p.parse_args()
    db = MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3000).alphaforge
    def score(e):
        return score_event(db, args.root, e)

    rows = []
    for category in ("directional", "expiry"):
        events = json.loads((args.root/category/"candidates.json").read_text())
        rows.extend(map(score, events))
    variants = {}
    wide = args.root/"directional"/"wide"/"candidates.json"
    if wide.exists():
        variants["S2_wider_selection"] = [score(e) for e in json.loads(wide.read_text())]
    expiry = json.loads((args.root/"expiry"/"summary.json").read_text())
    for name, key in (("S3", "hold_pair"), ("S4", "2")):
        variants[name+"_"+key] = [score(e) for r in expiry
                                  for e in r["arms"].get(name, {}).get(key, {}).get("signals", [])]
    result = {}
    for period, start, end in [("expiry_all", "2024-11-25", "2026-12-24"),
                               ("recent", "2026-09-01", "2026-12-24"),
                               ("sep_nov", "2026-09-01", "2026-11-30"),
                               ("dec", "2026-12-01", "2026-12-24")]:
        result[period] = {}
        for name in (("S3", "S4") if period == "expiry_all" else ("S1", "S2", "S3", "S4", "S6")):
            for symbol in ("NIFTY", "SENSEX"):
                subset = [r for r in rows if r["strategy"] == name and r["symbol"] == symbol
                          and start <= r["day"] <= end]
                result[period][symbol+"_"+name] = dict(summary(subset),
                    ten_minute=summary([r["ten_minute"] for r in subset]))
    write(args.root/"outcomes.json", dict(units="paise", groups=result, events=rows, variants=variants))


if __name__ == "__main__":
    main()
