"""Locked S5 redesign and directional exit reconciliation. See checkpoint 8841e39a.

Run with PYTHONPATH=backend, original study root and a new output directory.
The old entry ledger is fixed. No Greek estimation, book reconstruction, broker
activity, original ledger changes or threshold search. Monetary amounts in paise.
"""
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
import argparse
import hashlib
import json
import random

from pymongo import MongoClient

from app.option_engine.config import END, GRACE_MS, Session
from app.option_engine.terms import paise, require
from scripts import astra_history_price as pricing, astra_history_s5 as breakout

SPLIT = "2026-09-01"


class Archive:
    def __init__(self, root):
        self.root = root
        self.hashes = {name: digest for digest, name in (line.split(maxsplit=1) for line in
                       (root/"SHA256SUMS.txt").read_text(encoding="utf-8-sig").splitlines() if line)}

    def read(self, name):
        raw = (self.root/name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == self.hashes[name], "SOURCE_CHANGED")
        return json.loads(raw.decode("utf-8-sig"))


def decisions(db, archive):
    frozen = archive.read("outcomes.json")
    for group, filename, originals in (
        ("baseline", "directional/candidates.json", frozen["events"]),
        ("reserve", "directional/wide/candidates.json", frozen["variants"]["S2_wider_selection"]),
    ):
        for e in archive.read(filename):
            old, = [r for r in originals if all(r[k] == e[k] for k in
                    ("contract_key","strategy","decision_ms","strike","side","lot_size"))]
            s = Session(e["symbol"],e["day"])
            path = pricing.series(db, archive.root, e, s)
            replay = pricing.outcome(e,s,path,legacy=True)
            require(all(v == old[k] for k,v in replay.items()), "ORIGINAL_EXIT_CHANGED")
            new = pricing.score_event(db, archive.root, e)
            yield dict(group=group, original=replay, revised=new)


def confirm(side, minute, reference, close, spot_before, spot_after):
    """m names the end of the original signal candle, not its start."""
    require(side in ("CE","PE") and min(reference, close, spot_before, spot_after)>0, "BAD_CONFIRMATION")
    if minute+1 >= END:
        return "OUTSIDE_WINDOW"
    held = 2*close >= 3*reference
    aligned = (spot_after-spot_before)*(1 if side == "CE" else -1) > 0
    if not held:
        return "LOST_LEVEL" if aligned else "BOTH_FAILED"
    return "CONFIRMED" if aligned else "SPOT_NOT_ALIGNED"


def replay_s5(db, archive, record, signal):
    s = Session(record["symbol"], record["day"])
    key, m, lot = signal["key"], signal["minute"], signal["lot"]
    token, expiry = key.rsplit("|",1)
    reference = paise(signal["base"])
    require(expiry == record["expiry"] and record["pins"][signal["side"]] == key
            and reference > 0 and record["mode"] == breakout.MODE, "CHANGED_S5_PIN")
    event = dict(contract_key=key, instrument_key=token, expiry=expiry, side=signal["side"],
                 strike=signal["strike"], lot_size=lot, tick_paise=breakout.TICK)
    bars = pricing.series(db, archive.root, event, s)
    require(m-1 in bars and m in bars and bars[m-1][3] == paise(signal["premium"])
            and 2*bars[m-1][3] >= 3*reference, "SIGNAL_OR_CONFIRMATION_GAP")
    times = [s.at(m-1),s.at(m)]
    spot = {}
    for r in db.candles_1m.find(dict(instrument=s.symbol, ts={"$in":times})):
        ts = r["ts"]
        require(ts not in spot and r.get("bar_end_ms",ts+60000) == ts+60000, "SPOT_CONFLICT")
        spot[ts] = paise(r["close"])
    require(len(spot) == 2, "SPOT_INPUT_GAP")
    state = confirm(signal["side"], m, reference, bars[m][3], *[spot[t] for t in times])
    path = {k:v[:4] for k,v in bars.items()}

    def run(delay, failure=False):
        trade = breakout.price(s, m+delay, path, lot, 1, failure_reference=reference if failure else None)
        require(trade["state"] == "PRICED", trade["state"])
        stress = breakout.fixed_stress(s, trade, lot)
        require(stress["state"] == "PRICED", stress["state"])
        return dict(trade, stress=stress["net_paise"])

    old = run(0)
    require(all(old[k] == v for k,v in signal["base_cost"].items())
            and old["stress"] == signal["stress"]["net_paise"], "ORIGINAL_S5_CHANGED")
    row = dict(symbol=s.symbol, day=s.day, key=key, side=signal["side"], dte=record["dte"], minute=m,
               check_ms=s.at(m+1)+GRACE_MS, status=state, original=old, wait=run(1), wait_late=run(2))
    if state == "CONFIRMED":
        row.update(candidate=run(1,True), late=run(2,True))
    return row


