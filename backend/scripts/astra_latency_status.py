"""Read-only ASTRA timing summaries. No market, order or user-setting calls."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from math import ceil
import os
from statistics import median

from app.option_engine.config import IST, STUDIES, Session
from app.option_engine.latency import COLLECTION


def stats(values):
    series = sorted(values)
    if not series:
        return {"n": 0}
    return dict(n=len(series), median_ms=median(series), p95_ms=series[ceil(.95*len(series))-1],
                max_ms=series[-1])


def summarize(rows):
    cuts, events, routes, clients = defaultdict(list), {}, {}, defaultdict(list)
    losses = 0
    for row in rows:
        stage = row["stage"]
        if stage == "cut":
            cuts[row["lane"]].append(row)
            losses = max(losses, row.get("dropped", 0))
        elif stage == "producer":
            events[row["event_id"]] = row
        elif stage == "route":
            routes[row["event_id"]] = row
        else:
            clients[(row["source"], row["pane"])].append(row)
    observers = {lane: dict(count=len(group), last_close_ms=max(r["close_ms"] for r in group),
                           close_to_decision=stats(r["decision_ms"]-r["close_ms"] for r in group),
                           decision_to_ack=stats(r["available_ms"]-r["decision_ms"] for r in group))
                 for lane, group in cuts.items()}
    by_kind = defaultdict(list)
    for event in events.values():
        by_kind[event["kind"]].append(event)
    generated = {}
    for kind, group in by_kind.items():
        generated[kind] = dict(
            count=len(group), by_strategy=Counter(e["strategy"] for e in group),
            decision_to_available=stats(e["available_ms"]-e["decision_ms"] for e in group),
            close_to_available=stats(e["available_ms"]-e["close_ms"] for e in group if e.get("close_ms")),
            feed_to_ingest=stats(e["received_ms"]-e["feed_ms"] for e in group
                                 if e.get("feed_ms") and e.get("received_ms") and e["received_ms"] >= e["feed_ms"]),
            ingest_to_available=stats(e["available_ms"]-e["received_ms"] for e in group
                                      if e.get("received_ms") and e["available_ms"] >= e["received_ms"]))
    panes = {}
    for source in ("chart", "monitor"):
        for pane in ("index", "option"):
            key = source + "/" + pane
            samples = clients[source, pane]
            draws = defaultdict(list)
            receipts = set()
            for r in samples:
                if r["event_id"] not in events:
                    continue
                if r["stage"] == "receipt":
                    receipts.add(r["event_id"])
                else:
                    draws[r["event_id"]].append(r)
            # One first frame per event and source/pane, not per repaint or open tab.
            groups = defaultdict(list)
            for group in draws.values():
                r = min(group, key=lambda v: v["at_ms"])
                bucket = "/".join([r["kind"], r["stage"], "warm" if r["warm"] else "cold"])
                groups[bucket].append(r)
            counts = {}
            for kind, group in by_kind.items():
                ids = {e["event_id"] for e in group}
                counts[kind] = dict(generated=len(ids), pane_receipts=len(ids & receipts),
                                    measured=len(ids.intersection(draws)), no_frame=len(ids.difference(draws)))
            panes[key] = dict(counts=counts, measurements={
                label: dict(by_strategy=Counter(r["strategy"] for r in group),
                            decision_to_frame=stats(r["at_ms"]-r["decision_ms"] for r in group),
                            available_to_receipt=stats(r["arrival_ms"]-r["available_ms"] for r in group),
                            receipt_to_frame=stats(r["at_ms"]-r["arrival_ms"] for r in group),
                            close_to_frame=stats(r["at_ms"]-r["close_ms"] for r in group if r.get("close_ms")))
                for label, group in groups.items()})
    return dict(observers=observers, storage_loss_counter=losses, generated=generated,
                master_winners_first_projected=len(routes), panes=panes)


def main():
    from pymongo import MongoClient
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    output = dict(session=args.session, checked_ms=int(datetime.now(IST).timestamp()*1000), symbols={})
    with MongoClient(os.environ["MONGO_URL"], serverSelectionTimeoutMS=2500, socketTimeoutMS=10000) as client:
        table = client[os.environ["DB_NAME"]][COLLECTION]
        for symbol in STUDIES:
            s = Session(symbol, args.session)
            output["symbols"][symbol] = summarize(
                table.find({"session": s.day, "symbol": symbol}, {"_id": 0, "expires_at": 0}).max_time_ms(6000))
    print(json.dumps(output, sort_keys=True))


if __name__ == "__main__":
    main()
