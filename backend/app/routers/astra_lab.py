"""User-initiated research. Recorded observations and coverage are read-only."""

import json
from datetime import datetime
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pymongo.errors import PyMongoError
from starlette.concurrency import run_in_threadpool

from app.db import get_db
from app.option_engine.config import IST, SHARED_JOURNAL, Session, readable, shared_enabled
from app.option_engine.coverage import load_coverage
from app.option_engine.lab import replay
from app.option_engine.sample import sample
from app.option_engine.terms import MissingEvidence, require

api = APIRouter(prefix="/option-engine/lab", tags=["charts"])
MAX_BYTES = 2 * 1024 * 1024
_slot = BoundedSemaphore(1)


def unique(items):
    result = dict(items)
    require(len(result) == len(items), "DUPLICATE_FIELD")
    return result


def compute(data):
    if not _slot.acquire(blocking=False):
        raise HTTPException(429, "Offline replay busy.", headers={"Retry-After": "2"})
    try:
        body = json.loads(data, object_pairs_hook=unique)
        require(
            isinstance(body, dict)
            and "tape" in body
            and body.keys() <= {"tape", "settings", "as_of_ms", "checkpoint", "shadow"},
            "INVALID_REPLAY",
        )
        result = replay(body["tape"], body.get("settings"), body.get("as_of_ms"), body.get("checkpoint"),
                        shadow=body.get("shadow", False))
        return Response(
            json.dumps(result, allow_nan=False, separators=(",", ":")),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )
    except MissingEvidence as exc:
        raise HTTPException(422, str(exc)) from exc
    except (
        TypeError,
        KeyError,
        ValueError,
        AttributeError,
        ArithmeticError,
        IndexError,
        RecursionError,
    ) as exc:
        raise HTTPException(422, "Invalid research tape or settings.") from exc
    finally:
        _slot.release()


@api.get("/sample")
def illustration():
    return sample()


@api.post("/replay")
async def simulate(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Replay request exceeds 2 MiB.")
        data.extend(chunk)
    return await run_in_threadpool(compute, data)


@api.get("/tick-stream")
async def tick_stream(symbol: Literal["NIFTY", "SENSEX"], session: str):
    """Passive view of current-session bids. No connection or subscription side effects."""
    from fastapi.responses import StreamingResponse
    from app.option_engine.config import tick_watch_enabled
    from app.option_engine.tick_watch import messages

    try:
        s = Session(symbol, session)
        if s.day != datetime.now(IST).date().isoformat():
            raise ValueError()
    except (ValueError, OverflowError, OSError) as exc:
        raise HTTPException(422, "Current IST session required.") from exc
    if not tick_watch_enabled():
        return Response(status_code=204)
    return StreamingResponse(
        messages(get_db(), s, session_scope=True), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@api.get("/strategy-session")
async def session_choices(response: Response):
    from app.option_engine.session_strategies import settings
    from app.option_engine.config import live_view

    response.headers["Cache-Control"] = "no-store"
    if not live_view():
        raise HTTPException(409, "ASTRA live view is disabled.")
    try:
        return await settings(get_db(), int(datetime.now(IST).timestamp()*1000))
    except (PyMongoError, ValueError, KeyError, TypeError, TimeoutError):
        raise HTTPException(503, "ASTRA session settings unavailable.")


@api.post("/strategy-session")
async def update_session_choices(request: Request):
    from app.option_engine.session_strategies import Changed, save
    from app.option_engine.config import live_view

    if not live_view():
        raise HTTPException(409, "ASTRA live view is disabled.")
    if (request.headers.get("origin") not in ("http://localhost:3000", "http://127.0.0.1:3000")
            or request.headers.get("content-type", "").split(";")[0] != "application/json"):
        raise HTTPException(403, "Use the local chart application.")
    body = bytearray()
    async for part in request.stream():
        if len(body)+len(part) > 1024:
            raise HTTPException(413, "Invalid strategy selection.")
        body.extend(part)
    try:
        return await save(get_db(), json.loads(body, object_pairs_hook=unique),
                          lambda: int(datetime.now(IST).timestamp()*1000))
    except Changed:
        raise HTTPException(409, "Session settings changed. Reload before applying.")
    except (TypeError, ValueError, KeyError, RecursionError):
        raise HTTPException(422, "Invalid strategy selection.")
    except (PyMongoError, TimeoutError):
        raise HTTPException(503, "Could not save session settings.")


@api.get("/signals")
async def signals(
    response: Response, symbol: Literal["NIFTY", "SENSEX"], session: str, as_of_ms: int | None = None
):
    """Verified live and historical observations. No market call or execution side effect."""
    from app.option_engine.config import live_view
    from app.option_engine.live_view import load

    response.headers["Cache-Control"] = "no-store"
    try:
        s = Session(symbol, session)
        now = int(datetime.now(IST).timestamp() * 1000)
        if now < s.at(0) or as_of_ms is not None and not s.at(0) <= as_of_ms < s.at(1440):
            raise ValueError()
    except (ValueError, OverflowError, OSError) as exc:
        raise HTTPException(422, "Invalid IST session or cursor.") from exc
    if not live_view():
        return dict(status="DISABLED", symbol=s.symbol, session=s.day, events=[])
    cutoff = min(as_of_ms or s.at(1440) - 1, now)
    try:
        result = await load(get_db(), s, cutoff)
        if as_of_ms is None:
            from app.option_engine.latency import routed
            routed(result)
        return result
    except (PyMongoError, TimeoutError, OSError) as exc:
        raise HTTPException(503, "Signal journal unavailable.") from exc
    except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError, IndexError) as exc:
        raise HTTPException(409, "Signal journal verification failed.") from exc


@api.get("/experiments")
async def experiments(
    response: Response, symbol: Literal["NIFTY", "SENSEX"], session: str, as_of_ms: int | None = None
):
    """Separate paper observations. A read never evaluates a strategy or opens a feed."""
    from app.option_engine.forward_setups import load

    response.headers["Cache-Control"] = "no-store"
    try:
        s = Session(symbol, session)
        now = int(datetime.now(IST).timestamp() * 1000)
        if now < s.at(0) or as_of_ms is not None and not s.at(0) <= as_of_ms < s.at(1440):
            raise ValueError()
    except (ValueError, OverflowError, OSError) as exc:
        raise HTTPException(422, "Invalid IST session or cursor.") from exc
    try:
        return await load(get_db(), s, min(now, as_of_ms or s.at(1440)-1))
    except (PyMongoError, TimeoutError, OSError) as exc:
        raise HTTPException(503, "Experiment journal unavailable.") from exc
    except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError, IndexError) as exc:
        raise HTTPException(409, "Experiment journal verification failed.") from exc


