"""Coverage may request a contract. Only witnessed, timely publications admit the field."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from app.option_engine import local_ws, market
from app.option_engine.config import MINUTE, OPEN, Session, broad_coverage
from app.option_engine.readiness import readiness
from tests.test_astra_local_ws import S, T, Stream, book, enabled, tick, KEY, SECOND
from tests.test_astra_shared_observer import database

FLAG = "ALPHAFORGE_ASTRA_COVERAGE"


@pytest.mark.asyncio
async def test_late_start_observes_both_indices_without_admitting_open(enabled, monkeypatch, database):
    other = Session("SENSEX", "2026-12-24")
    trackers = [local_ws.Tracker(S, book(376, known=T - 500))]
    other_book = book(382, known=other.at(615) - 500)
    other_book.update(symbol=other.symbol, expiry=other.day, session=other.day)
    for t in other_book["terms"]:
        token = t["instrument_key"].replace("NSE_FO", "BSE_FO")
        t.update(
            symbol=other.symbol, expiry=other.day, instrument_key=token, contract_key=token + "|" + other.day
        )
    trackers.append(local_ws.Tracker(other, other_book))
    assert not broad_coverage()
    assert not await local_ws._wanted(database, trackers[0], T)
    monkeypatch.setenv(FLAG, "1")
    for tracker in trackers:
        assert await local_ws._wanted(database, tracker, tracker.s.at(615)) == set(tracker.keys)
        await database[market.BOOKS].insert_one(
            dict(tracker.book, _id=f"market-v1:{tracker.s.symbol}:{tracker.s.day}")
        )
        observed = await readiness(database, tracker.s, tracker.expiry, tracker.s.at(615), None)
        assert observed["master"] == "LATE" and not observed["basket"] and not observed["cycle"]
        assert observed["expiry_day"]
    stream = Stream(54)
    monkeypatch.setattr(local_ws, "_drain", AsyncMock())
    for tracker in trackers:
        await local_ws.watch(database, stream, tracker, lambda: tracker.s.at(615))
        assert tracker.subscribed == len(tracker.keys) and not stream.leases
    assert stream.peak == 2 and stream.queue is None


@pytest.mark.asyncio
async def test_protect_consumers_and_use_nearest_under_pressure(enabled, monkeypatch, database):
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.setattr(local_ws, "_drain", AsyncMock())
    stream = Stream(1296)
    await database.ticks.insert_one(
        dict(
            instrument_key=S.index_key, ts=T - 300, ingest_ts=T - 100, source="upstox_ws_v3", last_price=25000
        )
    )
    tracker = local_ws.Tracker(S, book(382))
    await local_ws.watch(database, stream, tracker, lambda: T)
    assert tracker.subscribed == 4
    assert len(stream.existing) == 1296 and not stream.leases
    called = local_ws._drain.await_args.args[2]
    assert len(called.keys) == 382


@pytest.mark.asyncio
async def test_coverage_comparison_never_bridges_disconnect_or_missing_side(enabled, monkeypatch, database):
    monkeypatch.setenv(FLAG, "1")
    tracker = local_ws.Tracker(S, book())
    tracker.subscribed = 2
    for offset in range(31):
        end = T + offset * MINUTE
        if offset == 20:
            tracker.gap()
        for at in (end - 300, end):
            tracker.push(tick(at))
            tracker.push(tick(at, SECOND, option_greeks=None))
        if offset % 5 == 0:
            assert await local_ws.seal(database, tracker, end, lambda: end + 10)
            row = await database[market.BOOKS].find_one({"cutoff": end})
            summary = row["summary"]
            assert summary["oi_ce"] == summary["oi_pe"] == summary["delta_ce"] == 1
            assert summary["delta_pe"] == 0
            assert summary["oi_pairs"] == (2 if offset == 15 else 0)
            assert len(tracker.oi_runs) <= 3
    assert not await database.ticks.count_documents({})


@pytest.mark.asyncio
async def test_preopen_readiness_respects_clock_and_scope(enabled, database):
    s = Session("SENSEX", "2026-12-24")
    known = s.at(OPEN - 1)
    scope = dict(symbol=s.symbol, session=s.day, expiry=s.day, known_ms=known)
    await database[market.BOOKS].insert_one(dict(scope, _id=f"market-v1:{s.symbol}:{s.day}"))
    await database.astra_directional_manifest.insert_one(
        dict(
            scope,
            _id=f"{s.symbol}:{s.day}",
            schema="astra-manifest-v1",
            cycle=dict(known_ms=known),
            basket=dict(known_ms=s.at(OPEN) + 1),
        )
    )
    early = await readiness(database, s, s.day, known - 1, None)
    assert early["master"] == "MISSING" and not early["cycle"]
    status = await readiness(
        database,
        s,
        s.day,
        s.at(OPEN),
        dict(listed=2, subscribed=2, listed_ce=1, listed_pe=1, oi_ce=1, oi_pe=0),
    )
    assert status["master"] == "PREOPEN" and status["cycle"] and not status["basket"]
    assert any("PE OI" in text for text in status["notes"])
    assert any("13:55" in text for text in status["notes"])
