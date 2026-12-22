from datetime import datetime, timedelta
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import intraday_option_capture as capture


DAY = "2026-11-19"
OPEN = datetime.fromisoformat(DAY + "T09:15:00+05:30")


def candle(minute=0, volume=100, oi=250):
    return [(OPEN + timedelta(minutes=minute)).isoformat(), 100, 110, 90, 105, volume, oi]


def book(inst="NIFTY", expiry=DAY):
    return [dict(underlying=inst, underlying_key=capture.INSTRUMENT_KEYS[inst],
                 expiry_date=expiry, strike=25000, side=side,
                 instrument_key=f"{capture.EXCHANGES[inst]}|{i}")
            for i, side in enumerate(("CE", "PE"), 1)]


def test_only_unambiguous_finalized_ohlc_and_real_volume_oi_are_ingested():
    bad_price = candle(1)
    bad_price[2] = 98
    rows = [candle(-1), candle(0, 0, 0), bad_price, candle(2, None), candle(3)[:6],
            candle(4, oi=float("nan")), candle(5), candle(5, oi=249), candle(6)]
    assert list(capture._closed_rows({"data": {"candles": rows}}, OPEN,
                                     OPEN + timedelta(minutes=6)).values()) == [candle(0, 0, 0)]


def test_nearest_expiry_and_distinct_verified_identities_are_required():
    pair = book()
    later = book(expiry="2026-11-26")
    assert capture._active_pair(later + pair, "NIFTY", DAY, 25000)["PE"] == pair[1]
    # One side at the later expiry cannot stand in for a missing nearest leg.
    with pytest.raises(ValueError, match="missing"):
        capture._active_pair(later + [pair[0]], "NIFTY", DAY, 25000)
    with pytest.raises(ValueError, match="Ambiguous"):
        capture._active_pair(pair + [{**pair[0], "instrument_key": "NSE_FO|3"}], "NIFTY", DAY, 25000)
    with pytest.raises(ValueError, match="contract key"):
        capture._active_pair([pair[0], {**pair[1], "instrument_key": "BSE_FO|4"}], "NIFTY", DAY, 25000)


@pytest.mark.asyncio
async def test_concurrent_refresh_retry_and_late_bar_use_the_exact_opening_contract(monkeypatch):
    current = OPEN + timedelta(minutes=3)
    anchor = AsyncMock(side_effect=lambda q, projection: {"close": 25009.0} if q == {
        "instrument": "NIFTY", "ts": int(OPEN.timestamp()*1000)} else None)
    db = SimpleNamespace(candles_1m=SimpleNamespace(find_one=anchor),
                         option_contracts=SimpleNamespace(update_one=AsyncMock()))
    contracts = AsyncMock(return_value=book())
    transient_error = True
    async def fetch(url):
        nonlocal transient_error
        if "NSE_FO%7C2/" in url and transient_error:
            transient_error = False
            raise RuntimeError("provider unavailable")
        rows = [candle(0), candle(2), candle(3)]
        if current >= OPEN + timedelta(minutes=4):
            rows.extend([candle(1), candle(4)])
        return {"data": {"candles": rows}}
    get = AsyncMock(side_effect=fetch)
    persist = AsyncMock()
    monkeypatch.setattr(capture.upstox_client, "fetch_option_contracts", contracts)
    monkeypatch.setattr(capture.upstox_client, "_authenticated_get", get)
    monkeypatch.setattr(capture, "persist_option_candles_bulk", persist)
    worker = capture.IntradayOptionCapture(db=db, clock=lambda: current)

    first, second = await asyncio.gather(worker.refresh(), worker.refresh())
    assert first["NIFTY"]["PE"] == {"error": "RuntimeError"}
    assert first["SENSEX"]["status"] == "waiting_for_opening_spot_candle"
    assert second == {"status": "already_polled"}
    assert get.await_count == 2 and persist.await_count == 1
    assert persist.await_args.args[1]["ts"].tolist() == [int((OPEN+timedelta(minutes=i)).timestamp()*1000) for i in [0, 2]]
    current += timedelta(minutes=1)
    retried = await worker.refresh()
    assert retried["NIFTY"] == {"CE": {"available": 4, "written": 2}, "PE": {"available": 4, "written": 4}}
    assert contracts.await_count == 1 and get.await_count == 4
    assert db.option_contracts.update_one.await_count == 2
    match, update = db.option_contracts.update_one.await_args.args
    assert match["expiry_date"] == DAY and match["side"] == "PE"
    assert set(update) == {"$setOnInsert"}
    assert persist.await_args.kwargs["verify_identity"] is True
    assert persist.await_args.args[1].iloc[0]["source_endpoint"] == "intraday-candle-v3"


@pytest.mark.asyncio
async def test_no_fetch_before_opening_bar_closes_on_holidays_or_off_hours():
    for now in (OPEN + timedelta(seconds=59), OPEN + timedelta(hours=9), OPEN + timedelta(days=2, hours=1)):
        worker = capture.IntradayOptionCapture(db=object(), clock=lambda: now)
        assert await worker.refresh() == {"status": "outside_session"}
