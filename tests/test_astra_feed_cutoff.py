"""Exercise one real supervisor turn with in-memory managers and dated ASTRA tracks."""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import runtime
from app.option_engine import config, live_view, tick_watch
from app.option_engine.observation_store import digest
from app.option_engine.tick_levels import VERSION, Track, scope
from tests.test_live_feed_health import FakeManager


DAY = "2026-12-24"


def _signal(symbol, expiry, day=DAY):
    s = config.Session(symbol, day)
    key = s.study.segment + "|123"
    return dict(
        id=s.key, signal_id=s.key, kind="signal", symbol=symbol, session=day, strategy="S5",
        mode="strict", decision_ms=s.at(615), contract_key=key + "|" + expiry,
        instrument_key=key, strike=10000, side="CE", expiry=expiry, premium=100,
        plan=dict(tick_paise=5, entry=100, stop=65, targets=[]),
    )


def _track(symbol, expiry, day=DAY):
    signal = _signal(symbol, expiry, day)
    return Track(scope(config.Session(symbol, day), signal), signal["decision_ms"])


@pytest.fixture
def feed(monkeypatch):
    for flag in (config.SHARED_FLAG, "ALPHAFORGE_ASTRA_LIVE_VIEW",
                 "ALPHAFORGE_ASTRA_CHART_WATCH", "ALPHAFORGE_ASTRA_TICK_WATCH"):
        monkeypatch.setenv(flag, "1")
    stream = FakeManager(running=True)
    roller = FakeManager(running=True)
    monitor = FakeManager(running=True)
    owner = tick_watch.Watch(None, stream)
    state = {"suppressed": False}
    monkeypatch.setattr(tick_watch, "_active", owner)
    monkeypatch.setattr(runtime, "upstox_stream_manager", stream)
    monkeypatch.setattr(runtime, "live_candle_roller", roller)
    monkeypatch.setattr(runtime, "live_exit_monitor", monitor)
    monkeypatch.setattr(runtime, "_feed_supervisor", state)
    monkeypatch.setattr(runtime, "_default_stream_instrument_keys", lambda: ["test"])
    monkeypatch.setattr(runtime, "maybe_run_live_recovery", AsyncMock())
    monkeypatch.setattr(runtime, "maybe_recover_candles", AsyncMock())

    async def run_once(clock, *, valid_token=True, day=DAY):
        now = datetime.fromisoformat(day + "T" + clock + "+05:30")
        monkeypatch.setattr(runtime, "datetime", SimpleNamespace(now=lambda tz: now.astimezone(tz)))
        status = AsyncMock(return_value={"connected": True, "expired": not valid_token})
        monkeypatch.setattr(runtime, "upstox_client", SimpleNamespace(get_connection_status=status))
        sleep = AsyncMock(side_effect=[None, asyncio.CancelledError()])
        monkeypatch.setattr(runtime, "asyncio", SimpleNamespace(sleep=sleep))
        with pytest.raises(asyncio.CancelledError):
            await runtime._live_feed_supervisor_loop()
        return state["last_actions"]

    return SimpleNamespace(stream=stream, roller=roller, monitor=monitor, owner=owner,
                           state=state, tick=run_once)


