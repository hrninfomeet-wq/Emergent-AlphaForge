"""Offline, read-only Flow ablation. See docs/astra/flow-retrospective-20261226.md."""
import argparse
import csv
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

IST = timezone(timedelta(minutes=330))
SCENARIOS = ("base", "stress", "ten")
FILTERS = ("premium", "liquidity", "hold", "fade", "pressure", "all")


def money(value):
    if value in ("", None):
        return None
    n = Decimal(value)*100
    if n != int(n):
        raise ValueError("Fractional paise")
    return int(n)


def minute(hm):
    h, m = map(int, hm.split(":"))
    return 60*h + m


def load(root, pullback, rejection):
    path = root / "report/signals.csv"
    manifest = {p: h for h, p in (line.split(maxsplit=1) for line in
                (root/"SHA256SUMS.txt").read_text(encoding="utf-8-sig").splitlines() if line)}
    for filename in ("report/signals.csv", "outcomes.json"):
        if hashlib.sha256((root/filename).read_bytes()).hexdigest() != manifest[filename]:
            raise ValueError("Historical file changed: "+filename)
    outcomes = json.loads((root/"outcomes.json").read_text(encoding="utf-8-sig"))
    stamps = {}
    for arm, signals in [("Baseline", outcomes["events"]), *outcomes["variants"].items()]:
        for s in signals:
            at = datetime.fromtimestamp(s["decision_ms"]/1000, IST)
            assert at.date().isoformat() == s["day"]
            stamps[(arm, s["day"], s["strategy"], s["contract_key"], at.hour*60+at.minute)] = s["decision_ms"]
    rows = []

    def add(group, day, sym, strategy, m, side, key, strike, lot, base, stress, ten, first, last,
            entry, sale, fees, at=None):
        if base is not None:
            if not (m < first < last and (sale-entry)*lot-fees == base):
                raise ValueError("Unreconciled trade "+str((day, sym, m)))
        token, expiry = key.rsplit("|", 1)
        if at is None:
            # S5, S3 controlled pullback and S4 rejection all cut at close + 10 seconds.
            assert strategy in ("S3", "S5") or group == "S4 rejection"
            at = int(datetime.fromisoformat(day).replace(tzinfo=IST).timestamp()*1000)+m*60000+10000
        rows.append(dict(group=group, day=day, symbol=sym, strategy=strategy, decision_ms=at, side=side,
                         contract_key=key, instrument_key=token, strike=float(strike), lot=lot,
                         expiry=expiry, base=base, stress=stress, ten=ten))

    with path.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            m, name, day, group, key = minute(r["signal_minute_ist"]), r["strategy"], r["date"], r["scenario"], r["contract"]
            stamp = stamps[(group, day, name, key, m)] if name != "S5" else None
            add(group, day, r["symbol"], name, m, r["side"], key, r["strike"], int(r["quantity"]),
                money(r["net_inr"]), money(r["stress_net_inr"]), money(r["ten_minute_net_inr"]),
                minute(r["entry_ist"]) if r["entry_ist"] else None, minute(r["exit_ist"]) if r["exit_ist"] else None,
                money(r["entry_inr"]), money(r["exit_inr"]), money(r["costs_inr"]), stamp)
    with pullback.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            assert r["family"] == "controlled_pullback"
            val = lambda k: int(r[k]) if r.get(k) else None
            add("S3 pullback", r["day"], r["symbol"], "S3", val("minute"), r["side"], r["contract_key"],
                r["strike"], val("lot_size"), val("net"), val("net_stress"), None, val("first"), val("last"),
                val("entry"), val("exit"), val("fees"))
    with rejection.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if (r["arm"], r["variant"], r["book_ticks_per_side"], r["cap"]) != ("S4","rejection","1","10min"):
                continue
            add("S4 rejection", r["date"], r["index"], "S4", minute(r["decision_ist"]), r["side"],
                r["contract"], r["strike"], int(r["quantity"]), money(r["net_inr"]),
                money(r["stress_net_inr"]), None, minute(r["entry_ist"]) if r["entry_ist"] else None,
                minute(r["exit_ist"]) if r["exit_ist"] else None, money(r["entry_inr"]),
                money(r["exit_inr"]), money(r["fees_inr"]))
    ids = [(x["group"], x["strategy"], x["contract_key"], x["decision_ms"]) for x in rows]
    if len(set(ids)) != len(rows):
        raise ValueError("Repeated candidate")
    return rows


