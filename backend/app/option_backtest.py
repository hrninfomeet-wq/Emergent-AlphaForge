"""Pair spot/index backtest trades with executable option candles."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

from app.options_universe import select_contract_for_signal
from app.slippage import SlippageConfig
from app.exit_engine import intrabar_exit
from app.option_costs import CostConfig, round_trip_charges
from app.live_friction import fill_premium
from app.portfolio import SizingConfig, size_position, build_rupee_equity_curve
from app.market_context import build_trade_context
from app.dte import compute_dte
from app.session_spec import CAS_REVISED_ISO, index_contract_closed, last_index_bar_ts
from app.exit_controls import (ExitControlsConfig, effective_premium_stop,
                               stop_fill_price, EXIT_TRAIL_STOP, EXIT_BREAKEVEN_STOP,
                               DailyCapsConfig, daily_governor_decision, SKIPPED_STATUS)


def replay_expiry_holding(*, symbol: str, expiry: str, side: str, strike: float,
                          entry_premium: float, quantity: int, as_of_ms: int,
                          official: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Cash-only scenario for a long explicitly held through exercise.

    An intraday trade missing an exit is never passed here implicitly. It
    remains unpriced in the executable metrics, optimizer and walk-forward.
    """
    from app.paper_settlement import cash_close
    from app.settlement import applies, final_record, positive

    if (not applies(symbol, expiry) or side not in ("CE", "PE") or not positive(strike)
            or not positive(entry_premium) or type(quantity) is not int or quantity <= 0):
        raise ValueError("Expected revised-regime index option terms and a positive long holding")
    scenario = dict(status="UNPRICED", symbol=symbol, expiry=expiry, side=side, strike=strike,
                    entry_premium=entry_premium, quantity=quantity, as_of_ms=as_of_ms,
                    cash_per_unit=None, cash_value=None, gross_pnl=None, net_pnl=None)
    if (not official or official.get("status") != "final" or official.get("symbol") != symbol
            or official.get("expiry") != expiry or official["available_at_ms"] > as_of_ms):
        return scenario
    reference = final_record(symbol, expiry, official["cts_vwap"],
                             official["available_at_ms"], official["source"])
    contract = dict(underlying=symbol, expiry_date=expiry, side=side, strike=strike)
    settled = cash_close(dict(status="OPEN", option_contract=contract, quantity=quantity,
                              entry_price=entry_premium), reference, as_of_ms)
    return dict(scenario, status="CASH_SETTLED", settlement=reference,
                cash_per_unit=settled["exit_price"], cash_value=settled["exit_value"],
                gross_pnl=settled["gross_realized_pnl"], net_pnl=settled["net_realized_pnl"],
                charges=settled["charges"])


def _empty_metrics() -> Dict[str, Any]:
    return {
        "paired_trade_count": 0,
        "wins": 0,
        "losses": 0,
        "win_rate": 0.0,
        "total_option_pnl_pts": 0.0,
        "total_option_pnl_value": 0.0,
        "avg_option_pnl_pts": 0.0,
        "best_option_pnl_pts": 0.0,
        "worst_option_pnl_pts": 0.0,
        "option_trail_exits": 0,
        "option_breakeven_exits": 0,
        "skipped_by_cap": 0,
        "skipped_daily_loss": 0,
        "skipped_daily_target": 0,
        "skipped_max_trades": 0,
    }


def _ist_session_date(ts_ms: Any) -> Optional[str]:
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    try:
        return (_dt.fromtimestamp(int(ts_ms) / 1000, tz=_tz.utc) + _td(hours=5, minutes=30)).strftime("%Y-%m-%d")
    except Exception:
        return None


def _coverage() -> Dict[str, int]:
    return {
        "spot_trade_count": 0,
        "paired_trade_count": 0,
        "missing_contract": 0,
        "missing_entry_candle": 0,
        "missing_exit_candle": 0,
        "skipped_by_cap": 0,
    }


def _candle_at_or_before(rows: pd.DataFrame, target_ts: int, max_age_ms: int) -> Optional[Dict[str, Any]]:
    """Latest completed option bar knowable at a one-minute spot decision.

    Both spot and option bars are labelled by interval *start*.  The strategy's
    decision at ``target_ts`` therefore occurs at ``target_ts + 60s``.  New rows
    persist bar_end_ts explicitly; legacy rows derive the same boundary here.
    """
    if rows.empty:
        return None
    decision_ts = int(target_ts) + 60_000
    bar_ends = (
        pd.to_numeric(rows["bar_end_ts"], errors="coerce").fillna(rows["ts"] + 60_000)
        if "bar_end_ts" in rows.columns else rows["ts"] + 60_000
    )
    eligible = rows[(rows["ts"] <= target_ts) & (bar_ends <= decision_ts) & ((decision_ts - bar_ends) <= max_age_ms)]
    if eligible.empty:
        return None
    return eligible.assign(_bar_end=bar_ends.loc[eligible.index]).sort_values(
        ["_bar_end", "ts"], kind="mergesort").iloc[-1].drop(labels=["_bar_end"]).to_dict()


def _has_candle_at_or_before(sorted_ts: List[int], target_ts: int, max_age_ms: int) -> bool:
    """Pure twin of _candle_at_or_before's presence test over a SORTED ts list:
    is there a candle at-or-before target_ts within max_age_ms? (No DataFrame —
    used by the option preflight, which works from a per-key ts index.)"""
    if not sorted_ts:
        return False
    import bisect
    pos = bisect.bisect_right(sorted_ts, target_ts) - 1
    return pos >= 0 and (target_ts - sorted_ts[pos]) <= max_age_ms


def preflight_trade_pairs(sorted_ts: List[int], entry_ts: int, exit_ts: int,
                          entry_age_ms: int, exit_age_ms: int, *,
                          index_expiry: Optional[str] = None) -> bool:
    """A spot trade pairs only if BOTH its entry and its exit have an option
    candle at-or-before within the respective max-age window — the same two
    gates simulate_paired_option_trades enforces. Checking only the entry side
    (the pre-2026-07-05 bug) overstated preflight coverage: illiquid strikes
    with an entry print but an exit-side gap were counted as would-pair, then
    silently dropped as MISSING_EXIT_CANDLE in the real run."""
    return (not index_contract_closed(entry_ts + 60_000, index_expiry)
            and not index_contract_closed(exit_ts + 60_000, index_expiry)
            and _has_candle_at_or_before(sorted_ts, entry_ts, entry_age_ms)
            and _has_candle_at_or_before(sorted_ts, exit_ts, exit_age_ms))


