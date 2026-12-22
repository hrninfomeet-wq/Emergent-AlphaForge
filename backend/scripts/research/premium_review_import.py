"""Check a closing-review manifest and optionally publish one immutable viewer snapshot."""
import argparse
import asyncio
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import time

from app.chart_premium_flow import archived_contract
from app.chart_premium_signals import TERMS
from app.db import get_db
from app.instruments import AUX_INSTRUMENT_KEYS, INSTRUMENT_KEYS
from app.premium_chart import _prefix


async def prepare(directory, manifest):
    day = manifest["day"]
    start = int(datetime.fromisoformat(day + "T09:15:00+05:30").timestamp())
    closed = (start + 375 * 60) * 1000
    keys = set()
    tapes = []
    for name, meta in manifest["data"].items():
        if Path(name).name != name:
            raise ValueError("Invalid series name")
        raw = (directory / (name + ".json")).read_bytes()
        digest = sha256(raw).hexdigest()
        if digest != meta["sha256"]:
            raise ValueError(f"Checksum mismatch for {name}")
        record = json.loads(raw)
        bars, instrument = record["bars"], record["instrument"]
        key = instrument["instrument_key"]
        option = instrument["kind"] == "option"
        if (key in keys or not closed <= record["stamp"] <= time.time()*1000
                or len(bars) != 375 or _prefix(bars, start, option=option) != 375):
            raise ValueError(f"Invalid closing tape for {name}")
        if option:
            terms = await archived_contract(key, instrument["expiry"], instrument["strike"], instrument["option_type"])
            if (not terms or instrument["expiry"] < day
                    or any(terms[k] != instrument[k] for k in TERMS)):
                raise ValueError(f"Contract mismatch for {name}")
        elif (instrument["kind"] != "index" or name not in ("NIFTY", "SENSEX", "INDIAVIX")
              or key != (INSTRUMENT_KEYS | AUX_INSTRUMENT_KEYS)[name]):
            raise ValueError(f"Index mismatch for {name}")
        keys.add(key)
        tapes.append(dict(instrument=instrument, bars=bars, sha256=digest, stamp=record["stamp"]))
    if not tapes:
        raise ValueError("Empty review")
    return {"_id": day, "tapes": tapes}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    doc = await prepare(args.directory, json.loads(args.manifest.read_bytes()))
    print(doc["_id"], len(doc["tapes"]), "tapes,", sum(len(t["bars"]) for t in doc["tapes"]), "bars validated")
    if args.publish:
        archive = get_db().premium_review_tapes
        result = await archive.update_one({"_id": doc["_id"]}, {"$setOnInsert": doc}, upsert=True)
        if await archive.find_one({"_id": doc["_id"]}) != doc:
            raise ValueError("Existing review differs. No replacement permitted.")
        print("Published" if result.upserted_id else "Already present")


if __name__ == "__main__":
    asyncio.run(main())
