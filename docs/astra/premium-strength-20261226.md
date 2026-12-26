# ASTRA premium strength · 26 December 2026

**Keep premium strength observational.** Five of eight winners in the additional priced chain sample would have been rejected. The broader candle approximation also removed winners, and its estimated net effect reversed across indices. Nothing in this study suppresses or delays chart signals.

## Why only seven

The [original comparison](flow-retrospective-20261226.md) required a dated call and put before it checked either feature. Of 131 reconstructed setups, 72 failed that check. Both first-seen times were missing in 62, one was missing in two, six pairs were first seen late, and two had duplicate current and expired aliases. Another 52 passed that check but lacked qualifying chain receipts.

The [premium-only replay](../../tools/astra_premium_strength.py) checked the selected option independently, without requiring the opposite leg or the order book. It recovered **no additional recorded arrivals**. The following is a second breakdown of the same 131, by the limiting chain input.

| Chain evidence at decision | Prior pair failure | Prior chain gap | Previously measured | Total |
|---|---:|---:|---:|---:|
| Three matching snapshots with recorded receipts | 0 | 0 | 7 | 7 |
| Matching snapshots with request times only | 5 | 20 | 0 | 25 |
| No chain that day for the index | 61 | 24 | 0 | 85 |
| Chain only outside the decision window | 6 | 8 | 0 | 14 |
| Total | 72 | 52 | 7 | 131 |

The first archived chain for each index was on 27 August 2026. Of the 85 without a chain day, 60 setups predate that archive. The other 25 have no stored index chain on their date. Of the 14 partial days, 13 decisions preceded the first matching capture and one came after the last. The first explicit receipts in the archive for each index were on 26 November. A missing recording alone cannot establish why the recorder was unavailable.

