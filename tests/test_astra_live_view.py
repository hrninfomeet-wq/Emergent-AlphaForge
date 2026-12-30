"""Read-only market observations, causal journal/chart IDs, and legacy S5 visibility."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import Response
from fastapi.exceptions import HTTPException

from app.option_engine import live_view, observer
from app.option_engine.config import FLAG, SHARED_FLAG, SHARED_JOURNAL
from app.option_engine.policy import ARMS
from app.routers import astra_lab
from tests.test_astra_directional import NIFTY, SENSEX
from tests.test_astra_shared_observer import database
from tests.test_option_engine_capture import isolated
from tests import test_astra_phase_j_signals as scenarios
from tests import test_astra_local_matrix as local_scenarios

VIEW = "ALPHAFORGE_ASTRA_LIVE_VIEW"


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("name", ARMS)
@pytest.mark.parametrize("side", ["CE", "PE"])
async def test_all_observed_ids_and_prices(database, monkeypatch, isolated, tmp_path, s, name, side):
    monkeypatch.setenv(VIEW, "1")
    await scenarios.test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, name, side)
    data = await live_view.load(database, s, s.at(900))
    assert data["status"] == "ENABLED"
    (event,) = [e for e in data["events"] if e["kind"] == "signal"]
    (decision,) = data["master_decisions"]
    assert decision["signal_ids"] == [event["id"]] and decision["side"] == side
    assert event["strategy"] == name and event["side"] == side
    assert event["id"] == event["signal_id"] and event["mode"] == "strict"
    assert sum(row["signals"] for row in data["diagnostics"]["rows"] if row["strategy"] == name) == 1
    assert event["expiry"] == s.day and event["contract_key"] == event["instrument_key"] + "|" + s.day
    assert event["spot"] > event["premium"] > 0 and event["strike"] > 0
    assert event["stop"] is None if name == "S5" else 0 < event["stop"] < event["premium"]
    old = await live_view.load(database, s, event["decision_ms"] - 1)
    assert old["master_decisions"] == []
    assert not [e for e in old["events"] if e["kind"] == "signal"]
    assert not any(row["signals"] for row in old["diagnostics"]["rows"])
    same = await live_view.load(database, s, event["decision_ms"])
    assert same["events"] == data["events"]
    if name == "S6":
        assert data["events"][0]["kind"] == "armed"
    if name == "S5":
        # The original S5 ID and both openings remain available before shared observation began.
        await database[SHARED_JOURNAL].delete_many({})
        prior = await live_view.load(database, s, event["decision_ms"])
        assert len(prior["events"]) == 3 and prior["events"][-1]["id"] == event["id"]
        assert prior["diagnostics"]["rows"] == [
            row for row in same["diagnostics"]["rows"] if row["strategy"] == "S5"
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["S1", "S2", "S4"])
async def test_local_isolated_and_exact_id(database, monkeypatch, isolated, tmp_path, name):
    s = SENSEX
    monkeypatch.setenv(VIEW, "1")
    await local_scenarios.test_independent_journals(
        database, isolated, monkeypatch, tmp_path, s, name, "PE", True
    )
    data = await live_view.load(database, s, s.at(900))
    (e,) = [e for e in data["events"] if e["kind"] == "signal"]
    assert e["id"].startswith(observer.identity(s, local=True) + ":")
    assert e["strategy"] == name and e["mode"] == "local_ws_v1"
    assert [r["mode"] for r in data["diagnostics"]["rows"] if r["signals"]] == ["local_ws_v1"]
    assert e["details"]["delta_seen_ms" if name == "S1" else "oi_seen_ms"] <= e["decision_ms"]
    monkeypatch.delenv("ALPHAFORGE_ASTRA_LOCAL_WS")
    assert not [e for e in (await live_view.load(database, s, s.at(900)))["events"] if e["kind"] == "signal"]


@pytest.mark.asyncio
async def test_read_flag_rewind_and_corrupt_receipt(database, monkeypatch):
    s = NIFTY
    now = s.at(620) + observer._wake(620)
    monkeypatch.delenv(VIEW, raising=False)
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv(FLAG, "0")
    monkeypatch.setattr(astra_lab, "get_db", lambda: database)
    monkeypatch.setattr(
        astra_lab, "datetime", SimpleNamespace(now=lambda tz: datetime.fromtimestamp(now / 1000, tz))
    )

    async def load(cursor=None):
        response = Response()
        report = await astra_lab.signals(response, s.symbol, s.day, cursor)
        assert response.headers["Cache-Control"] == "no-store"
        return report

    assert (await load())["status"] == "DISABLED"
    monkeypatch.setenv(VIEW, "1")
    assert await observer.observe_once(database, s, None, clock=lambda: now)
    assert (await load(now + 5000))["as_of_ms"] == now
    assert (await load(now - 1))["decisions"] == []
    with pytest.raises(HTTPException) as exc:
        await load(s.at(1440))
    assert exc.value.status_code == 422
    await database[SHARED_JOURNAL].update_one(
        {}, {"$set": {"steps.0.result.view_events": [{"id": "unknown"}]}}
    )
    with pytest.raises(HTTPException) as exc:
        await load()
    assert exc.value.status_code == 409


def test_one_broken_annotation_preserves_underlying_decisions(monkeypatch):
    from tests.test_astra_shared_observer import _packet

    packet = _packet(NIFTY, 620)
    state, expected = observer.reduce(NIFTY, {}, packet)
    original = live_view.events_for_cut

    def fail_one(s, old, states, packet, receipt, *args):
        if "S2" in receipt["strategies"]:
            raise KeyError("bars")
        return original(s, old, states, packet, receipt, *args)

    monkeypatch.setattr(live_view, "events_for_cut", fail_one)
    packet["view_version"] = live_view.VERSION
    saved, result = observer.reduce(NIFTY, {}, packet)
    assert saved == state
    assert result == dict(expected, view_gaps=["S2"], view_events=[])


@pytest.mark.asyncio
async def test_preopen_exposes_pinned_expiry_only_after_it_is_known(database):
    from app.option_engine.market import BOOKS

    s, known = SENSEX, SENSEX.at(540)
    await database[BOOKS].insert_one(
        dict(
            _id=f"market-v1:{s.symbol}:{s.day}", symbol=s.symbol, session=s.day, expiry=s.day, known_ms=known
        )
    )
    assert (await live_view.load(database, s, known - 1))["expiry"] is None
    ready = await live_view.load(database, s, known)
    assert ready["expiry"] == s.day and ready["readiness"]["master"] == "PREOPEN"
    assert not ready["events"] and not ready["decisions"]
