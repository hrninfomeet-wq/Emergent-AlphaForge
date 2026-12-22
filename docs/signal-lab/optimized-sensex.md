# SENSEX Strategy Research · 19 December 2026

**Fibonacci Pullback ranked first among six comparable SENSEX presets. Keep
it in research.** Across all expiries, its priced trades lost ₹168.17 over the
two later periods combined. DTE 2 was its most promising result to check on
fresh dates. The December DTE 2 check covered only three sessions.

Open [Charts](http://localhost:3000/charts) → SENSEX → 1m or 5m → Research
overlays & forecast → Strategy research → **Fibonacci Pullback · SENSEX**.
Expand **Leaders by expiry** for the comparison or **Backtest and later check**
for the historical result. The ordinary Fibonacci Pullback entry still uses its
defaults. The optimized entry is optional. The comparison never changes the
selected strategy, sends orders or enables an expiry filter.

## Results by trading days to expiry

Confirmed: the [replay ledger](sensex-trades.csv) and [group totals](sensex-results.json)
match the independent [price and date checks](verify_sensex.py). Each figure
below is a simulated net amount in rupees for one ATM lot per trade. DTE 0
means the nearest contract expires that session. DTE 1 and 2 count trading
days to that expiry using the dated contract list and project calendar.

| DTE | Highest eligible preset | 10 Sep–30 Nov 2026 | Trades / dates | Double spread | 1–18 Dec 2026 | Trades / dates |
|---|---|---:|---:|---:|---:|---:|
| 0 | Fibonacci Pullback | ₹12,363.03 | 45 / 12 | ₹10,781.32 | −₹5,367.77 | 9 / 3 |
| 1 | Opening-Range Regime Router | ₹9,717.32 | 40 / 5 | ₹6,715.62 | ₹249.04 | 2 / 1 |
| 2 | Fibonacci Pullback | ₹7,086.32 | 47 / 11 | ₹2,931.41 | ₹4,570.75 | 14 / 3 |

DTE 0 turned negative in December. DTE 1 has only one later date. DTE 2
remained positive in December even with doubled spread at ₹3,235.75.
These are retrospective comparisons, with repeated trades on the same date.

**How the ranking works.** Apply the [NIFTY comparison rule](optimized-chart.md)
to each expiry group. Require 30 fully priced trades and at least 95% pricing
coverage. Rank by the lowest net across the base case, twice the spread, one
extra minute of delay and removal of the best day. Keep December separate.
Only Fibonacci qualified by sample size for DTE 0 and 2. Two strategies qualified
for DTE 1. This evidence is too thin for automatic strategy selection.

The highest raw September–November totals for DTE 0 and DTE 1 came from
smaller samples. Opening-Range Regime Router made ₹13,649.03 on 16 DTE 0 trades
over two dates. Explosive Reversal ATR made ₹14,217.43 on eight DTE 1 trades
over six dates. Their December results were −₹6,204.48 and −₹2,846.59 respectively.

## All expiries

The [comparison](compare_sensex.py) used the six SENSEX presets with index
entries, nearest ATM options and index exits saved through 8 September UTC.
The two premium-trigger configurations use a separate engine. Saved names
are labels. The comparison checked the actual settings and used all trading
days to expiry, including longer expiries. No tuning on the December block.

| Preset | Sep–Nov trades | Net | Lowest tested net | Dec priced / attempts | Dec net |
|---|---:|---:|---:|---:|---:|
| Fibonacci Pullback | 201 | ₹1,102.04 | −₹14,737.13 | 55 / 59 | −₹1,270.21 |
| ATR Sigma Router | 62 | −₹9,023.16 | −₹17,206.12 | 9 / 10 | −₹2,962.95 |
| VWAP Mean Reversion | 69 | −₹18,250.00 | −₹23,862.95 | 6 / 7 | −₹1,618.26 |
| SENSEX Explosive Reversal | 44 | −₹12,000.21 | −₹25,111.55 | 15 / 17 | −₹6,265.08 |
| Opening-Range Regime Router | 106 | −₹32,602.60 | −₹45,310.11 | 11 / 23 | −₹16,925.93 |
| Explosive Reversal ATR | 60 | −₹33,150.08 | −₹49,881.95 | 18 / 20 | −₹6,462.33 |

The [pinned profile](../../backend/app/chart_sensex_fibonacci.py) preserves the
60-bar swing, optimized levels and periods, one open setup, 26-bar cooldown,
09:25–14:44 entry bars and the 14:45 exit bar. The chart ledger records index
points. The separate option simulation locks the contract on the signal and
uses the following minute's open for entry and exit, outward tick rounding,
0.50% adverse pricing per side and the chart fee model. Reported volume cannot
guarantee a fill. All 22 missing prices out of 678 attempts occurred on
18 December, outside the DTE 0–2 groups. Missing trades are excluded from net.

The preset label says 300%. Recalculating local run
`bc9b7b53-19aa-4e1f-9abb-dc8ed0a9129b` from gross amounts less charges gave
₹4,29,780.64 on ₹2,00,000 starting capital, or 214.89%, with a 37.54% maximum
drawdown. This used five lots across 757 simulated trades from 3 November
2025 through 28 August 2026. The later one-lot checks use different prices
and sizing. No future return can be inferred from the label.

## Reproduction and checkpoints

1. Sol checked how the chart plugins consume prior bars. Both reversal
   plugins used a median over the entire supplied price window. The comparison
   uses their current-price fallback to keep future prices out of earlier
   decisions. The original trading plugins were left unchanged.
2. The primary reviewer reconciled saved configurations, simulated later
   entries and checked the selection rule against the ledger. A first pass
   included a ₹6,257.12 profit on the shortened 8 November session that the
   chart excludes. Repeating the study on regular sessions removed it.
   The rankings were unchanged.
3. The independent verifier checked trading days, prices, fees and totals,
   then matched 260 chart entries to the engine by minute and direction.
   NIFTY retained all 148 matches. The 103 focused backend tests and 288
   frontend tests passed. On local build `c543691e2674`, 1m and 5m replay
   agreed on the 17 December call and the 18 December put. This validates
   the decision path. Forward fills and profitability remain unverified.

From the project root with the original local data, the first command
regenerates the comparison files. The others read the database without
changing it. The next useful check is fresh forward evidence on DTE 2,
including missing and unfillable opportunities.

```powershell
.venv/Scripts/python.exe -B docs/signal-lab/compare_sensex.py
.venv/Scripts/python.exe -B docs/signal-lab/verify_sensex.py
.venv/Scripts/python.exe -B docs/signal-lab/verify_chart.py
```
