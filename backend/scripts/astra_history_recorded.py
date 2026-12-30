"""Read-only replay of retained ASTRA decisions, not a historical fill simulator.

Feed to the running backend's python -B - or run as scripts.astra_history_recorded.
Each output line is one independent index-day checkpoint. Never repairs inputs or
writes journals. Run after the close to avoid partial-day or racing data.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
import os
import sys

from pymongo import MongoClient

from app.option_engine import live_view, observation_store, observer, replay, tick_levels
from app.option_engine import expiry_data, policy, simulation
from app.option_engine.config import COLLECTION, END, MINUTE, REFERENCE, SHARED_JOURNAL, STUDIES, VERSION, Session
from app.option_engine.local_fields import MODE, VERSION as LOCAL_VERSION
from app.option_engine.policy import ARMS
from app.option_engine.strategies.expiry import START
from app.option_engine.terms import MissingEvidence, require


def hm(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"


def minutes(present, start, stop):
    seen = set(present)
    expected = set(range(start, stop))
    require(len(seen) == len(present) and seen <= expected, "INVALID_MINUTE_SET")
    return dict(expected=len(expected), recorded=len(seen), first=hm(min(seen)) if seen else None,
                last=hm(max(seen)) if seen else None, missing=list(map(hm, sorted(expected - seen))))


def causes(steps):
    """Use distinct evaluator clocks, excluding minute-to-minute display carryovers."""
    first = {}
    reasons = {name: Counter() for name in ARMS}
    variants = {name: set() for name in ARMS}
    skipped = Counter()
    for step in steps:
        row = step["result"]
        for name, status in row["strategies"].items():
            if name == "S5":  # Its own journal captures observations before shared startup too.
                continue
            reason = status["reason"]
            if status["decision_ms"] != row["decision_ms"] or reason in {"WINDOW_BLOCKED", "AWAITING_5M"}:
                continue
            reasons[name][reason] += 1
            if status.get("variant"):
                variants[name].add(status["variant"])
            first.setdefault(name, dict(at=hm(row["minute"]), reason=reason))
            if reason == "EXPIRY_SEQUENCE_GAP":
                skipped[name] += 1
    return {name: dict(first=first[name], reasons=dict(counts), checks=sum(counts.values()),
                       sequence_gaps=skipped[name], variants=sorted(variants[name]))
            for name, counts in reasons.items() if counts}


def opening_summary(s, doc):
    """Audit an actual retained expiry opening if present. Never promote a recovered frame."""
    result = {}
    for step in doc["steps"]:
        row = step["result"]
        if row["expiry"] != s.day or row["minute"] != START:
            continue
        packet = observation_store._unpack(step["evidence"], doc["blocks"])
        for name in ("S3", "S4"):
            frame = packet["inputs"].get(name)
            if isinstance(frame, dict) and frame.get("opening"):
                o = frame["opening"]
                spread = o["high_paise"] - o["low_paise"]
                result[name] = dict(minutes=o["minutes"], recovered=(o.get("recovery") or {}).get("minutes", 0),
                                    open_paise=o["open_paise"], high_paise=o["high_paise"], low_paise=o["low_paise"],
                                    range_bps=round(spread * 10_000 / o["open_paise"], 4), vix_bps=o["vix_bps"])
    return result


def verify_lane(s, doc, local):
    if doc is None:
        return dict(status="ABSENT")
    require(all(s.at(0) <= x["result"]["decision_ms"] < s.at(1440) for x in doc["steps"]),
            "OUT_OF_SESSION_RECEIPT")
    result = observation_store.report(s, doc, s.at(1440), verify=True, local=local)
    require(result["status"] == "OBSERVED", "NO_RECEIPTS")
    return dict(status="VERIFIED", expiry=result["expiry"], checkpoint=doc["checkpoint"],
                clocks=minutes([step["result"]["minute"] for step in doc["steps"]], REFERENCE, observer.STOP),
                causes=causes(doc["steps"]), opening=opening_summary(s, doc),
                signals=[o["signal_id"] for o in result["signals"]])


def verify_s5(s, doc):
    if doc is None:
        return dict(status="ABSENT")
    require(all(s.at(0) <= x["packet"]["decision_ms"] < s.at(1440) for x in doc["steps"]),
            "OUT_OF_SESSION_RECEIPT")
    result = replay.snapshot(s, doc, s.at(1440), enabled=True, replay=True)
    require(result["verified"], "NO_RECEIPTS")
    reasons = Counter(step["events"][-1]["reason"] if step["events"] else "WATCHING" for step in doc["steps"])
    return dict(status="VERIFIED", expiry=result["expiry"], checkpoint=observation_store.digest(doc["state"]),
                causes={"S5": dict(checks=sum(reasons.values()), reasons=dict(reasons))},
                clocks=minutes([step["packet"]["minute"] for step in doc["steps"]], REFERENCE, END+1),
                capture=result.get("capture_summary"),
                signals=[e["id"] for e in result["events"] if e["kind"] == "signal"])


def corroboration(signal, strict, local):
    """Record the earliest point BOTH journals were present without backdating S5."""
    minute = signal["decision_ms"] // MINUTE
    clocks = []
    for lane in (strict, local):
        clock = next((v["result"]["decision_ms"] for v in (lane or {}).get("steps", [])
                      if v["result"]["decision_ms"] // MINUTE == minute), None)
        if clock is None:
            return None
        clocks.append(clock)
    return max(clocks + [signal["decision_ms"]])


def quote_check(rows, spec, clock):
    """Optional price test only. The upserted archive cannot prove a full quote sequence or a fill."""
    token, tick = spec["instrument_key"], spec["tick_paise"]
    cfg = policy.settings()
    slip = tick * cfg["slippage_ticks"]

    def book(now):
        row = expiry_data.latest(rows, {token}, now).get(token)
        quote = tick_levels.book_for(spec, row) if row else None
        return simulation.quote(quote, spec, now, cfg)

    initial = book(clock)
    limit = initial["ask_paise"] + slip + 2 * tick if initial else None
    eligible = []
    for now in sorted({r["ingest_ts"] for r in rows if clock < r["ingest_ts"] <= clock + 3000}):
        q = book(now)
        if q and q["quote_ms"] >= clock + cfg["delay_ms"] and q["received_ms"] == now:
            eligible.append(q)
    reason = ("NO_DECISION_BOOK" if not initial else "NO_DELAYED_BOOK" if not eligible else
              "PRICE_WITHIN_LIMIT" if min(q["ask_paise"] for q in eligible) + slip <= limit
              else "ABOVE_LIMIT")
    return dict(reason=reason, at_ms=clock, entry_delay_ms=cfg["delay_ms"], slippage_paise=slip,
                limit_paise=limit, decision_ask_paise=initial["ask_paise"] if initial else None,
                first_delayed_ask_paise=eligible[0]["ask_paise"] if eligible else None,
                first_delayed_ingest_ms=eligible[0]["received_ms"] if eligible else None,
                best_delayed_ask_paise=min((q["ask_paise"] for q in eligible), default=None),
                delayed_quotes=len(eligible))


def archived_quotes(db, spec, clock):
    window = {"$gte": clock - 5000, "$lte": clock + 3000}
    rows = list(db.ticks.find({"instrument_key": spec["instrument_key"], "ts": window,
                               "source": "upstox_ws_v3", "ingest_ts": window}).limit(4097))
    require(len(rows) <= 4096, "TICK_WINDOW_OVERFLOW")
    return quote_check(rows, spec, clock)


def audit(db, s, *, quotes=False):
    strict, local = [db[SHARED_JOURNAL].find_one({"_id": observer.identity(s, local=flag)})
                     for flag in (False, True)]
    s5 = db[COLLECTION].find_one({"_id": s.key})
    # Recompute each normalized packet, event, receipt and final state first.
    lanes = dict(strict=verify_lane(s, strict, False), s5=verify_s5(s, s5))
    lanes[MODE] = verify_lane(s, local, True)
    projection = live_view._project(s, s.at(1440), strict, local, s5)
    expected = {key for lane in lanes.values() for key in lane.get("signals", [])}
    events = [e for e in projection["events"] if e["kind"] == "signal"]
    require({e["id"] for e in events} == expected and len(events) == len(expected), "SIGNAL_PROJECTION_MISMATCH")
    signals = []
    for event in events:
        key = event["id"]
        item = {k: event[k] for k in ("id", "decision_ms", "strategy", "side", "contract_key", "strike", "premium")}
        item["journal_sources"] = [name for name, lane in lanes.items() if key in lane.get("signals", [])]
        item["both_journals_ms"] = corroboration(event, strict, local)
        item["bid_record"] = None
        ticks = db[tick_levels.COLLECTION].find_one({"_id": tick_levels.VERSION + ":" + key})
        if ticks:
            # A checkpoint proves bid observations, never an executable ask entry.
            spec = tick_levels.scope(s, event)
            st = tick_levels.Track.restore(spec, ticks).state
            item["bid_record"] = dict(samples=st["samples"], gaps=st["gaps"], status=st["status"],
                                      through_ms=st["through_ms"], high_paise=st["high"], low_paise=st["low"],
                                      last_paise=st["last"])
            if quotes and item["both_journals_ms"] is not None:
                group = next(g for g in projection["master_decisions"] if key in g["signal_ids"])
                if not group["pending"] and group["side"] == event["side"]:
                    item["archived_price_check"] = archived_quotes(db, spec, item["both_journals_ms"])
        signals.append(item)
    return dict(session=s.day, symbol=s.symbol, status="VERIFIED" if all(
        lane["status"] == "VERIFIED" for lane in lanes.values()) else "INCOMPLETE",
        expiry=projection["expiry"], lanes=lanes, signals=signals,
        current_policy_requires_local=live_view.local_enabled(), master_groups=projection["master_decisions"])


def sessions(db):
    # Ignore chart watch attachments. Only current, replayable ASTRA engines.
    names = set()
    for collection, versions in ((SHARED_JOURNAL, {observer.VERSION, LOCAL_VERSION}), (COLLECTION, {VERSION})):
        for doc in db[collection].find({}, {"_id": 1}):
            parts = str(doc["_id"]).split(":")
            if len(parts) == 3 and parts[0] in versions and parts[1] in STUDIES:
                names.add((parts[2], parts[1]))
    return [Session(sym, day) for day, sym in sorted(names)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--symbol", choices=sorted(STUDIES))
    parser.add_argument("--quote-check", action="store_true", help="Test price limits using retained WS ticks")
    args = parser.parse_args()
    seen, failures = 0, 0
    with MongoClient(os.environ["MONGO_URL"], serverSelectionTimeoutMS=3000,
                     socketTimeoutMS=15000, retryWrites=False) as client:
        db = client[os.environ["DB_NAME"]]
        for s in sessions(db):
            day = date.fromisoformat(s.day)
            if (args.start and day < args.start) or (args.end and day > args.end) or (
                    args.symbol and s.symbol != args.symbol):
                continue
            seen += 1
            try:
                result = audit(db, s, quotes=args.quote_check)
            except (MissingEvidence, KeyError, TypeError, ValueError, ArithmeticError, IndexError) as exc:
                result = dict(session=s.day, symbol=s.symbol, status="FAILED",
                              reason=str(exc) if isinstance(exc, MissingEvidence) else type(exc).__name__)
            print(json.dumps(result, sort_keys=True, allow_nan=False), flush=True)
            failures += result["status"] != "VERIFIED"
    return 1 if failures or not seen else 0


if __name__ == "__main__":
    sys.exit(main())
