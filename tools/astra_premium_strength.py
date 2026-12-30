"""Read-only ASTRA premium strength study. Run python -B -m tools.astra_premium_strength ROOT OUT."""
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

IST = timezone(timedelta(minutes=330))
MINUTE = 60_000
DELAYS = (0, 1000, 5000, 10000)


def starts(at):
    end = at // MINUTE * MINUTE
    return [end - i * MINUTE for i in (3, 2, 1)]


def instant(iso):
    dt = datetime.fromisoformat(iso)
    if dt.utcoffset() != IST.utcoffset(None):
        raise ValueError("Expected IST bar")
    return int(dt.timestamp() * 1000)


def units(value):
    n = Decimal(str(value)) * 100
    if not n.is_finite() or n <= 0 or n != int(n):
        raise ValueError("Invalid price")
    return int(n)


def merge_bar(data, ts, bar):
    o, h, low, c = map(units, bar[:4])
    v = bar[4]
    if not (low <= min(o, c) <= max(o, c) <= h and v and v > 0 and int(v) == v):
        raise ValueError("Invalid option bar")
    row = (o, h, low, c, int(v))
    if data.setdefault(ts, row) != row:
        raise ValueError("Conflicting observations")


def closed_bars(db, r):
    from app.option_engine.terms import stamp
    day, at, expiry = r["day"], r["decision_ms"], r["expiry"]
    sym, token, key = r["symbol"], r["instrument_key"], r["contract_key"]
    times = starts(at)
    if (key != token + "|" + expiry or day > expiry or r["side"] not in ("CE", "PE")
            or datetime.fromtimestamp(times[0]/1000, IST).date().isoformat() != day):
        raise ValueError("Invalid frozen contract or timestamp")
    aliases = [token, token + "|" + datetime.fromisoformat(expiry).strftime("%d-%m-%Y")]
    terms = dict(underlying=sym, expiry_date=expiry, strike=r["strike"])
    pair = list(db.option_contracts.find(terms))
    owned = [t for t in pair if t["side"] == r["side"]]
    if not owned or not all(t["instrument_key"] in aliases and t["lot_size"] == r["lot"]
                           and t.get("contract_key", key) == key for t in owned):
        raise ValueError("Contract or lot mismatch")
    seen = [stamp(t.get("first_seen_at")) for t in pair]
    if len(pair) != 2 or {t["side"] for t in pair} != {"CE", "PE"}:
        pair_reason = "pair_count"
    elif not all(seen):
        pair_reason = "missing_one_clock" if any(seen) else "missing_both_clocks"
    elif max(seen) > at:
        pair_reason = "late"
    else:
        pair_reason = "dated_clocks"

    spot, option = {}, {}
    for t in db.candles_1m.find(dict(instrument=sym, ts={"$in": times})):
        ts = t["ts"]
        if ts in spot or t.get("bar_end_ms", ts+MINUTE) != ts+MINUTE:
            raise ValueError("Conflicting index bar")
        spot[ts] = units(t["close"])
    for t in db.options_1m.find(dict(**terms, side=r["side"], instrument_key={"$in": aliases},
                                     ts={"$in": times})):
        ts = t["ts"]
        if (t.get("contract_key", key) != key or t.get("bar_end_ts", ts+MINUTE) != ts+MINUTE
                or instant(t["datetime"]) != ts):
            raise ValueError("Dated option mismatch")
        merge_bar(option, ts, [t[k] for k in ("open", "high", "low", "close", "volume")])
    missing = len(times) - len(option)
    for bar in r["archive"]:
        ts = instant(bar[0])
        if ts not in times:
            raise ValueError("Unexpected archive time")
        merge_bar(option, ts, bar[1:])
    if set(times) != set(option) or set(times) != set(spot):
        raise ValueError(f"Incomplete closed bars for {key} {at}")
    return dict(spot=[spot[t] for t in times], premium=[option[t][3] for t in times],
                archive_minutes=missing, pair_reason=pair_reason,
                grid=[all(p % 5 == 0 for p in option[t][:4]) for t in times])


def clock_copy(rows, delay):
    """Only fill absent receipts on research copies. Keep existing timestamps, even late ones."""
    return [dict(t, received_at_ms=t["captured_at_ms"]+delay)
            if t.get("received_at_ms") is None else t for t in rows]


def insert_upper(rows):
    """Sensitivity only. The recorder calls insert_one after fetch. ObjectId precision is 1 s."""
    return [dict(t, received_at_ms=int(t["_id"].generation_time.timestamp())*1000+999)
            for t in rows]


