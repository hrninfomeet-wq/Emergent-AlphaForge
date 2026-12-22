"""Revision-aware point-in-time index inputs shared by all research setups."""

from math import ceil
from collections import defaultdict, deque
from datetime import datetime

from app.candle_versions import asof_candle
from app.option_flow import IST
from app.session_spec import session_spec

MINUTE = 60_000


async def replay_decision_minutes(db, decision_id):
    """Read the exact closed-minute prefix recorded by the journal, or raise ValueError.

    A wall-clock cutoff alone cannot order overlapping Mongo writes stamped within
    one millisecond. Each position in minute_revisions pins one canonical revision
    from the session open, even when the warehouse now has a different latest bar.
    """
    decision = await db.chart_option_decisions.find_one(
        {"_id": decision_id},
        {"session": 1, "symbol": 1, "bar_ms": 1, "inputs_as_of_ms": 1, "minute_revisions": 1},
    )
    if not decision:
        raise ValueError(f"Unknown decision {decision_id}")
    revisions = decision.get("minute_revisions")
    if (
        not isinstance(revisions, list)
        or not revisions
        or any(not isinstance(rev, int) or isinstance(rev, bool) or rev <= 0 for rev in revisions)
    ):
        raise ValueError("Decision has no complete revision vector")
    day = decision["session"]
    session = session_spec(day)
    midnight = int(datetime.fromisoformat(day).replace(tzinfo=IST).timestamp() * 1000)
    first = midnight + session.open_min * MINUTE
    last, cutoff = decision["bar_ms"], decision["inputs_as_of_ms"]
    if last != first + (len(revisions) - 1) * MINUTE or len(revisions) > session.expected_candles:
        raise ValueError("Decision revision count does not match the session prefix")
    rows = (
        await db.candles_1m.find(
            {"instrument": decision["symbol"], "ts": {"$gte": first, "$lte": last}}, {"_id": 0}
        )
        .sort("ts", 1)
        .to_list(len(revisions) + 1)
    )
    if len(rows) != len(revisions):
        raise ValueError("Warehouse minute prefix is incomplete or ambiguous")
    prefix = []
    for i, (row, rev) in enumerate(zip(rows, revisions)):
        ts = first + i * MINUTE
        versions = [v for v in [*(row.get("bar_history") or []), row] if v.get("bar_revision") == rev]
        if row["ts"] != ts or len(versions) != 1:
            raise ValueError(f"Missing or ambiguous minute {ts} revision {rev}")
        version = {**versions[0], "ts": ts, "instrument": decision["symbol"]}
        version.pop("bar_history", None)
        if row.get("datetime") is not None:
            version["datetime"] = row["datetime"]
        # A later quarantine can annotate an older revision in-place. At an
        # equal timestamp the saved revision establishes it was still visible.
        if (version.get("repair_pending_ms") or 0) >= cutoff:
            version["repair_pending_ms"] = None
        bar = asof_candle(version, cutoff)
        if bar is None or any(bar.get(k) is None for k in ("open", "high", "low", "close")):
            raise ValueError(f"Minute {ts} revision {rev} unavailable at the decision cutoff")
        prefix.append(bar)
    return prefix


class SessionInputs:
    def __init__(self, db):
        self.db = db
        self.cache = {}

    async def through(self, symbol, day, start_ms, last_ms, as_of_ms):
        key = (symbol, day)
        self.cache = {k: rows for k, rows in self.cache.items() if k[1] == day}
        cache = self.cache.setdefault(key, {})
        # Return an ID for each existing minute but transfer candle contents only
        # on a cache miss or revision change. A warehouse clear/reimport changes ID
        # even if timestamps and revision numbers are reused.
        versions = defaultdict(list)
        for item in cache.values():
            versions[item.get("bar_revision"), item.get("repair_pending_ms")].append(item["_id"])
        query = {"instrument": symbol, "ts": {"$gte": start_ms, "$lte": last_ms}}
        hits = [
            {
                "$and": [
                    {"$in": ["$_id", ids]},
                    {"$eq": [{"$ifNull": ["$bar_revision", None]}, rev]},
                    {"$eq": [{"$ifNull": ["$repair_pending_ms", None]}, repair]},
                ]
            }
            for (rev, repair), ids in versions.items()
        ]
        result = await self.db.candles_1m.aggregate(
            [
                {"$match": query},
                {
                    "$project": {
                        "_id": 0,
                        "ts": 1,
                        "changed": {"$cond": [{"$or": hits}, "$$REMOVE", "$$ROOT"]},
                    }
                },
            ]
        ).to_list(400)
        observed = set()
        for row in result:
            observed.add(row["ts"])
            if "changed" in row:
                cache[row["ts"]] = row["changed"]
        for ts in tuple(cache):
            if start_ms <= ts <= last_ms and ts not in observed:
                del cache[ts]
        prefix = [asof_candle(cache.get(ts, {}), as_of_ms) for ts in range(start_ms, last_ms + 1, MINUTE)]
        if not prefix or any(row is None for row in prefix):
            return None
        for row in prefix:
            row.pop("_id", None)
        return prefix


class StageLatency:
    def __init__(self):
        self.by_symbol = {}

    def add(self, symbol, day, close, durable, decision):
        if not close <= durable <= decision:
            return
        current, samples = self.by_symbol.get(symbol, (None, None))
        if current != day:
            samples = deque(maxlen=256)
            self.by_symbol[symbol] = day, samples
        samples.append((durable - close, decision - durable, decision - close))

    def snapshot(self, symbol, day):
        current, samples = self.by_symbol.get(symbol, (None, []))
        count = len(samples) if day == current else 0
        fields = ("close_to_durable_p95_ms", "durable_to_decision_p95_ms", "close_to_decision_p95_ms")
        return {
            "samples": count,
            **{
                key: sorted(s[i] for s in samples)[ceil(0.95 * count) - 1] if count else None
                for i, key in enumerate(fields)
            },
        }


if __name__ == "__main__":
    import argparse
    import asyncio
    import json

    from app.db import get_client, get_db

    parser = argparse.ArgumentParser(description="Replay the pinned spot minutes of a saved paper decision.")
    parser.add_argument("decision_id", help="Mongo _id from chart_option_decisions")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(replay_decision_minutes(get_db(), args.decision_id)), allow_nan=False))
    except ValueError as error:
        parser.exit(1, f"Replay unavailable: {error}\n")
    finally:
        get_client().close()
