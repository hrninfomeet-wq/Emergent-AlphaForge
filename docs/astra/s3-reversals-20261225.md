# ASTRA S3 reversal study · 25 December 2026

**Decision after the backtest.** Reject both replacements for live S3. Failed breakouts lost ₹12,644.84 and wick sweeps lost ₹8,704.50 net. Both lost before friction across the two indices combined. Keep the classifier frozen and stop tuning these definitions on this history. Revisit only with a distinct hypothesis and independent evidence. The original protocol follows unchanged.

## Checkpoint 1 · rules fixed before scoring

**Question.** Can either of two price rejections replace S3 for expiry-day option buying? Keep the existing master and all live behavior unchanged. Use the classifier at `84e11bde`, Git blob `22c74d150ee40a5a3745bb39f78a895e785188e9`. Do not modify it or use activity labels to choose winners.

**Data and scope.** The local expiry list and the previous S3 premium compression ledger agree on all 218 expiry dates, 109 for each index. The ledger SHA-256 is `c81818652a44629f44c5b438cbeb64360c0eadb5c3994f103e6fd3a913e28430`. Use existing warehouse data and the same dated supplements. No extra historical feed. These dates have already been studied. The 1 September 2026 split is a diagnostic, not a blind holdout.

1. Scan every session from 11:00 to 13:30 IST inclusive at five-minute boundaries, independently of prior S3 outcomes. At minute m use the 15 closed index minutes ending at m. The first ten define the high and low. Use only information available by m plus ten seconds. Treat missing, ambiguous or late inputs as gaps. The historical close-time proxy and recorded receipt verification must be reported separately.
2. **Failed breakout.** Use exactly v1 `FAILED_BREAK`. At least one of the final five closes is outside on one side only, and the last close returns inside, including equality. Fade the direction of that break. Do not turn a two-sided close break into a reversal.
3. **Wick sweep.** Require v1 `INSIDE_RANGE` with all five opening prices inside the reference as well. Only one boundary can be strictly pierced by a high or low in those five minutes. Touching is insufficient. Fade the excursion. This is a candle proxy for a liquidity sweep. No inference about resting orders or actual stops.
4. An upper excursion selects a PE and a lower excursion a CE. Hold the exact same-expiry ATM pair chosen at the m−15 close from the dated ladder, lower tie. Require 15 complete positive-volume traded minutes for each leg, using existing S3 validations. The selected option must finish above its last five-minute open and volume-weighted typical price, and the opposite must close lower than at minute ten. Retain S3's 80% structural floor rounded up to the tick. Do not require straddle compression or expansion.
5. First confirmed candle setup per arm per index-expiry. That opportunity is consumed even if either book or the exit path is absent. Compare both arms independently. Never sum their P&Ls. Audit both fresh decision books using the original checks. Price a separate candle simulation with the same ASTRA one-lot S3 exits, next complete minute open, one adverse tick per side, dated charges and ten-minute cap. Report unpriced paths. Stress two ticks per side and a separate one-minute entry delay on matched paths.
6. Compare both indices and the earlier and later periods against doing nothing and S3 premium compression, the like-for-like midday predecessor. Keep the original afternoon S3 reclaim distinct. Include setup counts, drawdown, quarterly results, best-month removal, October 2026 exclusion, complete-input comparison, paired whole-week resampling on shared usable sessions and an independent directional check on all underlying patterns irrespective of premium. A no-setup session earns zero only when coverage is sufficient. Do not count unavailable paths as zero.
7. Freeze a single definition per arm. No parameter sweep, post-result threshold, preferred month, direction or index. Require a positive result after costs across both indices and periods, resistance to friction and concentration, and evidence of improvement over both comparators before considering further validation. Allow for testing two ideas by reporting simultaneous conservative intervals for the four main comparisons. No historical test alone qualifies a rule for live confirmation.

## Checkpoint 2 · implementation and controls

The protocol was committed in `f5018c20` before scoring. [Pattern and option checks](../../backend/app/option_engine/strategies/s3_reversals.py) landed in `6cec03f2`. [Replay and comparison](../../backend/scripts/astra_s3_reversals.py) landed in `fdbf4310`. Both strategies are research only. No change to the classifier, routing, Charts, broker access or scheduled S4 and S5 work.

- Scanned 6,758 five-minute decision windows across 218 regular expiry sessions from 28 November 2024 through 24 December 2026. Each index contributed 109 sessions. Both patterns can occur on an expiry, in different windows. A confirmed setup consumes its own strategy's slot. Missing earlier bars remain flagged.
- Replayed the previous midday compression strategy from the same local inputs. Its session ledger and summary matched the prior artifacts byte for byte. Its 134 simulations totalled −₹16,390.19. The [original afternoon volume-reset trigger](live-study-20261224.md) produced no signals in its earlier test. It is a separate strategy. Cash earns zero in the comparison.
- Assumptions for the simulation include an opening ladder of dated contracts, a ₹0.05 tick, closed candles available at their end time, first entry at the next whole minute after the ten-second decision grace period, and the existing one-lot stop, trail, exit and fee code. There was no substitution for missing candles. The gross column restores the two adverse ticks and fees on those same paths. The two-tick scenario keeps exit times fixed.