def verdict(p, b):
    """True means retain. Missing inputs never cast a vote."""
    result = dict.fromkeys(FILTERS)
    if p["state"] == "OBSERVED":
        result["premium"] = p["outpaced"]
    if b["state"] == "OBSERVED":
        result.update(liquidity=b["bid_lot"] and b["ask_lot"] and b["spread_bp"] <= 45,
                      hold=b["bid_holding"], fade=b["opposite_fading"])
        if b["depth"] is not None:
            result["pressure"] = (b["pressure"] >= .1 and
                                  round(b["pressure"]-b["opposing_pressure"], 4) >= .18 and b["depth"] >= -.15)
    if all(result[k] is not None for k in FILTERS[:-1]):
        result["all"] = all(result[k] for k in FILTERS[:-1])
    return result


def compare(rows, rule, cost):
    priced = [x for x in rows if x[cost] is not None]
    valid = [x for x in priced if x["rules"][rule] is not None]
    blocked = [x for x in valid if not x["rules"][rule]]
    def net(xs):
        return sum(x[cost] for x in xs)
    change_by_day = Counter()
    for x in blocked:
        change_by_day[x["day"]] -= x[cost]
    return dict(total=len(rows), priced=len(priced), usable=len(valid), unmatched=len(priced)-len(valid),
                sessions=len({x["day"] for x in valid}), wins=sum(x[cost] > 0 for x in valid),
                losses=sum(x[cost] < 0 for x in valid), missed=sum(x[cost] > 0 for x in blocked),
                avoided=sum(x[cost] < 0 for x in blocked), blocked=len(blocked),
                before=net(valid), after=net(valid)-net(blocked), change=-net(blocked),
                excluding_best=-net(blocked)-max([0, *change_by_day.values()]))


def export_cases(rows, file):
    """Compact review sheet. Empty cells are unavailable, never a zero return."""
    def amount(x):
        return "" if x is None else f"{x/100:.2f}"
    cases = []
    for row in rows:
        p, b = row["premium"], row["book"]
        case = dict(cohort=row["group"], index=row["symbol"], strategy=row["strategy"],
                    decision_ist=datetime.fromtimestamp(row["decision_ms"]/1000, IST).isoformat(timespec="milliseconds"),
                    strike=row["strike"], side=row["side"], expiry=row["expiry"], contract=row["contract_key"],
                    premium_input=p["state"], book_input=b["state"],
                    premium_change_inr=p.get("premium_change"), implied_change_inr=p.get("implied_change"),
                    chain_age_ms=p.get("age_ms"), spread_bp=b.get("spread_bp"),
                    book_age_ms=b.get("age_ms"), pressure=b.get("pressure"),
                    opposite_pressure=b.get("opposing_pressure"), depth=b.get("depth"))
        case.update({f"{k}_filter": "" if v is None else "retain" if v else "block" for k, v in row["rules"].items()})
        case.update(offer_screen=row.get("entry_check", row.get("offer_screen", "")),
                    simulated_net_inr=amount(row["base"]), stressed_net_inr=amount(row["stress"]),
                    ten_min_net_inr=amount(row["ten"]))
        cases.append(case)
    with file.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=list(cases[0]))
        writer.writeheader()
        writer.writerows(cases)


def attach(db, row):
    """Use dated warehouse contracts in lieu of the pruned daily cache. No synthetic receipt clock."""
    from app.option_engine import flow_shadow as flow
    from app.option_engine.terms import MissingEvidence, stamp, require
    s, at = flow.Session(row["symbol"], row["day"]), row["decision_ms"]
    result = dict(row)
    pair = list(db.option_contracts.find(dict(underlying=s.symbol, expiry_date=row["expiry"],
                     strike=row["strike"])).limit(3))
    try:
        require(len(pair) == 2 and {r["side"] for r in pair} == {"CE", "PE"}
                and all(0 < stamp(r.get("first_seen_at")) <= at
                        and r["underlying_key"] == s.index_key
                        and r["contract_key"].rsplit("|", 1)[-1] == row["expiry"]
                        and r["instrument_key"].split("|")[:2] == r["contract_key"].split("|")[:2]
                        and r["instrument_key"].startswith(s.study.segment+"|")
                        for r in pair), "NO_DATED_PAIR")
        own, opp = sorted(pair, key=lambda x: x["side"] != row["side"])
        lot, token, other = own["lot_size"], row["instrument_key"], opp["contract_key"].rsplit("|", 1)[0]
        require(own["contract_key"] == row["contract_key"] and token != other
                and lot > 0 and lot == opp["lot_size"] == row.get("lot", lot), "WRONG_PAIR")
    except MissingEvidence as exc:
        p = b = {"state": str(exc)}
    else:
        # Use the same three latest *received* snapshots as the installed reader.
        query = dict(instrument=s.symbol, expiry_date=row["expiry"], session_date=s.day,
                     ts={"$gte": at-330_000, "$lte": at}, received_at_ms={"$lte": at})
        projection = dict.fromkeys(("instrument", "underlying_key", "expiry_date", "session_date", "source",
                                    "ts", "received_at_ms", "captured_at_ms", "requested_expiry_date", "spot"), 1)
        projection["strikes"] = {"$filter": {"input": "$strikes", "as": "leg",
                                            "cond": {"$eq": ["$$leg.strike", row["strike"]]}}}
        snapshots = list(db.chain_snapshots.aggregate([
            {"$match": query}, {"$sort": {"received_at_ms": -1}}, {"$limit": 3}, {"$project": projection}
        ], maxTimeMS=3500))
        try:
            p = flow.premium(s, row, at, snapshots)
        except MissingEvidence as exc:
            p = {"state": str(exc)}
        # Remaining archived frames only. Upserts can remove an earlier observation.
        query = dict(instrument_key={"$in": [s.index_key, token, other]},
                     ts={"$gte": at-95_000, "$lte": at+1000},
                     ingest_ts={"$gte": at-35_000, "$lte": at})
        ticks = list(db.ticks.find(query).hint([("instrument_key", 1), ("ts", 1)]).limit(2001).max_time_ms(3500))
        try:
            require(len(ticks) < 2001, "OVERSIZE_WINDOW")
            require(all(stamp(r.get("stored_at")) for r in ticks), "NO_STORAGE_CLOCK")
            b = flow.liquidity(s, token, other, lot, at, ticks)
        except MissingEvidence as exc:
            b = {"state": str(exc)}
        if row["group"] != "Recorded" and (p["state"] == "OBSERVED" or b["state"] == "OBSERVED"):
            from scripts.astra_history_recorded import archived_quotes
            # Supplemental price eligibility at the simulated cut. No actual master or fill implied.
            check = archived_quotes(db, dict(row, tick_paise=5), at)
            result["offer_screen"] = check["reason"]
    result.update(premium=p, book=b, rules=verdict(p, b))
    return result


