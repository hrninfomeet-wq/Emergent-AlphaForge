"""Regressions for DTE selection before the Backtest Lab premium simulation."""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import premium_trigger_dispatch, runtime  # noqa: E402
from app.routers import premium_momentum_routes  # noqa: E402
from app.schemas import BacktestReq  # noqa: E402


SESSIONS = ("2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23")


@pytest.fixture
def premium_lab(monkeypatch):
    # Exercise the same schema defaults as the running app, independent of
    # which other test first populated the process-wide registry.
    from app.strategies.base import get_registry
    get_registry().auto_discover()
    # Two bars per session. The last session has no known upcoming expiry.
    days = [day for day in SESSIONS for _ in range(2)]
    times = ["09:31", "09:32"] * len(SESSIONS)
    spot = pd.DataFrame({
        "session_date": days,
        "ist_time": times,
        "ts": [pd.Timestamp(f"{day} {time}", tz="Asia/Kolkata").value // 10**6
               for day, time in zip(days, times)],
        "close": [26000.0] * len(days),
    })
    contracts = [{"expiry_date": "2026-12-22"}]

    cursor = Mock()
    cursor.sort.return_value = cursor
    cursor.to_list = AsyncMock(return_value=[])
    db = SimpleNamespace(candles_1m=SimpleNamespace(find=Mock(return_value=cursor)))
    monkeypatch.setattr(runtime, "get_db", lambda: db)
    monkeypatch.setattr(premium_momentum_routes, "_load_window",
                        AsyncMock(return_value=(spot.copy(), pd.DataFrame(), contracts)))
    dispatch = Mock(return_value={"dispatch": "premium_trigger_config", "trades": []})
    monkeypatch.setattr(premium_trigger_dispatch, "dispatch_full_backtest", dispatch)
    return spot, dispatch


@pytest.mark.parametrize(
    "filter_fields, expected_sessions",
    [
        ({"dte_filter": [0]}, ("2026-12-22",)),
        ({"dte_filter": [1, 2]}, ("2026-12-18", "2026-12-21")),
        ({"dte_filter": [6]}, ()),
        ({"dte_filter": "all"}, SESSIONS),
        ({}, SESSIONS),
    ],
    ids=["expiry-day", "trading-days-1-and-2", "no-match", "explicit-all", "omitted"],
)
@pytest.mark.asyncio
async def test_premium_lab_dispatches_matching_sessions(premium_lab, filter_fields, expected_sessions):
    spot, dispatch = premium_lab
    req = BacktestReq(
        strategy_id="premium_momentum",
        params={"momentum_pct": 15.0},
        start_ts=int(spot["ts"].iloc[0]),
        end_ts=int(spot["ts"].iloc[-1]),
        option_backtest={"enabled": True, **filter_fields},
    )

    result = await runtime._run_paired_option_backtest(req, [])

    dispatch.assert_called_once()
    actual_spot = dispatch.call_args.kwargs["spot_df"]
    expected_spot = spot.loc[spot["session_date"].isin(expected_sessions)]
    pd.testing.assert_frame_equal(actual_spot.reset_index(drop=True), expected_spot.reset_index(drop=True))
    assert result["dispatch"] == "premium_trigger_config"
    if isinstance(filter_fields.get("dte_filter"), list):
        stats = result["data"]["dte_filter"]
        assert stats["input_sessions"] == len(SESSIONS)
        assert stats["matched_sessions"] == len(expected_sessions)
    else:
        assert result["data"]["dte_filter"] is None


@pytest.mark.parametrize("bad", [True, -1, "dte-1", [1, "oops"], [False], 1.5])
def test_invalid_day_must_not_broaden_research(bad):
    from app.schemas import OptionBacktestReq
    with pytest.raises(ValueError):
        OptionBacktestReq(dte_filter=bad)


@pytest.mark.asyncio
async def test_coverage_matches_filtered_sessions(premium_lab, monkeypatch):
    spot, _ = premium_lab
    req = BacktestReq(strategy_id="premium_momentum", params={"momentum_pct": 15.0},
                      start_ts=int(spot["ts"].iloc[0]), end_ts=int(spot["ts"].iloc[-1]),
                      option_backtest={"enabled": True, "dte_filter": [1, 2]})
    result = await runtime._option_preflight_report(req)
    assert result["total_spot_trades"] == 2
    assert result["dte_filter"] == {"filter": [1, 2], "input_sessions": 4,
                                    "matched_sessions": 2, "unknown_sessions": 1}


@pytest.mark.asyncio
async def test_premium_rerank_costs_and_expiry_match_trial(monkeypatch):
    from app import optimizer
    from app.strategies.base import get_registry
    from tests.test_premium_trigger_dispatch_parity import _simple_ce_wins_scenario

    get_registry().auto_discover()
    strategy = get_registry().get("premium_momentum")
    spot, opt, contracts = _simple_ce_wins_scenario()
    monkeypatch.setattr(premium_momentum_routes, "_load_window",
                        AsyncMock(return_value=(spot, opt, contracts)))
    params = {"side": "ce", "momentum_pct": 15.0, "stop_pct": 20.0}
    candidate = dict(params=params, objective_value=0, metrics={})
    costs = dict(enabled=True, brokerage_per_order=20, spread_pct_of_premium=1)
    trial, _ = optimizer._evaluate_premium_trigger(
        strategy, strategy.merged_params(params), spot, opt, contracts,
        "NIFTY", "net_pnl_inr", 65, 0, 0, cost_config=costs)

    async def rank(day, charges):
        ranked, *_ = await optimizer._option_rerank(
            None, strategy, lambda _: spot, [candidate], "NIFTY", True, {},
            {"dte_filter": [day], "cost_config": charges})
        return ranked[0]

    assert (await rank(0, costs))["paired_trade_count"] == 0
    scored = await rank(2, costs)
    assert scored["paired_trade_count"] == 1
    assert scored["option_pnl_value"] == trial["total_option_pnl_value"]
    assert scored["option_pnl_value"] < (await rank(2, None))["option_pnl_value"]