## Checkpoint 3 · option results

Confirmed by the replay and a separate calculation from the dated contracts. Each row is an independent simulation. All 292 selected setups had a price path. Zero real fills are inferred. Drawdown is the largest drop in cumulative closed-trade P&L from its previous peak, starting at zero.

| Rule | Index | Wins / priced | Gross | Net after costs | Two ticks per side | Max drawdown |
|---|---|---:|---:|---:|---:|---:|
| Failed breakout | NIFTY | 27 / 75 | −₹2,300.50 | −₹6,817.01 | −₹7,330.16 | ₹9,637.33 |
| Failed breakout | SENSEX | 24 / 83 | −₹1,276.00 | −₹5,827.83 | −₹5,992.73 | ₹7,049.69 |
| Failed breakout | Both | 51 / 158 | −₹3,576.50 | −₹12,644.84 | −₹13,322.89 | ₹14,646.65 |
| Wick sweep | NIFTY | 26 / 62 | ₹3,485.25 | −₹246.58 | −₹670.36 | ₹5,223.26 |
| Wick sweep | SENSEX | 23 / 72 | −₹4,509.00 | −₹8,457.92 | −₹8,601.87 | ₹11,706.46 |
| Wick sweep | Both | 49 / 134 | −₹1,023.75 | −₹8,704.50 | −₹9,272.23 | ₹14,440.55 |

**What went wrong.** Across both indices, the simulated exits were already losing before costs. Failed breakouts then incurred ₹678.50 in tick costs and ₹8,389.84 in charges. Sweeps incurred ₹568.00 and ₹7,112.75 respectively. For NIFTY sweeps alone, ₹3,485.25 gross less ₹424.00 in tick costs and ₹3,307.83 in charges left a ₹246.58 loss. Earlier NIFTY sweeps gained ₹357.20 across 47 trades. The later 15 lost ₹603.78. Restricting deployment to this index based on the sample would introduce selection bias.

### Did the underlying reverse?

The directional check uses the signed index change from the open of minute m+1 to the open of m+11, irrespective of the option confirmation or exit. Positive means the index moved in the proposed reversal direction. Five-minute starts can overlap for ten-minute returns. The right pair of columns counts only the first price pattern on each expiry to reduce repetition.

| Rule | Positive / all | Mean, bp | Positive / first | First mean, bp |
|---|---:|---:|---:|---:|
| Failed breakout | 551 / 1176 | -0.760 | 100 / 217 | -0.837 |
| Wick sweep | 481 / 946 | -0.036 | 118 / 218 | 0.595 |

The first wick sweep had a small positive mean. The average across all sweeps was close to zero. Neither measure establishes a profitable option trade. A one-sided wick is only a proxy for a sweep. These candles cannot identify resting liquidity or stop orders.

### Compare the same expiry dates

Earlier incomplete option windows occurred 207 times over 49 failed-breakout sessions and 222 times over 50 wick-sweep sessions. Four and one of these sessions respectively had a later setup. Excluding each rule's own gap sessions left 154 failed breakouts at −₹13,418.43 and 133 sweeps at −₹8,660.61. No missing opportunity is imputed as a zero return.

The table below takes the intersection across **all three** strategies. Each cell shows net P&L and the trade count. A fully observed expiry with no signal contributes zero. The cash benchmark is ₹0 for every row.

| Index | Common expiries | Failed breakout | Wick sweep | Compression |
|---|---:|---:|---:|---:|
| NIFTY | 78 | −₹6,859.97 (73) | −₹202.69 (61) | −₹6,774.44 (59) |
| SENSEX | 88 | −₹6,181.55 (78) | −₹8,617.73 (71) | −₹3,624.53 (71) |
| Both | 166 | −₹13,041.52 (151) | −₹8,820.42 (132) | −₹10,398.97 (130) |

The wick strategy lost ₹1,578.55 less than compression on the same 166 dates. It also underperformed compression on SENSEX. Neither rule beat cash.

For each candidate separately the usable comparison against compression can include an extra session where the other candidate had missing data. Resample whole ISO weeks of paired outcomes 10,000 times with seed 20261225. Each interval below is the 0.625th to 99.375th percentile of the difference in mean rupees per expiry, a Bonferroni adjustment for four comparisons. Both indices in each week stay together. These are descriptive intervals given prior use of the sample, potential dependence across weeks and missing history.

| Rule | Sessions / weeks | Rule net | Compression net | vs cash per expiry | vs compression per expiry |
|---|---:|---:|---:|---:|---:|
| Failed breakout | 166 / 91 | −₹13,041.52 | −₹10,398.97 | −₹176.69 to ₹27.63 | −₹248.61 to ₹208.99 |
| Wick sweep | 167 / 92 | −₹8,820.42 | −₹12,871.54 | −₹162.90 to ₹65.41 | −₹216.60 to ₹259.34 |

