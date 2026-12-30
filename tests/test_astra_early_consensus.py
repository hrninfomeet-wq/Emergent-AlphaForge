"""The +10s evidence cut is fixed. Only idle time awaiting the S5 receipt can shrink."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.option_engine import observer
from app.option_engine.config import COLLECTION, END, FLAG, GRACE_MS, SHARED_FLAG, SHARED_JOURNAL
from app.option_engine.observation_store import report
from tests.test_astra_directional import NIFTY, SENSEX


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("minute", [565, END - 1, END, 899])
def test_seal_margin_and_legacy_clock(s, minute):
    start = s.at(minute)
    assert observer.due(s, start + GRACE_MS + 249) is None
    assert observer.due(s, start + GRACE_MS + 250) == minute
    assert observer.due(s, start + 20_000) == minute


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("local", [True, False])
@pytest.mark.parametrize("case,expected,reason", [
    ("committed", 10_250, "WATCHING"),
    ("disabled", 10_250, "S5_OBSERVER_DISABLED"),
    ("done", 10_250, "S5_COMPLETE"),
    ("delayed", 10_650, "WATCHING"),
    ("missing", 20_000, "AWAITING_S5"),
    ("expiry", 10_250, "OBSERVATION_WINDOW_CLOSED"),
    ("frozen", None, None),
])
async def test_no_early_commit_or_late_s5_loss(monkeypatch, s, local, case, expected, reason):
    minute = END if case == "expiry" else END - 1
    start = s.at(minute)
    now = start + 10_250
    seal = start + GRACE_MS
    monkeypatch.setenv(FLAG, "0" if case == "disabled" else "1")
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1" if local else "0")
    monkeypatch.setattr(observer, "now_ms", lambda: now)

    async def read(*args):
        if case in {"frozen", "missing"}:
            return None
        prior = case == "done" or (case == "delayed" and now < start + 10_590)
        packet = dict(minute=minute - int(prior), decision_ms=seal - 60_000 * int(prior))
        return dict(steps=[dict(packet=packet, events=[])], state=dict(done=case == "done"))

    async def sleep(seconds):
        nonlocal now
        assert not table.insert_one.await_count and 0 < seconds <= 0.2
        if case != "frozen":
            now += round(seconds * 1000)

    monkeypatch.setattr(observer, "asyncio", SimpleNamespace(
        wait_for=asyncio.wait_for, sleep=sleep, gather=asyncio.gather,
    ))
    table = SimpleNamespace(find_one=AsyncMock(return_value=None), insert_one=AsyncMock())
    db = {COLLECTION: SimpleNamespace(find_one=AsyncMock(side_effect=read)), SHARED_JOURNAL: table}
    await observer._observe_ready(db, s, None, None)
    if case == "frozen":
        table.find_one.assert_not_awaited()
        db[COLLECTION].find_one.assert_awaited_once()
        return
    assert now == start + expected
    assert table.insert_one.await_count == 1 + int(local)
    for call in table.insert_one.await_args_list:
        doc, = call.args
        is_local = doc["_id"] == observer.identity(s, local=True)
        assert not report(s, doc, now - 1, local=is_local)["strategies"]
        view = report(s, doc, now, local=is_local, verify=True)
        assert view["through_ms"] == now
        if not is_local:
            assert view["strategies"]["S5"] == dict(
                reason=reason, decision_ms=seal if reason == "WATCHING" else now,
            )
