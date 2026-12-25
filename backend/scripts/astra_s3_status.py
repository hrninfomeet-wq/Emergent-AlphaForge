"""Read-only S3 health, first paper opportunity and index revision audit."""
import argparse
from collections import Counter
from datetime import datetime
import json
import os

from pymongo import MongoClient

from app.option_engine import market, s3_shadow as shadow
from app.option_engine.config import GRACE_MS, IST, MINUTE, STUDIES, Session
from app.option_engine.s3_spot import original_minutes, verify_regime
from app.option_engine.strategies import s3_pullback as rule
from app.option_engine.terms import MissingEvidence


def audit(s, docs, cuts):
    """Compare recorded and latest index patterns only. Never revise an observed trade."""
    start, stop = shadow.FIRST-rule.LOOKBACK, shadow.LAST
    original = original_minutes(s, docs, start, stop)
    latest, duplicate = {}, set()
    for row in docs:
        i, offset = divmod(row["ts"]-s.at(0), MINUTE)
        if offset or row.get("instrument") != s.symbol or row.get("bar_status") != "final":
            continue
        m = i + 1
        if m in latest:
            duplicate.add(m)
        # Counterfactual only. This must not reach a live decision or P&L.
        try:
            latest[m] = market._minute(s.index_key, row, s.at(m), s.at(m))
        except MissingEvidence:
            continue
    for i in duplicate:
        latest.pop(i, None)
    counts, changes = Counter(), []
    for cut in cuts:
        m = cut["minute"]
        window = range(m-rule.LOOKBACK+1, m+1)
        sealed = {i:original[i] for i in window if i in original}
        if cut.get("spot_hash") != shadow.digest(sealed):
            counts["receipt_drift"] += 1
            continue
        if len(sealed) != rule.LOOKBACK or any(i not in latest for i in window):
            counts["incomplete"] += 1
            continue
        sides = [(rule.pattern(s, m, [data[i] for i in window], s.at(m)+GRACE_MS) or {}).get("side")
                 for data in (sealed, latest)]
        if sides[0] == sides[1]:
            counts["same_pattern"] += 1
        else:
            counts["changed_pattern"] += 1
            changes.append(dict(minute=m, original=sides[0], revised=sides[1]))
    return dict(counts=counts, differences=changes)


def report(db, s):
    state = db[shadow.COLLECTION].find_one({"_id":f"{s.symbol}:{s.day}"})
    if not state:
        return dict(status="NO_SESSION_RECORD")
    docs = list(db.candles_1m.find(dict(instrument=s.symbol,
                ts={"$gte":s.at(shadow.FIRST-rule.LOOKBACK), "$lt":s.at(shadow.LAST)})))
    arms = {}
    for name, arm in state["arms"].items():
        e = arm["setup"]
        summary = None
        if e:
            summary = {k:e[k] for k in ("minute","side","state","prior_gaps","entry","exit",
                       "last","net","fees","reason","missing_minute") if k in e}
            summary["contract"] = e["term"]["contract_key"]
        arms[name] = dict(counts=arm["counts"], gaps=arm["gaps"], first=summary)
    return dict(last=state["last"], checked_ms=state["checked_ms"], cuts=len(state["cuts"]),
                arms=arms, index_audit=audit(s, docs, state["cuts"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", default=datetime.now(IST).date().isoformat())
    args = parser.parse_args()
    verify_regime()
    with MongoClient(os.environ["MONGO_URL"], retryWrites=False, serverSelectionTimeoutMS=3000,
                     socketTimeoutMS=5000) as client:
        db = client[os.environ["DB_NAME"]]
        worker = db[shadow.COLLECTION].find_one({"_id":"worker"}, {"_id":0, "expires_at":0})
        print(json.dumps(dict(enabled=shadow.enabled(), observation_only=True, worker=worker,
              session=args.session, units="paise and minutes since IST midnight",
              symbols={k:report(db,Session(k,args.session)) for k in STUDIES}), indent=2))


if __name__ == "__main__":
    main()
