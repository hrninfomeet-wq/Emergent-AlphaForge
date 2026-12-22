# Signal Lab decision record · 18 December 2026

**Keep the new signals in Research.** No opening strategy qualified for an expiry
preference. The most striking pattern in saved NIFTY runs reversed in a later
replay. Broker settings, active strategy choices and paper journals are unchanged.

Open [Signal Lab](http://localhost:3000/signal-lab) for the date review, expiry
comparison and cash swing study. [Protocol](protocol.md) records the decision
criteria. All rupee figures below are simulations. Neither candle prices nor
sampled quotes demonstrate a fill.

The [NIFTY ATR Sigma](optimized-chart.md) and [SENSEX Fibonacci and DTE](optimized-sensex.md)
comparisons are separate research entries on [Charts](http://localhost:3000/charts).

## Existing strategies and engine

Confirmed: the [registry](registry.csv) and [saved-run audit](saved_runs.py) cover
20 strategies and 134 stored runs. 127 had paired options, 123 of those enabled
costs, and 102 of those had positive stored net. The audit reconciled the count
and sum of paired trades to each costed run. The [group table](saved_groups.csv)
breaks the results out by strategy, underlying and trading days to the **traded**
expiry, then separately by recorded regime. Each column reporting positive runs
counts runs within that group. The last column additionally requires 30 distinct
entry dates within the run and positive net after removing its best date.

- The 60,310 rows represented 31,042 distinct entries by strategy, index,
  timestamp, expiry, strike and side. An independent database grouping found the
  same 29,268 repeated rows. Different exits, sizes and filters can reuse the same
  entry. Regime labels can also differ for a shared entry. Do not sum the axes or
  interpret counts as independent bets, a win probability or a portfolio.
- Eight costed spot-strategy runs predate the [30 July candle identity fix](../BACKTEST_INTEGRITY_AUDIT.md).
  Retain them for provenance only. Costs, sample periods and lots vary. Existing
  filters named in saved forms may overstate what the simulator covers. In
  particular, [the spot filter](../../backend/app/backtest.py) checks score and
  allowed regimes. It does not enforce every live pre-trade control.
- Two strategies trigger on option premiums, `premium_momentum` and
  `algotest_option_buy_nifty`. The other 18 use spot decisions, including
  `atm_premium_flow_scalp`. There were no stored runs for `gap_fade` or
  `opening_range_breakout`. The simple fade control below differs from the
  existing RSI-based Gap Fade. Missing evidence is insufficient reason to delete
  a plug-in or invalidate its saved configurations.
- [Chart pullback](../chart-terminal/premium-pullback.md), [flow studies](../chart-terminal/flow-history-dec16.md)
  and the [prospective journals](../chart-terminal/premium-forward.md) have
  different entry clocks and evidence. Preserve them separately. The market
  condition check here uses completed prices and cross-index agreement. No
  language model or fitted selector gets to override the evidence.

### A tempting DTE 2 result failed the later check

Confirmed: all 26 costed NIFTY Confluence runs with DTE 2 trades appeared
positive on that subset. Their 2,593 rows represented 1,264 entries. Their last
exit was 7 September. The [follow-up](confluence.py) used the earliest saved
settings on 8 September–17 December 2026 in the current engine. No parameter
search. One lot, exact candles, 28% option target, 18% stop and the stored
0.7% spread setting. The final column changes the execution and exit model to
the delayed ten-minute study below. It tests entry quality separately.

| DTE | Entry dates | Closed / missing | Native net | Double spread | Ten-minute net |
|---|---:|---:|---:|---:|---:|
| 0 | 15 | 39 / 0 | ₹2,088.34 | ₹1,516.53 | −₹6,752.40 |
| 1 | 14 | 28 / 1 | −₹10,541.46 | −₹11,255.34 | ₹8,443.75 |
| 2 | 14 | 31 / 0 | −₹19,538.92 | −₹20,706.85 | −₹17,314.37 |
| 3+ | 26 | 51 / 0 | −₹12,064.23 | −₹26,064.01 | −₹3,395.52 |

The [trade ledger](confluence.csv) shows 21 stops, eight targets and two signal
exits on DTE 2. The native engine prices the signal candle close and can simulate
touches of exit levels. Delay and fill quality matter. This checks a single
configuration on later dates already used by other research. It cannot prove
that every version loses. The one unpriced DTE 1 entry stays unresolved.

## Opening gap comparison

Confirmed: [the ledger](trades.csv) covers attempts across 511 regular sessions
per index from 25 November 2024 to 17 December 2026. The [daily reference](reference.csv)
contains native Upstox daily closes checked against the project calendar. The
09:15 open must be at least 0.30% from the prior trading day's close. After the
09:19 bar closes, buy a call above the first three minutes' high or a put below
their low only when the other index moved the same way from its own open.
The comparison includes following or fading the gap without confirmation and
the existing Opening Shock first breakout after its 30-minute range.

Lock ATM and the nearest expiry. Require a traded signal minute. Allow one
complete minute of latency, then buy at the next open and exit ten minutes
later. For the gap entries that means 09:21 and 09:31 IST. Use one dated lot,
0.40% adverse pricing each way, outward tick rounding and modeled fees. The
stress case doubles adverse pricing. Opening Shock uses its own signal time and
the same ten-minute exit for comparison. These results do not measure its usual
exits. No intratrade stop is assumed in the fixed-horizon study.

| June–17 December 2026 | Closed / missing | Net | 0.80% each way |
|---|---:|---:|---:|
| Confirmed break | 30 / 0 | ₹1,189.34 | −₹1,018.26 |
| Follow gap | 122 / 1 | −₹3,985.24 | −₹12,177.20 |
| Fade gap | 123 / 0 | ₹1,159.70 | −₹6,923.83 |
| Opening Shock | 199 / 2 | −₹44,335.36 | −₹56,082.92 |

Confirmed: the [independent Decimal check](verify_gap.py) rebuilt all 81
confirmed trades and their prices. Development lost ₹9,168.53 on 33 closes,
validation lost ₹12,284.98 on 18, and the final period had 11 wins in 30.
Across the three periods the loss was ₹20,264.17. In the final period, gap
rejections contributed ₹3,370.29 and continuations lost ₹2,180.95. Removing
23 November alone turns the final net into −₹9,949.91. The extra minute of delay
gives ₹9,190.67. The five-session block resampling interval for final net spans
−₹22,927.82 to ₹28,747.39. The two indices are correlated. Summaries combine
observations to diagnose the rule, without modeling simultaneous capital needs.

| Confirmed break, final period | NIFTY closes | NIFTY net | SENSEX closes | SENSEX net |
|---|---:|---:|---:|---:|
| DTE 0 | 3 | ₹6,006.94 | 1 | −₹1,125.14 |
| DTE 1 | 4 | −₹919.56 | 2 | −₹1,604.88 |
| DTE 2 | 3 | −₹1,035.84 | 4 | ₹6,371.00 |
| DTE 3+ | 4 | −₹4,293.23 | 9 | −₹2,209.95 |

Both attractive cells contain 23 November. Zero of the 32 combinations of
entry rule, index and expiry bucket passed the [predefined tests](protocol.md).
[Full results](results.json) include missing outcomes, per-period drawdown,
validation, delayed entry, best-day dependence and 5,000 block resamples.
Reused history, small samples, gaps and model assumptions preclude any claim
about future profitability or probability of ruin.

## What changed in the app

- Fixed the opening range used by the regime router. A missing 09:15 bar
  used to reverse a test decision from a put to a call. Missing, shifted or
  invalid bars now withhold that range.
- Premium-native preflight, simulation, optimizer trials, reranking and survival
  checks honor the requested trading days to nearest expiry. The latter stages
  now use the configured costs. Only measured premium filters transfer from a
  backtest. Old runs must be rerun. In a 20-session November NIFTY momentum
  replay, the DTE subsets exactly reproduced the unfiltered entry times and net
  amounts. This is a consistency test.
- For dates after the archive, Signal Lab checks time-stamped inputs as of
  09:20:10 IST. It checks the recorded ask and bid for the actual contract
  and lot in the first five seconds of each observation window. Stale, late or
  missing samples stay unpriced. This view reads available records only.
  On 18 December both indices lacked complete opening minutes. The view
  withheld both observations. A later backfill cannot establish an earlier fill.
- Cash swing checks one selected NSE or BSE equity or a local daily CSV. It
  requires a close above the previous 20-session high, a rising 50-session
  average and volume at least 1.5 times the prior 20-session median. It replays
  one share without borrowing, enters next open and exits next open after a
  close below the preceding ten-session low. It checks up to 150 sessions
  through the previous trading day and assumes 0.25% friction each side.
  Open positions, fixed charges, dividends and price adjustments limit the
  result. Verify corporate actions. The browser check on NSE RELIANCE found
  zero closed trades and displayed Wait. One symbol cannot validate this rule.

## Verification and resumption

From the repository root with the local database available, run the following
in the project environment. The scripts read market data and update the local
research files. The opening replay also refreshes the packaged archive.
The saved inventory varies as local runs are added.

```powershell
.venv/Scripts/python.exe -B docs/signal-lab/saved_runs.py
.venv/Scripts/python.exe -B docs/signal-lab/confluence.py
.venv/Scripts/python.exe -B backend/scripts/research/opening_study.py
.venv/Scripts/python.exe -B docs/signal-lab/verify_gap.py
```

Confirmed: 132 targeted Python tests and 287 frontend tests passed. The full
Python suite had 7,481 passes and 21 failures. All 21 also failed on the clean
baseline at `b47e0c0`. The exported baseline had one additional Git metadata
failure. The targeted tests include the later Mongo timestamp correction.
Browser checks covered missing inputs, the 14 December SENSEX put example,
DTE switching, and NSE equity history.

Next evidence needed is prospective, time-stamped decisions and executable
quotes including failed attempts on fresh dates. Keep the rule fixed across
sessions. Review missingness, net after costs, drawdown and concentration
before considering any routing change. A missing morning cannot be repaired
as a prospective observation.
