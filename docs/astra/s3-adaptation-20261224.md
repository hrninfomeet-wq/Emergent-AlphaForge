# S3 premium compression · 24 December 2026

**Decision. Keep S3 in research.** Five October puts contributed ₹12,411.05. The other 24 recent setups lost ₹4,059.99. The rolling rule never admitted a setup when those five observations were removed from its history. No strategy, alert, order, scheduled task or running app was changed by this study.

## Checkpoint 1 · protocol before adaptive scoring

Decision to test. Can a rule known at the first setup improve the original results after costs, relative both to taking every setup and to standing aside? Keep the trade definition, pin, stop, ten-minute cap and execution assumptions from [the earlier run](continuity-20261224.md). Test two independent controls without combining them. Keep both outside the master and order paths.

The existing ledger contains 218 index-expiries and 134 first setups. Its SHA-256 is `c81818652a44629f44c5b438cbeb64360c0eadb5c3994f103e6fd3a913e28430`. The earlier and later results, the 1 September 2026 split and concentration in October are already known. These are historical diagnostics. There is no untouched holdout. Do not learn an October, put-only, index or calendar rule from this sample.

1. Reproduce the original signals, price paths and fees from the dated warehouse and check missing windows before attributing performance. Compare per-trade outcomes, fixed-horizon signed spot moves, the option path, compression conditions, market volatility, cost impact, outliers and calendar concentration. Use complete windows only. Treat no setup, missing data and failure of the live quote check separately.
2. **Market condition filter.** For the 30 minutes ending at the start of the 15-minute setup, take six successive five-minute spot changes. Admit the first setup only if the net change in the signal direction exceeds the square root of the sum of their squares. This single dimensionless test compares direction to the same day's local noise. No future price, prior trade outcome, date, symbol preference or fitted threshold. A missing bar or a flat history blocks admission.
3. **Rolling risk control.** Separately test whether the last 26 priced first setups, pooled across both indices strictly before the session date, have positive total return on premium after two ticks each way and removal of the best return. Use one quarter of approximate twice-weekly observations as a fixed history length. With less history stand aside. Continue observing skipped setups so the control can reactivate without a trade. Historical candle outcomes are a proxy, never live feedback.
4. For each rule skip the entire day if the first setup fails. No second chance, optimization, combination or post-result changes. Compare matching dates, costs doubled in ticks, an extra minute of delay on comparable priced paths, both indices, quarters and dependence on the best month. Resample calendar weeks together and report uncertainty in the change per original opportunity, counting skips as zero. Quote checks remain mandatory for any future live use.
5. A rule must remain positive across both periods and indices, survive removal of its best month and higher costs and improve over both baselines with meaningful evidence before pursuing it for confirmation. Even a historical pass requires new prospective observations. Keep existing scheduled S4 and S5 checks unchanged.

## Checkpoint 2 · what changed

The rerun reproduced the 218 session records and summary byte for byte. NIFTY and SENSEX contributed 109 expiries each, from 28 November 2024 through 24 December 2026. The 134 first setups were priced using the same one-lot candle simulation. Independent checks reconciled all entry and exit amounts, dated lots and net results. Only one setup had a qualifying archived pair of decision books. Simulated outcomes are not evidence of fills.

| Sample | Wins / setups | Net after costs | Mean index move in trade direction after 5 min | After 10 min | Average option move after 10 min |
|---|---:|---:|---:|---:|---:|
| Through August 2026 | 36 / 105 | −₹24,741.25 | −0.60 bp | −0.34 bp | −1.73% |
| September to 24 December | 14 / 29 | +₹8,351.06 | +2.55 bp | +2.36 bp | +5.93% |
| October puts only | 5 / 5 | +₹12,411.05 | +10.25 bp | +19.38 bp | +48.04% |
| Remaining recent setups | 9 / 24 | −₹4,059.99 | +0.95 bp | −1.18 bp | −2.84% |

These fixed-horizon moves compare the simulated entry minute's raw open with subsequent opens, even when the simulated stop exited earlier. A falling index helps puts. One basis point is 0.01%. The final two rows partition the recent sample. A persistent move after entry is a plausible explanation, but it cannot be known at entry. A larger initial impulse alone is unproven. The 15-minute directional move before the signal averaged 14.07 bp earlier and 15.20 bp later. Mean India VIX at the signal was 14.32 versus 14.50. Averages cannot exclude more subtle volatility effects.

**Where the money came from.** Let A be the purchased leg's raw option price change and B the opposite leg's change at the same strike, expiry and actual simulated exit minute. The common component is half the change of the straddle, (A+B)/2. The relative component is half the purchased leg's change against its opposite, (A−B)/2. Together they reconstruct A. Multiply by dated lot size, then deduct both adverse ticks and fees. All 134 pairs reconciled. Minute opens can be asynchronous. These components do not separately identify theta, volatility or causality.

