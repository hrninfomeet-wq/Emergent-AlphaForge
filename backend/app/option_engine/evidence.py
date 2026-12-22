"""Normalize market-only reads to durable, replayable observations. Never refresh data here."""
from __future__ import annotations

from app.candle_versions import asof_candle
from .config import DISCOVERY, DISCOVERY_END, GRACE_MS, MINUTE, OPEN, REFERENCE, Session
from .terms import MissingEvidence, freeze, paise, require, stamp


def option_bar(session: Session, term: dict, row: dict, start: int, cutoff: int) -> dict:
    """An overwritten warehouse row is knowable at its latest retrieval, never its first."""
    key = term["contract_key"]
    require(term["expiry"] == row.get("expiry_date") and term["expiry"] >= session.day
            and row.get("underlying") == session.symbol and row.get("contract_key") == key
            and row.get("instrument_key") == term["instrument_key"]
            and row.get("strike") == term["strike"] and row.get("side") == term["side"],
            "OPTION_IDENTITY_MISMATCH")
    end = start + MINUTE
    require(row.get("ts") == start and row.get("bar_end_ts") == end, "WRONG_OPTION_MINUTE")
    received = stamp(row.get("last_retrieved_at"))
    require(end <= received <= cutoff, "OPTION_NOT_AVAILABLE")
    o, h, low, close = (paise(row.get(k)) for k in ("open", "high", "low", "close"))
    vol = row.get("volume")
    require(isinstance(vol, (int, float)) and not isinstance(vol, bool)
            and 0 <= vol < float("inf"), "INVALID_OPTION_VOLUME")
    require(vol > 0, "ZERO_VOLUME")
    require(0 < low <= min(o, close) <= max(o, close) <= h, "INVALID_OPTION_OHLC")
    return dict(contract_key=key, ts=start, received_ms=received, close_paise=close,
                source=row.get("source_endpoint") or row.get("source") or "options_1m")


def index_bar(session, row, start, cutoff):
    bar = asof_candle(row or {}, cutoff)
    require(bar and bar.get("instrument") == session.symbol and bar["ts"] == start
            and start + MINUTE <= stamp(bar.get("available_ms")) <= cutoff
            and paise(bar.get("close")), "SPOT_NOT_AVAILABLE")
    return dict(ts=start, close=bar["close"], available_ms=bar["available_ms"],
                revision=bar.get("bar_revision"), source=bar.get("bar_source"))


async def recorder_manifest(db, s: Session, cutoff: int) -> dict:
    """Read-only reconciliation. The original NIFTY study rolls forward, never relabel it."""
    if s.symbol != "NIFTY":
        return {"status": "NOT_APPLICABLE"}
    prefix = f"nifty-s5-inputs-v1:{s.day}:"
    receipts = []
    for kind in ("universe", "opening"):
        row = await db.astra_s5_capture.find_one(
            {"_id": prefix + kind}, {"expiry": 1, "recorded_ms": 1, "session": 1,
                                     "symbol": 1, "kind": 1, "option_bars_known_by_side": 1})
        if (row and row.get("session") == s.day and row.get("symbol") == s.symbol
                and row.get("kind") == kind and 0 < stamp(row.get("recorded_ms")) <= cutoff):
            receipts.append(row)
    status = ("MISSING" if not receipts else "NOT_DTE0" if any(
        r.get("expiry") != s.day for r in receipts) else "INDEPENDENT_STUDY")
    return {"status": status, "receipts": receipts}


async def discovery(db, s: Session):
    """Use the first eligible timestamped same-session discovery, never the best later chain."""
    chain = await db.chain_snapshots.find_one({
        "instrument": s.symbol, "session_date": s.day,
        "captured_at_ms": {"$gte": s.at(DISCOVERY), "$lte": s.at(0) + DISCOVERY_END},
    }, sort=[("received_at_ms", 1), ("_id", 1)])
    require(chain, "DISCOVERY_MISSING")
    expiry = chain.get("expiry_date")
    require(isinstance(expiry, str) and expiry >= s.day and expiry == chain.get("requested_expiry_date"),
            "NOT_CURRENT_EXPIRY")
    terms = await db.option_contracts.find(
        {"underlying": s.symbol, "expiry_date": {"$gte": s.day, "$lte": expiry}},
        {k: 1 for k in ("underlying", "underlying_key", "contract_key", "instrument_key", "expiry_date",
                         "side", "lot_size", "source", "master_snapshot_at", "first_seen_at", "strike")},
    ).to_list(length=3001)
    require(len(terms) <= 3000, "MASTER_TOO_LARGE")
    return freeze(s, chain, terms)


