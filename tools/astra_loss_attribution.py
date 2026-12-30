"""Attribute the frozen ASTRA loss. No new Greek estimates, production writes or fetching.

python -B -m tools.astra_loss_attribution ROOT [--paths]
All monetary values printed are integer paise per original dated lot.
"""
from collections import Counter, defaultdict
import csv
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

SPLIT = "2026-09-01"
BASE = "Baseline"


def verified(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Study file changed: "+path.name)
    return data.decode("utf-8-sig")


def summaries(rows):
    """Adverse tick costs already appear inside the historical execution prices."""
    priced = [r for r in rows if r["base"] is not None]
    if not priced:
        return dict(signals=len(rows), priced=0)
    def total(name):
        return sum(x[name] for x in priced)
    net, fees, slip = total("base"), total("fees"), total("slip")
    by_day = Counter()
    for r in priced:
        by_day[r["day"]] += r["base"]
    return dict(signals=len(rows), priced=len(priced), wins=sum(r["base"] > 0 for r in priced),
                movement=net+fees+slip, slip=slip, fees=fees, net=net, two_ticks=total("stress"),
                ten=total("ten") if all(r["ten"] is not None for r in priced) else None,
                ex_best_day=net-max(0, max(by_day.values())),
                ex_best_trade=net-max(0, max(r["base"] for r in priced)),
                gains=sum(max(0, r["base"]) for r in priced), losses=sum(min(0, r["base"]) for r in priced))


def account(r, outcome, flag):
    if flag not in ("True", "False", ""):
        raise ValueError("Bad frozen label")
    result = dict(r, kept=flag == "True" if flag else None)
    if r["base"] is not None:
        first, last, entry, sale, cost, reason = outcome
        if not (0 < first < last and (sale-entry)*r["lot"]-cost == r["base"]):
            raise ValueError("Exit or fee mismatch")
        result.update(first=first, last=last, entry=entry, sale=sale, reason=reason, fees=cost,
                      slip=2*5*r["lot"])
    return result


def ledger(root):
    from tools.astra_flow_retrospective import load, money, minute, IST
    h = root/"astra-history-20261224"
    p = root/"astra-history-20261225/pullback/setups.csv"
    a = root/"astra-live-study-20261224/setups.csv"
    m = root/"astra-live-study-20261226/premium-cases.csv"
    for file in (p, a, m):
        name = file.relative_to(root).parts[0]
        checks = json.loads((root/"astra-retention"/(name+".json")).read_text())
        verified(file, checks[file.relative_to(root/name).as_posix()])
    frozen = load(h, p, a)
    def read(file):
        with file.open(encoding="utf-8-sig") as stream:
            return list(csv.DictReader(stream))
    def key(r):
        return r["group"], r["strategy"], r["contract_key"], int(r["decision_ms"])
    flags = read(m)
    models = {key(r):r for r in flags}
    # Scoring assigns the exit to 'reason'. Restore original expiry triggers from their source.
    origin = h/"expiry/candidates.json"
    manifest = {name: digest for digest, name in (s.split(maxsplit=1) for s in
                (h/"SHA256SUMS.txt").read_text(encoding="utf-8-sig").splitlines() if s)}
    expiry = json.loads(verified(origin, manifest["expiry/candidates.json"]))
    entries = {key(dict(r, group=BASE)):r["reason"] for r in expiry}
    if len(entries) != len(expiry):
        raise ValueError("Repeated expiry decision")
    outcomes = {}
    def record(group, strategy, day, token, step, amounts):
        k = group, strategy, day, token, step
        if k in outcomes:
            raise ValueError("Duplicate execution")
        outcomes[k] = amounts
    for group, path in ((BASE, h/"report/signals.csv"), ("S4 rejection", a)):
        for x in read(path):
            if group == BASE:
                if x["scenario"] != group:
                    continue
                st, when, fee = x["strategy"], x["signal_minute_ist"], x["costs_inr"]
            else:
                if (x["arm"], x["variant"], x["book_ticks_per_side"], x["cap"]) != ("S4","rejection","1","10min"):
                    continue
                st, when, fee = "S4", x["decision_ist"], x["fees_inr"]
            record(group, st, x["date"], x["contract"], minute(when),
                   (minute(x["entry_ist"]), minute(x["exit_ist"]), money(x["entry_inr"]),
                    money(x["exit_inr"]), money(fee), x["outcome"]) if x["net_inr"] else None)
    for x in read(p):
        record("S3 pullback", "S3", x["day"], x["contract_key"], int(x["minute"]),
               (*[int(x[k]) for k in ("first","last","entry","exit","fees")], x["reason"]) if x["net"] else None)
    if len(flags) != len(models) or len(models) != len(outcomes):
        raise ValueError("Duplicate or missing study rows")
    result = []
    for r in frozen:
        if r["group"] not in (BASE, "S3 pullback", "S4 rejection"):
            continue
        label = models.pop(key(r))
        for f in ("day", "symbol", "side", "lot", "base", "stress", "ten"):
            if ("" if r[f] is None else str(r[f])) != label[f]:
                raise ValueError("Frozen input differs: "+f)
        dt = datetime.fromtimestamp(r["decision_ms"]/1000, IST)
        outcome = outcomes.pop((r["group"], r["strategy"], r["day"], r["contract_key"], dt.hour*60+dt.minute))
        if (outcome is None) != (r["base"] is None):
            raise ValueError("Changed pricing status")
        case = account(r, outcome, label["model"] if r["group"] == BASE else "")
        if r["group"] == BASE and r["strategy"] == "S4":
            case["trigger"] = entries.pop(key(r))
        result.append(case)
    if outcomes or models or entries:
        raise ValueError("Unreconciled ledger")
    return result


def split(rows, *fields):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[f] for f in fields)].append(r)
    return sorted(groups.items())


