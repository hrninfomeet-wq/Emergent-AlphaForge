"""Dated eligibility at source time, independent of the browser's marker filters."""
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from app.option_engine import config, live_view, session_strategies as choices
from app.option_engine.config import OPEN, Session
from app.option_engine.policy import ARMS
from app.routers import astra_lab
from tests import test_astra_phase_j_signals as scenarios
from tests.test_astra_directional import NIFTY, SENSEX
from tests.test_astra_shared_observer import database
from tests.test_option_engine_capture import isolated


def payload(s, rev, *names):
    return dict(session=s.day, revision=rev, enabled=list(names))


@pytest.fixture(autouse=True)
def historical_clock(monkeypatch):
    # Historical fixture dates predate today's Mongo server clock.
    monkeypatch.setattr(choices, "DB_CLOCK", NIFTY.at(OPEN)-1000)


@pytest.mark.asyncio
async def test_session_route_weekend_pending_conflict_pause_reset(database, monkeypatch):
    monday = Session("NIFTY", "2026-12-28")
    now = Session("NIFTY", "2026-12-26").at(1)
    monkeypatch.setattr(config, "live_view", lambda: True)
    monkeypatch.setattr(astra_lab, "get_db", lambda: database)
    monkeypatch.setattr(astra_lab, "datetime", SimpleNamespace(now=lambda tz: datetime.fromtimestamp(now / 1000, tz)))
    app = FastAPI()
    app.include_router(astra_lab.api)
    url = "/option-engine/lab/strategy-session"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(url)
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == dict(session=monday.day, revision=0, active=list(ARMS), selected=list(ARMS),
                                       effective_ms=None, preopen=True)
        first = payload(monday, 0, "S4", "S2")
        assert (await client.post(url, json=first)).status_code == 403
        client.headers["origin"] = "http://localhost:3000"
        for bad in (["S9"], ["S4", "S4"], [False], [None], [{}], "S1"):
            assert (await client.post(url, json=dict(first, enabled=bad))).status_code == 422
        assert (await client.post(url, json=dict(first, revision=False))).status_code == 422
        assert (await client.post(url, json=first)).json()["selected"] == ["S2", "S4"]
        assert (await client.post(url, json=first)).status_code == 409
        now = monday.at(602)+25000
        saved = (await client.post(url, json=payload(monday, 1, "S1"))).json()
        assert saved["active"] == ["S2", "S4"] and saved["effective_ms"] == monday.at(603)
        assert (await client.post(url, json=payload(monday, 2))).json()["selected"] == []
        schedule, revision = await choices.read(database, Session("SENSEX", monday.day))
        assert revision == 3 and len(schedule) == 2
        assert choices.enabled(schedule, monday.at(603)-1) == ["S2", "S4"]
        now = monday.at(603)
        assert (await client.get(url)).json()["active"] == []
        now = monday.at(900)
        assert (await client.post(url, json=payload(monday, 3, "S3"))).status_code == 409
        fresh = (await client.get(url)).json()
        assert fresh["active"] == list(ARMS) and fresh["revision"] == 0 and fresh["session"] == "2026-12-29"


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("name", ARMS)
async def test_excluded_events_still_recorded_and_never_republished(database, monkeypatch, isolated, tmp_path, s, name):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    await scenarios.test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, name, "CE")
    raw = await live_view.load(database, s, s.at(900))
    event, = [e for e in raw["events"] if e["kind"] == "signal"]
    before = await live_view.load(database, s, event["decision_ms"])
    await choices.save(database, payload(s, 0, *(n for n in ARMS if n != name)), lambda: s.at(OPEN)-1)
    at = event["decision_ms"]
    filtered = await live_view.load(database, s, at)
    assert filtered["master_decisions"] == []
    assert not any(e["strategy"] == name for e in filtered["events"] + filtered["decisions"])
    assert filtered["diagnostics"] == before["diagnostics"]
    research = await live_view.load(database, s, at, include_ticks=False, session_scope=False)
    assert research["events"] == before["events"]
    if at < s.at(choices.LAST-1):
        await choices.save(database, payload(s, 1, *ARMS), lambda: at)
        again = await live_view.load(database, s, s.at(900))
        assert again["session_strategies"] == list(ARMS)
        assert again["master_decisions"] == [] and again["diagnostics"] == raw["diagnostics"]