| Sample | Common premium | Relative movement | Trading costs | Net |
|---|---:|---:|---:|---:|
| Earlier | −₹9,083.00 | −₹9,319.25 | ₹6,339.00 | −₹24,741.25 |
| Later | +₹3,512.75 | +₹6,673.00 | ₹1,834.69 | +₹8,351.06 |
| October puts | +₹4,577.75 | +₹8,175.00 | ₹341.70 | +₹12,411.05 |
| Remaining recent setups | −₹1,065.00 | −₹1,502.00 | ₹1,492.99 | −₹4,059.99 |

Earlier gross P&L was already −₹18,402.25. Average cost was ₹60.37 earlier versus ₹63.27 later. The stop rate fell from 41/105 to 7/29. Mean net return on each trade's entry premium moved from −4.15% to +5.09% but fell to −3.59% for the other 24 recent trades. The median recent trade lost ₹7.61. The result reflects outsized winners, not a consistently high win rate.

**Coverage.** The earlier sample had 518 missing option windows on 51 of 184 index-expiries. Three of those sessions produced a later setup. Omitting all 51 still leaves 102 setups on 133 adequately covered sessions and a loss of ₹21,222.60. No equivalent gap appeared on the 34 later index-expiries. Missing setups could change the unknown true result. Never count an unavailable window as an observed rejection.

## Checkpoint 3 · adaptive rules

The controls were frozen in `5bd6f23` before scoring. All first setups had the prior spot window. The rolling rule uses unrounded returns on premium including costs and the second entry tick. It observes skipped setups and updates only on subsequent dates. No future high, low or exit informs the same trade.

| Rule | Earlier net (trades) | Later net (trades) | Full net | Full at two ticks per side | NIFTY net | SENSEX net |
|---|---:|---:|---:|---:|---:|---:|
| Original | −₹24,741.25 (105) | +₹8,351.06 (29) | −₹16,390.19 | −₹16,943.35 | −₹6,774.44 | −₹9,615.75 |
| Prior direction | −₹10,280.43 (19) | +₹1,060.99 (10) | −₹9,219.44 | −₹9,339.90 | −₹8,375.45 | −₹843.99 |
| Rolling risk control | ₹0 (0) | +₹4,607.00 (16) | +₹4,607.00 | +₹4,543.57 | +₹4,718.52 | −₹111.52 |

- The directional test admitted only one of the five standout puts and lost in both indices over the full history. It did not solve the problem.
- The rolling rule selected 7 winners from 16 setups, all in 2026 Q4. Its first admission was 22 October. It closed on the 23 November opportunity and reopened on 26 November. On the 108 opportunities after warm-up, the original rule lost ₹676.58. Comparing with the full original loss overstates the improvement simply because the rule could not admit the first 26 trades.
- With a one-minute additional delay, comparable paired nets changed from −₹9,218.50 to −₹6,780.13 on 131 original trades, −₹8,327.66 to −₹2,594.54 on 28 trend trades, and +₹4,607.00 to +₹2,698.45 on 16 rolling trades. The other delayed paths were unavailable or invalid. Missing outcomes count as neither wins nor losses.
- Removing October P&L while freezing the decisions leaves the rolling rule at −₹1,209.26 on 13 trades. Removing October from the input history and **recomputing** the decisions leaves zero trades. Omitting only the five October puts also leaves zero. Omitting September instead still allows 15 rolling trades but loses ₹3,079.92. These are retrospective stress tests, not additional filters.
- The weekly resampling interval for the rolling improvement over taking every setup after warm-up was −₹158.41 to +₹239.52 per original opportunity. The recent baseline's mean net interval was −₹196.54 to +₹811.93 per setup. These are descriptive 2.5th and 97.5th percentiles over 10,000 whole-week resamples, using 65 and 17 calendar weeks respectively. The method preserves within-week pairing and assumes independent weeks with fixed decisions. Shared rolling history can create longer dependence. Neither range resolves the sign of the effect.

## Checkpoint 4 · disposition and reproduction

Keep the existing S3 route unchanged. The isolated research observer now consumes the first setup even when either decision book is missing so it cannot silently choose a later candidate. That source change is outside the installed build. The next useful evidence is a prospective comparison of the same first opportunity with timely paired books and a separately scored exit. Observe all eligible setups including vetoes. Keep these rules fixed and avoid an October-only, put-only or NIFTY-only rule chosen after seeing the outcomes.

Reproduction in the receipts worktree with the backend on PYTHONPATH and the approved local warehouse, while the original study files remain available.

```powershell
$base = "$env:LOCALAPPDATA/AlphaForge"
$history = "$base/astra-history-20261224"
$ledger = "$base/astra-forward-20261224/compression/days.json"
python -B -m scripts.astra_s3_adaptation $history $ledger
python -B -m pytest -p no:cacheprovider -q tests/test_astra_s3_adaptation.py tests/test_astra_s3_compression.py tests/test_astra_s3_morning.py tests/test_astra_history_s3_reclaim.py
```

The report includes monthly and quarterly scores, omitted-month replays and uncertainty. Monetary values in the script are in paise. The research observer change is `00b4ea2`, the controls are `2777b1a` and the paired attribution is `112f500`. The four focused test files passed 90 tests. No fresh historical feed, extra scheduled job or new long-term candle archive is required.
