"""A complete decision can use complementary real minutes, never a synthetic candle."""
from unittest.mock import AsyncMock

import pytest

from app import upstox_client
from app.option_engine import market_inputs as inputs
from app.option_engine.config import GRACE_MS, MINUTE, OPEN
from app.option_engine.directional_data import _support_bars
from app.option_engine.market import MarketCut
from app.option_engine.terms import MissingEvidence
from tests.test_astra_market_inputs import Clock, NIFTY, SENSEX, _book, _payload, _run, active, database


async def _paired(db, s, *, late=0, volume=40, duplicate=False):
    book, _ = await _book(db, s, s.day)
    term, future = book["terms"][0], book["future"]["contract_key"]
    # The timed collector got minutes 1 and 3. The independent warehouse got minute 2.
    for m in (OPEN + 1, OPEN + 3):
        item = await inputs.plan(db, s, m)
        item["tokens"][term["instrument_key"]] = term["contract_key"]
        quotes = list(_payload(item["tokens"], s.at(m), m - OPEN)["data"].values())
        await inputs._save(db, item, quotes, m, s.at(m), s.at(m) + 103)
    end = s.at(OPEN + 2)
    actual = end + GRACE_MS + late
    prices = dict(ts=end - MINUTE, bar_end_ts=end, open=2, high=2, low=2, close=2, volume=volume)
    for instr in (s.symbol, future):
        doc = dict(prices, instrument=instr, available_ms=actual, bar_status="final", volume_mode="minute_delta")
        await db.candles_1m.insert_one(dict(doc))
        if duplicate:
            await db.candles_1m.insert_one(dict(doc, close=1, low=1))
    option = dict(prices, **term, underlying=s.symbol, expiry_date=s.day, last_retrieved_at=actual)
    await db.options_1m.insert_one(dict(option))
    if duplicate:
        await db.options_1m.insert_one(dict(option, close=1, low=1))
    return MarketCut(db, s, OPEN + 3, book), term["contract_key"], future


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_complementary_receipts_are_ordered_whole_and_preserve_clocks(database, active, s):
    cut, option, future = await _paired(database, s)
    for bars in (await cut.spot_bars(), (await _support_bars(cut, [future]))[future],
                 (await cut.option_bars([option]))[option]):
        assert [bar["end_ms"] for bar in bars] == [s.at(OPEN + i) for i in (1, 2, 3)]
        assert [bar["close"] for bar in bars] == [100, 200, 300]
        assert [bar["received_ms"] - bar["end_ms"] for bar in bars] == [103, GRACE_MS, 103]
    assert [bar["volume"] for bar in bars] == [100, 40, 100]
    assert (await cut.option_bars([option], OPEN + 1))[option] == bars[1:]


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", [dict(late=1), dict(duplicate=True), dict(volume=0)])
async def test_incomplete_ambiguous_and_zero_volume_never_promote(database, active, fault):
    cut, option, future = await _paired(database, NIFTY, **fault)
    if "volume" not in fault:
        with pytest.raises(MissingEvidence):
            await cut.spot_bars()
    assert not await _support_bars(cut, [future])
    assert not await cut.option_bars([option])


@pytest.mark.asyncio
async def test_short_cooldown_does_not_discard_the_support_slot(database, active, monkeypatch):
    s, m = SENSEX, OPEN + 1
    await _book(database, s, s.day)
    end = s.at(m)
    clock = Clock(end)
    monkeypatch.setattr(upstox_client, "market_read_pressure",
                        lambda: (0, max(0, end + 4500 - clock()) / 1000))
    reader = AsyncMock()
    reader.previous.side_effect = lambda keys: _payload(keys, end)
    assert await _run(database, s, m, reader, clock) == {s.symbol: (12, 0)}
    reader.previous.assert_awaited_once()
    assert clock() == end + 4500