def _option_mfe_mae(rows: pd.DataFrame, entry_ts: int, exit_ts: int, entry_price: float) -> Dict[str, float]:
    window = rows[(rows["ts"] >= entry_ts) & (rows["ts"] <= exit_ts)]
    if window.empty:
        return {"option_mfe_pts": 0.0, "option_mae_pts": 0.0}
    high = float(window["high"].max()) if "high" in window else entry_price
    low = float(window["low"].min()) if "low" in window else entry_price
    return {
        "option_mfe_pts": round(max(0.0, high - entry_price), 3),
        "option_mae_pts": round(max(0.0, entry_price - low), 3),
    }


def _resolve_option_levels(
    entry_price: float,
    *,
    target_pts: Optional[float],
    stop_pts: Optional[float],
    target_pct: Optional[float],
    stop_pct: Optional[float],
) -> Dict[str, Optional[float]]:
    """Resolve absolute premium target/stop levels from points or percent.

    Delegates to the shared execution policy (`app.execution_policy`) so the
    sim and the live marker can never disagree about level math. Points take
    precedence over percent; target ABOVE entry, stop BELOW, floored at 0.
    """
    from app.execution_policy import resolve_premium_levels
    stop_level, target_level = resolve_premium_levels(
        entry_price,
        target_pts=target_pts, stop_pts=stop_pts,
        target_pct=target_pct, stop_pct=stop_pct,
        stop_floor=0.0,
    )
    return {"target_level": target_level, "stop_level": stop_level}


def _walk_window_arrays(
    rows: pd.DataFrame,
    *,
    entry_ts: int,
    backstop_ts: int,
    entry_price: float,
):
    """Extract the (entry_ts, backstop_ts] window as numpy ohlc arrays.

    The contract slice handed to ``_walk_option_exit`` is already sorted by ``ts``
    (built once in ``simulate_paired_option_trades``), so we locate the window with
    ``np.searchsorted`` instead of a boolean filter + ``.sort_values``. Returns
    ``(ts, open_, high, low, close, n)`` where the arrays are float64 (open_ may
    hold NaN where the column is absent). ``n == 0`` => empty window.

    Column fallbacks mirror the legacy per-bar reads: high/low/close fall back to
    close-then-entry_price; the per-bar walk read ``bar.get("close", last_close)``
    but ``last_close`` only changes across bars, so close missing on bar 0 ==
    entry_price and on bar i == prior close — i.e. forward-fill from entry_price,
    which is what a missing OHLC frame would never actually exercise (real candles
    always carry close). open_ has no fallback (used only for gap-fill, which reads
    ``bar.get("open")`` => None when absent).

    NaN/None scope: this vectorized path COERCES non-finite / None OHLC values
    (NaN high/low -> close -> entry_price; NaN close -> ffill -> entry_price; a
    None open_ -> NaN -> no gap-fill), a deliberate hardening over the legacy
    per-bar ``.get()`` reads (which passed NaN straight into the comparisons and
    raised on a None open). Byte-identity with the legacy walk is guaranteed only
    for FINITE, well-formed OHLC — which every production option candle is. We do
    NOT re-introduce the legacy NaN-passthrough / None-raises fragility."""
    if rows is None or rows.empty or "ts" not in rows.columns:
        empty = np.empty(0, dtype=float)
        return empty, empty, empty, empty, empty, 0
    ts_all = rows["ts"].to_numpy()
    # Window is (entry_ts, backstop_ts]. ``simulate_paired_option_trades`` hands a
    # ts-sorted slice (the fast path), but the parity unit-tests pass unsorted
    # rows and the frozen ref ``.sort_values("ts")`` first -- so re-sort when not
    # already monotonic (a no-op cost on the already-sorted production path).
    # stable sort: deterministic order on duplicate ts (default quicksort was non-deterministic on ties).
    # When the slice is already monotonic non-decreasing we skip the sort entirely, so input order is
    # preserved as a no-op; when we do sort, kind="stable" keeps input order within a dup-ts tie group.
    order = None
    if ts_all.shape[0] > 1 and not np.all(ts_all[:-1] <= ts_all[1:]):
        order = np.argsort(ts_all, kind="stable")
        rows = rows.iloc[order]
        ts_all = ts_all[order]
    lo = int(np.searchsorted(ts_all, entry_ts, side="right"))
    hi = int(np.searchsorted(ts_all, backstop_ts, side="right"))
    if hi <= lo:
        empty = np.empty(0, dtype=float)
        return empty, empty, empty, empty, empty, 0
    sl = slice(lo, hi)
    ts = ts_all[sl].astype(np.int64)
    # close: forward-fill from entry_price for any missing values (matches the
    # legacy ``last_close`` carry; real candles never trigger this).
    if "close" in rows.columns:
        close = pd.to_numeric(rows["close"].iloc[sl], errors="coerce").to_numpy(dtype=float)
        if np.isnan(close).any():
            cf = pd.Series(close).ffill().to_numpy()
            close = np.where(np.isnan(cf), float(entry_price), cf)
    else:
        close = np.full(hi - lo, float(entry_price), dtype=float)
    # high/low fall back to close, then entry_price.
    def _hl(col: str) -> np.ndarray:
        if col in rows.columns:
            arr = pd.to_numeric(rows[col].iloc[sl], errors="coerce").to_numpy(dtype=float)
            arr = np.where(np.isnan(arr), close, arr)
            return np.where(np.isnan(arr), float(entry_price), arr)
        return close.copy()
    high = _hl("high")
    low = _hl("low")
    if "open" in rows.columns:
        open_ = pd.to_numeric(rows["open"].iloc[sl], errors="coerce").to_numpy(dtype=float)
    else:
        open_ = np.full(hi - lo, np.nan, dtype=float)
    return ts, open_, high, low, close, hi - lo