All four intervals include zero. The data do not establish superiority over either control. Rejection here means the rules did not pass the promotion criteria. It does not prove reversals always lose.

### Time and cost checks

These are the full candle simulations, with the earlier and later split followed by calendar quarters. October exclusion addresses the concentration seen in [previous S3 research](s3-adaptation-20261224.md). The first and last quarters are partial, and earlier coverage was sparse. These dates were previously examined.

| Period | Expiries scanned | Failed breakout net (trades) | Wick sweep net (trades) |
|---|---:|---:|---:|
| Before Sep 2026 | 184 | −₹9,860.50 (125) | −₹4,267.46 (102) |
| Sep–Dec 2026 | 34 | −₹2,784.34 (33) | −₹4,437.04 (32) |
| 2024-Q4 | 10 | −₹208.02 (1) | No trades |
| 2025-Q1 | 26 | −₹49.26 (5) | ₹1,715.16 (1) |
| 2025-Q2 | 26 | ₹1,209.09 (15) | ₹2,127.68 (8) |
| 2025-Q3 | 27 | −₹936.01 (23) | −₹3,807.66 (22) |
| 2025-Q4 | 26 | −₹2,466.28 (23) | −₹1,883.64 (17) |
| 2026-Q1 | 26 | −₹4,640.03 (19) | ₹354.45 (20) |
| 2026-Q2 | 26 | −₹827.26 (24) | −₹2,798.58 (20) |
| 2026-Q3 | 26 | −₹2,361.24 (24) | ₹1,520.27 (23) |
| 2026-Q4 | 25 | −₹2,365.83 (24) | −₹5,932.18 (23) |

Keep the original setup when delaying entry by another minute. One delayed entry per rule had an invalid stop. Compare only the remaining matched trades. No variant was adopted.

| Rule | Without best trade | Without best month | Without Oct 2026 | Later without Oct | Matched trades | Normal timing | Delayed |
|---|---:|---:|---:|---:|---:|---:|---:|
| Failed breakout | −₹15,056.70 | −₹15,964.08 (2025-06) | −₹11,531.37 | −₹1,670.87 | 157 | −₹12,023.50 | −₹15,673.80 |
| Wick sweep | −₹10,865.14 | −₹12,356.18 (2026-03) | −₹7,386.37 | −₹3,118.91 | 133 | −₹8,263.55 | −₹5,644.94 |

## Checkpoint 4 · evidence and verification

- Only one failed breakout and three sweeps passed the original archived two-leg decision book check. Of the 158 failed breakouts, 2 had matching timed index candles including the anchor, 2 differed and 154 lacked complete clocks. For the 134 sweeps the counts were 2, 1 and 131. Rechecking the three different index versions preserved the pattern family and side.
- On the four book-qualified setups, a separate read of the selected contract at each minute plus ten seconds from simulated entry through exit found complete qualifying quotes for the two NIFTY cases only. Both had differences in archived index candles. The two SENSEX cases matched the index candles but lacked exit quotes. These quotes are a coverage check at a different instant from the simulated opens.
- No selected pair had 30 timely last-retrieval timestamps on the warehouse fallback. Historical prices may have been refreshed later. This is a limit on reconstructing the original evidence, so it cannot establish a live outage. There is no verified execution track record here.
- Recomputed each net from the CSV as (sale price − entry price) × dated lot size − charges. An independent implementation agreed on all selections and the ordered day, symbol, decision minute, contract, net and two-tick net hashes below. Index totals, quarters and split periods each reconciled. A second replay with additional clock checks preserved every original decision and price.
- 84 focused tests passed, including invalid clocks, prior gaps, unavailable first entries, matched controls and whole-week pairing. The full ASTRA suite passed 1,418 tests with seven warnings using an isolated disposable MongoDB. The frozen classifier still matches the Git blob recorded at checkpoint 1.

| Ordered price path SHA-256 | Digest |
|---|---|
| Failed breakout | `b520fec5a2d9928895c647cc0ee92a117e29be1b1e512e770aae1a01fdfcc16b` |
| Wick sweep | `b6f251d4c0fcaa973a9b7464d1b26c8b30ac4a52ecc6c28b39a6e904921d97ea` |

### Reproduction and retention

Use the backend Python environment with `backend` on `PYTHONPATH` and the local read-only research inputs. Choose a fresh output directory. The runner validates the predecessor ledger hash and expiry list. It checkpoints every 20 sessions. The final `study` directory contains `summary.json`, `days.json` and `setups.csv`. Price and P&L fields use paise, strike uses rupees and minute fields count from midnight IST.

```powershell
$root = "$env:LOCALAPPDATA/AlphaForge"
python -B -m scripts.astra_s3_reversals "$root/astra-history-20261224" "$root/astra-forward-20261224/compression/days.json" "$root/astra-forward-20261225/study"
```

All nine output and log files were registered for expiry on 19 February 2027. Each hash matched the retention registry. Reproduction depends on retained inputs. This study adds no new raw market history. Preserve the aggregate decision here after local artifacts expire.