def s5_rows(db, archive):
    seen = set()
    for source in sorted(archive.hashes):
        if not source.startswith(("s5/earlier/","evaluation/s5/")) or not source.endswith(".json"):
            continue
        if source.endswith("-summary.json"):
            continue
        record = archive.read(source)
        for signal in record["signals"]:
            row = replay_s5(db, archive, record, signal)
            identity = row["key"],row["day"],row["minute"]
            require(identity not in seen, "DUPLICATE_S5")
            seen.add(identity)
            yield row


def paired(rows, label):
    """Paired net change per calendar week with opportunities. No zero for missing data."""
    weeks, days = Counter(), Counter()
    n = wins = skipped_winners = flipped = stress = net = 0
    exits = Counter()
    for row in rows:
        old = row["original"]["net_paise"]
        trade = row.get(label)
        if trade is None:
            require(label in ("candidate","late") and row["status"] != "CONFIRMED", "MISSING_RESULT")
            skipped_winners += old > 0
            value = 0
        else:
            n += 1
            value = trade["net_paise"]
            stress += trade["stress"]
            wins += value > 0
            flipped += old > 0 and value <= 0
            exits[trade["reason"]] += 1
        net += value
        days[row["day"]] += value
        weeks[date.fromisoformat(row["day"]).isocalendar()[:2]] += value-old
    blocks = list(weeks.values())
    rng = random.Random(20261226)
    sims = sorted(sum(rng.choices(blocks,k=len(blocks))) for _ in range(10000))
    return dict(priced=n, wins=wins, net=net, stress=stress, skipped_winners=skipped_winners,
                flipped_winners=flipped, exits=dict(exits), without_best_day=net-max(0,max(days.values())),
                change=sum(blocks), weeks=len(blocks), paired_change_95=[sims[249],sims[9749]])


def summarize(rows):
    out = {}
    for symbol in ("NIFTY","SENSEX","all"):
        for period in ("early","recent","all"):
            subset = [r for r in rows if symbol in ("all",r["symbol"]) and
                      period in ("all","early" if r["day"] < SPLIT else "recent")]
            if subset:
                out[symbol+"/"+period] = {arm:paired(subset,arm) for arm in
                                          ("original","wait","candidate","wait_late","late")}
    return out


def directional_stats(rows):
    groups = defaultdict(list)
    for row in rows:
        e = row["revised"]
        groups["/".join((row["group"],e["symbol"],e["strategy"]))].append(row)
        if row["group"] == "baseline":
            groups["baseline"].append(row)
            if not e.get("quiet_future_cuts"):
                groups["baseline_without_quiet"].append(row)
    return {k:{arm:pricing.summary([r[arm] for r in v]) for arm in ("original","revised")}
            for k,v in groups.items()}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("root",type=Path)
    args.add_argument("out",type=Path)
    options = args.parse_args()
    archive = Archive(options.root)
    require(not options.out.exists(), "USE_NEW_OUTPUT_PATH")
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, serverSelectionTimeoutMS=3000) as client:
        db = client.alphaforge
        managed = list(decisions(db, archive))
        rows = list(s5_rows(db, archive))
    require(len(managed) == 18 and len(rows) == 70, "INCOMPLETE_LOCKED_COHORT")
    results = dict(units="one dated lot, paise", protocol="8841e39a", directional=directional_stats(managed),
                   s5=summarize(rows), confirmation=dict(Counter(r["status"] for r in rows)))
    options.out.mkdir()
    for name, data in (("exits",managed),("s5",rows),("summary",results)):
        (options.out/(name+".json")).write_text(json.dumps(data,indent=2,allow_nan=False),encoding="utf-8")
    print(results["directional"]["baseline"])
    print(results["s5"]["all/all"])


if __name__ == "__main__":
    main()
