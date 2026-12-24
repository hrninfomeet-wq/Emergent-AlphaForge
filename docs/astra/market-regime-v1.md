# ASTRA shared spot regime v1 · S3 compression

**Decision. Reject the S3 filter for live confirmation.** The classifier describes the last 15 minutes. The held, expanding break did not reliably predict the next ten. The source is ready for research. No installation, trading setting, live strategy selection or other scheduled study changed.

## Checkpoint 1 · protocol before classification or scoring

**Question.** Does the index hold a breakout while its local range expands? Can that distinction improve the first S3 premium-compression setup over taking all setups and over sitting out? This is a research comparison. Preserve all live choices, alerts, strategy windows and the separate five-minute breadth, pair and VIX policy.

**Data.** The existing 218 expiry sessions and 134 simulated first setups are already known, including the five October 2026 puts. The original days.json digest is `c81818652a44629f44c5b438cbeb64360c0eadb5c3994f103e6fd3a913e28430`. No earlier NIFTY or SENSEX option minutes were found in the local option table. No new provider downloads. The September 2026 boundary is a chronological diagnostic, not a blind holdout.

**One shared definition, frozen before scoring.** At the decision for minute m, use the last 15 complete one-minute index candles in three consecutive five-minute blocks. Require the right symbol and session, unique aligned buckets, valid final prices and receipt by both the decision and that minute's close plus ten seconds. A gap means unknown, never carry yesterday's or an older state. Market adaptation is through the moving reference, without outcome learning or symbol-specific constants.

- Activity is expanding if the latest high-low span is strictly larger than each previous block's span, contracting if smaller than each, otherwise balanced.
- Compare the last five closes with the extreme prices of the preceding ten bars. Closes outside on both sides mean a two-sided break. Two final closes beyond the same boundary mean a held break. A final outside close without that persistence is an initial break. A prior outside close followed by a return inside is a failed break. Otherwise the market is inside the range. Equality is inside. Wick-only excursions do not count as closed breaks.
- The only S3 test takes the first original setup if the break is held in its direction and activity is expanding. A veto consumes the session. No subsequent cherry-picking, switching sides, retuning, combining with the earlier filters or selecting a profitable state after seeing returns. A price pattern cannot replace the two qualifying decision books.
- Keep the original dated contracts, one-lot entries, stop logic, ten-minute cap, fees and adverse tick on each side. Reconcile all original paths before testing. Separately test two ticks each way and a one-minute extra delay on matched paths. Track misses, coverage, stops, quote evidence and drawdown. Preserve the earlier/later split and show both indices, chronological quarters, missing-window exclusions, no October, no five October puts, and best-month removal. Use paired weekly resampling on per-opportunity outcomes including zero for skips.
- As a separate check of the market description, use non-overlapping quarter-hour decisions from 11:00 through 13:30 IST on the same expiry sessions, regardless of S3. Report signed ten-minute index follow-through from the next full minute open after held expanding breaks. Never use these later prices at decision time or count them as option profits.
- Require positive results in each period and index, positive after stress and removal of concentrated gains, and evidence of improvement over both comparators before considering promotion. Unknown coverage, a thin sample or intervals crossing zero preclude a claim of reliable improvement. Historical success alone would still require prospective evidence. No automatic parameter fitting or live promotion.

## Checkpoint 2 · implementation and safeguards

Protocol `9a7a16df` preceded scoring. Implementation `785186eb` shares the timed candle checks and separates the market description from strategy decisions. Replay and auction guards are in `4251739a`.

- [Shared classifier](../../backend/app/option_engine/market_regime.py). `classify(session, bars, minute, clock)` produces an observation-only snapshot with symbol, session, version, timestamps, structure, direction of the break, range activity, block spans, reference high and low or an explicit unknown reason. It uses just the current index, without P&L, training data, option volume, Greeks, VIX or new subscriptions. Failure direction describes the original excursion and is not a reversal recommendation.
- [Master](../../backend/app/option_engine/master_router.py). The new description sits under `regime.market`. Existing priority still reads `regime.state`. Both views use the same timed spot window. No additional database read in the master. The original five-minute basket and option-pair flags in `policy.classify` still require their own evidence.
- [S3 premium compression](../../backend/app/option_engine/strategies/s3_compression.py). The research observer returns a reason for the S3 assessment. Set `require_regime=True` on a separate observation run to enforce it. Both modes consume the first setup before checking quotes. The observer still requires both decision books. Neither mode sends orders or changes the deployed S3 strategy.
- An edge-case test reproduced an auction minute inside nominal session hours on 27 October 2026. The classifier now excludes that auction. Missing, late, duplicate, wrong-index and malformed evidence cannot create an eligible regime. Additional bars after the cutoff did not change any of the 2,398 quarter-hour snapshots. Existing trend and opening fields matched the pre-change implementation on every snapshot.