def _walk_option_exit(
    rows: pd.DataFrame,
    *,
    entry_ts: int,
    backstop_ts: int,
    entry_price: float,
    target_level: Optional[float],
    stop_level: Optional[float],
    exit_cfg: Optional[ExitControlsConfig] = None,
) -> Dict[str, Any]:
    """Walk option candles forward to the first premium-level exit. With exit_cfg
    enabled, the stop is ratcheted per bar via effective_premium_stop using the
    running-max premium THROUGH the prior bar (look-ahead safe), and a long stop
    that gaps below fills at the bar open.

    Vectorized (Task 6, analyzing-governed-fast): the window is sliced via
    ``np.searchsorted`` and the first-crossing is found with numpy. The SAME
    deciders (``effective_premium_stop`` / ``stop_fill_price`` / ``intrabar_exit``
    semantics / ``_breakeven_binding``) drive every branch, so the result is
    byte-identical to the prior iterrows loop (frozen by
    tests/test_walk_option_exit_parity.py)."""
    use_overlay = exit_cfg is not None and exit_cfg.enabled
    ts, open_, high, low, close, n = _walk_window_arrays(
        rows, entry_ts=entry_ts, backstop_ts=backstop_ts, entry_price=entry_price,
    )
    if n == 0:
        # Empty window -> the same fall-through as the loop never running.
        return {"exit_ts": entry_ts, "exit_price": entry_price, "exit_reason": "OPTION_SIGNAL_EXIT"}

    last_ts = int(ts[-1])
    last_close = float(close[-1])

    if not use_overlay:
        # ---- Overlay OFF: fixed stop/target, fully vectorized first-crossing ----
        # intrabar_exit(is_long=True, stop_first=True): stop hits when low<=stop,
        # target when high>=target; on a same-bar tie, STOP wins.
        hit_stop = (low <= stop_level) if stop_level is not None else np.zeros(n, dtype=bool)
        hit_target = (high >= target_level) if target_level is not None else np.zeros(n, dtype=bool)
        hit_any = hit_stop | hit_target
        idxs = np.flatnonzero(hit_any)
        if idxs.size:
            i = int(idxs[0])
            if hit_stop[i]:  # stop wins ties (stop_first=True)
                return {"exit_ts": int(ts[i]), "exit_price": float(stop_level),
                        "exit_reason": "OPTION_STOP"}
            return {"exit_ts": int(ts[i]), "exit_price": float(target_level),
                    "exit_reason": "OPTION_TARGET"}
        return {"exit_ts": last_ts, "exit_price": last_close, "exit_reason": "OPTION_SIGNAL_EXIT"}

    # ---- Overlay ON: per-bar ratcheted stop via effective_premium_stop ----
    # running_max_prev[i] = peak high THROUGH bar i-1, seeded with entry_price
    # (look-ahead safe: the bar that prints the peak is not self-stopped).
    cummax = np.maximum.accumulate(high)
    running_max_prev = np.empty(n, dtype=float)
    running_max_prev[0] = float(entry_price)
    if n > 1:
        running_max_prev[1:] = np.maximum(float(entry_price), cummax[:-1])
    eff_stop = _vec_effective_premium_stop(
        entry=float(entry_price), running_max=running_max_prev,
        base_stop=stop_level, cfg=exit_cfg,
    )
    has_stop = ~np.isnan(eff_stop)
    hit_stop = has_stop & (low <= eff_stop)
    hit_target = (high >= target_level) if target_level is not None else np.zeros(n, dtype=bool)
    hit_any = hit_stop | hit_target
    idxs = np.flatnonzero(hit_any)
    if idxs.size:
        i = int(idxs[0])
        if hit_stop[i]:  # stop wins ties (stop_first=True)
            es = float(eff_stop[i])
            rm = float(running_max_prev[i])
            bar_open = None if np.isnan(open_[i]) else float(open_[i])
            fill = stop_fill_price(es, "STOP", bar_open)
            exit_reason = "OPTION_STOP"
            if stop_level is not None and es > float(stop_level):
                exit_reason = (EXIT_BREAKEVEN_STOP
                               if _breakeven_binding(entry_price, rm, es, exit_cfg)
                               else EXIT_TRAIL_STOP)
            elif stop_level is None:
                exit_reason = EXIT_TRAIL_STOP
            return {"exit_ts": int(ts[i]), "exit_price": fill, "exit_reason": exit_reason}
        return {"exit_ts": int(ts[i]), "exit_price": float(target_level),
                "exit_reason": "OPTION_TARGET"}
    return {"exit_ts": last_ts, "exit_price": last_close, "exit_reason": "OPTION_SIGNAL_EXIT"}


def _vec_effective_premium_stop(*, entry: float, running_max: np.ndarray,
                                base_stop: Optional[float],
                                cfg: ExitControlsConfig) -> np.ndarray:
    """Vectorized twin of ``effective_premium_stop`` over a running_max array.

    Byte-identical to calling ``effective_premium_stop`` per element: the
    ratcheted LONG stop = max(base, breakeven?, trailing?), with the SAME
    pts/pct branch and the SAME activation/trigger gating. Returns a float64
    array; NaN where no candidate applies (== ``None`` from the scalar fn)."""
    e = float(entry)
    rm = running_max
    n = rm.shape[0]
    # Stack candidates as columns; NaN means "candidate absent for this bar".
    cands = np.full((n, 3), np.nan, dtype=float)
    if base_stop is not None:
        cands[:, 0] = float(base_stop)
    if cfg.enabled:
        if cfg.be_trigger and cfg.be_trigger > 0:
            if cfg.unit == "pts":
                trigger_level = e + cfg.be_trigger
                lock_level = e + (cfg.be_lock or 0.0)
            else:
                trigger_level = e * (1.0 + cfg.be_trigger)
                lock_level = e * (1.0 + (cfg.be_lock or 0.0))
            cands[:, 1] = np.where(rm >= trigger_level, lock_level, np.nan)
        if cfg.trail_distance and cfg.trail_distance > 0:
            if cfg.unit == "pts":
                activation_level = e + (cfg.trail_activation or 0.0)
                trail_level = rm - cfg.trail_distance
            else:
                activation_level = e * (1.0 + (cfg.trail_activation or 0.0))
                trail_level = rm * (1.0 - cfg.trail_distance)
            cands[:, 2] = np.where(rm >= activation_level, trail_level, np.nan)
    # max over candidates ignoring NaN; all-NaN rows -> NaN (== None).
    all_nan = np.isnan(cands).all(axis=1)
    out = np.full(n, np.nan, dtype=float)
    if not all_nan.all():
        out[~all_nan] = np.nanmax(cands[~all_nan], axis=1)
    return out