@pytest.mark.asyncio
async def test_warm_stream_and_roller_only_before_the_first_candle(feed, monkeypatch):
    monkeypatch.setenv(config.SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_MARKET_INPUTS", "1")
    await feed.tick("09:12:59")
    assert not feed.stream.status()["running"] and not feed.roller.status()["running"]
    await feed.tick("09:13:00", valid_token=False)
    assert not feed.stream.status()["running"]
    feed.state["suppressed"] = True
    await feed.tick("09:13:20")
    assert not feed.stream.status()["running"] and feed.state["suppressed"]
    feed.state["suppressed"] = False
    assert await feed.tick("09:13:40") == ["start_stream", "start_roller"]
    assert await feed.tick("09:14:59") == []
    assert not feed.monitor.status()["running"]
    runtime.maybe_recover_candles.assert_not_awaited()
    await feed.tick("09:15:00")
    assert feed.monitor.status()["running"]
    assert feed.stream.start_calls == feed.roller.start_calls == 1
    runtime.maybe_recover_candles.assert_awaited_once()


@pytest.mark.asyncio
async def test_no_warmup_on_closed_day_or_without_astra(feed, monkeypatch):
    monkeypatch.setenv(config.SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_MARKET_INPUTS", "1")
    await feed.tick("09:13:20", day="2026-12-26")
    assert not feed.stream.status()["running"]
    monkeypatch.delenv("ALPHAFORGE_ASTRA_MARKET_INPUTS")
    await feed.tick("09:14:59")
    assert not feed.stream.status()["running"] and not feed.roller.status()["running"]


@pytest.mark.asyncio
async def test_expiry_close_does_not_disconnect_another_observed_contract(feed):
    expiring = _track("SENSEX", DAY)
    later = _track("NIFTY", "2026-12-29")
    feed.owner.tracks = {x.spec["id"]: x for x in (expiring, later)}
    assert await feed.tick("15:29:59") == []
    await feed.tick("15:30:00")
    assert feed.stream.stop_calls == 0
    assert feed.roller.stop_calls == feed.monitor.stop_calls == 1
    assert await feed.tick("15:44:59") == []
    assert feed.stream.start_calls == 0
    assert feed.roller.start_calls == feed.monitor.start_calls == 0
    await feed.tick("15:45:00")
    assert feed.stream.stop_calls == 1


@pytest.mark.asyncio
async def test_later_track_restarts_only_the_socket_and_respects_manual_stop(feed):
    late = _track("NIFTY", "2026-12-29")
    late.gap(late.spec["decision_ms"] + 2000, "RESTART")
    feed.owner.tracks = {late.spec["id"]: late}
    await feed.stream.stop()
    feed.state["suppressed"] = True
    await feed.tick("15:35:00")
    await feed.tick("15:35:20")
    assert feed.state["suppressed"] and feed.stream.start_calls == 0
    feed.state["suppressed"] = False
    await feed.tick("15:35:40", valid_token=False)
    assert feed.stream.start_calls == 0
    await feed.tick("15:36:00")
    assert feed.stream.start_calls == 1
    assert feed.roller.start_calls == feed.monitor.start_calls == 0
    assert late.state["gaps"] == 1 and late.state["samples"] == 0
    feed.state["suppressed"] = True
    await feed.tick("15:45:00")
    assert not feed.state["suppressed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("tampered", [False, True])
async def test_restart_rechecks_both_expiries_and_ignores_bad_checkpoints(feed, monkeypatch, tampered):
    signals = {"SENSEX": _signal("SENSEX", DAY), "NIFTY": _signal("NIFTY", "2026-12-29")}
    later = _track("NIFTY", "2026-12-29")
    doc = dict(_id=later.key, version=VERSION, spec=later.spec, state=later.state, revision=1,
               checksum=digest([later.spec, later.state, [], 1]))
    if tampered:
        doc["checksum"] = "changed"

    async def observed(db, s, now, include_ticks, *, session_scope):
        assert not include_ticks and not session_scope  # research recovery uses every recorded track
        return {"events": [signals[s.symbol]]}

    monkeypatch.setattr(live_view, "load", observed)
    monkeypatch.setattr(tick_watch, "_saved", AsyncMock(return_value={later.key: doc}))
    monkeypatch.setattr(feed.stream, "subscribe", lambda **kwargs: object(), raising=False)
    await feed.stream.stop()
    await feed.owner.reconcile(config.Session("NIFTY", DAY).at(15 * 60 + 40))
    await feed.tick("15:40:01")
    if tampered:
        assert not feed.owner.tracks and feed.stream.start_calls == 0
    else:
        assert set(feed.owner.tracks) == {later.spec["id"]}
        restored = feed.owner.tracks[later.spec["id"]]
        assert restored.state["gap_reason"] == "RESTART"
        assert restored.state["samples"] == 0
        assert feed.stream.start_calls == 1
        assert feed.roller.start_calls == feed.monitor.start_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["expired", "no_track", "retired", "disabled", "wrong_owner", "wrong_day"])
async def test_no_extension_without_an_active_later_track(feed, monkeypatch, case):
    track = _track("NIFTY", DAY if case == "expired" else "2026-12-29")
    if case != "no_track":
        feed.owner.tracks = {track.spec["id"]: track}
    if case == "retired":
        track.state["status"] = "STOP_TOUCHED"
    if case == "disabled":
        monkeypatch.setenv("ALPHAFORGE_ASTRA_TICK_WATCH", "0")
    if case == "wrong_owner":
        feed.owner.stream = object()
    await feed.tick("15:30:00", day="2026-12-25" if case == "wrong_day" else DAY)
    assert feed.stream.stop_calls == feed.roller.stop_calls == 1
    assert feed.stream.start_calls == 0


@pytest.mark.asyncio
async def test_cts_consumer_keeps_only_socket_until_segment_close(feed):
    # No ASTRA track is required for the independently registered CTS consumer.
    feed.stream.observes_settlement = True
    await feed.tick("15:29:59")
    await feed.tick("15:30:00")
    assert feed.stream.status()["running"]
    assert not feed.roller.status()["running"] and not feed.monitor.status()["running"]
    runtime.maybe_recover_candles.assert_awaited_once()
    await feed.stream.stop()
    await feed.tick("15:31:01", valid_token=False)
    assert not feed.stream.status()["running"]
    await feed.tick("15:44:59")
    assert feed.stream.status()["running"] and not feed.roller.status()["running"]
    await feed.tick("15:45:00")
    assert not feed.stream.status()["running"]
    runtime.maybe_recover_candles.assert_awaited_once()


@pytest.mark.asyncio
async def test_pre_revision_expiry_uses_the_earlier_segment_cutoff(feed):
    day = "2026-11-26"
    expiring = _track("SENSEX", day, day)
    feed.owner.tracks = {expiring.spec["id"]: expiring}
    await feed.tick("15:39:59", day=day)
    assert feed.stream.stop_calls == 0
    await feed.tick("15:40:00", day=day)
    assert feed.stream.stop_calls == 1
