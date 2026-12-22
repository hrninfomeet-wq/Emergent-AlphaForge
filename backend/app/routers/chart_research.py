"""Research-only chart routes; POST writes forecasts, never orders."""
import asyncio
import logging
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from app.chart_research import get_chart_research_service

api = APIRouter(prefix='/analysis', tags=['charts'])
_worker = None
_strategy_worker = None


@api.on_event('startup')
async def start_research_scoring():
    global _worker, _strategy_worker
    async def work():
        while True:
            await asyncio.sleep(30)
            try:
                await get_chart_research_service().settle_due()
            except Exception as exc:
                logging.getLogger(__name__).warning('Research settlement unavailable (%s)', type(exc).__name__)
    if _worker is None or _worker.done():
        _worker = asyncio.create_task(work())
    if _strategy_worker is None or _strategy_worker.done():
        ledger = get_chart_research_service().ledger
        if ledger is not None:
            _strategy_worker = asyncio.create_task(ledger.run(), name='chart-strategy-journal')


@api.on_event('shutdown')
async def stop_research_scoring():
    global _worker, _strategy_worker
    tasks = [task for task in (_worker, _strategy_worker) if task]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    _worker = _strategy_worker = None


class ObserveRequest(BaseModel):
    model_config = {'extra': 'forbid'}
    instrument_key: str = Field(min_length=1, max_length=200)
    timeframe: str = Field(max_length=4)
    strategy_id: str | None = Field(default=None, max_length=100)
    strategy_ids: list[str] | None = Field(default=None, max_length=8)
    forecast: bool = False
    before: int | None = Field(default=None, gt=0, le=253402300799)


class BarReplayRequest(BaseModel):
    model_config = {'extra': 'forbid'}
    instrument_key: str = Field(min_length=1, max_length=200)
    timeframe: str = Field(max_length=4)
    cursor: int = Field(strict=True, gt=0)
    end: int = Field(strict=True, gt=0)
    strategy_ids: list[str] = Field(default_factory=list, max_length=8)
    forecast: bool = False


@api.get('/catalog')
async def catalog(instrument_key: str, timeframe: str = '1m'):
    try:
        return await get_chart_research_service().catalog(instrument_key, timeframe)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, 'Chart analysis catalogue unavailable') from exc


@api.post('/observe')
async def observe(body: ObserveRequest):
    try:
        kwargs = {'before': body.before}
        if body.strategy_ids is not None:
            if any(not sid or len(sid) > 100 for sid in body.strategy_ids):
                raise ValueError('Invalid chart research strategy ID')
            kwargs['strategy_ids'] = body.strategy_ids
        return await get_chart_research_service().observe(
            body.instrument_key, body.timeframe, body.strategy_id, body.forecast, **kwargs)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, 'Chart analysis unavailable') from exc


@api.post('/replay')
async def bar_replay(body: BarReplayRequest):
    try:
        if any(not sid or len(sid) > 100 for sid in body.strategy_ids):
            raise ValueError('Invalid chart research strategy ID')
        return await get_chart_research_service().replay(
            body.instrument_key, body.timeframe, body.cursor, body.end,
            list(dict.fromkeys(body.strategy_ids)), body.forecast)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logging.getLogger(__name__).exception('Chart replay frame unavailable')
        raise HTTPException(503, 'Bar replay data is unavailable.') from exc


@api.get('/results')
async def results(instrument_key: str, strategy_ids: str = Query(default='', max_length=800),
                  limit: int = Query(default=100, ge=1, le=250), before: str | None = Query(default=None, max_length=330)):
    try:
        return await get_chart_research_service().ledger.results(instrument_key,
            [sid for sid in strategy_ids.split(',') if sid], limit, before)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
