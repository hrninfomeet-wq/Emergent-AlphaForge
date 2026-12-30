"""Manual paper review of the original 28 Dec 10:20 NIFTY S5 master observation only."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys

from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import astra_forward_supplement as supplement
from app.option_engine import chart_levels, latency, live_view, market, tick_levels
from app.option_engine.config import COLLECTION, IST, MINUTE, Session
from app.option_engine.terms import paise, require, stamp
from scripts import astra_history_s5 as history

S = Session("NIFTY", supplement.DAY)
M = 620
EVENT = f"{S.key}:{M}:CE:signal"
DECISION = S.at(M) + 10_011
CONTRACT = dict(side="CE", strike=25300, expiry="2026-12-29", instrument_key="NSE_FO|63920",
                contract_key="NSE_FO|63920|2026-12-29")


def _prior(folder):
    """The main session checkpoints retain the original ID and the dated contract."""
    for file in sorted(folder.glob("*.json")):
        doc = json.loads(file.read_text(encoding="utf-8"))
        if doc["session"] != S.day or doc["phase"] != "OPEN":
            continue
        at = datetime.fromisoformat(doc["checked_ist"])
        if at.tzinfo is None or not DECISION <= stamp(at) < S.at(930):
            continue
        index = doc["symbols"][S.symbol]
        for row in index.get("flow_shadow", {}).get("signals", []):
            if row["event_id"] == EVENT:
                require(row["mode"] == "strict" and row["strategy"] == "S5"
                        and row["decision_ms"] == DECISION
                        and all(row["contract"].get(k) == v for k, v in CONTRACT.items())
                        and any(r.get("decision_ms") == DECISION and r.get("strategy") == "S5"
                                and r.get("mode") == "strict" and r.get("side") == "CE"
                                for r in index.get("receipts", [])), "WRONG_PRE_CLOSE_OBSERVATION")
                return file.name
    raise ValueError("No pre-close S5 observation")


def _original(db, now):
    journal = db[COLLECTION].find_one({"_id": S.key}, max_time_ms=2000)
    # Verify retained inputs and the original S5 reducer. Do not rediscover a
    # shortlist, apply today's terms to other signals or recompute the vote.
    events, expiry = live_view._s5_events(S, journal, DECISION)
    e, = [row for row in events if row["id"] == EVENT]
    original, = [row for step in journal["steps"] for row in step["events"] if row["id"] == EVENT]
    require(e["strategy"] == "S5" and e["mode"] == "strict" and e["decision_ms"] == DECISION
            and original["bar_ms"] == S.at(M-1) and e["reason"] == "CLOSE_AT_OR_ABOVE_150_PERCENT"
            and expiry == CONTRACT["expiry"] and all(e[k] == v for k, v in CONTRACT.items())
            and paise(e["spot"]) and 2 * paise(e["premium"]) >= 3 * paise(e["details"]["base"]) > 0,
            "WRONG_S5_SIGNAL")
    route = db[latency.COLLECTION].find_one({"_id": "route:" + EVENT}, max_time_ms=1500)
    require(route and route["stage"] == "route" and route["event_id"] == EVENT
            and all(route[k] == e[k] for k in ("symbol", "session", "strategy", "mode", "decision_ms", "kind"))
            and DECISION <= route["available_ms"] <= route["route_ms"] <= now, "MASTER_UNVERIFIED")
    book = db[market.BOOKS].find_one({"_id": f"market-v1:{S.symbol}:{S.day}",
                                     "symbol": S.symbol, "session": S.day, "expiry": expiry}, max_time_ms=1500)
    require(book and S.at(0) <= stamp(book["known_ms"]) <= DECISION, "MISSING_DATED_MASTER")
    key = CONTRACT["contract_key"]
    term, = [t for t in book["terms"] if t["contract_key"] == key]
    pins = journal["steps"][0]["packet"]["universe"]["contracts"]
    pin, = [t for t in pins if t["contract_key"] == key]
    require(all(pin[k] == term[k] == v for k, v in CONTRACT.items())
            and stamp(pin["lot_size"]) == term["lot_size"] > 0
            and term["tick_paise"] == history.TICK, "UNVERIFIED_CONTRACT")
    e["plan"] = chart_levels.price_plan(S, e, [term], book["known_ms"])
    spec = tick_levels.scope(S, e)
    require(not spec["targets"] and e["plan"]["entry_basis"] == "Closed option candle"
            and spec["tick_paise"] == history.TICK, "WRONG_PLAN")
    return original, spec, term, route["route_ms"]


def _bids(db, spec, now):
    doc = db[tick_levels.COLLECTION].find_one({"_id": tick_levels.VERSION + ":" + EVENT}, max_time_ms=1500)
    require(doc, "MISSING_BID_HISTORY")
    track = tick_levels.Track.restore(spec, doc)
    view = track.view(now)
    first = track.state.get("first")
    return dict(status=view["status"], samples=view["samples"], through_ms=view["through_ms"],
                gaps=view["gaps"], gap_reason=view["gap_reason"], first_bid=first[1]/100 if first else None,
                last_bid=view["last_bid"], high_bid=view["high_bid"], low_bid=view["low_bid"],
                mfe=view["mfe"], mae=view["mae"], trail_updates=len([e for e in view["events"] if e["kind"] == "trail"]),
                last_transition=view["events"][-1] if view["events"] else None)


def _simulate(path, lot):
    # S5 uses start-minute OHLC tuples, a trailing stop and no premium target.
    base = history.price(S, M, path, lot, ticks=1)
    return dict(base=base, stress=history.fixed_stress(S, base, lot))


def _prices(db, term, reference, reader):
    key, lot = term["contract_key"], term["lot_size"]
    stored = history.Minutes(db, S, {key: term}, {})
    rows = stored.load([key], M-1, history.EXIT).get(key, {})
    warehouse = {m: prices for m, (_, prices) in rows.items()}
    require(not stored.off_grid and (M-1 not in warehouse or warehouse[M-1][3] == reference),
            "WAREHOUSE_REFERENCE_CONFLICT")
    result = dict(warehouse_paise=_simulate(warehouse, lot))
    if result["warehouse_paise"]["base"]["state"] not in ("ENTRY_UNPRICED", "EXIT_PATH_GAP"):
        return result
    try:
        rows = supplement._path(S, term, reader(term["instrument_key"]))
        require(rows.get(M, {}).get("close") == reference, "REFERENCE_MISMATCH")
        path = {end-1: tuple(bar[k] for k in ("open", "high", "low", "close")) for end, bar in rows.items()}
        require(all(path[i] == warehouse[i] for i in path.keys() & warehouse.keys()),
                "CONFLICTING_WAREHOUSE")
        result.update(source="UPSTOX_INTRADAY_1M", intraday_paise=_simulate(path, lot))
    except Exception as exc:
        result.update(source="UNPRICED", reason=supplement._reason(exc))
    return result


def check(db, folder, now, reader=supplement._read):
    require(supplement._after_close(S, now), "OUTSIDE_SESSION")
    prior = _prior(folder)
    event, spec, term, routed = _original(db, now)
    result = dict(id=EVENT, prior=prior, contract=spec["contract_key"], decision_ms=DECISION,
                  master_projected_ms=routed, closed_premium_paise=spec["entry"],
                  chart_floor_paise=spec["initial"], tick_paise=spec["tick_paise"], lot=term["lot_size"])
    # A quote or stop touch is not a fill. Keep missing observations separate
    # from a hypothetical next-minute price path, even after a feed gap.
    for name, get in (
        ("passive_bids_rupees", lambda: _bids(db, spec, now)),
        ("offer_check_paise", lambda: history.recorded_gate(db, S, event, term["lot_size"])),
        ("paper_1m", lambda: _prices(db, term, spec["entry"], reader)),
    ):
        try:
            result[name] = get()
        except Exception as exc:
            result[name] = dict(state="UNAVAILABLE", reason=supplement._reason(exc))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, choices=[S.day])
    parser.add_argument("--save", required=True, action="store_true")
    parser.parse_args()
    clock = datetime.now(IST)
    now = stamp(clock)
    if not supplement._after_close(S, now):
        parser.error("Only after 15:45 IST on 28 December 2026")
    folder = Path(os.environ["LOCALAPPDATA"]) / "AlphaForge" / "astra-checkpoints" / S.day
    out = folder / "s5-supplement"
    out.mkdir(exist_ok=True)
    report = dict(session=S.day, symbol=S.symbol, checked_ist=clock.isoformat(), observation_only=True)
    try:
        with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, directConnection=True,
                         serverSelectionTimeoutMS=3000, socketTimeoutMS=5000) as client:
            report["result"] = check(client.alphaforge, folder, now)
    except Exception as exc:
        report["result"] = dict(state="UNPRICED", reason=supplement._reason(exc))
    with (out / clock.strftime("%H%M%S%f.json")).open("x", encoding="utf-8") as file:
        json.dump(report, file, allow_nan=False)
    return report


if __name__ == "__main__":
    try:
        print(json.dumps(main(), allow_nan=False))
    except Exception:
        print('{"state":"SUPPLEMENT_UNAVAILABLE"}')
        sys.exit(1)
