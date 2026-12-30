"""Config-driven premium-trigger backtest and shared dated option loader.

Backtest Lab and Optimizer also call _load_window directly.
"""
from __future__ import annotations

import logging

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import get_db
from app.instruments import canonical_instrument_key
from app.premium_momentum import lock_reference_strike, normalize_hhmm
from app.premium_momentum_backtest import _sides_for, expiry_for_session, preload_scope
from app.premium_trigger_config import config_from_dict
from app.premium_trigger_dispatch import dispatch_backtest
from app.runtime import OPTION_CANDLE_LOAD_CAP
from app.warehouse import load_candles_df

api = APIRouter()
log = logging.getLogger(__name__)


def _json_safe(obj: Any) -> Any:
    """Recursively convert numpy scalars to native Python for JSON serialization.
    The pure sim walks numpy-backed premium series, so trade `entry_ts`/`exit_ts`
    come back as numpy.int64 — fine for host asserts, but FastAPI cannot encode
    them. This route is the JSON boundary, so it normalizes here."""
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, np.generic):
        return obj.item()
    return obj


def _empty_result(params: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "trades": [],
        "coverage": {"sessions_total": 0, "sessions_traded": 0, "sessions_excluded": 0,
                     "sessions_no_signal": 0, "exclude_reasons": {}},
        "summary": {"lot_size": 1, "lots": 1, "costs_enabled": False,
                    "gross_pnl_pts": 0.0, "net_pnl_pts": 0.0,
                    "net_pnl_rupees": 0.0, "charges_rupees": 0.0},
        "params": dict(params),
    }


async def _load_window(instrument: str, start_ts: int, end_ts: int, *,
                       ref_time: str, moneynesses: List[str],
                       sides: List[str],
                       lazy_enabled: bool = False) -> Optional[Tuple[pd.DataFrame, pd.DataFrame, List[Dict[str, Any]]]]:
    """Shared loader: (spot_df, option_candles, contracts) for the window, or None
    when there are no spot candles. Pre-locks the UNION of (session x side x
    moneyness) strikes so every config a sweep evaluates finds its candles.
    When lazy_enabled, widens the preload to the full warehouse moneyness band
    AND BOTH SIDES via the pure preload_scope helper -- the reversal leg is
    opposite-side with a fresh strike locked from spot at an unknown future
    bar; widening moneyness alone would leave a single-side run with zero
    opposite-side candles and 100% lazy_excluded_no_data (review finding C1)."""
    moneynesses, sides = preload_scope(moneynesses, sides, lazy_enabled)
    ref_time = normalize_hhmm(ref_time) or "09:31"   # review C1: unpadded fail-open
    db = get_db()
    spot_df = await load_candles_df(instrument, start_ts, end_ts)
    if spot_df.empty:
        return None
    _dt = pd.to_datetime(spot_df["ts"], unit="ms", utc=True).dt.tz_convert("Asia/Kolkata")
    spot_df["session_date"] = _dt.dt.strftime("%Y-%m-%d")
    spot_df["ist_time"] = _dt.dt.strftime("%H:%M")

    first_session = str(spot_df["session_date"].min())
    last_session = str(spot_df["session_date"].max())
    expiry_ceiling = (pd.Timestamp(last_session) + pd.Timedelta(days=14)).strftime("%Y-%m-%d")
    contracts = await db.option_contracts.find(
        {"underlying": instrument,
         "expiry_date": {"$gte": first_session, "$lte": expiry_ceiling}},
        {"_id": 0},
    ).sort([("expiry_date", 1), ("strike", 1), ("side", 1)]).to_list(length=None)
    expiries = sorted({str(c.get("expiry_date")) for c in contracts if c.get("expiry_date")})
    if not expiries:
        return spot_df, pd.DataFrame(), []

    locked_keys: set[str] = set()
    for session, sdf in spot_df.groupby("session_date"):
        ref_rows = sdf[sdf["ist_time"] >= ref_time].sort_values("ts")
        if ref_rows.empty:
            continue
        sess_expiry = expiry_for_session(str(session), expiries)
        if sess_expiry is None:
            continue
        sess_contracts = [c for c in contracts if str(c.get("expiry_date")) == sess_expiry]
        spot_at_ref = float(ref_rows.iloc[0]["close"])
        for side in sides:
            for m in moneynesses:
                locked = lock_reference_strike(contracts=sess_contracts, underlying=instrument,
                                               spot_at_ref=spot_at_ref, side=side, moneyness=m)
                if locked:
                    locked_keys.add(str(locked["instrument_key"]))

    option_rows: List[Dict[str, Any]] = []
    if locked_keys:
        canon_keys = sorted({canonical_instrument_key(k) for k in locked_keys})
        option_rows = await db.options_1m.find(
            {"instrument_key": {"$in": canon_keys},
             "ts": {"$gte": int(start_ts), "$lte": int(end_ts)}},
            {"_id": 0},
        ).sort("ts", 1).to_list(length=OPTION_CANDLE_LOAD_CAP)
    # The sort is oldest-first, so a capped load drops the NEWEST candles and the
    # most recent sessions silently lose their premium series. The ordinary paired
    # path already detects and reports this; the premium path stamped
    # `candles_capped: False` as a literal, so the UI's cap warning (keyed on that
    # flag) could never fire here. Signalled via DataFrame.attrs rather than a
    # wider return tuple shared with Backtest Lab and Optimizer.
    _capped = len(option_rows) >= OPTION_CANDLE_LOAD_CAP
    if _capped:
        log.warning(
            "premium window load hit the %d-row cap (%d strike keys); oldest-first "
            "sort means the NEWEST candles were dropped and recent sessions will "
            "not price", OPTION_CANDLE_LOAD_CAP, len(locked_keys))
    _odf = pd.DataFrame(option_rows)
    _odf.attrs["candles_capped"] = _capped
    return spot_df, _odf, contracts


