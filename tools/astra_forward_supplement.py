"""Manual Dec 28 post-close paper scoring. No signal generation or raw candle storage."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode

from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import astra_forward_checkpoint as checkpoint
from tools.astra_forward_score import score
from app.option_engine import forward_setups, market
from app.option_engine.config import GRACE_MS, IST, MINUTE, OPEN, Session
from app.option_engine.daily_history import _ISO_MINUTE
from app.option_engine.terms import paise, require, stamp
from scripts.astra_forward_study import EXIT, execute, terms_for

DAY = "2026-12-28"
# Keep the broker session entirely within the installed backend. One GET per
# unpriced observation. The subprocess emits only market data into a private pipe.
_READER = """
import asyncio, json, sys
from datetime import datetime
from app.option_engine.config import IST
from app.option_engine.recovery import _intraday
now = datetime.now(IST)
if now.date().isoformat() != '2026-12-28' or (now.hour, now.minute) < (15, 45):
    sys.exit(2)
print(json.dumps(asyncio.run(_intraday(sys.argv[1])), allow_nan=False))
"""


def _read(token):
    require(re.fullmatch(r"(?:NSE|BSE)_FO\|[0-9]{1,16}", token), "INVALID_TOKEN")
    response = subprocess.run(
        ["docker", "exec", "-i", "alphaforge_backend", "python", "-B", "-", token],
        input=_READER.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=35, check=True,
    )
    return json.loads(response.stdout)


def _after_close(s, now):
    return s.day == DAY and s.regular and s.at(945) <= now < s.at(1440)


def _prior(folder, s, event):
    """Match the identities retained by the existing pre-close observer."""
    fields = ("id", "instrument_key", "contract_key", "expiry", "side", "strike",
              "evidence_cutoff_ms", "decision_ms", "valid_until_ms", "recovered_warmup")
    matched = False
    for file in sorted((folder / "forward").glob("*.json")):
        doc = json.loads(file.read_text(encoding="utf-8"))
        at = datetime.fromisoformat(doc["checked_ist"])
        require(at.tzinfo is not None, "CHECKPOINT_TIME")
        if (doc["session"] != s.day or doc["phase"] != "OPEN"
                or not event["decision_ms"] <= stamp(at) < s.at(945)):
            continue
        result = doc["symbols"][s.symbol]
        if result.get("state") != "OBSERVED":
            continue
        require(result["api_matches_journal"] and not result["invalid"]
                and len(result["events"]) == 1
                and all(result["events"][0][field] == event[field] for field in fields),
                "CHECKPOINT_MISMATCH")
        matched = True
    require(matched, "NO_PRIOR_OBSERVATION")


def _term(db, s, event, minute):
    """Cross-check the recorded spot and exact contract against both dated catalogues."""
    book = db[market.BOOKS].find_one(
        {"_id": f"market-v1:{s.symbol}:{s.day}", "symbol": s.symbol, "session": s.day}, max_time_ms=1500)
    require(book and s.at(0) <= stamp(book["known_ms"]) <= s.at(minute - 5), "MISSING_MASTER")
    spot = paise(event["spot"])
    require(spot and event["decision_ms"] + MINUTE == event["valid_until_ms"]
            and event["evidence_cutoff_ms"] == s.at(minute) + GRACE_MS, "INVALID_CLOCK_OR_SPOT")
    # Only the version available at the decision can challenge the frozen spot.
    # A missing warehouse version is possible for a sealed WS-only observation.
    doc = db.candles_1m.find_one({"instrument": s.symbol, "ts": s.at(minute - 1)}, max_time_ms=1500)
    original = forward_setups._closed(s, doc, s.at(minute), event["evidence_cutoff_ms"])
    require(original is None or original["close"] == spot, "CONFLICTING_SPOT")
    pair = forward_setups._pair(market.MarketCut(db, s, minute, book), spot)
    term = pair.get(event["contract_key"])
    require(term and all(term[k] == event[k] for k in ("side", "instrument_key", "strike", "expiry"))
            and term["tick_paise"] == 5, "MISMATCHED_TERM")
    prices = [paise(event[k]) for k in ("stop", "premium", "target")]
    require(0 < prices[0] < prices[1] < prices[2] and paise(event["entry"]) == prices[1]
            and all(p % term["tick_paise"] == 0 for p in prices), "INVALID_PLAN")
    docs = list(db.option_contracts.find(dict(underlying=s.symbol, expiry_date=term["expiry"],
                                              side=term["side"], strike=term["strike"]), max_time_ms=1500))
    known = terms_for(s, docs).get(term["contract_key"]) if docs else None
    require(known and known["lot_size"] == term["lot_size"], "MISSING_OR_CONFLICTING_CONTRACT")
    return term


def _path(s, term, payload):
    """A single unmerged end-minute series. Never fill a missing minute."""
    require(payload.get("status") == "success", "PROVIDER_UNAVAILABLE")
    data = payload["data"]
    identity = dict(instrument_key=term["instrument_key"], instrument_token=term["instrument_key"],
                    contract_key=term["contract_key"], expiry=term["expiry"], expiry_date=term["expiry"],
                    side=term["side"], strike=term["strike"], underlying=s.symbol, underlying_key=s.index_key)
    for doc in (payload, data):
        require(all(doc.get(k, value) == value for k, value in identity.items()), "PROVIDER_IDENTITY")
    rows = data["candles"]
    require(isinstance(rows, list) and 0 < len(rows) <= 390, "MISSING_INTRADAY")
    path, seen = {}, set()
    for row in rows:
        require(isinstance(row, list) and len(row) == 7 and _ISO_MINUTE.fullmatch(row[0]), "BAR_FORMAT")
        ts = stamp(datetime.fromisoformat(row[0]))
        m, rem = divmod(ts - s.at(0), MINUTE)
        require(not rem and OPEN <= m < 945 and m not in seen, "DUPLICATE_OR_WRONG_TIME")
        seen.add(m)
        if m > EXIT:
            continue
        volume = row[5]
        require(type(volume) in (float, int) and 0 <= volume < 10**12 and int(volume) == volume,
                "INVALID_VOLUME")
        if not volume:
            continue
        o, h, low, c = (paise(v) for v in row[1:5])
        require(0 < low <= min(o, c) <= max(o, c) <= h
                and all(p % term["tick_paise"] == 0 for p in (o, h, low, c)), "INVALID_OHLC")
        path[m + 1] = dict(open=o, high=h, low=low, close=c, volume=int(volume))
    return path


def _compare(db, s, minute, event, term, reader):
    result = dict(id=event["id"], decision_ms=event["decision_ms"], contract=term["contract_key"],
                  lot=term["lot_size"], tick_paise=term["tick_paise"],
                  warehouse_paise=score(db, s, event, Path(__file__)))
    if result["warehouse_paise"]["state"] not in ("ENTRY_GAP", "PATH_GAP"):
        result["supplement"] = "NOT_REQUIRED"
        return result
    try:
        path = _path(s, term, reader(term["instrument_key"]))
        require(path.get(minute, {}).get("close") == paise(event["premium"]), "REFERENCE_MISMATCH")
        # Do not silently pick the better of two conflicting versions.
        alias = term["instrument_key"] + "|" + datetime.fromisoformat(term["expiry"]).strftime("%d-%m-%Y")
        q = dict(underlying=s.symbol, expiry_date=term["expiry"], strike=term["strike"], side=term["side"],
                 instrument_key={"$in": [term["instrument_key"], alias]},
                 ts={"$gte": s.at(minute + 1), "$lte": s.at(EXIT)})
        for row in db.options_1m.find(q, max_time_ms=1500):
            key = (row["ts"] - s.at(0)) // MINUTE + 1
            if key in path:
                require(row.get("contract_key", term["contract_key"]) == term["contract_key"]
                        and all(paise(row[k]) == path[key][k] for k in ("open", "high", "low", "close"))
                        and row.get("volume") == path[key]["volume"], "CONFLICTING_WAREHOUSE")
        args = (s, minute, path, term["lot_size"], term["tick_paise"], paise(event["stop"]), paise(event["target"]))
        result.update(supplement="UPSTOX_INTRADAY_1M", minutes=len(path),
                      intraday_paise=dict(**execute(*args), delayed=execute(*args, delay=1)))
    except Exception as exc:
        result.update(supplement="UNPRICED", reason=_reason(exc))
    return result


def _reason(exc):
    # No exception text from drivers, broker or subprocess may escape.
    from app.option_engine.terms import MissingEvidence
    if isinstance(exc, MissingEvidence) and re.fullmatch("[A-Z_]{2,48}", str(exc)):
        return str(exc)
    return "READ_OR_VALIDATION_FAILED"


def check(db, folder, s, now, reader=_read):
    require(_after_close(s, now), "OUTSIDE_SESSION")
    path = "option-engine/lab/experiments?" + urlencode(dict(symbol=s.symbol, session=s.day, as_of_ms=now))
    batch = checkpoint.get(path)
    journal = db.astra_forward_setups.find_one(
        dict(_id=forward_setups.identity(s), symbol=s.symbol, session=s.day,
             version=checkpoint.VERSION, observation_only=True), max_time_ms=1500)
    summary = checkpoint.summarize(s, now, batch, journal)
    require(journal and summary["api_matches_journal"] and summary["enabled"] and not summary["invalid"],
            "EVIDENCE_MISMATCH")
    if not batch["events"]:
        return dict(state=summary["state"])
    event, = batch["events"]
    _prior(folder, s, event)
    record, = journal["cuts"]
    require(record["events"] == [event] and re.fullmatch("[0-9a-f]{64}", record["inputs_hash"])
            and event["recovered_warmup"] is bool(record["recovered_minutes"]), "INVALID_PROOF")
    term = _term(db, s, event, record["minute"])
    return _compare(db, s, record["minute"], event, term, reader)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, choices=[DAY])
    parser.add_argument("--save", required=True, action="store_true")
    parser.parse_args()
    clock = datetime.now(IST)
    now = stamp(clock)
    if not _after_close(Session("NIFTY", DAY), now):
        parser.error("Only after 15:45 IST on 28 December 2026")
    folder = Path(os.environ["LOCALAPPDATA"]) / "AlphaForge" / "astra-checkpoints" / DAY
    target = folder / "forward-supplement"
    target.mkdir(exist_ok=True)
    results = {}
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, directConnection=True,
                     serverSelectionTimeoutMS=3000, socketTimeoutMS=5000) as client:
        for symbol in checkpoint.RULE:
            try:
                results[symbol] = check(client.alphaforge, folder, Session(symbol, DAY), now)
            except Exception as exc:
                results[symbol] = dict(state="UNPRICED", reason=_reason(exc))
    report = dict(session=DAY, checked_ist=clock.isoformat(), observation_only=True, symbols=results)
    with (target / clock.strftime("%H%M%S%f.json")).open("x", encoding="utf-8") as out:
        json.dump(report, out, allow_nan=False)
    return report


if __name__ == "__main__":
    try:
        print(json.dumps(main(), allow_nan=False))
    except Exception:
        print('{"state":"SUPPLEMENT_UNAVAILABLE"}')
        sys.exit(1)
