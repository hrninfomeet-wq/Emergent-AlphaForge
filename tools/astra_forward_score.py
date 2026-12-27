"""Read local forward calls after close and price their exact contracts. No write or signal regeneration."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import urlopen

from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.option_engine.config import GRACE_MS, IST, MINUTE, Session
from app.option_engine.terms import paise, require
from scripts.astra_forward_study import execute, option_series, terms_for


def score(db, s, event, empty):
    """Use the recorded cutoff, strike and plan even if historical spot later changed."""
    m, remainder = divmod(event["evidence_cutoff_ms"] - s.at(0), MINUTE)
    key = event["contract_key"]
    require(
        event["observation_only"] is True
        and event["session"] == s.day
        and event["symbol"] == s.symbol
        and key == event["instrument_key"] + "|" + event["expiry"]
        and 575 <= m <= 870
        and remainder == GRACE_MS
        and event["evidence_cutoff_ms"] <= event["decision_ms"] < s.at(m) + 20000,
        "WRONG_OBSERVATION",
    )
    result = dict(id=event["id"], minute=m, contract=key, recovered=event["recovered_warmup"])
    docs = list(
        db.option_contracts.find(
            dict(underlying=s.symbol, expiry_date=event["expiry"], side=event["side"], strike=event["strike"])
        )
    )
    if not docs or not (t := terms_for(s, docs).get(key)):
        return dict(result, state="MISSING_CONTRACT")
    path = option_series(db, empty, s, dict(t, tick_paise=5))
    args = (s, m, path, t["lot_size"], 5, paise(event["stop"]), paise(event["target"]))
    return dict(result, **execute(*args), delayed=execute(*args, delay=1))


def read(db, s, empty):
    url = "http://127.0.0.1:8001/api/option-engine/lab/experiments?"
    with urlopen(url + urlencode(dict(symbol=s.symbol, session=s.day)), timeout=5) as response:
        batch = json.load(response)
    require(
        batch["observation_only"] is True
        and batch["status"] == "ENABLED"
        and batch["session"] == s.day
        and batch["symbol"] == s.symbol,
        "NOT_AVAILABLE",
    )
    rows = [score(db, s, e, empty) for e in batch["events"]]
    return dict(symbol=s.symbol, day=s.day, status="RECORDED" if rows else "NO_RECORDED_CALL", calls=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__ + " Money fields in paise.")
    parser.add_argument("session", help="Closed regular session YYYY-MM-DD (IST)")
    day = parser.parse_args().session
    sessions = [Session(sym, day) for sym in ("NIFTY", "SENSEX")]
    now = int(datetime.now(IST).timestamp() * 1000)
    if any(not s.regular or now < s.at(930) for s in sessions):
        parser.error("Supply a completed regular session after 15:30 IST")
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, serverSelectionTimeoutMS=4000) as client:
        with TemporaryDirectory() as empty:
            print(json.dumps([read(client.alphaforge, s, Path(empty)) for s in sessions], indent=2))