**Upstox check.** The [expired candle endpoint](https://upstox.com/developer/api-documentation/get-expired-historical-candle-data/) provides OHLC, volume and open interest. The [option chain](https://upstox.com/developer/api-documentation/get-pc-option-chain/) and [Greeks](https://upstox.com/developer/api-documentation/option-greek/) requests have no historical observation-time parameter. None can recover the original local receipt time. Three read-only expired-contract queries matched all eight targeted minutes against stored OHLCV and OI. These covered NIFTY 17 November, SENSEX 17 September and the two unpriced NIFTY 7 September decisions. No broad download or warehouse update was needed.

The warehouse covered 130 windows. The existing Upstox archive supplied the remaining SENSEX 74900 CE window on 17 September. Dated identity checks included underlying, strike, side, expiry, token and lot. Both unpriced NIFTY 23800 PE references on 7 September contained OHLC fields off the original simulator's five-paise grid, confirmed by Upstox. Preserve the two exclusions. Never round into a simulated trade.

## Results

The live rule uses three same-expiry observations, 30–90 seconds apart. The last premium increase must exceed both 1% of the earlier premium and the index move multiplied by the **earlier signed delta**. A missed winner is a profitable simulated setup the rule would block. Changes below equal the negative sum of blocked net outcomes. Each row compares the same priced setups before and after the filter.

| Evidence | Priced | Losses avoided | Winners missed | Change in net |
|---|---:|---:|---:|---:|
| Recorded chain receipts | 7 | 4 of 5 | 0 of 2 | +₹7,229.39 |
| Additional chain captures, assumed one-second delay | 23 | 9 of 15 | 5 of 8 | −₹173.09 |
| Minute model, NIFTY | 44 | 8 of 30 | 2 of 14 | +₹4,317.70 |
| Minute model, SENSEX | 85 | 23 of 71 | 7 of 14 | −₹3,691.33 |
| Minute model, both | 129 | 31 of 101 | 9 of 28 | +₹626.37 |

The minute sample overlaps both chain samples. Do not add these rows. The baseline spans 18 March 2025 through 24 December 2026 with 96 priced dates. These independent one-lot simulations reuse the original next-full-minute entries, adverse ticks, exits and fees. They do not establish fills or portfolio returns.

### How much timing matters

The [recorder](../../backend/app/chain_recorder.py) sets the capture clock before making the request. The historical created-at field repeats that time. The one-second estimate follows the historical directional study. Only copies of snapshots without receipts received assumed times. At uniform 0 or 1 second delay, the extra sample lost ₹173.09 versus no filter. At 5 or 10 seconds, it gained ₹2,890.47. Five of the 25 triples changed. One verdict switched, a profitable SENSEX 72300 PE on 8 October. Its last request started 3,792 ms before the decision. An assumed delay above that cutoff selected an earlier interval.

As an independent approximation, the original recorder called insert after receiving the chain. The end of the [database identifier's generation second](https://pymongo.readthedocs.io/en/stable/api/bson/objectid.html#bson.objectid.ObjectId.generation_time) was within the decision cutoff and reproduced all 25 one-second decisions. This check depends on normal local identifier generation and clock consistency. Neither approximation proves the actual arrival time. Even the 19 priced setups whose triples stayed identical across all four delays lost three of six winners.

### What the minute model can tell us

Use only the two latest completed one-minute bars ending at or before the decision, with positive option volume. The separate lag check moves both bars back one minute. The spot Black-Scholes solver uses the earlier premium, earlier spot, strike, 6.5% fixed rate, no dividends and calendar time to 15:30 IST expiry. Independent bisection reproduced all 131 model decisions. **Only three of seven decisions matched the recorded chain rule.** Even substituting the recorded prior delta into the minute comparison gave just three matches. Closes and snapshots measure different price intervals.

- The model skipped ₹25,265.43 of losses and ₹24,639.06 of gains. Simulated net went from −₹29,575.38 to −₹28,949.01. Excluding the best contribution day changed the improvement to −₹1,851.29. Two adverse ticks per side gave +₹754.32. The ten-minute exit gave +₹2,255.50 and missed 15 winners. Moving the window back one minute gave +₹20,542.39 and missed 12 winners. Do not select a window on this evidence.
- For 10 of 129 priced setups, premium rose at most 1%, so the candle comparison fails for every valid delta. Another 22 pass even at unit absolute delta. The other 97 depend on delta. Blocking just the 10 clear failures avoided eight losses and missed two winners. Fixed absolute deltas 0.25, 0.50 and 0.75 respectively missed three, nine and 19 winners. None are calibrated thresholds.
- In separate studies the same minute model cut net by ₹1,988.43 on 32 priced S3 pullbacks and by ₹2,690.08 on 67 priced S4 rejections. Keep those cohorts separate from the baseline.

## Checkpoints and replay

Rules were fixed in `2fc6cec0` and `4d5ccc4e`. Offline tooling and tests are in `1060d528`. The installed Flow, price solver and evidence helpers matched source after line-ending normalization. All 63 focused tests passed using a disposable Mongo database. A separate SQLite calculation reproduced counts and paired net for all 462 summary rows.

To reproduce while the registered input ledgers exist, use an unused output directory with the local backend running. The command reads local data only. The three targeted Upstox checks were separate.

```powershell
$root = "$env:LOCALAPPDATA/AlphaForge"
python -B -m tools.astra_premium_strength "$root" "$root/astra-live-study-20261226"
```

The existing output folder is write-protected by the script's new-directory check. Its two CSV files are registered for expiry on 20 February 2027. In `premium-cases.csv`, True means retain, False means block, blank means unavailable. Spot, option prices and outcome columns use paise, chain changes use original price units. Chain age uses time since receipt for recorded data and time since capture for estimates. In `premium-filters.csv`, before, after, change and excluding_best are paise. No raw study data is committed.

For forward validation, check chain recording before the first eligible decisions on both indices. Compare actual recorded receipts against simulated labels, and keep missed winners visible by index and strategy. Continue the existing shadow checks without changing admission rules.
