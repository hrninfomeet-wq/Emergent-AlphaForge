"""Pinned SENSEX chart entry. See docs/signal-lab/optimized-sensex.md."""
from app.chart_optimized import ChartPreset
from app.strategies.plugins.fibonacci_pullback import FibonacciPullback

ID = "fibonacci_pullback_sensex_202608"
PARAMS = {
    "swing_lookback": 60, "fib_entry_low": 0.4908930922103411, "fib_entry_high": 0.8814582755771191,
    "signal_threshold": 31, "cooldown_bars": 26, "spot_target_pts": 246.58059712194665,
    "spot_stop_pts": 55.86307265151167, "ema_fast": 13, "ema_slow": 40, "rsi_length": 8,
    "macd_fast": 8, "macd_slow": 56, "macd_signal": 15, "atr_length": 29, "adx_length": 8,
    "chop_length": 25,
}
PROFILE = {
    "name": "fibonacci_pullback · SENSEX · net_pnl_inr · 300%",
    "schedule": "Regular sessions · 09:25–14:44 IST",
    "backtest": "300% is the preset label. The 3 Nov 2025 – 28 Aug 2026 replay returned 214.89% "
                "on ₹2 lakh, with 37.54% maximum drawdown. 757 simulated ATM trades, "
                "five lots each, 1% spread plus charges.",
    "follow_up": "One lot after costs · 10 Sep–30 Nov 2026 +₹1,102.04 on 201 trades. "
                 "Doubling the spread gave −₹14,737.13. "
                 "1–18 Dec −₹1,270.21 on 55 priced trades. Four attempts lacked prices.",
    "caveat": "Chart signals use index levels, a 60-bar swing and a 26-bar cooldown. No expiry filter.",
    "expiry": [
        dict(dte=0, strategy="Fibonacci Pullback", trades=45, dates=12, net=12363.03,
             later_trades=9, later_dates=3, later_net=-5367.77),
        dict(dte=1, strategy="Opening-Range Regime Router", trades=40, dates=5, net=9717.32,
             later_trades=2, later_dates=1, later_net=249.04),
        dict(dte=2, strategy="Fibonacci Pullback", trades=47, dates=11, net=7086.32,
             later_trades=14, later_dates=3, later_net=4570.75),
    ],
}
PRESET = ChartPreset("SENSEX", ID, "Fibonacci Pullback · SENSEX", FibonacciPullback(), PARAMS, PROFILE,
                     "1m index signals · Ranked first of six. Lost in the December check.")
