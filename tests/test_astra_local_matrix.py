"""Phase K. Synthetic full-feed ticks through both persisted journals, offline only."""

import pytest

from app import upstox_client
from app.option_engine import field_clocks, local_ws, observer
from app.option_engine.config import CAPTURE_FLAG, FLAG, GRACE_MS, OPEN, SHARED_FLAG, SHARED_JOURNAL
from app.option_engine.observation_store import report
from app.option_engine.terms import MissingEvidence
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_expiry import expiry_frames
from tests.test_astra_phase_j_signals import REASONS, _directional, _expiry
from tests.test_astra_shared_observer import database
from tests.test_option_engine_capture import isolated


async def _untimed(db, name, monkeypatch):
    """Leave prices, book quantities and chain values intact. Disable Phase J's external feed."""
    monkeypatch.delenv(field_clocks.SOURCE, raising=False)
    if name == "S4":
        await db.ticks.update_many({}, {"$unset": {"oi_ms": ""}})
    else:
        field = "delta_ms" if name == "S1" else "oi_updated_ms"
        clocks = {f"strikes.$[].{side}.{field}": "" for side in ("ce", "pe")}
        await db.chain_snapshots.update_many({}, {"$unset": clocks})


def _feed(s, name, side):
    """Give the WS its own timeline, independent of later HTTP snapshot arrivals."""
    if name == "S4":
        for m, frame in expiry_frames(s, name, side).items():
            yield m, {k: dict(open_interest=q["oi"]) for k, q in frame["books"].items()}
        return

    tape = scenario(name, s, s.day, side)
    if name == "S1":
        for m, frame in tape:
            yield m, {
                t["contract_key"]: dict(option_greeks={"delta": t["delta_bps"] / 10000})
                for t in frame["terms"]
            }
    else:
        ((last, frame),) = tape
        for m in range(last - 15, last + 1):
            values = frame["oi"]["prior" if m < last else "current"]
            yield m, {k: dict(open_interest=v["value"]) for k, v in values.items()}


def _push(tracker, s, values, cutoff):
    for at in (cutoff - 200, cutoff):
        for key, fields in values.items():
            tracker.push(
                dict(
                    instrument_key=key.rsplit("|", 1)[0],
                    source="upstox_ws_v3",
                    mode="full",
                    stream_connection="run1",
                    stream_connected_ms=s.at(OPEN),
                    initial_snapshot=False,
                    ingest_ts=at,
                    received_ts=at - 100,
                    ts=at - 200,
                    **fields,
                )
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX], ids=["NIFTY", "SENSEX"])
@pytest.mark.parametrize("name", ["S1", "S2", "S4"])
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("local_only", [True, False], ids=["local-only", "strict-only"])
async def test_independent_journals(database, isolated, monkeypatch, tmp_path, s, name, side, local_only):
    db = database
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    monkeypatch.setenv(FLAG, "0")
    monkeypatch.setenv(CAPTURE_FLAG, "0")
    monkeypatch.delenv(field_clocks.SOURCE, raising=False)
    if name == "S4":
        book, first, last = await _expiry(db, s, name, side, False, monkeypatch)
    else:
        book, first, last = await _directional(db, s, name, side, False, monkeypatch, tmp_path)
    if local_only:
        await _untimed(db, name, monkeypatch)

    tracker = local_ws.Tracker(s, book)
    tape = dict(_feed(s, name, side))
    prefixes = {}
    for minute in range(min(tape), last + 1):
        # In the strict-only case, retain the whole earlier WS history, then miss the trigger cut.
        if minute in tape and (minute != last or local_only):
            cutoff = s.at(minute) + (GRACE_MS if name == "S4" else 0)
            _push(tracker, s, tape[minute], cutoff)
            if name == "S4" or minute % 5 == 0:
                await local_ws.seal(db, tracker, cutoff, clock=lambda: cutoff + 10)
        if minute < first:
            continue
        when = s.at(minute) + observer._wake(minute)
        assert await observer.observe_once(db, s, book, clock=lambda: when)
        assert not await observer.observe_once(db, s, book, clock=lambda: when)
        if minute == last - 1:
            for local in (False, True):
                doc = await db[SHARED_JOURNAL].find_one({"_id": observer.identity(s, local=local)})
                prefixes[local] = report(s, doc, when, local=local)
                assert not prefixes[local]["signals"]

    for local in (False, True):
        scope = observer.identity(s, local=local)
        doc = await db[SHARED_JOURNAL].find_one({"_id": scope})
        assert len(doc["steps"]) == last - first + 1
        assert report(s, doc, when - 1, verify=True, local=local) == prefixes[local]
        with pytest.raises(MissingEvidence, match="INVALID_OBSERVATION_SCOPE"):
            report(s, doc, when, verify=True, local=not local)
        result = report(s, doc, when, verify=True, local=local)
        assert result["expiry"] == s.day
        status = result["strategies"][name]
        if local != local_only:
            assert not result["signals"], status
            if local:
                assert status["reason"] and status["reason"] != REASONS[name][0], status
            else:
                expected = "MISSING_TIMED_OI" if name == "S2" else REASONS[name][1]
                assert status["reason"] == expected, status
            continue

        (signal,) = result["signals"]
        assert signal == status
        assert signal["reason"] == REASONS[name][0]
        assert signal["decision_ms"] == when
        assert signal["strategy"] == name and signal["side"] == side
        assert signal["signal_id"] == f"{scope}:{last}:{name}:{side}"
        pair = book["terms"][2:4] if name == "S4" else book["terms"][:2]
        (key,) = [t["contract_key"] for t in pair if t["side"] == side]
        assert signal["contract_key"] == key and key.endswith("|" + s.day)

    upstox_client.get_token.assert_not_awaited()
    upstox_client._authenticated_get.assert_not_awaited()