async def opening_context(db, s: Session):
    """Use a dated index feed observation for today's open and previous close."""
    start, end = s.at(OPEN), s.at(REFERENCE)
    row = await db.ticks.find_one({
        "instrument_key": s.index_key, "ts": {"$gte": start, "$lt": end},
        "ingest_ts": {"$gte": start, "$lte": end + GRACE_MS},
        "open": {"$gt": 0}, "close_price": {"$gt": 0}, "source": "upstox_ws_v3",
    }, sort=[("ts", 1), ("_id", 1)])
    require(row and row["instrument_key"] == s.index_key and row.get("source") == "upstox_ws_v3"
            and stamp(row.get("ts")) < end
            and start <= stamp(row.get("ts")) <= stamp(row.get("ingest_ts")) <= end + GRACE_MS
            and paise(row.get("open")) and paise(row.get("close_price")), "OPEN_OR_PRIOR_CLOSE_MISSING")
    return dict(open=row["open"], prior_close=row["close_price"], ts=row["ts"], received_ms=row["ingest_ts"],
                source="upstox_ws_v3", index_key=s.index_key)


async def minute_evidence(db, s: Session, contracts: list[dict], minute: int, packet: dict, *, batch=None):
    """Retain partial evidence on a skip. No provider fallback or silent shortlist edits."""
    end = s.at(minute)
    start, cutoff = end - MINUTE, end + GRACE_MS
    key_map = {c["contract_key"]: c for c in contracts}
    try:
        if batch and batch.get("batch_index"):
            spot = batch.get("index") or {}
            require(spot.get("instrument_key") == s.index_key
                    and spot.get("bar_source") == "upstox_prev_ohlc_I1"
                    and end <= stamp(spot.get("requested_ms")) <= stamp(spot.get("available_ms"))
                    <= batch["sealed_ms"] <= cutoff, "SPOT_NOT_AVAILABLE")
        else:
            spot = await db.candles_1m.find_one({"instrument": s.symbol, "ts": start})
        packet["spot"] = index_bar(s, spot, start, cutoff)
    except MissingEvidence as exc:
        packet["coverage"]["spot"] = str(exc)
    else:
        packet["coverage"]["spot"] = "VALID"
    missing = {}
    if batch is not None:
        coverage = batch["coverage"]
        missing = coverage["issues"]
        all_rows = batch["rows"]
        keys = {r["contract_key"] for r in all_rows}
        require(coverage["received"] == len(all_rows) == len(keys)
                and coverage["failed"] == len(missing) and not keys.intersection(missing)
                and coverage["requested"] == len(all_rows) + len(missing)
                and all(t["expiry"] == batch["expiry"] and t["dte"] == batch["dte"] for t in contracts)
                and set(key_map) <= keys.union(missing), "WRONG_CAPTURE_SCOPE")
        if minute == REFERENCE:
            require(set(key_map) == keys.union(missing), "SHORTLIST_CHANGED")
        rows = [r for r in all_rows if r["contract_key"] in key_map]
        require(all(end <= r["requested_ms"] <= r["last_retrieved_at"] <= batch["sealed_ms"] <= cutoff
                    for r in rows), "LATE_CAPTURE")
    else:
        rows = await db.options_1m.find(
            {"contract_key": {"$in": list(key_map)}, "ts": start},
            {k: 1 for k in ("contract_key", "instrument_key", "expiry_date", "underlying", "side",
                             "strike", "open", "high", "low", "close", "volume", "ts", "bar_end_ts",
                             "source_endpoint", "source", "last_retrieved_at")},
        ).to_list(length=len(key_map) + 1)
    by_key = {r.get("contract_key"): r for r in rows}
    require(len(rows) == len(by_key) and by_key.keys() <= key_map.keys(), "AMBIGUOUS_OPTION_MINUTE")
    bars, issues = [], {}
    for key in sorted(key_map):
        if key not in by_key:
            issues[key] = missing.get(key, "INCOMPLETE_OPTION_MINUTE")
            continue
        try:
            bars.append(option_bar(s, key_map[key], by_key[key], start, cutoff))
        except MissingEvidence as exc:
            issues[key] = str(exc)
    packet["bars"] = bars
    packet["coverage"]["options"] = dict(expected=len(key_map), valid=len(bars), issues=issues)
    require("spot" in packet, "SPOT_NOT_AVAILABLE")
    if issues:
        raise MissingEvidence(next(iter(issues.values())))