def _breakeven_binding(entry, running_max, eff_stop, cfg) -> bool:
    """True when the breakeven candidate (not trailing) produced eff_stop — for
    exit-reason attribution. Recomputes the breakeven level only."""
    e = float(entry)
    if not (cfg.be_trigger and cfg.be_trigger > 0):
        return False
    if cfg.unit == "pts":
        be_level = e + (cfg.be_lock or 0.0)
        trig = e + cfg.be_trigger
    else:
        be_level = e * (1.0 + (cfg.be_lock or 0.0))
        trig = e * (1.0 + cfg.be_trigger)
    return float(running_max) >= trig and abs(be_level - float(eff_stop)) < 1e-9


def _compute_metrics(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    paired = [t for t in trades if t.get("status") == "PAIRED"]
    if not paired:
        return _empty_metrics()

    pnls_pts = np.array([float(t.get("option_pnl_pts", 0.0)) for t in paired])
    pnls_value = np.array([float(t.get("option_pnl_value", 0.0)) for t in paired])
    wins = pnls_pts[pnls_pts > 0]
    losses = pnls_pts[pnls_pts <= 0]
    return {
        "paired_trade_count": int(len(paired)),
        "wins": int(len(wins)),
        "losses": int(len(losses)),
        "win_rate": round(len(wins) / len(paired) * 100, 2),
        "total_option_pnl_pts": round(float(pnls_pts.sum()), 3),
        "total_option_pnl_value": round(float(pnls_value.sum()), 2),
        "total_charges": round(float(sum(float(t.get("total_charges") or 0.0) for t in paired)), 2),
        # Persisted so a TRIMMED list row can still show PF. It used to be derived
        # client-side from the full option trade array, which the run-list
        # projection no longer ships. None when there are no losses — the same
        # convention backtest.compute_metrics uses for the spot side.
        "profit_factor": _profit_factor(pnls_value),
        # Spread is deducted inside the FILLS, so it is already absorbed by
        # `total_gross_option_pnl_value` and was invisible in the cost summary —
        # a user reading "charges -14,924" was missing a further ~39,694 of
        # spread on the same trades (audit 2026-07-30, understated 3.7x).
        # Reported explicitly so "gross - charges = net" stops implying that
        # charges are the whole cost.
        "total_spread_cost_value": round(float(sum(
            _spread_cost_value(t) for t in paired)), 2),
        "total_cost_value": round(float(sum(
            _spread_cost_value(t) + _safe_num(t.get("total_charges")) for t in paired)), 2),
        "total_gross_option_pnl_value": round(float(sum(float(t.get("gross_option_pnl_value", t.get("option_pnl_value", 0.0))) for t in paired)), 2),
        "avg_option_pnl_pts": round(float(pnls_pts.mean()), 3),
        "best_option_pnl_pts": round(float(pnls_pts.max()), 3),
        "worst_option_pnl_pts": round(float(pnls_pts.min()), 3),
        "option_target_exits": int(sum(1 for t in paired if t.get("option_exit_reason") == "OPTION_TARGET")),
        "option_stop_exits": int(sum(1 for t in paired if t.get("option_exit_reason") == "OPTION_STOP")),
        "option_signal_exits": int(sum(1 for t in paired if t.get("option_exit_reason") in ("OPTION_SIGNAL_EXIT", "SPOT_EXIT"))),
        "option_trail_exits": int(sum(1 for t in paired if t.get("option_exit_reason") == "OPTION_TRAIL_STOP")),
        "option_breakeven_exits": int(sum(1 for t in paired if t.get("option_exit_reason") == "OPTION_BREAKEVEN_STOP")),
        "skipped_by_cap": int(sum(1 for t in trades if t.get("status") == "SKIPPED_DAILY_CAP")),
        "skipped_daily_loss": int(sum(1 for t in trades if t.get("skip_reason") == "DAILY_LOSS_HALT")),
        "skipped_daily_target": int(sum(1 for t in trades if t.get("skip_reason") == "DAILY_TARGET_HALT")),
        "skipped_max_trades": int(sum(1 for t in trades if t.get("skip_reason") == "MAX_TRADES_HALT")),
    }


def build_context_breakdown(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate paired-trade P&L by context dimension (regime / time-of-day /
    DTE / VIX bucket) so the user can see WHERE a strategy has edge.

    Each bucket reports trade_count, win_rate, total rupee P&L, and avg P&L.
    Only PAIRED trades with a context block are counted.
    """
    dims = {"regime": {}, "time_of_day": {}, "dte": {}, "vix_bucket": {}}
    for t in trades:
        if t.get("status") != "PAIRED":
            continue
        ctx = t.get("context") or {}
        pnl = float(t.get("option_pnl_value", 0.0))
        win = pnl > 0
        for dim in dims:
            key = ctx.get(dim)
            if key is None:
                key = "UNKNOWN"
            key = str(key)
            b = dims[dim].setdefault(key, {"trade_count": 0, "wins": 0, "total_pnl_value": 0.0})
            b["trade_count"] += 1
            b["wins"] += 1 if win else 0
            b["total_pnl_value"] += pnl
    # Finalize derived stats.
    out: Dict[str, Any] = {}
    for dim, buckets in dims.items():
        out[dim] = {}
        for key, b in buckets.items():
            n = b["trade_count"]
            out[dim][key] = {
                "trade_count": n,
                "win_rate": round(b["wins"] / n * 100, 2) if n else 0.0,
                "total_pnl_value": round(b["total_pnl_value"], 2),
                "avg_pnl_value": round(b["total_pnl_value"] / n, 2) if n else 0.0,
            }
    return out


def build_option_equity_curve(trades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    equity = 0.0
    peak = 0.0
    curve: List[Dict[str, Any]] = []
    for trade in trades:
        if trade.get("status") != "PAIRED":
            continue
        equity += float(trade.get("option_pnl_value", 0.0))
        peak = max(peak, equity)
        curve.append({
            "ts": trade.get("option_exit_ts"),
            "datetime": trade.get("signal_exit_datetime", ""),
            "equity_value": round(equity, 2),
            "drawdown_value": round(equity - peak, 2),
            "pnl_value": round(float(trade.get("option_pnl_value", 0.0)), 2),
        })
    return curve


def _profit_factor(pnls_value) -> Optional[float]:
    """Gross win / gross loss over per-trade rupee P&L, or None when there were no
    losing trades — matching `backtest.compute_metrics`'s spot convention so the
    two families agree on what "no profit factor" means."""
    wins = float(sum(float(v) for v in pnls_value if float(v) > 0))
    loss = abs(float(sum(float(v) for v in pnls_value if float(v) < 0)))
    if loss <= 0:
        return None
    return round(wins / loss, 3)


def _safe_num(value: Any) -> float:
    """Numeric or 0.0. Cost reporting must never crash a completed backtest, and
    a malformed row must not poison the total via NaN."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return 0.0
    return out if out == out else 0.0  # NaN check


def _spread_cost_value(trade: Dict[str, Any]) -> float:
    """Rupee bid-ask spread paid on one round trip.

    Both engines store the spread as POSITIVE points on each side
    (entry_fill - raw_entry, raw_exit - exit_fill) and apply it to the fills, so
    this is the cost already buried inside the reported "gross".
    """
    qty = _safe_num(trade.get("quantity"))
    pts = _safe_num(trade.get("entry_spread_pts")) + _safe_num(trade.get("exit_spread_pts"))
    return pts * qty


def candle_contract_identity(instrument_key: Any, expiry_date: Any,
                             contract_key: Any = None) -> str:
    """The identity a candle row is grouped under — the SINGLE definition.

    Shared by ``build_candles_by_key`` and the backtest preflight so the two can
    never disagree. They did on 2026-07-30: the preflight indexed by
    ``canonical_instrument_key(instrument_key)`` and reported 100% coverage while
    the real run paired 10/253, because it never exercised the grouping that was
    broken. A certification tool that cannot reproduce the lookup it certifies is
    worse than no tool — its green answer sent the user to re-fetch data that was
    already stored.

    Only a genuine non-blank STRING ``contract_key`` is authoritative. NaN (what
    pandas puts in the column for legacy rows in a MIXED frame), None, empty and
    whitespace all fall back to the derived token+expiry identity.
    """
    from app.instruments import contract_identity_key

    if isinstance(contract_key, str) and contract_key.strip():
        return contract_key.strip()
    return contract_identity_key(instrument_key, expiry_date)


def build_candles_by_key(option_candles: Optional[pd.DataFrame]) -> Dict[str, pd.DataFrame]:
    """Group candles by immutable token+expiry contract identity.

    This is the SINGLE definition of the grouping that ``simulate_paired_option_trades``
    consumes; the optimizer calls it ONCE per re-rank and passes the result into
    every per-candidate sim (which would otherwise re-group the identical frame
    ~150x). Output is byte-identical to the inlined groupby it replaced: ts cast
    to int, sorted by (instrument_key, ts), canonical-keyed, concatenated +
    ts-sorted on key collision. Returns {} for an empty/None frame."""
    from app.instruments import canonical_instrument_key, contract_identity_key
    candles = option_candles.copy() if option_candles is not None else pd.DataFrame()
    if candles.empty:
        return {}
    candles["ts"] = candles["ts"].astype(int)
    # stable sort: deterministic order on duplicate ts (default quicksort was non-deterministic on ties)
    expiries = candles["expiry_date"] if "expiry_date" in candles.columns else [None] * len(candles)
    explicit = candles["contract_key"] if "contract_key" in candles.columns else [None] * len(candles)
    # `contract_key` arrived in v0.56.1 and only ~2.3% of options_1m docs carry
    # it, so a loaded frame routinely MIXES both shapes. pandas then materialises
    # the column and the absent entries become NaN — and `bool(float("nan"))` is
    # True, so a bare `if ck` accepted it and keyed those rows as the literal
    # string "nan". Every legacy candle collapsed into one bogus bucket and its
    # real identity disappeared: a Confluence backtest paired 10 of 253 signals
    # while all 243 misses had candles sitting in the warehouse, reported as
    # `no_candles_for_strike` (i.e. it looked like a DATA gap, sending the user
    # to re-fetch what was already there).
    #
    # Only a genuine non-blank STRING is an identity. Nothing else — NaN, None,
    # empty, whitespace — may substitute for the derived one.
    candles["_contract_key"] = [
        candle_contract_identity(ik, expiry, ck)
        for ik, expiry, ck in zip(candles["instrument_key"], expiries, explicit)
    ]
    candles = candles.sort_values(["_contract_key", "ts"], kind="mergesort").reset_index(drop=True)
    grouped: Dict[str, List[pd.DataFrame]] = {}
    for k, g in candles.groupby("_contract_key", sort=False):
        grouped.setdefault(str(k), []).append(g.drop(columns=["_contract_key"]))
    result = {
        # stable sort: deterministic order on duplicate ts (default quicksort was non-deterministic on ties)
        key: (frames[0] if len(frames) == 1 else pd.concat(frames).sort_values("ts", kind="mergesort"))
        for key, frames in grouped.items()
    }
    # Compatibility for old/fixture rows with no expiry metadata and for a
    # single contract split across plain + dated key forms.  Add a token alias
    # only when that token maps to at most ONE dated identity.  Reused tokens
    # spanning multiple expiries deliberately get no canonical alias, so they
    # can never be cross-paired.
    by_token: Dict[str, List[str]] = {}
    for identity in result:
        by_token.setdefault(canonical_instrument_key(identity), []).append(identity)
    for token, identities in by_token.items():
        dated = {identity for identity in identities if identity != token}
        if len(dated) <= 1:
            frames = [result[identity] for identity in identities]
            result[token] = (
                frames[0] if len(frames) == 1
                else pd.concat(frames).sort_values("ts", kind="mergesort")
            )
        elif token in result:
            # An undated legacy slice is ambiguous beside multiple dated
            # identities. Do not expose it through the research lookup.
            result.pop(token, None)
    return result


def simulate_paired_option_trades(
    *,
    spot_trades: Iterable[Dict[str, Any]],
    contracts: Iterable[Dict[str, Any]],
    option_candles: pd.DataFrame,
    underlying: str,
    moneyness: str = "otm1",
    lots: int = 1,
    entry_max_age_sec: int = 120,
    exit_max_age_sec: int = 180,
    expiry_by_trade: Optional[Dict[int, str]] = None,
    fixed_expiry_date: Optional[str] = None,
    slippage_config: Optional[Dict[str, Any]] = None,
    exit_mode: str = "spot_exit",
    option_target_pts: Optional[float] = None,
    option_stop_pts: Optional[float] = None,
    option_target_pct: Optional[float] = None,
    option_stop_pct: Optional[float] = None,
    cost_config: Optional[Dict[str, Any]] = None,
    sizing_config: Optional[Dict[str, Any]] = None,
    exit_controls: Optional[Dict[str, Any]] = None,
    daily_caps: Optional[Dict[str, Any]] = None,  # wired in the next task (daily governor)
    candles_by_key: Optional[Dict[str, pd.DataFrame]] = None,
    contracts_by_expiry: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Map each spot signal trade to a long CE/PE option premium trade.

    Execution friction (via app.live_friction.fill_premium): EITHER the
    %-of-premium bid-ask spread (when the cost model configures one) OR per-side
    point slippage (app.slippage) — never both, since both model the same bid-ask
    cost. Pass slippage_config={...} to tune the point model (used only when no
    spread is configured); pass {"atm_pts": 0} etc. to disable a bucket.

    Exit modes:
      - "spot_exit" (default): the option is sold when the spot trade exits
        (target/stop/time on the INDEX). The option just mirrors the spot trade.
      - "option_levels": the option is exited on its OWN premium target/stop
        (points or percent), scanning option candles forward from entry. If
        neither level triggers, the spot exit acts as a backstop. This models a
        pure option buyer who manages the position on premium, not on the index.
    """
    exit_mode = str(exit_mode or "spot_exit").lower()
    use_option_levels = exit_mode == "option_levels" and (
        (option_target_pts and option_target_pts > 0)
        or (option_stop_pts and option_stop_pts > 0)
        or (option_target_pct and option_target_pct > 0)
        or (option_stop_pct and option_stop_pct > 0)
    )
    contract_list = list(contracts or [])
    spot_trade_list = list(spot_trades or [])
    slippage_cfg = SlippageConfig.from_dict(slippage_config)
    cost_cfg = CostConfig.from_dict(cost_config)
    sizing_cfg = SizingConfig.from_dict(sizing_config)
    exit_cfg = ExitControlsConfig.from_dict(exit_controls)
    caps_cfg = DailyCapsConfig.from_dict(daily_caps)
    session_ledger: Dict[str, Dict[str, float]] = {}
    from app.instruments import canonical_instrument_key, contract_identity_key
    # Pre-group candles by instrument_key ONCE. The pairing loop below looks up
    # the candles for a contract on every trade; scanning the full frame per
    # trade is O(trades x candles) and becomes the bottleneck when the optimizer
    # re-ranks many candidates. A dict of per-key frames makes each lookup O(1).
    # Keys are CANONICALIZED (2-part broker form): the same contract can be
    # selected via a plain-keyed (current-sync) or dated-keyed (expired-sync)
    # metadata doc, and candles must pair either way (root cause #3, 2026-06-12).
    #
    # When the caller already grouped the SAME candle frame (optimizer re-rank
    # sims the same candles_df across ~150 candidates), it passes candles_by_key
    # so we skip the redundant re-group. Default None => build it here (today's
    # behaviour, byte-identical). The two paths share build_candles_by_key.
    if candles_by_key is None:
        candles_by_key = build_candles_by_key(option_candles)
    # Same treatment for the CONTRACT side. The per-trade eligible-contract filter
    # below rebuilt `[c for c in contract_list if ...]` for every trade, which is
    # O(trades x contracts) — the single largest cost in the optimizer's option
    # re-rank (measured: 3.03s per candidate at 15,208 contracts x 2,112 trades,
    # vs ~0.00s indexed). Buckets are built by append over the caller's order, so
    # each one is byte-identical to the list the comprehension produced. The
    # optimizer passes a shared index so ~75 per-candidate sims don't each rebuild
    # the identical mapping; None => build it here (unchanged behaviour).
    if contracts_by_expiry is None:
        contracts_by_expiry = {}
        for _c in contract_list:
            contracts_by_expiry.setdefault(str(_c.get("expiry_date", "")), []).append(_c)

    coverage = _coverage()
    coverage["spot_trade_count"] = len(spot_trade_list)
    paired_trades: List[Dict[str, Any]] = []
    entry_max_age_ms = max(0, int(entry_max_age_sec or 0)) * 1000
    exit_max_age_ms = max(0, int(exit_max_age_sec or 0)) * 1000
    lot_count = max(1, int(lots or 1))
    # Sorted expiry universe for DTE classification (metadata-driven).
    _all_expiries_sorted = sorted({
        str(c.get("expiry_date")) for c in contract_list if c.get("expiry_date")
    })

    # Whether the contract universe carries expiry metadata at all. When it does
    # not (e.g. single-expiry test fixtures), we keep the permissive behavior.
    _contracts_have_expiry = any(c.get("expiry_date") for c in contract_list)

    for idx, spot_trade in enumerate(spot_trade_list):
        direction = str(spot_trade.get("direction", "")).upper()
        resolved_expiry = fixed_expiry_date or (expiry_by_trade or {}).get(idx)
        # Build eligible contracts. If an expiry is resolved, filter to it. If no
        # expiry is resolved AND the universe has expiry metadata, do NOT fall
        # back to all contracts — that silently selects the OLDEST expiry and
        # pairs to long-dead contracts (the bug behind near-zero pairing). Only
        # when contracts carry no expiry metadata do we allow the full set.
        if resolved_expiry:
            eligible_contracts = contracts_by_expiry.get(str(resolved_expiry), [])
        elif _contracts_have_expiry:
            eligible_contracts = []
        else:
            eligible_contracts = list(contract_list)
        selected = select_contract_for_signal(
            contracts=eligible_contracts,
            underlying=underlying,
            spot_price=float(spot_trade.get("entry_price", 0.0)),
            direction=direction,
            moneyness=moneyness,
        ) if eligible_contracts else None
        base = {
            "index_trade_id": idx,
            "direction": direction,
            "signal_entry_ts": spot_trade.get("entry_ts"),
            "signal_exit_ts": spot_trade.get("exit_ts"),
            "signal_entry_datetime": spot_trade.get("entry_datetime", ""),
            "signal_exit_datetime": spot_trade.get("exit_datetime", ""),
            "index_entry_price": spot_trade.get("entry_price"),
            "index_exit_price": spot_trade.get("exit_price"),
            "moneyness": moneyness,
            "resolved_expiry_date": resolved_expiry,
        }
        # Market-context snapshot: regime + time-of-day (from the spot signal)
        # and DTE (from expiry metadata). VIX is joined later by the caller when
        # available. This lets us analyze where the strategy actually has edge.
        entry_date_iso = _ist_session_date(spot_trade.get("entry_ts"))
        trade_dte = compute_dte(entry_date_iso, _all_expiries_sorted) if entry_date_iso else None
        base["context"] = build_trade_context(
            regime=spot_trade.get("regime"),
            ist_time=spot_trade.get("ist_time"),
            ts_ms=spot_trade.get("entry_ts"),
            dte=trade_dte,
            vix=spot_trade.get("vix"),
        )
        sess = entry_date_iso if caps_cfg.active else None
        if sess is not None:
            led = session_ledger.setdefault(sess, {"cum": 0.0, "min": 0.0, "max": 0.0, "admitted": 0})
            decision = daily_governor_decision(
                realized_cum_min=led["min"], realized_cum_max=led["max"],
                entry_count=int(led["admitted"]), cfg=caps_cfg)   # ALREADY-admitted (pre-this-trade)
            if decision["halt"]:
                coverage["skipped_by_cap"] += 1
                # contract not resolved at this point -> no _contract_fields (governor gates the ENTRY)
                paired_trades.append({**base, "status": SKIPPED_STATUS, "skip_reason": decision["reason"]})
                continue

        if selected and entry_date_iso and entry_date_iso >= CAS_REVISED_ISO and not selected.get("expiry_date"):
            # Undated legacy fixtures cannot establish a revised trading cutoff.
            selected = None
        if not selected:
            coverage["missing_contract"] += 1
            miss = ("no_expiry_resolved (no upcoming expiry on/after the trade date in contract metadata)"
                    if not resolved_expiry
                    else "no_contract_for_strike (no contract at the resolved ATM/moneyness strike for this expiry)")
            paired_trades.append({**base, "status": "MISSING_CONTRACT", "miss_reason": miss})
            continue

        instrument_key = selected["instrument_key"]
        if candles_by_key:
            identity = contract_identity_key(instrument_key, selected.get("expiry_date"))
            rows = candles_by_key.get(identity)
            if rows is None:
                rows = candles_by_key.get(canonical_instrument_key(instrument_key), pd.DataFrame())
        else:
            rows = pd.DataFrame()
        # The spot bar's *end* is the decision. An age-tolerant lookup of a
        # pre-close premium cannot make a closed contract executable again.
        expiry = selected.get("expiry_date")
        entry_ts = int(spot_trade.get("entry_ts", 0))
        entry_closed = index_contract_closed(entry_ts + 60_000, expiry)
        entry = None if entry_closed else _candle_at_or_before(rows, entry_ts, entry_max_age_ms)
        if not entry:
            coverage["missing_entry_candle"] += 1
            # Distinguish "contract has zero candles in the loaded set" from
            # "candles exist but none near the entry minute" so the UI can guide
            # the user (fetch the strike vs. widen the entry age window).
            if entry_closed:
                miss_reason = "contract_closed_at_entry (the index option had stopped trading by the decision)"
            elif rows.empty:
                miss_reason = "no_candles_for_strike (this strike/expiry was never fetched into options_1m)"
            else:
                miss_reason = "no_candle_near_entry (candles exist for the strike but none within the entry age window)"
            paired_trades.append({
                **base, **_contract_fields(selected),
                "status": "MISSING_ENTRY_CANDLE",
                "miss_reason": miss_reason,
            })
            continue
        exit_ts = int(spot_trade.get("exit_ts") or spot_trade.get("entry_ts") or 0)
        exit_closed = index_contract_closed(exit_ts + 60_000, expiry)
        exit_candle = None if exit_closed else _candle_at_or_before(rows, exit_ts, exit_max_age_ms)
        backstop_ts = int(exit_candle["ts"]) if exit_candle else None
        if exit_closed and use_option_levels:
            # A resting stop or target may have triggered in the last minute.
            # Its absence gives us no permission to invent a sale at the close.
            day = min(_ist_session_date(exit_ts) or expiry, expiry)
            backstop_ts = last_index_bar_ts(day, expiry)

        raw_entry_price = float(entry["close"])
        # Apply entry friction first so option target/stop levels are measured
        # against the actual (filled) price, matching how a real buyer manages.
        # fill_premium (app.live_friction) is the SHARED fill model: EITHER the
        # half %-of-premium spread OR point slippage (never both). The live paper
        # path books entry/exit fills through the exact same function, so sim and
        # live can never disagree about the fill price (see tests/test_live_friction.py).
        entry_fill = fill_premium(
            raw_premium=raw_entry_price, side="BUY",
            moneyness=moneyness, ts_ms=int(entry["ts"]),
            expiry_iso=str(selected.get("expiry_date") or "") or None,
            slippage_cfg=slippage_cfg, cost_cfg=cost_cfg,
        )
        entry_spread_pts = entry_fill["spread_pts"]
        entry_price = entry_fill["price"]

        # Determine the exit. In spot_exit mode the option is sold at the spot
        # trade's exit candle. In option_levels mode we scan option candles
        # forward from entry for the first premium target/stop hit, with the
        # spot exit as a backstop.
        option_exit_reason = "SPOT_EXIT"
        option_levels = {"target_level": None, "stop_level": None}
        if use_option_levels and backstop_ts is not None:
            option_levels = _resolve_option_levels(
                entry_price,
                target_pts=option_target_pts,
                stop_pts=option_stop_pts,
                target_pct=option_target_pct,
                stop_pct=option_stop_pct,
            )
            walk = _walk_option_exit(
                rows,
                entry_ts=entry_ts if exit_closed else int(entry["ts"]),
                backstop_ts=backstop_ts,
                entry_price=entry_price,
                target_level=option_levels["target_level"],
                stop_level=option_levels["stop_level"],
                exit_cfg=exit_cfg,
            )
            raw_exit_price = float(walk["exit_price"])
            exit_candle_ts = int(walk["exit_ts"])
            option_exit_reason = walk["exit_reason"]
        elif exit_candle:
            raw_exit_price = float(exit_candle["close"])
            exit_candle_ts = int(exit_candle["ts"])

        if not exit_candle and option_exit_reason in ("SPOT_EXIT", "OPTION_SIGNAL_EXIT"):
            coverage["missing_exit_candle"] += 1
            paired_trades.append({
                **base, **_contract_fields(selected),
                "status": "MISSING_EXIT_CANDLE",
                "miss_reason": (
                    "contract_closed_at_exit (no executable exit before cutoff, no settlement assumed)"
                    if exit_closed else
                    "no_candle_near_exit (candles exist for the strike but none within the exit age window)"
                ),
            })
            continue

        # Apply exit slippage. Selling exit receives LESS than mid. Same shared
        # fill model as the entry (and the live close path).
        exit_fill = fill_premium(
            raw_premium=raw_exit_price, side="SELL",
            moneyness=moneyness, ts_ms=exit_candle_ts,
            expiry_iso=str(selected.get("expiry_date") or "") or None,
            slippage_cfg=slippage_cfg, cost_cfg=cost_cfg,
        )
        exit_spread_pts = exit_fill["spread_pts"]
        exit_price = exit_fill["price"]
        pnl_pts = round(exit_price - entry_price, 3)
        lot_size = int(selected.get("lot_size") or 1)
        # Position sizing. lot SIZE comes from the contract; the lot COUNT is
        # either the user's fixed lots or sized from premium-at-risk. The option
        # stop level (when present) drives the per-unit risk estimate.
        sizing = size_position(
            entry_premium=entry_price,
            lot_size=lot_size,
            stop_level=option_levels.get("stop_level"),
            cfg=sizing_cfg,
        )
        sized_lots = int(sizing["lots"]) if sizing_cfg.enabled else lot_count
        quantity = lot_size * sized_lots
        gross_pnl_value = round(pnl_pts * quantity, 2)
        # Statutory + brokerage charges (rupees) for the round trip. Zero when
        # the cost model is disabled, preserving legacy gross behavior.
        charges = round_trip_charges(
            entry_premium=entry_price,
            exit_premium=exit_price,
            quantity=quantity,
            cfg=cost_cfg,
            exit_ts=exit_candle_ts,
        ) if cost_cfg.enabled else None
        total_charges = float(charges["total_charges"]) if charges else 0.0
        pnl_value = round(gross_pnl_value - total_charges, 2)
        if sess is not None:
            led = session_ledger[sess]
            led["admitted"] += 1
            led["cum"] += float(pnl_value)
            led["min"] = min(led["min"], led["cum"])
            led["max"] = max(led["max"], led["cum"])
        mfe_mae = _option_mfe_mae(rows, int(entry["ts"]), exit_candle_ts, entry_price)
        coverage["paired_trade_count"] += 1
        paired_trades.append({
            **base,
            **_contract_fields(selected),
            "status": "PAIRED",
            "atm_at_entry": selected.get("atm"),
            "option_entry_ts": int(entry["ts"]),
            "option_entry_decision_ts": int(spot_trade.get("entry_ts", 0)) + 60_000,
            "option_exit_ts": exit_candle_ts,
            "option_exit_decision_ts": (exit_candle_ts if exit_closed else exit_ts) + 60_000,
            "raw_entry_option_price": round(raw_entry_price, 3),
            "raw_exit_option_price": round(raw_exit_price, 3),
            "entry_option_price": round(entry_price, 3),
            "exit_option_price": round(exit_price, 3),
            "option_exit_reason": option_exit_reason,
            "option_target_level": round(option_levels["target_level"], 3) if option_levels["target_level"] is not None else None,
            "option_stop_level": round(option_levels["stop_level"], 3) if option_levels["stop_level"] is not None else None,
            "entry_slippage_pts": entry_fill["slippage_pts"],
            "exit_slippage_pts": exit_fill["slippage_pts"],
            "slippage_bucket": entry_fill["bucket"],
            "expiry_tail_applied": bool(entry_fill["tail"] or exit_fill["tail"]),
            "lot_size": lot_size,
            "lots": sized_lots,
            "quantity": quantity,
            "sizing_mode": sizing.get("sizing_mode"),
            "risk_per_unit": sizing.get("risk_per_unit"),
            "risk_amount": sizing.get("risk_amount"),
            "risk_exceeded": sizing.get("risk_exceeded"),
            "entry_spread_pts": round(entry_spread_pts, 4),
            "exit_spread_pts": round(exit_spread_pts, 4),
            "gross_option_pnl_value": gross_pnl_value,
            "charges": charges,
            "total_charges": round(total_charges, 2),
            "option_pnl_pts": pnl_pts,
            "option_pnl_value": pnl_value,
            **mfe_mae,
        })

    return {
        "enabled": True,
        "underlying": underlying.upper(),
        "moneyness": moneyness,
        "exit_mode": exit_mode,
        "option_exit_config": {
            "target_pts": option_target_pts,
            "stop_pts": option_stop_pts,
            "target_pct": option_target_pct,
            "stop_pct": option_stop_pct,
            "applied": bool(use_option_levels),
        },
        "slippage_config": slippage_cfg.to_dict(),
        "cost_config": cost_cfg.to_dict(),
        "sizing_config": sizing_cfg.to_dict(),
        "coverage": coverage,
        "metrics": _compute_metrics(paired_trades),
        "equity_curve": build_option_equity_curve(paired_trades),
        "portfolio": build_rupee_equity_curve(paired_trades, capital=sizing_cfg.capital),
        "context_breakdown": build_context_breakdown(paired_trades),
        "trades": paired_trades,
    }


def _contract_fields(contract: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "instrument_key": contract.get("instrument_key"),
        "trading_symbol": contract.get("trading_symbol", ""),
        "underlying": contract.get("underlying", ""),
        "expiry_date": contract.get("expiry_date", ""),
        "strike": contract.get("strike"),
        "side": contract.get("side"),
    }
