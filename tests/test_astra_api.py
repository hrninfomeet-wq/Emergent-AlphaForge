"""Exercise only the isolated ASGI router. No application lifecycle or external transport."""

import ast
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.routers import astra_lab as lab
from app.option_engine.config import Session

URL = "/option-engine/lab"


def client(monkeypatch):
    app = FastAPI()
    app.include_router(lab.api)
    monkeypatch.setattr(lab, "get_db", lambda: pytest.fail("unexpected database access"))
    monkeypatch.setattr(lab, "readable", lambda: False)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://offline.invalid")


@pytest.mark.asyncio
async def test_stateless_routes(monkeypatch):
    async with client(monkeypatch) as c:
        sample = (await c.get(URL + "/sample")).json()
        r = await c.post(URL + "/replay", json={"tape": sample})
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        full = r.json()
        assert full["synthetic"] and full["summary"]["filled"] == 2
        through = sample["events"][10]["decision_ms"]
        part = (await c.post(URL + "/replay", json={"tape": sample, "as_of_ms": through})).json()
        assert part["summary"]["signals"] == 2 and not part["summary"]["filled"]
        restarted = await c.post(URL + "/replay", json={"tape": sample, "checkpoint": part["checkpoint"]})
        assert restarted.json() == full
        for symbol in ["NIFTY", "SENSEX"]:
            resp = await c.get(URL + "/coverage", params={"symbol": symbol, "session": sample["session"]})
            assert resp.json() == {"status": "DISABLED"}
        assert (await c.post(URL + "/replay", content=b"x" * (lab.MAX_BYTES + 1))).status_code == 413
        assert (await c.post(URL + "/replay", json={"tape": sample, "execute": True})).status_code == 422
        assert (await c.post(URL + "/replay", content=b'{"tape":{},"tape":{}}')).status_code == 422
        with lab._slot:
            assert (await c.post(URL + "/replay", json={"tape": sample})).status_code == 429


@pytest.mark.asyncio
async def test_coverage_caps_cursor_and_isolates_recorder(monkeypatch):
    s = Session("NIFTY", "2026-12-22")
    async with client(monkeypatch) as c:
        monkeypatch.setattr(lab, "readable", lambda: True)
        marker = object()
        monkeypatch.setattr(lab, "get_db", lambda: marker)

        async def recorded(db, target, cutoff):
            assert target == s and db is marker and cutoff == s.at(564)
            return {"status": "GAP", "slots": 4}

        monkeypatch.setattr(lab, "load_coverage", recorded)
        params = {"symbol": s.symbol, "session": s.day, "as_of_ms": s.at(564)}
        assert (await c.get(URL + "/coverage", params=params)).json() == {"status": "GAP", "slots": 4}
        assert (
            await c.get(URL + "/coverage", params=dict(params, as_of_ms=s.at(1440)))
        ).status_code == 422


def test_no_application_startup_or_execution_imports():
    assert {(r.path, tuple(r.methods)) for r in lab.api.routes} == {
        (URL + "/sample", ("GET",)),
        (URL + "/replay", ("POST",)),
        (URL + "/coverage", ("GET",)),
        (URL + "/observations", ("GET",)),
        (URL + "/signals", ("GET",)),
        (URL + "/experiments", ("GET",)),
        (URL + "/tick-stream", ("GET",)),
        (URL + "/monitor-bars", ("GET",)),
        (URL + "/latency", ("POST",)),
        (URL + "/strategy-session", ("GET",)),
        (URL + "/strategy-session", ("POST",)),
    }
    code = ast.parse(Path(lab.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(code):
        if isinstance(node, ast.ImportFrom) and node.module.startswith("app."):
            assert node.module in {
                "app.db",
                "app.option_engine.config",
                "app.option_engine.coverage",
                "app.option_engine.observer",
                "app.option_engine.observation_store",
                "app.option_engine.tick_watch",
                "app.option_engine.latency",
                "app.option_engine.monitor_bars",
                "app.option_engine.session_strategies",
                "app.nse_calendar",
                "app.option_engine.live_view",
                "app.option_engine.forward_setups",
                "app.option_engine.sample",
                "app.option_engine.lab",
                "app.option_engine.terms",
            }
            if node.module == "app.option_engine.forward_setups":
                assert [item.name for item in node.names] == ["load"]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            assert node.func.attr not in {
                "insert_one",
                "update_one",
                "place_order",
                "modify_order",
                "cancel_order",
                "create_task",
                "delete",
                "put",
                "patch",
            }
            if node.func.attr == "post":
                assert ast.unparse(node.func) == "api.post"
