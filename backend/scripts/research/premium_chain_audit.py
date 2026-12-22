"""Rebuild ranked paper plans for receipt-dated sessions. Read-only Mongo access."""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import date, timezone
from pathlib import Path

from app.chart_premium_flow import SYMBOLS, flow_frame
from app.db import get_db
from app.premium_flow import SQUARE
from scripts.research.premium_sample import opening


async def audit(db, through):
    result = []
    for key, symbol in SYMBOLS.items():
        days = await db.chain_snapshots.distinct("session_date", {
            "instrument": symbol, "received_at_ms": {"$gt": 0}, "session_date": {"$lte": through}})
        for day in sorted(days):
            index = dict(kind="index", instrument_key=key)
            cutoff = opening(date.fromisoformat(day)) + (SQUARE + 1) * 60_000
            async def frame(subject, at, tf="1m"):
                return await flow_frame(None, subject, tf, at, db=db)
            data = await frame(index, cutoff)
            events = []
            for row in data["signals"]:
                contract = row["contract"]
                same = await frame(contract, cutoff, "5m")
                match = any(r == row for r in same["signals"])
                decision = row["decision_ms"]
                before = await frame(index, decision-1)
                pending = await frame(index, decision)
                assert not any(r["id"] == row["id"] for r in before["signals"])
                initial = next(r for r in pending["signals"] if r["id"] == row["id"])
                assert initial["status"] == "pending" and initial["selection"]["received_ms"] <= decision
                assert all(initial[k] == row[k] for k in ("stop", "target1", "target2", "contract", "reason"))
                bar = await db.options_1m.find_one(dict(
                    underlying=symbol, expiry_date=contract["expiry"], strike=contract["strike"],
                    side=contract["option_type"], ts=decision-60_000))
                ingested = bar.get("first_ingested_at")
                first_ms = int(ingested.replace(tzinfo=timezone.utc).timestamp() * 1000) if ingested else None
                events.append(dict(row, option_5m_matches=match, pending_limit=initial["entry"],
                                   decision_bar_first_ingested_ms=first_ms,
                                   decision_bar_stored_before_wait_end=bool(first_ms and first_ms < decision+60_000)))
            result.append(dict(day=day, symbol=symbol, reason=data["reason"], signals=events))
    return dict(through=through, basis="Historical close reconstruction, timestamped chain. No broker fills.",
                sessions=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--through", default="2026-12-11")
    args = parser.parse_args()
    async def main():
        return await audit(get_db(), args.through)
    report = asyncio.run(main())
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    for session in report["sessions"]:
        print(session["day"], session["symbol"], session["reason"])