def report(rows):
    baseline = [r for r in rows if r["group"] == BASE]
    if any(r["kept"] is None for r in baseline if r["base"] is not None):
        raise ValueError("Unclassified priced row")
    for r in rows:
        r["period"] = "early" if r["day"] < SPLIT else "recent"
    for label, cohort in (("original", baseline), ("old_filter", [x for x in baseline if x["kept"]])):
        for fields in ((), ("symbol",), ("strategy",), ("strategy","symbol"), ("period",),
                       ("strategy","symbol","period")):
            for keys, subset in split(cohort, *fields):
                print(label, *keys, json.dumps(summaries(subset)))
    for keys, subset in split([x for x in rows if x["group"] != BASE], "group", "symbol"):
        print(*keys, json.dumps(summaries(subset)))
    for keys, subset in split([x for x in baseline if x["strategy"] == "S4"], "symbol", "trigger", "reason"):
        print("Theta", *keys, json.dumps(summaries(subset)))
    return baseline


def s5_exit(bars, first, entry, end=910):
    """Independent bar replay. Intrabar order is unknown. Never trail from a high after a stop."""
    def tick(p):
        return (p+4)//5*5
    floor, stage, peak = tick((entry*65+99)//100), "initial", entry
    for m in range(first, end):
        _, high, low, close = bars[m]
        if low <= floor:
            return m+1, "STOP", stage, floor, peak
        peak = max(peak, high)
        if 5*peak >= 9*entry:
            stage, floor = "peak", tick(peak*80//100)
        elif 5*peak >= 7*entry:
            stage, floor = "breakeven", entry
        if close <= floor:
            return m+1, "TRAIL_CLOSE", stage, floor, peak
    return end, "TIME_EXIT", "time", floor, peak


def path_input(root, rows):
    h = root/"astra-history-20261224"
    manifest = {p: v for v, p in (line.split(maxsplit=1) for line in
                (h/"SHA256SUMS.txt").read_text(encoding="utf-8-sig").splitlines() if line)}
    def read(rel):
        return json.loads(verified(h/rel, manifest[rel]))
    out = []
    for r in rows:
        if r["strategy"] != "S5":
            continue
        folder = "s5/earlier" if r["day"] < SPLIT else "evaluation/s5"
        name = f"{r['symbol']}-{r['day']}.json"
        source = read(folder+"/"+name)
        rec, = [e for e in source["signals"] if e["key"] == r["contract_key"] and e["minute"]+1 == r["first"]]
        if rec["base_cost"]["net_paise"] != r["base"] or source["expiry"] != r["expiry"]:
            raise ValueError("Wrong S5 signal")
        out.append(dict(r, ref=round(rec["base"]*100), trigger=round(rec["premium"]*100),
                        discovery=source["discovery_bars"], dte=source["dte"]))
    return out


def paths(db, r):
    from app.option_engine.config import Session
    from app.option_engine.terms import paise
    s = Session(r["symbol"], r["day"])
    first, last = r["first"], r["last"]
    key, token, exp = r["contract_key"], r["instrument_key"], r["expiry"]
    aliases = [token, token+"|"+datetime.fromisoformat(exp).strftime("%d-%m-%Y")]
    bars = {}
    horizon = first+10
    query = dict(underlying=s.symbol, instrument_key={"$in": aliases}, expiry_date=exp, side=r["side"],
                 strike=r["strike"], ts={"$gte": s.at(first-2), "$lte": s.at(max(last, horizon))})
    for t in db.options_1m.find(query, {"_id":0}).hint([("instrument_key", 1), ("ts", 1)]):
        m, err = divmod(t["ts"]-s.at(0), 60000)
        if err or t.get("contract_key", key) != key or m in bars or t.get("bar_end_ts", s.at(m+1)) != s.at(m+1):
            raise ValueError("Invalid contract or bar identity")
        prices = tuple(paise(t[k]) for k in ("open", "high", "low", "close"))
        o, h, low, c = prices
        if 0 < low <= min(o,c) <= max(o,c) <= h and t["volume"] > 0 and all(p%5 == 0 for p in prices):
            bars[m] = prices
    if (bars[first-2][3] != r["trigger"] or r["trigger"]*2 < r["ref"]*3 or
            bars[first][0]+5 != r["entry"] or bars[last][0]-5 != r["sale"]):
        raise ValueError("Price path changed for "+key)
    exit_min, reason, stage, floor, _ = s5_exit(bars, first, r["entry"])
    if (exit_min, reason) != (last, r["reason"]):
        raise ValueError("Exit replay mismatch")
    spot = {t["ts"]: paise(t["open"]) for t in db.candles_1m.find(
        dict(instrument=s.symbol, ts={"$in":[s.at(first), s.at(horizon)]}), {"ts":1, "open":1})}
    diag = dict(stage=stage, overshoot=(floor-r["sale"])*r["lot"] if stage != "time" else None,
                faded=bars[first][0]*2 < r["ref"]*3, plus10=None, aligned=None,
                gross_risk=(r["entry"]-(r["entry"]*65+499)//500*5)*r["lot"])
    if horizon in bars and len(spot) == 2 and min(spot.values()) > 0:
        sign = 1 if r["side"] == "CE" else -1
        diag.update(plus10=bars[horizon][0]-bars[first][0],
                    aligned=sign*(spot[s.at(horizon)]-spot[s.at(first)]))
    return diag


def path_report(rows):
    raw = subprocess.run(["docker","exec","-i","alphaforge_backend","python","-B","-c",
                          Path(__file__).read_text(encoding="utf-8-sig"), "--worker"],
                         input=json.dumps(rows), text=True, encoding="utf-8", capture_output=True)
    if raw.returncode:
        raise RuntimeError(raw.stderr[-1000:])
    for r, line in zip(rows, raw.stdout.splitlines(), strict=True):
        r.update(json.loads(line))
    for fields in (("stage",), ("symbol","stage"), ("period","stage"), ("symbol","period"),
                   ("symbol","period","dte"), ("symbol","dte"), ("faded",), ("symbol","faded")):
        for keys, sub in split(rows, *fields):
            obs = [t for t in sub if t["aligned"] is not None]
            print("S5", dict(zip(fields, keys)), "setups/dates/wins/net/initial", len(sub),
                  len({t["day"] for t in sub}), sum(t["base"]>0 for t in sub), sum(t["base"] for t in sub),
                  sum(t["stage"] == "initial" for t in sub),
                  "fixed_10m/spot_right/premium_up/both", len(obs), sum(t["aligned"]>0 for t in obs),
                  sum(t["plus10"]>0 for t in obs), sum(t["plus10"]>0 and t["aligned"]>0 for t in obs))
    initial = [t for t in rows if t["stage"] == "initial"]
    diff = [t["overshoot"] for t in initial]
    risks = [t["gross_risk"] for t in rows]
    print("Initial floor shortfalls, max, net gap", sum(i>0 for i in diff), max(diff), sum(diff))
    print("Range of initial premium risk before costs", min(risks), max(risks))
    for keys, sub in split(rows, "period"):
        print("S5", *keys, "without largest two", sum(sorted(t["base"] for t in sub)[:-2]),
              "reference pool sizes", dict(Counter(t["discovery"] for t in sub)))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        from pymongo import MongoClient
        with MongoClient(os.environ["MONGO_URL"], retryWrites=False) as client:
            for candidate in json.load(sys.stdin):
                print(json.dumps(paths(client[os.environ["DB_NAME"]], candidate)))
    else:
        base = Path(sys.argv[1])
        original = report(ledger(base))
        if "--paths" in sys.argv[2:]:
            path_report(path_input(base, original))
