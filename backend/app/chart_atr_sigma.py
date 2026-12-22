"""Reviewed NIFTY ATR Sigma chart profile. Index decisions only, no execution I/O."""
from __future__ import annotations

from app.chart_optimized import ChartPreset, REGIMES, evaluate as evaluate_preset
from app.strategies.plugins.atr_sigma_router import ATRSigmaRouter

# Freeze the saved parameters under a separate journal ID. A later optimizer
# run or edit to a user preset must not rewrite the meaning of old signals.
ID = "atr_sigma_router_nifty_202608"
NAME = "ATR Sigma Router · NIFTY"
PLUGIN = ATRSigmaRouter()
PARAMS = {
    "entry_family": 2, "band_atr_mult": 0.6740196747895448,
    "expansion_ratio": 0.9521659621345919, "stop_atr_mult": 4.971864874417024,
    "target_atr_mult": 5.158422996920802, "min_stop_bps": 23.760212324694656,
    "time_stop_minutes": 83, "weekday_mask": 13, "trend_filter": False, "edge_trigger": False,
    "signal_threshold": 54, "cooldown_bars": 33, "ema_fast": 20, "ema_slow": 45,
    "rsi_length": 23, "macd_fast": 13, "macd_slow": 45, "macd_signal": 6,
    "atr_length": 28, "adx_length": 18, "chop_length": 25, "swing_lookback": 10,
}
# Full report, costs and replay sources in docs/signal-lab/optimized-chart.md.
PROFILE = {
    "name": "atr_sigma_router · NIFTY · 342% · 3-11to26-8-26",
    "schedule": "Mon, Wed, Thu · 09:25–14:44 IST",
    "backtest": "3 Nov 2025 – 26 Aug 2026 · +342.30% on ₹2 lakh, 35.41% maximum drawdown. "
                "349 simulated ATM trades, five lots each, 1% spread plus charges.",
    "follow_up": "One lot after costs · Sep–Nov 2026 +₹6,360.14. Doubling the spread gave −₹5,158.98. "
                 "1–17 Dec 2026 −₹5,564.52 on 19 priced trades. Two entries lacked prices.",
    "caveat": "Charts show index levels, with one open signal and a 33-bar cooldown. "
              "The saved backtest exits at the stop, target or the close of the 14:45 bar.",
}


PRESET = ChartPreset("NIFTY", ID, NAME, PLUGIN, PARAMS, PROFILE,
                     "1m index signals · Later option replay lost with higher costs.")


def evaluate(frame, from_time=0):
    return evaluate_preset(PRESET, frame, from_time)
