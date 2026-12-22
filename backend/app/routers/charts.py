"""Private chart terminal: history, market stream and read-only overlays."""
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.chart_data import get_chart_data_service
from app.chart_positions import chart_positions
from app.chart_stream import chart_event_stream, chart_multi_event_stream, parse_chart_channels
from app.tick_stream import SSE_HEADERS

api = APIRouter(prefix="/charts", tags=["charts"])


async def _instrument(key):
    try:
        return await get_chart_data_service().resolve(key)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "Instrument catalogue is unavailable; try a saved index or retry.") from exc


@api.get("/instruments")
async def instruments(q: str = Query("", max_length=100), limit: int = Query(30, ge=1, le=100)):
    try:
        return await get_chart_data_service().search(q, limit=limit)
    except Exception as exc:
        raise HTTPException(503, "Instrument search is temporarily unavailable.") from exc


@api.get("/opening-study")
async def opening_study(day: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    from datetime import date
    from fastapi.responses import JSONResponse
    from app.db import get_db
    from app.opening_review import review

    if day is not None:
        try:
            date.fromisoformat(day)
        except ValueError as exc:
            raise HTTPException(422, "Choose a valid session date.") from exc
    try:
        payload = await review(get_db(), day)
    except ValueError as exc:
        raise HTTPException(422, "Session or study data unavailable for that date.") from exc
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


@api.get("/premium-forward")
async def premium_forward(day: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    from datetime import datetime
    from app.chart_data import IST
    from app.db import get_db
    from app.premium_forward import report
    if day is not None:
        try:
            datetime.fromisoformat(day)
        except ValueError as exc:
            raise HTTPException(422, "Choose a valid calendar date.") from exc
    return await report(get_db(), day or datetime.now(IST).date().isoformat())


@api.get("/premium-history")
async def premium_history(instrument_key: str = Query(..., max_length=200),
                          expiry: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                          strike: float | None = Query(None, gt=0, allow_inf_nan=False),
                          option_type: str | None = Query(None, pattern="^(CE|PE)$"),
                          day: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                          source: str = Query("auto", pattern="^(auto|recorded|paper|replay|candles)$"),
                          strict_chop: bool = False):
    from app.chart_premium_flow import archived_contract
    from app.chart_premium_signals import SYMBOLS
    from app.db import get_db
    from app.premium_history import history
    terms = (expiry, strike, option_type)
    if instrument_key in SYMBOLS and all(v is None for v in terms):
        instrument = dict(instrument_key=instrument_key, kind="index", symbol=SYMBOLS[instrument_key])
    elif all(v is not None for v in terms):
        instrument = await archived_contract(instrument_key, expiry, strike, option_type)
        if not instrument:
            raise HTTPException(409, "Dated option terms unavailable. Try history on its index.")
    else:
        raise HTTPException(422, "Select a supported index or a complete dated contract.")
    try:
        return await history(get_db(), get_chart_data_service(), instrument, day, source, strict_chop)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@api.get("/premium-signals")
async def premium_signals(instrument_key: str = Query(..., max_length=200),
                          expiry: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                          strike: float | None = Query(None, gt=0, allow_inf_nan=False),
                          option_type: str | None = Query(None, pattern="^(CE|PE)$"),
                          timeframe: str = Query("1m", pattern="^(1m|5m)$"),
                          as_of_ms: int | None = Query(None, gt=0),
                          study: str = Query("pullback", pattern="^(pullback|flow)$"),
                          strict_chop: bool = False):
    from app.chart_premium_signals import premium_frame
    if strict_chop and study != "flow":
        raise HTTPException(422, "The strict sideways filter requires Flow v2.")
    supplied = (expiry, strike, option_type)
    if any(v is None for v in supplied) and (study != "flow" or any(v is not None for v in supplied)):
        raise HTTPException(422, "Option requests require expiry, strike and option type.")
    if study == "flow" and as_of_ms is not None and expiry is not None:
        from app.chart_premium_flow import archived_contract
        instrument = await archived_contract(instrument_key, expiry, strike, option_type)
        if not instrument:
            raise HTTPException(409, "Dated option terms unavailable for replay.")
    else:
        instrument = await _instrument(instrument_key)
    expected = dict(instrument_key=instrument_key, expiry=expiry, strike=strike, option_type=option_type)
    if instrument.get("kind") == "index":
        if study != "flow" or any(v is not None for v in (expiry, strike, option_type)):
            raise HTTPException(400, "Use the flow study without option terms for an index.")
    elif instrument.get("kind") != "option" or any(instrument.get(k) != v for k, v in expected.items()):
        raise HTTPException(409, "Option identity changed. Reselect the expiry, strike and side.")
    try:
        if study == "flow":
            from app.chart_premium_flow import flow_frame
            return await flow_frame(get_chart_data_service(), instrument, timeframe, as_of_ms,
                                    strict_chop=strict_chop)
        return await premium_frame(get_chart_data_service(), instrument, timeframe, as_of_ms)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "Premium signal history unavailable. Please retry.") from exc


@api.get("/history")
async def history(instrument_key: str = Query(..., max_length=200),
                  timeframe: str = Query("1m", pattern="^(1m|3m|5m|15m|30m|1h|1d|1w)$"),
                  limit: int = Query(600, ge=2, le=2000), before: int | None = Query(None, gt=0)):
    try:
        return await get_chart_data_service().history(instrument_key, timeframe=timeframe, limit=limit, before=before)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "Chart history is temporarily unavailable.") from exc


