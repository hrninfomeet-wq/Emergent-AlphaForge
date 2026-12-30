"""Read-only index clock comparison using retained ticks and an in-memory roller.

From backend: python -B -m scripts.astra_candle_clock_check 2026-12-22 2026-12-23
The retained tape can collapse repeated updates with the same event timestamp.
Compare closes only. The rollover frame's ingestion is a simulated seal clock.
"""
import argparse
import asyncio
from collections import Counter
from datetime import date
import json

from pymongo import MongoClient

from app.candle_versions import LIVE_SOURCE, asof_candle
from app.live_candle_roller import LiveCandleRoller
from app.option_engine.config import GRACE_MS, MINUTE, Session

FIRST, STOP = 635, 810  # 10:35 through 13:29 IST, bar start times


async def compare(db, s, tape):
    query = dict(instrument_key=s.index_key, source=LIVE_SOURCE,
                 ts={"$gte": s.at(FIRST-1), "$lt": s.at(STOP+1)})
    fields = ("ts", "received_ts", "ingest_ts", "last_price", "instrument_key", "source",
              "stream_connection", "stream_connected_ms", "initial_snapshot", "inferred_clock")
    ticks = sorted(db[tape].find(query, {k: 1 for k in fields}),
                   key=lambda t: (t["ingest_ts"], t["_id"]))
    sealed = {}

    async def collect(symbol, frame, unused):
        bar = frame.iloc[0]
        start = int(bar["ts"])
        end = start + MINUTE
        if end <= ingest <= end + GRACE_MS:
            if bar["bar_status"] == "final":
                sealed[start] = float(bar["close"])
            else:
                sealed.pop(start, None)

    roller = LiveCandleRoller(stream_manager=None, db_factory=lambda: None, persister=collect)
    for tick in ticks:
        ingest = tick["ingest_ts"]
        await roller._handle_tick(tick)
    if roller.status()["last_error"]:
        raise RuntimeError(roller.status()["last_error"])

    counts = Counter(compared=0, original_matches=0, replay_matches=0, unsealed=0, differences=0)
    differences = []
    candles = db.candles_1m.find(dict(instrument=s.symbol, bar_source="upstox_intraday",
                                      ts={"$gte": s.at(FIRST), "$lt": s.at(STOP)})).sort("ts", 1)
    for row in candles:
        start = row["ts"]
        original = asof_candle(row, start + MINUTE + GRACE_MS)
        if not original or original.get("bar_source") != LIVE_SOURCE:
            continue
        counts["compared"] += 1
        counts["original_matches"] += int(original["close"] == row["close"])
        if start not in sealed:
            counts["unsealed"] += 1
        elif sealed[start] == row["close"]:
            counts["replay_matches"] += 1
        else:
            counts["differences"] += 1
            hh, mm = divmod((start - s.at(0)) // MINUTE, 60)
            differences.append(f"{hh:02d}:{mm:02d}")
    return counts, differences


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dates", nargs="+", type=date.fromisoformat)
    parser.add_argument("--tape", choices=("ticks", "tick_archive"), default="ticks")
    args = parser.parse_args()
    totals = Counter()
    result = []
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, serverSelectionTimeoutMS=3000) as client:
        for day in sorted(set(args.dates)):
            for symbol in ("NIFTY", "SENSEX"):
                s = Session(symbol, day.isoformat())
                counts, times = await compare(client.alphaforge, s, args.tape)
                totals.update(counts)
                result.append(dict(day=s.day, symbol=symbol, **counts, mismatch_starts_ist=times))
    print(json.dumps(dict(tape=args.tape, sessions=result, total=totals), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
