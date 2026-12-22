# NIFTY optimized chart preset · 18 December 2026

**Decision.** ATR Sigma Router led the five comparable saved configurations,
but lost under higher costs and in the separate December check. It is an
optional research entry. No live preference, saved preset or execution
configuration was changed.

Open [Charts](http://localhost:3000/charts) → NIFTY → 1m or 5m → Research
overlays & forecast → Strategy research → **ATR Sigma Router · NIFTY**.
Use **Backtest and later check** for evidence and **Ledger** for prior signals.
The 5m view shows the same closed one-minute decisions. The chart reports
index points. The option amounts here come from a separate simulation.

## Why the name says 342%

Confirmed: [reconciliation](verify_chart.py) matched the preset parameters in
both stored runs. Recomputing the cumulative equity and drawdown from gross
option amounts less charges gives these figures for five lots per entry on
₹2,00,000 starting capital with a modeled 1% spread.

| Stored run | Window end | Trades | Net | Return | Max drawdown |
|---|---|---:|---:|---:|---:|
| 4cef93ad | 26 Aug 2026 | 349 | ₹6,84,602.06 | 342.30% | 35.41% |
| 1333e0ac, carrying the 342% label | 28 Aug 2026 | 352 | ₹6,66,405.61 | 333.20% | 35.41% |

Both began trading on 3 November 2025. The later December rerun used ten
lots and cannot be compared directly. The display uses the matching August
window and states the size. No future return is implied.

## Selection rule fixed before the later comparison

1. Compare distinct NIFTY presets saved by 30 August with the same scope as
   the requested one. Use only index candles, ATM options, no expiry filter,
   spot exits and the 09:25–14:45 IST window. Merge identical effective
   parameters. Keep the stored periods and score, cooldown and regime gates.
2. Use September–November 2026 for selection. Reserve 1–17 December for a
   separate check. These are retrospective and overlap other research.
3. Use one dated lot. Lock the nearest ATM on the signal close. Use the
   following one-minute open after each entry and exit decision. Require a
   traded signal candle, exact contracts and sufficient reported volume.
   Apply 0.50% adverse pricing per side and the chart's dated fees. Stress at
   1% each way and separately delay both prices another minute. Report misses.
4. Require at least 30 selection trades and at least 95% coverage. Rank by
   the lowest net across base, doubled cost, one-minute delay and base without
   the best day. A negative worst case disqualifies any claim of resilience.
   Keep the requested ATR example available for research regardless of rank.
   No training, tuning or order placement during the review.

## Review assignments

- Sol, locate the chart list, evaluate the difference between adding a preset
  and a usable chart strategy, and identify affected paths. Accepted after
  tracing the catalog through the chart ledger and replay.
- Terra, implement the expandable entry and test opt-in selection. Accepted
  after checking the displayed costs, name, dates and persistent checkbox
  behavior during a chart refresh. The primary review simplified rendering.
- Primary reviewer, reconcile the named returns against the saved trades,
  select the candidate, implement the research entry, compare the actual
  chart decisions to backtests, then check the deployed chart and tests.

## Results

Confirmed: [comparison script](compare_chart.py), [results](chart-comparison.json)
and [individual attempts](chart-comparison.csv) agree on priced net and the
best-day sensitivity. The two ATR presets had identical effective parameters.
The filters exclude option flow inputs, option-level exits, expiry-specific
rules and configurations saved after the cutoff. The comparison uses the ATR
run's common minimum score of 60 and TREND, TREND_EXPANDING or MIXED regime
gate. Each rule also retains its plugin thresholds and indicator periods.

| Preset | Sep–Nov priced / attempted | Net | Lowest tested net | Dec 1–17 net |
|---|---:|---:|---:|---:|
| ATR Sigma Router | 127 / 127 | ₹6,360.14 | −₹7,298.05 | −₹5,564.52 |
| Fibonacci Pullback, 404% label | 162 / 162 | −₹25,711.99 | −₹38,812.92 | ₹21,340.89 |
| Explosive Reversal | 118 / 118 | −₹29,280.49 | −₹40,650.83 | −₹24,958.96 |
| Fibonacci Pullback, 154% label | 142 / 142 | −₹47,151.68 | −₹60,034.32 | ₹10,366.14 |
| VWAP Mean Reversion | 114 / 115 | −₹63,332.52 | −₹71,903.25 | ₹19,439.93 |

The ATR result falls to −₹7,298.05 after removing the best day, −₹5,158.98
with double the spread and ₹4,129.82 with an extra minute of latency. Its
December result covers 19 of 21 attempts. Both misses were on 14 December.
The ranking uses September–November only. No configuration stayed positive
across all checks. No new optimization was needed to identify a research
candidate. Changes in market conditions, missing quotes and candle-based
execution limit any interpretation of the returns.

## Chart behavior and validation

The [pinned profile](../../backend/app/chart_atr_sigma.py) uses volatility
expansion on Monday, Wednesday and Thursday, 09:25–14:44 bar starts, one
active setup and a 33-bar cooldown from entry. The saved simulator checks
the stop and target, then closes at the 14:45 bar close. Of the original
349 trades, 138 lasted longer than the plugin's advisory 83 minutes.
The chart therefore uses the observed backtest deadline. The ledger retains
its existing gap-aware exits and marks ambiguous candles separately. Missing
session prefixes block further decisions. The profile has a distinct ID
so future edits to a saved preset cannot relabel these records.

Confirmed: all 148 later entries matched by timestamp and direction across
74 sessions with the chart's 400-bar prior history. An independent decimal
calculation checked base, stress and delayed prices on 146 complete attempts.
Local 1m and 5m playback returned the same 17 December 09:25 put decision
after its bar closed. All 100 focused backend tests and 288 frontend tests
passed. The frontend and backend report build `147c49fa5c4c`.

Reproduce with the project environment and original local data. The comparison
reads stored presets and replaces just the comparison files. The verifier
reads those files and Mongo without updates.

```powershell
.venv/Scripts/python.exe -B docs/signal-lab/compare_chart.py
.venv/Scripts/python.exe -B docs/signal-lab/verify_chart.py
```
