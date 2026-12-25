"""Assemble the real routing table without starting workers or reading local settings."""
from collections import Counter
from pathlib import Path
from runpy import run_path

import dotenv
from httpx import ASGITransport, AsyncClient
import pytest

from app import s5_capture
from app.option_engine import config
from app.routers import astra_lab, option_engine


@pytest.mark.asyncio
async def test_consolidated_chart_and_journal_routes_are_isolated(monkeypatch):
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: False)
    for flag in (config.FLAG, config.CAPTURE_FLAG, config.READ_FLAG, config.AUDIT_FLAG,
                 "ALPHAFORGE_S5_DTE0_READS", config.SHARED_FLAG, s5_capture.FLAG):
        monkeypatch.delenv(flag, raising=False)
    assert not s5_capture.enabled()
    monkeypatch.setenv(s5_capture.FLAG, "1")
    assert not s5_capture.enabled() and not config.shared_enabled()
    assert not any(f() for f in (config.enabled, config.readable, config.capturing, config.audit_enabled))

    def unexpected_read():
        pytest.fail("The original recorder flag must not grant ASTRA access to storage")

    for router in (astra_lab, option_engine):
        monkeypatch.setattr(router, "get_db", unexpected_read)
    app = run_path(str(Path(__file__).parents[1] / "backend" / "server.py"))["app"]
    endpoints = Counter((method, route.path) for route in app.routes
                        for method in getattr(route, "methods", ()))
    for path in ("charts/history", "charts/opening-study", "charts/option-signals",
                 "option-engine/snapshot", "option-engine/replay", "option-engine/lab/sample",
                 "option-engine/lab/coverage", "option-engine/lab/observations"):
        assert endpoints["GET", "/api/" + path] == 1
    assert [(method, path) for method, path in endpoints.elements()
            if path.startswith("/api/option-engine/") and method != "GET"] == [
                ("POST", "/api/option-engine/lab/replay"),
                ("POST", "/api/option-engine/lab/strategy-session"),
                ("POST", "/api/option-engine/lab/latency")]

    # ASGITransport makes in-process calls only and does not enter app startup.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        params = {"symbol": "NIFTY", "session": "2026-12-22"}
        snapshot = await client.get("/api/option-engine/snapshot", params=params)
        assert snapshot.status_code == 200 and snapshot.json()["enabled"] is False
        lab = "/api/option-engine/lab"
        assert (await client.get(lab + "/coverage", params=params)).json() == {"status": "DISABLED"}
        assert (await client.get(lab + "/observations", params=params)).json()["status"] == "DISABLED"
        tape = (await client.get(lab + "/sample")).json()
        run = await client.post(lab + "/replay", json={"tape": tape})
        assert run.status_code == 200
        signals = [r for r in run.json()["receipts"] if r["kind"] == "signal"]
        assert [r["symbol"] for r in signals] == ["NIFTY", "SENSEX"]
        assert all(r["signal_id"] == r["id"] for r in signals)
        assert (await client.post(lab + "/replay", json={"tape": tape})).json() == run.json()