class PremiumTriggerBacktestReq(BaseModel):
    """Request body for the config-driven backtest route.

    `premium_trigger`: the declarative config block. Same schema whether it's
                       coming from the deployment record, the Optimizer, the AI
                       authoring wizard, or the frontend builder.
    """
    instrument: str
    start_ts: int
    end_ts: int
    premium_trigger: Dict[str, Any] = Field(default_factory=dict)


@api.post("/premium-trigger/backtest")
async def premium_trigger_backtest(req: PremiumTriggerBacktestReq) -> Dict[str, Any]:
    """Run the same premium simulator used by Backtest Lab."""
    instrument = req.instrument.upper()
    try:
        cfg = config_from_dict(req.premium_trigger)
    except Exception as exc:
        # Pydantic ValidationError -> user-friendly 400 (any typo in a field
        # name or an out-of-range value must surface here, not at sim time).
        raise HTTPException(400, f"invalid premium_trigger config: {exc}") from exc

    params_for_load = cfg.to_backtest_params()
    loaded = await _load_window(
        instrument, req.start_ts, req.end_ts,
        ref_time=str(params_for_load.get("reference_time") or "09:31"),
        moneynesses=[str(params_for_load.get("moneyness") or "itm1")],
        sides=_sides_for(params_for_load.get("side")),
    )
    if loaded is None:
        # Same shape as _empty_result, augmented with the config for
        # traceability (so the caller doesn't lose their input on empty runs).
        empty = _empty_result(params_for_load)
        empty["premium_trigger_config"] = cfg.model_dump(mode="json")
        empty["dispatch"] = "premium_trigger_config"
        return empty
    spot_df, option_candles, contracts = loaded
    return _json_safe(dispatch_backtest(
        cfg=cfg, spot_df=spot_df, option_candles=option_candles,
        contracts=contracts, instrument=instrument,
    ))