def snapshots(db, r):
    from app.option_engine import flow_shadow as flow
    from app.option_engine.terms import MissingEvidence
    s, at = flow.Session(r["symbol"], r["day"]), r["decision_ms"]
    query = dict(instrument=s.symbol, expiry_date=r["expiry"], session_date=s.day,
                 ts={"$gte": at-330_000, "$lte": at}, captured_at_ms={"$lte": at})
    projection = dict.fromkeys(("instrument", "underlying_key", "expiry_date", "session_date", "source",
                                "ts", "received_at_ms", "captured_at_ms", "requested_expiry_date", "spot"), 1)
    projection["strikes"] = {"$filter": {"input": "$strikes", "as": "leg",
                                        "cond": {"$eq": ["$$leg.strike", r["strike"]]}}}
    raw = list(db.chain_snapshots.aggregate([{"$match": query}, {"$project": projection}], maxTimeMS=5000))
    if not raw:
        exists = db.chain_snapshots.find_one(dict(instrument=s.symbol, session_date=s.day), {"_id": 1})
        return dict(clock="outside_window" if exists else "no_chain_day")
    try:
        p = flow.premium(s, r, at, raw)
        clock = "receipt"
    except MissingEvidence:
        if any(t.get("received_at_ms") is not None for t in raw):
            raise ValueError("Unresolved receipt or mixed clocks")
        delayed = []
        for delay in DELAYS:
            try:
                delayed.append(flow.premium(s, r, at, clock_copy(raw, delay)))
            except MissingEvidence:
                delayed.append(None)
        p = delayed[1]
        if not p:
            return dict(clock="incomplete_capture")
        clock = "capture_only"
    out = dict(clock=clock, chain_keep=p["outpaced"], chain_delta=p["prior_delta"],
               chain_change=p["premium_change"], chain_spot_change=p["spot_change"],
               chain_age_ms=p["age_ms"] + (0 if clock == "receipt" else 1000))
    # Separate check with a coarse clock. Never replace genuine timestamps in the main test.
    upper = insert_upper(raw)
    if all(0 <= t["received_at_ms"]-t["captured_at_ms"] <= 10_000 for t in upper):
        try:
            bounded = flow.premium(s, r, at, upper)
        except MissingEvidence:
            pass
        else:
            out["upper_keep"] = bounded["outpaced"]
            out["upper_before"] = all(t["received_at_ms"] <= at for t in upper)
            if clock == "receipt":
                out["upper_covers"] = all(a["received_at_ms"] <= b["received_at_ms"]
                                          for a, b in zip(raw, upper))
    if clock == "capture_only":
        out["same_triple"] = all(result and
            [t-delay for t in result["received_ms"]] == [t-1000 for t in p["received_ms"]]
            for delay, result in zip(DELAYS, delayed))
        for delay, result in zip(DELAYS, delayed):
            out["capture_"+str(delay)] = result and result["outpaced"]
    return out


def prior_delta(r, ts, spot, price):
    from app.live.greeks import compute_greeks
    years = (instant(r["expiry"]+"T15:30:00+05:30")-ts)/(365*86_400_000)
    g = compute_greeks(spot/100, r["strike"], years, price/100, r["side"] == "CE", rate=0.065)
    if g and g["confidence"] == "ok" and 0 < abs(g["delta"]) <= 1:
        return g["delta"]


def worker():
    from pymongo import MongoClient
    with MongoClient(os.environ["MONGO_URL"], retryWrites=False) as client:
        db = client[os.environ["DB_NAME"]]
        for r in json.load(sys.stdin):
            bars = closed_bars(db, r)
            deltas = [prior_delta(r, ts+MINUTE, bars["spot"][i], bars["premium"][i])
                      for i, ts in enumerate(starts(r["decision_ms"])[:2])]
            print(json.dumps(dict(**bars, **snapshots(db, r), deltas=deltas), allow_nan=False))

def minute_rules(side, p0, p1, s0, s1, delta):
    """Integer paise. Floor and ceiling bound every possible signed model delta."""
    if side not in ("CE", "PE") or min(p0, p1, s0, s1) <= 0:
        raise ValueError("Invalid prices or side")
    gain, move = p1-p0, s1-s0
    adjusted = move if side == "CE" else -move
    if delta is not None and not 0 < (delta if side == "CE" else -delta) <= 1:
        raise ValueError("Wrong delta sign")
    rules = {name: gain*100 > p0 and 4*gain > q*adjusted
             for q, name in enumerate(("floor", "d25", "d50", "d75", "d100"))}
    rules["model"] = None if delta is None else gain*100 > p0 and gain > move*delta
    rules["decisive"] = rules["floor"] if rules["floor"] == rules["d100"] else None
    return rules


