"""Closed-minute evaluation for pinned index research configurations."""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.exit_engine import intrabar_exit
from app.indicator_groups import GROUPS
from app.session_spec import session_spec
from app.strategies.base import StrategyBase, validate_signal


@dataclass(frozen=True)
class ChartPreset:
    symbol: str
    id: str
    name: str
    plugin: StrategyBase
    params: dict
    profile: dict
    note: str


REGIMES = frozenset(("TREND", "TREND_EXPANDING", "MIXED"))
START, END = 9 * 60 + 25, 14 * 60 + 45


def _tuned_frame(frame, params):
    # VWAP and the session clock are independent of the parameter set. Only
    # recompute the tuned inputs used by the pinned plugins and regime gate.
    work = frame[["ts", "high", "low", "close", "open", "dt", "ist_time", "session_date",
                  "in_cas_window", "gap_before", "vwap"]].copy()
    for group in GROUPS:
        if group.name in {"ema", "atr", "adx", "chop", "atr_avg", "regime"}:
            for key, series in group.compute(work, params).items():
                work[key] = series
    return work


def evaluate(preset, frame, from_time=0):
    """Replay entries in order. Suppress a broken prefix until its holes are repaired."""
    params = preset.params
    result = dict(signals=[], _evaluated=set(), status="waiting",
                  reason="Waiting for prior candles and a complete opening.")
    if frame.empty:
        return result
    work = _tuned_frame(frame, params)
    for day, group in work.groupby("session_date", sort=False):
        if group.ts.iloc[-1] < from_time * 1000:
            continue
        spec = session_spec(day)
        if spec.open_min != 555 or spec.expected_candles != 375:
            result.update(status="unavailable", reason=f"Requires a regular {preset.symbol} session.")
            continue
        first = int(group.index[0])
        midnight = int(group.dt.iloc[0].normalize().timestamp())
        if first < 100 or work.gap_before.iloc[first-100:first].any():
            result.update(status="waiting", reason="Waiting for 100 prior minutes to warm up ATR.")
            continue
        result.update(status="ready", reason=None)
        active = None
        last_entry = -params["cooldown_bars"]
        for offset, row in enumerate(group.to_dict("records")):
            stamp = int(row["ts"] // 1000)
            minute = spec.open_min + offset
            if minute >= END:
                break
            if row["ts"] != (midnight + minute * 60) * 1000:
                result.update(status="waiting", reason=f"Waiting for complete 1-minute {preset.symbol} candles from 09:15.")
                break
            if minute < START:
                continue
            if not all(math.isfinite(row[k]) for k in ("atr", "atr_avg", "adx", "chop", "vwap")):
                result.update(status="waiting", reason="Waiting for complete ATR and regime inputs.")
                break
            if stamp >= from_time:
                result["_evaluated"].add(stamp)
            if active is not None:
                price, _ = intrabar_exit(high=row["high"], low=row["low"], stop=active["stop"],
                                         target=active["target"], is_long=active["direction"] == "CE")
                if price is None:
                    continue
                active = None
            if offset - last_entry < params["cooldown_bars"] or row["regime"] not in REGIMES:
                continue
            i = first + offset
            # Both reviewed plugins read at most the signal row. Fibonacci
            # takes the preceding swing range from this positional prefix.
            ctx = {"history_df": work.iloc[:i+1], "i": i, "instrument": preset.symbol, "session_date": day}
            sig = validate_signal(preset.plugin.evaluate(row, work.iloc[i-1], params, ctx))
            if sig.direction not in ("CE", "PE") or sig.blockers or sig.score < max(60, params["signal_threshold"]):
                continue
            entry = float(row["close"])
            sign = 1 if sig.direction == "CE" else -1
            # The source spot engine uses the 14:45 candle as its time exit,
            # measured from the close of the signal bar.
            active = dict(id=f"{preset.id}-{stamp}", time=stamp, price=entry, entry=entry,
                          direction=sig.direction, text=preset.name, stop=entry-sign*sig.spot_stop_pts,
                          target=entry+sign*sig.spot_target_pts, time_stop_minutes=END-minute,
                          reasons=[*sig.reasons, f"{row['regime']} · score {sig.score}"])
            last_entry = offset
            if stamp >= from_time:
                result["signals"].append(active)
    return result
