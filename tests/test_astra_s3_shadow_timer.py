"""The scheduled wake must cross the wall-clock boundary even in a VM."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.option_engine import s3_shadow as shadow


@pytest.mark.asyncio
@pytest.mark.parametrize("startup_ms", [0, 2])
async def test_wake_cannot_round_back_into_the_preceding_minute(monkeypatch, startup_ms):
    db = MagicMock()
    db[shadow.COLLECTION].create_index = AsyncMock()
    deadline = 1_798_182_260_000
    assert deadline % shadow.MINUTE == shadow.WAKE
    # The startup check may itself cross the next scheduled boundary.
    now = deadline-1
    observations = []
    sleeps = []

    async def sleep(seconds):
        nonlocal now
        sleeps.append(seconds)
        # A VM timer returns a millisecond early for the next full-minute wait.
        now += int(seconds*1000) - int(seconds > 0.9)

    async def poll(_db, stamp):
        nonlocal now
        observations.append(stamp)
        if len(observations) == 1:
            now += startup_ms

    monkeypatch.setattr(shadow, "now_ms", lambda: now)
    monkeypatch.setattr(shadow, "enabled", lambda: len(observations) < 3)
    monkeypatch.setattr(shadow, "poll", poll)
    monkeypatch.setattr(shadow.asyncio, "sleep", sleep)
    await shadow.run(db)
    assert observations[0] == deadline-1
    assert deadline <= observations[1] < deadline+15
    assert deadline+60000 <= observations[2] < deadline+60015
    assert sleeps.count(0.010) >= 2
    db[shadow.COLLECTION].create_index.assert_awaited_once_with("expires_at", expireAfterSeconds=0)
