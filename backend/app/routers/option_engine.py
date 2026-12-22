"""Read-only, cursor-bounded access to current-expiry and archived S5 studies."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pymongo.errors import PyMongoError

from app.db import get_db
from app.option_engine.config import COLLECTION, IST, LEGACY, Session, readable
from app.option_engine.replay import snapshot

api = APIRouter(prefix="/option-engine", tags=["charts"])
Symbol = Literal["NIFTY", "SENSEX"]


async def _read(response, symbol, session, as_of_ms, replay):
    now = datetime.now(IST)
    try:
        s = Session(symbol, session if session is not None else now.date().isoformat())
    except ValueError as exc:
        raise HTTPException(422, "Use an IST session in YYYY-MM-DD format.") from exc
    if as_of_ms is not None and not s.at(0) <= as_of_ms < s.at(1440):
        raise HTTPException(422, "The cursor must belong to the selected IST session.")
    response.headers["Cache-Control"] = "no-store"
    on = readable()
    cutoff = min(as_of_ms or s.at(1440), int(now.timestamp() * 1000))
    try:
        doc = await get_db()[COLLECTION].find_one({"_id": s.key}) if on else None
        if on and doc is None:
            old = Session(symbol, s.day, LEGACY)
            doc = await get_db()[COLLECTION].find_one({"_id": old.key})
            if doc:
                s = old
        return snapshot(s, doc, cutoff, enabled=on, replay=replay)
    except PyMongoError as exc:
        raise HTTPException(503, "Observation journal unavailable.") from exc
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise HTTPException(409, "Observation receipt check failed. No signals returned.") from exc


@api.get("/snapshot")
async def observations(response: Response, symbol: Symbol, session: str | None = None,
                       as_of_ms: int | None = Query(None, gt=0)):
    return await _read(response, symbol, session, as_of_ms, False)


@api.get("/replay")
async def replay_observations(response: Response, symbol: Symbol, session: str | None = None,
                              as_of_ms: int | None = Query(None, gt=0)):
    return await _read(response, symbol, session, as_of_ms, True)
