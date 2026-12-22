"""Recheck one preselected stored rule against later local data. No writes to Mongo."""
import asyncio
import csv
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

from pymongo import MongoClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))
os.environ["MONGO_URL"] = "mongodb://127.0.0.1:27017"
from app import runtime as engine
from app.dte import compute_dte
from app.instruments import UNDERLYING_META
from app.opening_study import MINUTE, opening_ms
from app.schemas import BacktestReq
from app.strategies.base import get_registry
from scripts.research.opening_study import simulate

START = opening_ms("2026-09-08")
END = opening_ms("2026-12-17") + 375 * MINUTE - 1
IST = timezone(timedelta(hours=5, minutes=30))


async def replay(db):
    loaded = db.backtest_runs.find_one(
        {"strategy_id": "confluence_scalper", "instrument": "NIFTY",
         "created_at": "2026-06-30T17:36:34.482882+00:00"},
        {"config": 1})
    if not loaded:
        raise ValueError("Missing original June configuration")
    cfg = loaded["config"]
    opts = cfg["option_backtest"]
    assert (opts["option_target_pct"], opts["option_stop_pct"],
            opts["cost_config"]["spread_pct_of_premium"]) == (28, 18, .7)
    opts.update(lots=1, auto_fetch=False, entry_max_age_sec=0, exit_max_age_sec=0)
    cfg.update(start_ts=START, end_ts=END, walkforward=False)
    req = BacktestReq(**cfg)
    registry = get_registry()
    registry.auto_discover()
    strategy = registry.get(req.strategy_id)
    params = strategy.merged_params(req.params)
    spot = await engine.load_candles_df("NIFTY", START, END)
    spot, _ = await engine.attach_required_data(spot, strategy.required_data)
    frame = engine.precompute_all_indicators(spot, params)
    frame["regime"] = engine.classify_regime_series(frame)
    entries = engine.run_backtest(
        frame, strategy, params, instrument="NIFTY", costs_enabled=req.costs_enabled,
        pretrade_filters=req.pretrade_filters, trade_window_start=req.trade_window_start,
        trade_window_end=req.trade_window_end)["trades"]
    scenarios = []
    for spread in (.7, 1.4):
        req.option_backtest.cost_config["spread_pct_of_premium"] = spread
        result = await engine._run_paired_option_backtest(req, entries)
        if result["data"].get("candles_capped") or len(result["trades"]) != len(entries):
            raise ValueError("Truncated paired replay")
        scenarios.append({r["index_trade_id"]: r for r in result["trades"]})
    expiries = sorted(db.option_contracts.distinct("expiry_date", {"underlying": "NIFTY"}))
    rows = []
    for i, signal in enumerate(entries):
        ts = signal["entry_ts"]
        day = datetime.fromtimestamp(ts / 1000, IST).date().isoformat()
        expiry = next(e for e in expiries if e >= day)
        step = UNDERLYING_META["NIFTY"]["strike_step"]
        strike = int(signal["entry_price"] / step + .5) * step
        a, b = (s[i] for s in scenarios)
        assert a["status"] == b["status"]
        if a["status"] == "PAIRED":
            for t in a, b:
                assert t["side"] == signal["direction"] and t["expiry_date"] == expiry
                assert t["lots"] == 1 and t["option_entry_ts"] == ts
            strike = a["strike"]
            assert strike == b["strike"]
        priced = simulate(db, dict(symbol="NIFTY", day=day, expiry=expiry, strike=strike,
                                   minute=(ts - opening_ms(day)) // MINUTE, side=signal["direction"]))
        rows.append(dict(day=day, time=signal["ist_time"], side=signal["direction"],
                         regime=signal["regime"], strike=strike, expiry=expiry,
                         dte=compute_dte(day, [expiry]), native=a["status"],
                         exit=a.get("option_exit_reason"), net=a.get("option_pnl_value"),
                         double_spread=b.get("option_pnl_value"), fixed=priced["state"],
                         ten_min=priced.get("net"), ten_min_stress=priced.get("stress")))
    return rows


def main():
    with MongoClient(os.environ["MONGO_URL"], serverSelectionTimeoutMS=3000) as client:
        rows = asyncio.run(replay(client.alphaforge))
    with (HERE / "confluence.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    for n in range(4):
        group = [r for r in rows if min(r["dte"], 3) == n]
        print(n, len({r["day"] for r in group}), "dates", Counter(r["native"] for r in group),
              Counter(r["fixed"] for r in group),
              [round(sum(r[x] or 0 for r in group), 2)
               for x in ("net", "double_spread", "ten_min", "ten_min_stress")])


if __name__ == "__main__":
    main()