## Checkpoint 3 · results

The original 218 expiry-session records and aggregate report matched byte for byte after replay. The study covers 109 NIFTY and 109 SENSEX expiries from 28 November 2024 to 24 December 2026. All 134 baseline first setups had a priced path and a historical spot window. The filter retained 81. It rejected 21 initial breaks, 30 breaks without range expansion and two two-sided breaks. Independent reconstruction from the setup CSV and raw candles selected the identical dates and net. The ordered accepted-date digest is `1e02f9aac05949cbc5a23e90526e67b643a518d7ded37ba3efe759d267bb8a31`.

| Sample | Baseline setups | Baseline net | Filtered wins / trades | Filtered net | Filtered net, two ticks per side |
|---|---:|---:|---:|---:|---:|
| All | 134 | −₹16,390.19 | 28 / 81 | −₹15,137.61 | −₹15,499.89 |
| NIFTY | 59 | −₹6,774.44 | 16 / 41 | −₹2,379.57 | −₹2,661.92 |
| SENSEX | 75 | −₹9,615.75 | 12 / 40 | −₹12,758.04 | −₹12,837.97 |
| Through August 2026 | 105 | −₹24,741.25 | 20 / 64 | −₹21,826.19 | −₹22,109.54 |
| September to 24 December | 29 | +₹8,351.06 | 8 / 17 | +₹6,688.58 | +₹6,609.65 |
| Recent excluding October | 21 | −₹3,354.51 | 4 / 12 | −₹638.92 | −₹694.35 |
| Recent excluding five October puts | 24 | −₹4,059.99 | 4 / 13 | −₹1,184.24 | −₹1,246.17 |
| No missing earlier option windows | 131 | −₹12,871.54 | 28 / 80 | −₹13,119.32 | −₹13,479.60 |

**Selection quality.** The total loss was ₹1,252.58 smaller, but 53 fewer trades were taken. Mean loss per trade rose from ₹122.31 to ₹186.88. Excluding 51 sessions with missing option windows removes three baseline trades and one accepted trade. The filter then loses ₹247.78 more than the matched baseline. Standing aside has zero simulated trading P&L. Drawdown on accumulated closed trades fell from ₹28,210.88 to ₹23,630.95. Position size was unchanged.

**Stress and concentration.** Only Q4 2025 and Q4 2026 were positive among eight active quarters. Removing October 2026, the best month, leaves a loss of ₹22,465.11 over the full period. Four of the five October puts survived the filter. An extra minute of entry delay on 79 matched filtered paths changed −₹8,857.70 to −₹6,383.21. Two delayed paths were unavailable or invalid. Stress never substitutes a missing book.

**Uncertainty.** A descriptive 95% interval for improvement per original opportunity spans −₹132.13 to +₹131.34 versus the unfiltered S3 rule and −₹289.06 to +₹56.42 versus sitting out. These are percentiles of 10,000 paired resamples of the 84 weeks with setups. Each skipped setup earns zero. Calendar weeks may remain correlated. Repeated research on the same sample also limits inference.

**Market behavior.** The 2,398 non-overlapping spot decisions included 1,195 inside ranges, 593 held breaks, 360 failed breaks, 235 initial breaks and 15 two-sided breaks. The activity or structure label changed on 1,901 of 2,180 successive quarter-hour comparisons within a session. This confirms responsiveness, not predictive accuracy. Of 318 expanding held breaks, 146 had favorable ten-minute follow-through. Mean signed index movement was −0.14 bp overall, −0.76 bp on NIFTY and +0.51 bp on SENSEX. This check uses the same sessions independent of setup selection. It does not establish an independent holdout.

**Availability.** The candle simulation assumes final historical data available at close. Only two of the 134 setups had 15 verifiable, timely index versions under the recorded-clock check. Neither passed. No admitted setup had a qualifying archived pair of option books. Missing historic receipt clocks cannot establish a live outage or a fill.

## Reproduce

The 71 focused tests passed. The full ASTRA suite passed 1,378 tests with seven warnings against a separate disposable MongoDB. The running application was not replaced.

With the receipts backend on PYTHONPATH and the original local studies still within their 56-day retention period, run the [read-only aggregate report](../../backend/scripts/astra_s3_regime.py).

```powershell
$a = "$env:LOCALAPPDATA/AlphaForge"
python -B -m scripts.astra_s3_regime "$a/astra-history-20261224" "$a/astra-forward-20261224/compression/days.json" --expect-sha256 c81818652a44629f44c5b438cbeb64360c0eadb5c3994f103e6fd3a913e28430
```

Keep v1 frozen. Use its labels for attribution only. Require a genuinely new prospective sample with received index versions, two decision books and a separate exit path before reconsidering any live use. Do not select a profitable month, side or index after seeing these rows.
