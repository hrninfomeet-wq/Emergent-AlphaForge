"""Option warehouse coverage summaries."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from app.instruments import INSTRUMENT_KEYS
from app.nse_calendar import SPECIAL_SESSION_HOURS
from app.session_spec import CAS_REVISED_ISO, LEGACY_SESSION_CANDLES, OPTIONS, session_spec

# Pre-2026-08-03 value, kept for callers that predate the CAS split. Prefer
# `expected_candle_count(date, OPTIONS)`: from 2026-08-03 the derivatives session
# runs to 15:40, so a complete contract-day is 385 bars, not 375. Comparing a
# post-CAS day against a flat 375 would let a day that is missing the entire
# 15:30-15:40 tape still report 100% coverage.
EXPECTED_1M_CANDLES_PER_CONTRACT_DAY = LEGACY_SESSION_CANDLES


def summarize_option_coverage(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize per-day option candle storage by underlying."""
    by_underlying: Dict[str, Dict[str, Any]] = {}
    for row in rows or []:
        underlying = str(row.get("underlying") or "").upper()
        date = str(row.get("date") or "")
        if not underlying or not date:
            continue
        candles = int(row.get("candles", 0) or 0)
        contracts = int(row.get("contracts", 0) or 0)
        complete_contracts = int(row.get("complete_contracts", 0) or 0)
        incomplete_contracts = max(0, contracts - complete_contracts)
        expiry = row.get("expiry_date") if underlying in INSTRUMENT_KEYS else None
        per_contract = session_spec(date, OPTIONS, index_expiry=expiry).expected_candles or LEGACY_SESSION_CANDLES
        expected = int(row.get("expected_candles", contracts * per_contract))
        coverage_pct = round(min(100.0, (candles / expected) * 100), 2) if expected else 0.0
        bucket = by_underlying.setdefault(underlying, {
            "underlying": underlying,
            "total_candles": 0,
            "contract_keys": set(),
            "days": [],
        })
        bucket["total_candles"] += candles
        for key in row.get("instrument_keys", []) or []:
            if key:
                bucket["contract_keys"].add(str(key))
        bucket["days"].append({
            "date": date,
            "candles": candles,
            "contracts": contracts,
            "complete_contracts": complete_contracts,
            "incomplete_contracts": incomplete_contracts,
            "expected_candles_for_stored_contracts": expected,
            "coverage_pct": coverage_pct,
        })

    result: Dict[str, Any] = {}
    for underlying, bucket in by_underlying.items():
        days = sorted(bucket["days"], key=lambda item: item["date"])
        result[underlying] = {
            "underlying": underlying,
            "total_candles": int(bucket["total_candles"]),
            "contract_count": len(bucket["contract_keys"]),
            "first_date": days[0]["date"] if days else None,
            "last_date": days[-1]["date"] if days else None,
            "days": days,
        }
    return result


def _valid_minutes():
    """Mongo accumulator shared by coverage and audit. Retain empty contract-days.

    The warehouse already enforces unique (instrument_key, ts). An extra
    off-session row must not compensate for a missing tradable minute.
    """
    def hhmm(minute):
        return f"{minute // 60:02d}:{minute % 60:02d}"

    def bounds(day):
        segment = session_spec(day, OPTIONS)
        expiring = session_spec(day, OPTIONS, index_expiry=day)
        early = {"$and": [{"$eq": ["$date", "$expiry_date"]}, {"$in": ["$underlying", list(INSTRUMENT_KEYS)]}]}
        end = {"$cond": [early, hhmm(expiring.close_min), hhmm(segment.close_min)]}
        return {"$and": [{"$gte": ["$$minute", hhmm(segment.open_min)]}, {"$lt": ["$$minute", end]}]}

    hours = bounds(CAS_REVISED_ISO)
    for day in SPECIAL_SESSION_HOURS:
        if day >= CAS_REVISED_ISO:
            hours = {"$cond": [{"$eq": ["$date", day]}, bounds(day), hours]}
    valid = {"$let": {
        "vars": {"minute": {"$dateToString": {
            "date": {"$toDate": "$ts"}, "timezone": "Asia/Kolkata", "format": "%H:%M",
        }}},
        "in": {"$and": [
            {"$gte": ["$expiry_date", "$date"]},
            {"$eq": [{"$mod": ["$ts", 60_000]}, 0]},
            hours,
        ]},
    }}
    return {"$sum": {"$cond": [{"$lt": ["$date", CAS_REVISED_ISO]}, 1, {"$cond": [valid, 1, 0]}]}}


def contract_day_counts(db, match):
    return db.options_1m.aggregate([
        {"$match": match},
        {"$project": {
            "underlying": 1,
            "instrument_key": 1,
            "expiry_date": 1,
            "ts": 1,
            "date": {
                "$dateToString": {
                    "format": "%Y-%m-%d",
                    "timezone": "Asia/Kolkata",
                    "date": {"$toDate": "$ts"},
                }
            },
        }},
        {"$group": {
            "_id": {
                "underlying": "$underlying",
                "date": "$date",
                "instrument_key": "$instrument_key",
                "expiry": "$expiry_date",
            },
            "candles": _valid_minutes(),
        }},
    ])


async def get_option_coverage(db: Any, underlying: str | None = None) -> Dict[str, Any]:
    match: Dict[str, Any] = {}
    if underlying:
        match["underlying"] = str(underlying).upper()
    days = {}
    async for doc in contract_day_counts(db, match):
        identity = doc["_id"]
        symbol, day = identity["underlying"], identity["date"]
        expiry = identity.get("expiry") if symbol in INSTRUMENT_KEYS else None
        expected = session_spec(day, OPTIONS, index_expiry=expiry).expected_candles
        if expected == 0:
            continue
        row = days.setdefault((symbol, day), {
            "underlying": symbol, "date": day, "contracts": 0, "candles": 0,
            "complete_contracts": 0, "expected_candles": 0, "instrument_keys": set(),
        })
        row["contracts"] += 1
        row["candles"] += doc["candles"]
        row["expected_candles"] += expected
        row["complete_contracts"] += int(doc["candles"] >= expected)
        row["instrument_keys"].add(identity["instrument_key"])
    return summarize_option_coverage(days.values())
