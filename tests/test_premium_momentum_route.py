"""Retirement of the standalone page routes and coverage for the shared backtest."""


from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Dict
from uuid import uuid4

import pandas as pd
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from tests import disposable_mongo_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import app.db as _dbmod  # noqa: E402
import app.routers.premium_momentum_routes as _routes  # noqa: E402


def _ms(ist: str) -> int:
    return int(pd.Timestamp(ist, tz="Asia/Kolkata").value // 1_000_000)


@pytest.fixture
def warehouse(monkeypatch):
    from pymongo import MongoClient
    url = disposable_mongo_url()
    name = "test_premium_route_" + uuid4().hex
    monkeypatch.setenv("MONGO_URL", url)
    monkeypatch.setenv("DB_NAME", name)
    monkeypatch.setattr(_dbmod, "_client", None)
    monkeypatch.setattr(_dbmod, "_db", None)
    with MongoClient(url, serverSelectionTimeoutMS=3000) as client:
        try:
            client[name].candles_1m.insert_many([
                dict(instrument="NIFTY", ts=_ms(day + " 09:15") + i * 60000,
                     open=25000, high=25001, low=24999, close=25000, volume=100)
                for day in ("2026-06-15", "2026-06-16") for i in range(375)
            ])
            yield
        finally:
            if _dbmod._client is not None:
                _dbmod._client.close()
            client.drop_database(name)


def _post(body: Dict[str, Any]) -> Dict[str, Any]:
    async def _run() -> Dict[str, Any]:
        app = FastAPI()
        app.include_router(_routes.api)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as ac:
            resp = await ac.post("/premium-trigger/backtest", json=body)
        assert resp.status_code == 200, resp.text
        return resp.json()

    return asyncio.run(_run())


@pytest.mark.asyncio
async def test_standalone_routes_are_absent_but_config_backtest_remains(monkeypatch):
    from unittest.mock import AsyncMock
    loader = AsyncMock(return_value=None)
    monkeypatch.setattr(_routes, "_load_window", loader)
    app = FastAPI()
    app.include_router(_routes.api)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        for path in ("/premium-momentum/backtest", "/premium-momentum/tune"):
            assert (await client.post(path, json={})).status_code == 404
        loader.assert_not_awaited()
        response = await client.post("/premium-trigger/backtest", json={
            "instrument": "NIFTY", "start_ts": 1, "end_ts": 2,
            "premium_trigger": {"momentum_pct": 15.0},
        })
        assert response.status_code == 200
        assert response.json()["dispatch"] == "premium_trigger_config"
        loader.assert_awaited_once()


def test_route_runs_a_real_warehouse_backtest(warehouse):
    out = _post({
        "instrument": "NIFTY",
        # A small in-warehouse range: Mon + weekly-expiry Tue.
        "start_ts": _ms("2026-06-15 00:00"),
        "end_ts": _ms("2026-06-16 23:59"),
        "premium_trigger": {
            "reference_time": "09:31", "moneyness": "itm1",
            "side": "first_to_trigger", "momentum_pct": 15.0,
            "target_pct": 50.0, "stop_pct": 20.0,
        },
    })

    # Structure: the sim's contract, surfaced by the route.
    assert isinstance(out.get("trades"), list)
    cov = out.get("coverage")
    assert isinstance(cov, dict)
    for key in ("sessions_total", "sessions_traded", "sessions_excluded",
                "sessions_no_signal", "exclude_reasons"):
        assert key in cov, f"coverage missing {key}"
    assert isinstance(cov["sessions_total"], int)
    # Both seeded days must reach the simulator even without option prices.
    assert cov["sessions_total"] == 2
    assert cov["sessions_traded"] == 0
    assert not out["trades"]
    # Coverage accounting is exhaustive (never a mis-fill: every session is
    # traded, excluded, or no-signal).
    assert cov["sessions_total"] == (
        cov["sessions_traded"] + cov["sessions_excluded"] + cov["sessions_no_signal"]
    )


def test_route_empty_range_returns_zeroed_coverage(warehouse):
    """A range with no spot candles returns a well-formed zeroed report, not 500."""
    out = _post({
        "instrument": "NIFTY",
        "start_ts": _ms("2019-01-01 00:00"),
        "end_ts": _ms("2019-01-02 00:00"),
        "premium_trigger": {"reference_time": "09:31", "moneyness": "itm1", "momentum_pct": 15.0},
    })
    assert out["trades"] == []
    assert out["coverage"]["sessions_total"] == 0
