"""Offline checks for the two concurrent ASTRA S5 observers and their durable GET budget."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from app import upstox_client
from app.option_engine.budget import BUDGET, WRITE_MARGIN_MS
from app.option_engine.capture import MarketData, capture_once, receipt
from app.option_engine.config import CAPTURE_FLAG, FLAG, GRACE_MS, INDEX_FLAG, REFERENCE, SHARED_FLAG, Session
from .test_option_engine import NIFTY
from .test_option_engine_capture import provider


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for flag in (FLAG, CAPTURE_FLAG, SHARED_FLAG, INDEX_FLAG):
        monkeypatch.setenv(flag, "1")
    monkeypatch.setattr(upstox_client, "_priority_gets", 0)
    monkeypatch.setattr(upstox_client, "_limited_until", 0)
    monkeypatch.setattr(upstox_client, "get_token", AsyncMock(side_effect=AssertionError("offline only")))


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["provider", "lease"])
async def test_short_remaining_cooldown_can_expire_inside_existing_slot(monkeypatch, source):
    db = provider(monkeypatch)
    await db.collect()
    expires = NIFTY.at(REFERENCE) + 2700
    if source == "lease":
        db.inputs.docs[BUDGET].update(next_ms=expires, limited=True)
    else:
        monkeypatch.setattr(upstox_client, "market_read_pressure",
                            lambda: (0, max(0, expires - db.clock()) / 1000))
    assert await db.collect(REFERENCE)
    batch = await receipt(db, NIFTY, REFERENCE)
    assert len(db.requested) == 1
    assert batch["coverage"]["received"] == 20
    assert expires <= batch["attempts"][0]["requested_ms"] <= batch["deadline_ms"]


async def _both(monkeypatch):
    first = provider(monkeypatch)
    await first.collect()
    second = provider(monkeypatch, Session("SENSEX", NIFTY.day), "2026-12-24", 7)
    await second.collect()
    second.inputs.docs.pop(BUDGET)
    first.inputs.docs.update(second.inputs.docs)
    monkeypatch.setattr(upstox_client, "_authenticated_get", first.get)
    first.now = NIFTY.at(REFERENCE) + 1000
    return first, second.s


async def _launch(db, sensex):
    reader = MarketData()

    async def collect(s):
        return await capture_once(db, s, clock=db.clock, sleep=db.sleep, reader=reader)

    assert all(await asyncio.gather(collect(NIFTY), collect(sensex)))
    return await receipt(db, NIFTY, REFERENCE), await receipt(db, sensex, REFERENCE)


@pytest.mark.asyncio
async def test_shared_market_read_has_two_exact_independent_receipts(monkeypatch):
    db, sensex = await _both(monkeypatch)
    first, second = await _launch(db, sensex)
    assert len(db.requested) == 1
    assert len(db.requested[0]) == 20 + 14 + 2
    assert first["attempts"][0]["requested_ms"] == second["attempts"][0]["requested_ms"]
    for batch, session, count in ((first, NIFTY, 20), (second, sensex, 14)):
        assert batch["coverage"] == dict(requested=count, received=count, failed=0, issues={})
        assert batch["index"]["instrument_key"] == session.index_key
        assert all(row["underlying"] == session.symbol for row in batch["rows"])
        assert set(batch["attempts"][0]["keys"]) == {session.index_key, *[r["instrument_key"] for r in batch["rows"]]}


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["provider", "lease"])
async def test_unavailable_until_write_margin_preserves_both_denials_without_dispatch(monkeypatch, source):
    db, sensex = await _both(monkeypatch)
    expires = NIFTY.at(REFERENCE) + GRACE_MS - WRITE_MARGIN_MS
    if source == "lease":
        db.inputs.docs[BUDGET].update(next_ms=expires, limited=True)
    else:
        monkeypatch.setattr(upstox_client, "market_read_pressure",
                            lambda: (0, max(0, expires - db.clock()) / 1000))
    for batch in await _launch(db, sensex):
        assert len(batch["attempts"]) == 1
        assert "requested_ms" not in batch["attempts"][0]
        assert set(batch["coverage"]["issues"].values()) == {"RATE_LIMITED"}
    assert not db.requested


@pytest.mark.asyncio
@pytest.mark.parametrize("duplicate", [True, False])
async def test_only_the_affected_option_is_retried_after_shared_partial(monkeypatch, duplicate):
    db, sensex = await _both(monkeypatch)
    key = "BSE_FO|2000"

    def partial(_, data):
        if len(db.requested) == 1:
            token = next(k for k, q in data.items() if q["instrument_token"] == key)
            if duplicate:
                data["extra"] = data[token]
            else:
                data.pop(token)

    db.fault = partial
    first, second = await _launch(db, sensex)
    assert len(db.requested) == 2 and db.requested[-1] == [key]
    assert len(first["attempts"]) == 1 and first["coverage"]["received"] == 20
    earlier, later = second["attempts"]
    assert set(earlier["issues"].values()) == {"DUPLICATE_TOKEN" if duplicate else "MISSING_TOKEN"}
    assert earlier["accepted"] == 13 and later["accepted"] == 1
    assert earlier["received_ms"] < later["requested_ms"] < second["deadline_ms"]
    assert second["coverage"]["received"] == 14


@pytest.mark.asyncio
async def test_shared_429_is_one_attempt_and_one_durable_cooldown(monkeypatch):
    db, sensex = await _both(monkeypatch)
    refused = AsyncMock(side_effect=upstox_client.MarketRateLimit(95))
    monkeypatch.setattr(upstox_client, "_authenticated_get", refused)
    first, second = await _launch(db, sensex)
    assert refused.await_count == 1
    for batch in (first, second):
        assert len(batch["attempts"]) == 1
        assert batch["attempts"][0]["requested_ms"] == db.now
        assert set(batch["coverage"]["issues"].values()) == {"RATE_LIMITED"}
    assert db.inputs.docs[BUDGET]["limited"]
    assert db.inputs.docs[BUDGET]["next_ms"] == db.now + 95_000


@pytest.mark.asyncio
async def test_cancel_one_in_flight_reader_does_not_cancel_the_other_or_reopen_a_claim(monkeypatch):
    db, sensex = await _both(monkeypatch)
    reader = MarketData()
    pending, release = asyncio.Event(), asyncio.Event()

    async def delayed(*args, **kwargs):
        pending.set()
        await release.wait()
        return await db.get(*args, **kwargs)

    monkeypatch.setattr(upstox_client, "_authenticated_get", delayed)
    tasks = [asyncio.create_task(capture_once(db, s, clock=db.clock, sleep=db.sleep, reader=reader))
             for s in (NIFTY, sensex)]
    await asyncio.wait_for(pending.wait(), 1)
    tasks[0].cancel()
    with pytest.raises(asyncio.CancelledError):
        await tasks[0]
    release.set()
    assert await tasks[1]
    assert not reader.waiting
    assert (await receipt(db, sensex, REFERENCE))["coverage"]["received"] == 14
    assert not await capture_once(db, NIFTY, clock=db.clock, sleep=db.sleep, reader=reader)
    assert len(db.requested) == 1
