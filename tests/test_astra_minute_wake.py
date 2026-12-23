"""A timer wake can precede the wall-clock boundary in a market-data container."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.option_engine import capture, coordinator, observer
from app.option_engine.config import END, GRACE_MS, IST, Session


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol", ["NIFTY", "SENSEX"])
@pytest.mark.parametrize(
    "worker,offset",
    [
        ("s5", GRACE_MS),
        ("capture", capture.FIRST_READ_MS),
        ("shared", observer._wake(638)),
        ("expiry", observer._wake(841)),
        ("end", 0),
    ],
)
async def test_early_timer_never_reads_previous_slot(monkeypatch, symbol, worker, offset):
    s = Session(symbol, "2026-12-23")
    minute = {"expiry": 841, "end": END}.get(worker, 638)
    target = s.at(minute) + offset
    now = target - 30000
    seen = []

    async def early(seconds):
        nonlocal now
        # The first timer returns five milliseconds early. Wall time then catches up.
        elapsed = round(seconds * 1000)
        now += elapsed - 5 if elapsed > 100 else elapsed

    async def observe(*args):
        seen.append(now)
        if len(seen) == 2:
            raise asyncio.CancelledError()

    module = coordinator if worker in ("s5", "end") else capture if worker == "capture" else observer
    monkeypatch.setattr(module, "now_ms", lambda: now)
    monkeypatch.setattr(module, "asyncio", SimpleNamespace(sleep=early, wait_for=asyncio.wait_for))
    monkeypatch.setattr(
        module,
        "datetime",
        SimpleNamespace(
            now=lambda tz: datetime.fromtimestamp(now / 1000, IST), fromtimestamp=datetime.fromtimestamp
        ),
    )
    if module is capture:
        monkeypatch.setattr(module, "capturing", lambda: True)
        monkeypatch.setattr(module, "capture_once", observe)
        run = module.watch
    else:
        monkeypatch.setattr(module, "enabled" if module is coordinator else "shared_enabled", lambda: True)
        monkeypatch.setattr(module, "observe_once", observe)
        if module is observer:

            async def no_network(*args):
                return None

            monkeypatch.setattr(module, "session_book", no_network)
        run = module._watch
    with pytest.raises(asyncio.CancelledError):
        await run(None, symbol)
    assert target <= seen[-1] <= target + 50
    if module is coordinator:
        assert coordinator.due(s, seen[-1]) == minute
    if module is observer:
        assert observer.due(s, seen[-1]) == minute


@pytest.mark.asyncio
async def test_recheck_multiple_early_wakes_without_postdating_or_moving_cut():
    when = 1000

    async def sleep(seconds):
        nonlocal when
        when += max(1, round(seconds * 1000) - 3)

    await capture._until(62000, lambda: when, sleep)
    assert 62000 <= when <= 62010