def frozen(root):
    from tools.astra_flow_retrospective import load
    history = root/"astra-history-20261224"
    rows = load(history, root/"astra-history-20261225/pullback/setups.csv",
                root/"astra-live-study-20261224/setups.csv")
    path = root/"astra-history-20261226/flow-events.jsonl"
    manifest = json.loads((root/"astra-retention/astra-history-20261226.json").read_text())
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest[path.name]:
        raise ValueError("Changed Flow ledger")
    def key(r):
        return r["group"], r["strategy"], r["contract_key"], r["decision_ms"]
    old = {key(x): x for x in map(json.loads, path.read_text(encoding="utf-8-sig").splitlines())}
    selected, requests = [], []
    for r in rows:
        if r["group"] not in ("Baseline", "S3 pullback", "S4 rejection"):
            continue
        original = old[key(r)]
        if any(original[k] != v for k, v in r.items()):
            raise ValueError("Mismatch against frozen candidate")
        selected.append(original)
        request = {k: v for k, v in r.items() if k not in ("base", "ten", "stress")}
        file = history/"options"/f"{r['symbol']}-{r['day']}.json"
        bars = json.loads(file.read_text(encoding="utf-8-sig")).get(r["contract_key"], []) if file.exists() else []
        request["archive"] = [x for x in bars if instant(x[0]) in starts(r["decision_ms"])]
        requests.append(request)
    return selected, requests


def evaluate(original, evidence):
    p, s, d = evidence["premium"], evidence["spot"], evidence["deltas"]
    old = original["premium"]
    clock = evidence["clock"]
    if old["state"] == "OBSERVED" and (clock != "receipt" or
            old["outpaced"] != evidence["chain_keep"] or old["prior_delta"] != evidence["chain_delta"]
            or old["age_ms"] != evidence["chain_age_ms"]):
        raise ValueError("Original premium evidence changed")
    case = {k: v for k, v in original.items() if k in
             ("group", "symbol", "strategy", "day", "side", "contract_key", "strike", "decision_ms",
              "expiry", "lot", "base", "ten", "stress")}
    case.update(original_state=old["state"], decision_ist=datetime.fromtimestamp(
        original["decision_ms"]/1000, IST).isoformat(), **{k: v for k, v in evidence.items()
        if k not in ("spot", "premium", "grid", "deltas") and not k.startswith("capture_")})
    case.update(grid_ok=all(evidence["grid"][1:]), lag_grid_ok=all(evidence["grid"][:2]))
    if original["base"] is not None and not all(evidence["grid"]):
        raise ValueError("Off-grid option bar in priced study")
    for i, tag in enumerate(("early", "prior", "latest")):
        case[tag+"_premium"] = p[i]
        case[tag+"_spot"] = s[i]
    rules = {}
    for name in ("receipt", "capture_only"):
        rules[name] = evidence["chain_keep"] if clock == name else None
    if clock == "capture_only":
        rules["insert_bound"] = evidence.get("upper_keep") if evidence.get("upper_before") else None
        rules["stable_triple"] = evidence["chain_keep"] if evidence["same_triple"] else None
    else:
        rules["insert_bound"] = rules["stable_triple"] = None
    for delay in DELAYS:
        name = "capture_"+str(delay)
        rules[name] = evidence.get(name)
    for i, prefix in ((1, ""), (0, "lag_")):
        case[prefix+"model_delta"] = d[i]
        scores = minute_rules(original["side"], p[i], p[i+1], s[i], s[i+1], d[i])
        rules.update({prefix+k: v for k, v in scores.items()})
    return dict(**case, rules=rules)


def write_csv(file, rows):
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with file.open("x", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def report(rows):
    from tools.astra_flow_retrospective import compare
    for group in sorted({r["group"] for r in rows}):
        cohort = [r for r in rows if r["group"] == group]
        print(group, len(cohort), Counter((r["original_state"], r["clock"]) for r in cohort))
        print("Pair gaps", Counter(r["pair_reason"] for r in cohort if r["original_state"] == "NO_DATED_PAIR"))
        for symbol in ("NIFTY", "SENSEX", "Both"):
            selected = [r for r in cohort if symbol in ("Both", r["symbol"])]
            for rule in rows[0]["rules"]:
                for cost in ("base", "stress", "ten"):
                    summary = compare(selected, rule, cost)
                    if summary["priced"]:
                        yield dict(group=group, symbol=symbol, rule=rule, cost=cost, **summary)


def main(root, out):
    selected, requests = frozen(root)
    raw = subprocess.run(["docker", "exec", "-i", "alphaforge_backend", "python", "-B", "-c",
                          Path(__file__).read_text(encoding="utf-8-sig"), "--worker"],
                         input=json.dumps(requests), text=True, encoding="utf-8", stdout=subprocess.PIPE, check=True)
    rows = [evaluate(r, json.loads(line)) for r, line in zip(selected, raw.stdout.splitlines(), strict=True)]
    stats = list(report(rows))
    out.mkdir(exist_ok=False)
    write_csv(out/"premium-cases.csv", [{**{k: v for k, v in r.items() if k != "rules"},
                                       **r["rules"]} for r in rows])
    write_csv(out/"premium-filters.csv", stats)


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    else:
        main(*map(Path, sys.argv[1:]))
