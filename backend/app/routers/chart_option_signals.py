"""Read-only snapshots and refresh events for the shadow option journal."""

import asyncio
import json
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pymongo.errors import PyMongoError

from app.tick_stream import SSE_HEADERS

api = APIRouter(prefix="/option-signals", tags=["charts"])
Symbol = Literal["NIFTY", "SENSEX"]
_service = None
_replay_slot = asyncio.Lock()


def service():
    global _service
    if _service is None:
        from app.db import get_db
        from app.shadow_journal import ShadowJournal
        from app.shadow_context import upstox_daily_reference
        from app.shadow_market import ShadowMarket
        from app.runtime import live_candle_roller, upstox_stream_manager

        db = get_db()
        market = ShadowMarket(db, tick_lookup=upstox_stream_manager.latest_tick_for)
        _service = ShadowJournal(
            db, market, forming=live_candle_roller.forming_bar, forming_event=live_candle_roller.forming_event,
            daily_provider=upstox_daily_reference,
        )
    return _service


@api.get("")
async def history(
    symbol: Symbol, limit: int = Query(40, ge=1, le=200), before: int | None = Query(None, gt=0)
):
    try:
        return await service().snapshot(symbol, limit, before)
    except Exception as exc:
        raise HTTPException(503, "Option signal journal unavailable.") from exc


@api.get("/stream")
async def stream(symbol: Symbol, request: Request):
    journal = service()

    async def events():
        queue = asyncio.Queue(maxsize=32)
        journal.listeners[symbol].add(queue)
        try:
            # Always resume from durable history. Toasts are only sent for decisions
            # witnessed during this connection, including after a browser reconnect.
            yield "event: journal\ndata: " + json.dumps({"symbol": symbol, "refresh": True}) + "\n\n"
            while not await request.is_disconnected():
                try:
                    kind, data = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                packet = {**data, "sent_ms": journal.clock()}
                yield f"event: {kind}\ndata: {json.dumps(packet,allow_nan=False)}\n\n"
        finally:
            journal.listeners[symbol].discard(queue)

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


@api.get("/replay")
async def replay_history(symbol: Symbol, start: date, end: date):
    from app.db import get_db
    from app.mtf_replay import IST, MAX_DAYS, replay

    if not 0 <= (end - start).days < MAX_DAYS or end >= datetime.now(IST).date():
        raise HTTPException(422, f"Choose up to {MAX_DAYS} calendar days ending before today in IST.")
    if _replay_slot.locked():
        raise HTTPException(429, "Another option replay is running.")
    try:
        async with _replay_slot:
            return await asyncio.wait_for(replay(get_db(), symbol, start, end), timeout=25)
    except asyncio.TimeoutError as exc:
        raise HTTPException(503, "Option replay timed out.") from exc
    except (PyMongoError, ValueError) as exc:
        raise HTTPException(503, "Option replay data is unavailable.") from exc
