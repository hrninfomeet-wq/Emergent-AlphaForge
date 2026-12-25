"""Read-only check of S5 previews on retained quotes. No tick export or simulated fills.

Run with backend on PYTHONPATH. Stored last-trade timestamps can collapse multiple
feed frames. Replay uses ingest time and recorded decision clocks, not commit latency.
"""

import argparse
from collections import Counter
import os

from pymongo import MongoClient

from app.option_engine.config import COLLECTION, Session
from app.option_engine.intrabar import Previews
from app.option_engine.kernel import reduce_step
from app.option_engine.watch_rules import pinned


def check(db, s, tape):
    doc = db[COLLECTION].find_one({"_id": s.key})
    if not doc or not doc["state"]["pins"]:
        return {"available": False}
    state, hits, counts = None, [], Counter()
    fields = ("ts", "received_ts", "ingest_ts", "stream_connected_ms")
    projection = {k: 1 for k in (*fields, "instrument_key", "last_price", "inferred_clock", "source",
                                 "stream_connection", "initial_snapshot", "mode")}
    for step in doc["steps"]:
        packet = step["packet"]
        old = state
        state, events, _ = reduce_step(s, old, packet)
        if events != step["events"]:
            raise ValueError("Decision replay diverged")
        if not old:
            continue
        levels = list(pinned(s, old))
        if not levels:
            continue
        view = Previews()
        view.replace(s, "S5", "strict", levels, old["through_ms"])
        end = levels[0].end
        query = {"instrument_key": {"$in": sorted(view.tokens())},
                 "ts": {"$gte": old["through_ms"], "$lt": end+1000}}
        rows = sorted(db[tape].find(query, projection), key=lambda r: r.get("ingest_ts", 0))
        for row in rows:
            for field in fields:
                if isinstance(row.get(field), int):
                    row[field] = int(row[field])
            seen = row.get("ingest_ts", 0)
            if not old["through_ms"] <= seen < end:
                continue
            counts["frames"] += 1
            view.check(seen)
            generation = view.generation
            view.accept(row, seen)
            if view.generation > generation:
                for e in view.events.values():
                    if e["instrument_key"] == row["instrument_key"] and e["decision_ms"] == seen:
                        counts[e["kind"]] += 1
        for event in events:
            if event["kind"] == "signal":
                key = event["evidence"]["contract_key"]
                times = [e["decision_ms"] for e in view.snapshot(s, end-1)
                         if e["contract_key"] == key and e["kind"] == "watch"]
                hits.append((event["side"], packet["minute"], end-times[0] if times else None))
    if state != doc["state"]:
        raise ValueError("State replay diverged")
    return dict(counts, receipts=len(doc["steps"]), watch_before_close_ms=hits)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("days", nargs="+")
    parser.add_argument("--tape", choices=("ticks", "tick_archive"), default="ticks")
    args = parser.parse_args()
    with MongoClient(os.environ["MONGO_URL"], serverSelectionTimeoutMS=3000) as client:
        for day in args.days:
            for symbol in ("NIFTY", "SENSEX"):
                print(symbol, day, check(client[os.getenv("DB_NAME", "alphaforge")],
                                         Session(symbol, day), args.tape))
