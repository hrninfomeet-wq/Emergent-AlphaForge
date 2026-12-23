"""O1: run synthetic V3 sockets and immutable ASTRA cuts entirely in memory."""

import asyncio
from types import SimpleNamespace

import pytest

from app import upstox_stream
from app.option_engine import directional_data, local_ws
from app.option_engine.config import MINUTE, OPEN
from app.option_engine.strategies.directional import evaluate
from app.option_engine.terms import MissingEvidence
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_directional_data import _cut
from tests.test_astra_field_clocks import _connect
from tests.test_astra_local_matrix import _feed, _push
from tests.test_astra_local_ws import enabled, tick
from tests.test_upstox_stream import _double, _feed_map_entry, _int, _ltpc, _message
from tests.test_upstox_stream_health import _manager, _Socket

pytestmark = pytest.mark.asyncio


@pytest.fixture(params=[NIFTY, SENSEX], ids=["NIFTY", "SENSEX"])
def session(request, enabled, monkeypatch):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_COVERAGE", "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_TIMING_GRACE", "1")
    return request.param


def _setup(s, name, side):
    minute, frame = scenario(name, s, side=side)[-1]
    cut = _connect(_cut(s, minute, frame))
    return cut, dict(cut.context, terms=cut.terms)


def _publication(token, when, *, initial=False):
    # Separate the trade clock from receipt time as two different V3 frames repeat both fields.
    body = _message(1, _ltpc(100, when - 500, 10, 99))
    body += _message(3, _double(1, 0.55)) + _double(7, 1000)
    feed = _message(2, _message(1, body)) + _int(4, 1)
    return _int(1, 0 if initial else 1) + _message(2, _feed_map_entry(token, feed)) + _int(3, when - 10)


class _Wire(_Socket):
    def __init__(self):
        self.inbox = asyncio.Queue()

    async def recv(self):
        item = await self.inbox.get()
        if isinstance(item, Exception):
            raise item
        return item


async def _until(ready):
    async with asyncio.timeout(2):
        while not ready():
            await asyncio.sleep(0)


@pytest.mark.parametrize("interruption", ["offline", "reconnect", "restart", "fresh"])
async def test_viewer_only_seals_fields_from_the_current_socket(session, interruption, monkeypatch):
    cut, book = _setup(session, "S1", "CE")
    tracker = local_ws.Tracker(session, book)
    tracker.times = [cut.end]
    now = cut.end - 200
    monkeypatch.setattr(upstox_stream, "time", SimpleNamespace(time=lambda: now / 1000))
    first, second = _Wire(), _Wire()
    sockets = iter((first, second))
    manager = _manager(lambda url: next(sockets))
    baseline = [session.index_key]
    key = cut.terms[0]["contract_key"]
    token = cut.terms[0]["instrument_key"]
    retry = asyncio.Event()

    async def retry_delay():
        # Control only the manager's reconnect backoff, leaving ASTRA timers alone.
        await retry.wait()
        raise asyncio.TimeoutError

    await manager.start(instrument_keys=baseline, persist=False)
    watcher = None
    try:
        await _until(lambda: manager.status()["connected"])
        old_id = manager.status()["session_id"]
        monkeypatch.setattr(manager._stop_event, "wait", retry_delay)
        watcher = asyncio.create_task(local_ws.watch(cut.db, manager, tracker, lambda: now))
        await _until(lambda: manager._tick_subscribers)
        for offset in (150, 100):
            now = cut.end - offset
            first.inbox.put_nowait(_publication(token, now))
            await _until(lambda: tracker.fields["oi"].get(key, {}).get("seen_ms") == now)
        before = tracker.snapshot(cut.end)
        assert key in before["oi"] and key in before["delta"]

        first.inbox.put_nowait(ConnectionError("offline rehearsal"))
        await _until(lambda: not manager.status()["connected"])
        assert manager.status()["running"] and manager.status()["reconnect_count"] == 1
        now = cut.end - 50
        if interruption == "restart":
            await manager.stop()
            await manager.start(instrument_keys=baseline, persist=False)
        elif interruption != "offline":
            retry.set()
        if interruption != "offline":
            await _until(lambda: manager.status()["connected"])
            assert (manager.status()["session_id"] != old_id) == (interruption == "restart")
        if interruption == "fresh":
            second.inbox.put_nowait(_publication(token, now, initial=True))
            await _until(lambda: not tracker.snapshot(cut.end)["summary"]["continuous"])
            for offset in (40, 20):
                now = cut.end - offset
                second.inbox.put_nowait(_publication(token, now))
                await _until(lambda: tracker.fields["oi"].get(key, {}).get("seen_ms") == now)
                if offset == 40:
                    assert not tracker.snapshot(cut.end)["summary"]["continuous"]

        now = cut.end + 1
        if interruption == "offline":
            with pytest.raises(MissingEvidence, match="LOCAL_DISCONNECTED"):
                await asyncio.wait_for(watcher, 2)
            assert not (await local_ws.read(cut, now))["current"]
        else:
            await asyncio.wait_for(watcher, 2)
            sealed = (await local_ws.read(cut, now))["current"]
            if interruption == "fresh":
                for field in ("oi", "delta"):
                    row = sealed[field][key]
                    assert row["connection"] != before[field][key]["connection"]
                    assert row["first_ms"] == cut.end - 40 and row["seen_ms"] == cut.end - 20
                    assert row["changed_ms"] is None
            else:
                assert not sealed["oi"] and not sealed["delta"]
                assert not sealed["summary"]["continuous"]
        assert not manager._tick_subscribers and not manager._quote_leases
        assert manager.status()["execution_instrument_keys"] == baseline
    finally:
        if watcher and not watcher.done():
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
        await manager.stop()