def worker():
    from pymongo import MongoClient
    from scripts.astra_history_recorded import sessions, audit
    historical = json.load(sys.stdin)
    with MongoClient(os.environ["MONGO_URL"], retryWrites=False, socketTimeoutMS=20000) as client:
        db = client[os.environ["DB_NAME"]]
        for s in sessions(db):
            if s.day > "2026-12-24":
                continue
            report = audit(db, s, quotes=True)
            for e in report["signals"]:
                key = e["contract_key"]
                token, expiry = key.rsplit("|", 1)
                eligibility = e.get("archived_price_check", {}).get("reason")
                if not eligibility:
                    eligibility = "NO_JOINT_MINUTE" if not e["both_journals_ms"] else "UNVERIFIED"
                historical.append(dict(group="Recorded", symbol=s.symbol, day=s.day,
                    strategy=e["strategy"], decision_ms=e["decision_ms"], strike=e["strike"], side=e["side"],
                    instrument_key=token, contract_key=key, expiry=expiry, base=None, stress=None, ten=None,
                    event_id=e["id"], entry_check=eligibility, both_journals_ms=e["both_journals_ms"]))
        for row in historical:
            print(json.dumps(attach(db, row), allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("pullback", type=Path)
    parser.add_argument("rejection", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = load(args.history, args.pullback, args.rejection)
    raw = subprocess.run(["docker", "exec", "-i", "alphaforge_backend", "python", "-B", "-c",
                          Path(__file__).read_text(encoding="utf-8-sig"), "--worker"],
                         input=json.dumps(rows), text=True, encoding="utf-8", stdout=subprocess.PIPE, check=True)
    enriched = [json.loads(line) for line in raw.stdout.splitlines()]
    assert len(enriched) >= len(rows)
    report = []
    for group in sorted({r["group"] for r in enriched}):
        for symbol in ["NIFTY", "SENSEX", "Both"]:
            subset = [r for r in enriched if r["group"] == group and symbol in ("Both", r["symbol"])]
            if not subset:
                continue
            for k in FILTERS:
                for cost in SCENARIOS:
                    report.append(dict(group=group, symbol=symbol, rule=k, cost=cost, **compare(subset, k, cost)))
    args.output.mkdir(exist_ok=True, parents=True)
    export_cases(enriched, args.output/"flow-cases.csv")
    (args.output/"flow-events.jsonl").write_text(raw.stdout, encoding="utf-8")
    with (args.output/"flow-filters.csv").open("w", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(report[0]))
        out.writeheader()
        out.writerows(report)
    print("Input hashes", [hashlib.sha256(p.read_bytes()).hexdigest()
          for p in [args.history/"report/signals.csv", args.pullback, args.rejection]])
    for g in sorted({r["group"] for r in enriched}):
        group = [r for r in enriched if r["group"] == g]
        print(g, len(group), dict(Counter(x["premium"]["state"] for x in group)),
              dict(Counter(x["book"]["state"] for x in group)))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    else:
        main()