@api.get("/history/around")
async def history_around(instrument_key: str = Query(..., max_length=200),
                         timeframe: str = Query("1m", pattern="^(1m|3m|5m|15m|30m|1h|1d|1w)$"),
                         at: int = Query(..., gt=0)):
    try:
        return await get_chart_data_service().history_around(instrument_key, timeframe, at)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "Chart history is temporarily unavailable.") from exc


@api.get("/stream")
async def stream(request: Request, instrument_key: str = Query(..., max_length=200),
                 timeframe: str = Query("1m", pattern="^(1m|3m|5m|15m|30m|1h|1d|1w)$")):
    from app.runtime import upstox_stream_manager
    instrument = await _instrument(instrument_key)
    return StreamingResponse(chart_event_stream(
        manager=upstox_stream_manager, instrument=instrument, timeframe=timeframe,
        history_loader=get_chart_data_service().history, is_disconnected=request.is_disconnected,
        history_peek=get_chart_data_service().peek_history,
    ), media_type="text/event-stream", headers=SSE_HEADERS)


@api.get("/positions")
async def positions(instrument_key: str = Query(..., max_length=200)):
    return await chart_positions(await _instrument(instrument_key))


@api.get("/streams")
async def streams(request: Request, channels: str = Query(..., max_length=12000)):
    try:
        selected = parse_chart_channels(channels)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    resolved, errors = [], []
    for channel in selected:
        try:
            resolved.append((await _instrument(channel["instrument_key"]), channel["timeframe"]))
        except HTTPException as exc:
            # A saved/expired instrument cannot disable the other visible charts.
            errors.append({**channel, "warnings": [str(exc.detail)]})
    manager = None
    if resolved:
        from app.runtime import upstox_stream_manager
        manager = upstox_stream_manager
    service = get_chart_data_service()
    return StreamingResponse(chart_multi_event_stream(
        manager=manager, channels=resolved, history_loader=service.history,
        is_disconnected=request.is_disconnected, history_peek=service.peek_history,
        initial_errors=errors,
    ), media_type="text/event-stream", headers=SSE_HEADERS)


# Watchlist preferences and quotes share this chart-only API namespace.
from app.routers.chart_watchlist import api as watchlist_api
api.include_router(watchlist_api)

from app.routers.chart_options import api as options_api
api.include_router(options_api)

from app.routers.chart_research import api as research_api
api.include_router(research_api)
from app.routers.chart_option_signals import api as option_signals_api
api.include_router(option_signals_api)