async def test_queued_socket_between_two_reconnects_cannot_certify_the_latest(session):
    cut, book = _setup(session, "S1", "CE")
    tracker = local_ws.Tracker(session, book)
    tracker.times = [cut.end]
    key = cut.terms[0]["contract_key"]
    queue = asyncio.Queue()
    queue.dropped_count = 0
    for at in (cut.end - 500, cut.end - 400):
        tracker.push(tick(at, key, stream_connected_ms=session.at(OPEN)))
        queue.put_nowait(tick(at + 300, key, stream_connection="intermediate", stream_connected_ms=cut.end - 300))
    assert tracker.snapshot(cut.end)["summary"]["continuous"]

    # Before consuming the backlog the observer knew A. By the next poll C is
    # connected, but the only queued publications are from B.
    def status():
        return dict(connected=True, mode="full", session_id="same", reconnect_count=2 if queue.empty() else 0)

    await local_ws._drain(cut.db, SimpleNamespace(status=status), tracker, queue,
                          lambda: cut.end + 1 if queue.empty() else cut.end - 100)
    sealed = (await local_ws.read(cut, cut.now))["current"]
    assert not sealed["oi"] and not sealed["delta"]
    assert not sealed["summary"]["continuous"]


@pytest.mark.parametrize("case", ["duplicate", "expired", "recovered"])
async def test_s1_delta_must_recover_independently_of_repeated_oi(session, case):
    cut, book = _setup(session, "S1", "PE")
    tracker = local_ws.Tracker(session, book)
    key = cut.terms[1]["contract_key"]
    last = cut.end - {"duplicate": 0, "expired": 65_001, "recovered": 65_000}[case]
    old = dict(ts=session.at(OPEN), stream_connected_ms=session.at(OPEN), option_greeks={"delta": -0.55})
    new = dict(old, stream_connection="new", stream_connected_ms=last - 300)
    for at in (last - 500, last - 400):
        tracker.push(tick(at, key, **old))
    tracker.push(tick(last - 250, key, initial_snapshot=True, **new))
    assert not tracker.snapshot(last)["summary"]["continuous"]
    tracker.push(tick(last - 200, key, **dict(new, option_greeks=None)))
    first = tick(last - 100, key, **new)
    tracker.push(first)
    tracker.push(first if case == "duplicate" else tick(last, key, **new))
    assert await local_ws.seal(cut.db, tracker, cut.end, lambda: cut.end)
    cut.local = await local_ws.read(cut, cut.now)
    current = cut.local["current"]
    assert current["oi"][key]["first_ms"] == last - 200
    assert current["summary"]["delta_seen"] == int(case != "expired")
    frame = (await directional_data.frames(cut, {}))["S1"]
    cut.chain.assert_not_awaited()
    if case != "recovered":
        assert not current["delta"] and frame == "MISSING_LOCAL_DELTA"
    else:
        assert current["delta"][key]["first_ms"] == last - 100
        assert current["summary"]["delta_grace"] == 1
        state = evaluate("S1", session, cut.minute, session.day, frame, {}, local=True)
        assert state["candidate"]["contract_key"] == key


@pytest.mark.parametrize("restart", ["before_prior", "after_prior", "missing_oi"])
async def test_s2_comparison_requires_a_full_uninterrupted_window(session, restart):
    cut, book = _setup(session, "S2", "CE")
    tracker = local_ws.Tracker(session, book)
    key = cut.terms[0]["contract_key"]
    prior = cut.minute - 15
    for minute, values in _feed(session, "S2", "CE"):
        at = session.at(minute)
        if minute == prior + 1 and restart == "after_prior":
            # The process restarted while the underlying stream ID remained identical.
            tracker = local_ws.Tracker(session, book)
        if minute == prior + 1 and restart == "missing_oi":
            values[key]["open_interest"] = 0
        _push(tracker, session, values, at)
        if minute % 5 == 0:
            assert await local_ws.seal(cut.db, tracker, at, lambda: at)
        if minute == prior:
            contender = local_ws.Tracker(session, book)
            _push(contender, session, {key: dict(open_interest=123)}, at)
            assert not await local_ws.seal(cut.db, contender, at, lambda: at + 1)

    cut.local = await local_ws.read(cut, cut.now)
    assert cut.local["prior"]["oi"][key]["value"] == 1000
    assert cut.local["current"]["oi"][key]["value"] == 970
    pairs = cut.local["current"]["summary"]["oi_pairs"]
    frame = (await directional_data.frames(cut, {}))["S2"]
    cut.chain.assert_not_awaited()
    state = evaluate("S2", session, cut.minute, session.day, frame, {}, local=True)
    if restart == "before_prior":
        assert pairs == len(cut.terms)
        assert state["candidate"]["contract_key"] == key
    else:
        assert pairs == (0 if restart == "after_prior" else len(cut.terms) - 1)
        assert state["reason"] == "LOCAL_FEED_GAP" and "candidate" not in state
    assert await local_ws.read(cut, cut.now + MINUTE) == cut.local