@api.post("/latency", status_code=204)
async def timing_receipts(request: Request):
    """Accept bounded, best-effort timings for known live events only. No journal writes."""
    from urllib.parse import urlsplit
    from app.option_engine.latency import accept

    try:
        origin = urlsplit(request.headers.get("origin", ""))
    except ValueError:
        raise HTTPException(403, "Invalid origin.")
    if (origin.scheme not in ("https", "http") or origin.hostname not in ("127.0.0.1", "localhost", "::1")
            or request.headers.get("content-type", "").split(";")[0] != "application/json"):
        raise HTTPException(403, "Local chart only.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 24576:
            raise HTTPException(413, "Timing batch too large.")
        body.extend(chunk)
    try:
        rows = json.loads(body)
    except (ValueError, RecursionError):
        rows = None
    if not isinstance(rows, list) or len(rows) > 32:
        raise HTTPException(400, "Invalid timing batch.")
    accept(rows)
    return Response(status_code=204)


@api.get("/monitor-bars")
async def monitor_bars(response: Response, symbol: Literal["NIFTY", "SENSEX"],
                       session: str, instrument_key: str):
    from app.option_engine.config import tick_watch_enabled
    from app.option_engine.monitor_bars import load
    from app.nse_calendar import is_trading_day

    response.headers["Cache-Control"] = "no-store"
    clock = datetime.now(IST)
    if len(instrument_key) > 80 or session != clock.date().isoformat():
        raise HTTPException(422, "Current session and exact key required.")
    try:
        s = Session(symbol, session)
        now = int(clock.timestamp() * 1000)
        if not (tick_watch_enabled() and s.regular and is_trading_day(s.day)
                and s.at(555) <= now < s.at(930)):
            return dict(instrument_key=instrument_key, timeframe="1m", bars=[], as_of_ms=now)
        return await load(get_db(), s, instrument_key, now)
    except (ValueError, MissingEvidence):
        raise HTTPException(422, "Unsupported instrument.")
    except (PyMongoError, TimeoutError, OSError):
        raise HTTPException(503, "Passive chart unavailable.")


@api.get("/observations")
async def observations(
    response: Response, symbol: Literal["NIFTY", "SENSEX"], session: str, as_of_ms: int | None = None
):
    from app.option_engine.observer import identity
    from app.option_engine.observation_store import report
    from app.option_engine.config import local_enabled
    response.headers["Cache-Control"] = "no-store"
    try:
        s = Session(symbol, session)
        if as_of_ms is not None and not s.at(0) <= as_of_ms < s.at(1440):
            raise ValueError()
    except (ValueError, OverflowError, OSError) as exc:
        raise HTTPException(422, "Invalid IST session or cursor.") from exc
    if not shared_enabled():
        return dict(status="DISABLED", symbol=s.symbol, session=s.day)
    cutoff = min(as_of_ms or s.at(1440), int(datetime.now(IST).timestamp() * 1000))
    try:
        doc = await get_db()[SHARED_JOURNAL].find_one({"_id": identity(s)}, {"steps": 1, "version": 1})
        result = report(s, doc, cutoff)
    except PyMongoError as exc:
        raise HTTPException(503, "Observation store unavailable.") from exc
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
        raise HTTPException(409, "Observation receipt check failed.") from exc
    if local_enabled():
        try:
            local = await get_db()[SHARED_JOURNAL].find_one(
                {"_id": identity(s, local=True)}, {"steps": 1, "version": 1}
            )
            result["local"] = report(s, local, cutoff, local=True)
        except (PyMongoError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
            result["local"] = dict(report(s, None, cutoff, local=True), status="UNAVAILABLE")
    return result


@api.get("/coverage")
async def coverage(
    response: Response, symbol: Literal["NIFTY", "SENSEX"], session: str, as_of_ms: int | None = None
):
    response.headers["Cache-Control"] = "no-store"
    try:
        s = Session(symbol, session)
        if as_of_ms is not None and not s.at(0) <= as_of_ms < s.at(1440):
            raise ValueError()
    except (ValueError, OverflowError, OSError) as exc:
        raise HTTPException(422, "Invalid IST session or cursor.") from exc
    if not readable():
        return {"status": "DISABLED"}
    cutoff = min(as_of_ms or s.at(1440), int(datetime.now(IST).timestamp() * 1000))
    try:
        return await load_coverage(get_db(), s, cutoff)
    except PyMongoError as exc:
        raise HTTPException(503, "Recorded input store unavailable.") from exc
    except (KeyError, ValueError, AttributeError, TypeError, OverflowError) as exc:
        raise HTTPException(409, "Recorded evidence failed validation.") from exc