@pytest.mark.asyncio
async def test_pause_preserves_previous_vote(database, monkeypatch, isolated, tmp_path):
    s = NIFTY
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    await scenarios.test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, "S5", "PE")
    raw = await live_view.load(database, s, s.at(900))
    event, = [e for e in raw["events"] if e["kind"] == "signal"]
    await choices.save(database, payload(s, 0), lambda: event["decision_ms"])
    paused = await live_view.load(database, s, s.at(900))
    assert paused["events"] == raw["events"] and paused["master_decisions"] == raw["master_decisions"]
    assert paused["session_strategies"] == []


def test_side_conflict_and_preview_scope():
    vote = dict(decision_ms=101, arbitration="SIDE_CONFLICT", signals=[
        dict(strategy="S1", side="PE", signal_id="1"), dict(strategy="S2", side="CE", signal_id="2")])
    schedule = [dict(from_ms=100, enabled=["S1"]), dict(from_ms=200, enabled=["S2"])]
    assert choices.lane_vote([], vote) == "SIDE_CONFLICT"
    assert choices.lane_vote(schedule, vote) == "OBSERVATION_ONLY"
    assert choices.lane_vote(schedule, dict(vote, signals=vote["signals"][:1])) == "SIDE_CONFLICT"
    watches = [dict(strategy="S1", decision_ms=101), dict(strategy="S2", decision_ms=105)]
    assert choices.previews(schedule, watches, 199) == watches[:1]
    assert choices.previews(schedule, watches, 200) == []


@pytest.mark.asyncio
async def test_server_time_in_real_update(database, monkeypatch):
    monkeypatch.setattr(choices, "DB_CLOCK", {"$toLong": "$$NOW"})
    def clock():
        return int(datetime.now(config.IST).timestamp()*1000)
    target = choices.target(clock())
    choice = await choices.save(database, payload(target, 0, "S5"), clock)
    assert choice["selected"] == ["S5"]
    rows, _ = await choices.read(database, target)
    assert rows[0]["saved_ms"] < rows[0]["from_ms"]


@pytest.mark.asyncio
async def test_queued_write_cannot_backdate_a_selection(database, monkeypatch):
    clock = lambda: NIFTY.at(620)-1
    monkeypatch.setattr(choices, "DB_CLOCK", NIFTY.at(620))
    with pytest.raises(choices.Changed):
        await choices.save(database, payload(NIFTY, 0), clock)
    assert await choices.read(database, NIFTY) == ([], 0)
    await choices.save(database, payload(NIFTY, 0, "S3"), lambda: NIFTY.at(620))
    monkeypatch.setattr(choices, "DB_CLOCK", NIFTY.at(621))
    with pytest.raises(choices.Changed):
        await choices.save(database, payload(NIFTY, 1), lambda: NIFTY.at(620)+100)
    assert (await choices.settings(database, NIFTY.at(621)))["active"] == ["S3"]


@pytest.mark.asyncio
async def test_missing_opposing_marker_preserves_active_veto(database, monkeypatch, isolated, tmp_path):
    from app.option_engine import observer, observation_store
    s = NIFTY
    await scenarios.test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, "S5", "CE")
    doc = await database[config.SHARED_JOURNAL].find_one({"_id": observer.identity(s)})
    step = doc["steps"][-1]
    result = step["result"]
    when = result["decision_ms"]
    result["signals"].append(dict(strategy="S1", side="PE", decision_ms=when, signal_id="gap"))
    result.update(arbitration="SIDE_CONFLICT", view_gaps=["S1"])
    step["checksum"] = observation_store.digest([result, step["evidence"]])
    s5 = await database[config.COLLECTION].find_one({"_id": s.key})
    def project(*names):
        schedule = [dict(from_ms=s.at(OPEN), enabled=list(names))]
        return live_view._project(s, when, doc, None, s5, schedule)["master_decisions"][0]
    assert project("S1", "S5")["reason"] == "SIDE_CONFLICT"
    assert project("S5")["side"] == "CE"
