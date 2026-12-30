# ASTRA Flow backtest · 26 December 2026

**Keep Flow in shadow mode.** The premium comparison was promising on the original exits. Shorter exits reversed the winner result. Requiring every check eliminated every matched baseline opportunity. This history does not support a new veto.

## What the data supports

The frozen rules were checkpointed at `d962701c`. The [read-only comparison](../../tools/astra_flow_retrospective.py) uses the [installed features](../../backend/app/option_engine/flow_shadow.py), the original strike and expiry, and data available through the candidate's decision clock. An unavailable measure cannot count as a rejection. The aggregate study uses existing one-lot candle simulations with their original slippage, brokerage and other charges. These numbers describe independent historical setups. They are not fills, account returns or a simulated portfolio.

- **Baseline.** 131 reconstructed setups dated 18 March 2025 to 24 December 2026, of which 129 had a simulated result. Only seven had both the three chain receipts and synchronized 30-second book windows. Of the remaining 124, 72 failed dated-pair verification and 52 lacked time-matched inputs. Missingness is concentrated in older sessions.
- **Measured sample.** NIFTY contributed two setups out of 46 and SENSEX five out of 85. All seven occurred on just four days in December 2026, the 17th, 22nd, 23rd and 24th. Both baseline winners were on the 24th. Only the two NIFTY setups passed the separate delayed price-limit screen at the simulated decision times. That test establishes price availability only.
- **Recorded calls.** All four index-day journals for 23–24 December reproduced. Three distinct S5 strategy events had retrospective Flow coverage. On the 23rd SENSEX lacked a joint master decision. On the 24th the SENSEX initial quote failed validation and NIFTY's delayed offer exceeded the limit. No qualified master entry, so there is no realized win/loss classification. NIFTY's reconstructed 10:17 setup is distinct from its recorded 10:29 decision even though the strike matches.

## Single-filter comparisons

Each line applies just that condition to the same seven priced baseline cases, leaving the other rules unchanged. Five cases lost money and two made money. All numbers below are after the archived model's costs.

| Retain only when | Losses avoided / 5 | Winners missed / 2 | Retained / 7 | Simulated net |
| --- | ---: | ---: | ---: | ---: |
| No Flow requirement | 0 | 0 | 7 | −₹4,511.72 |
| Premium gain exceeds prior signed delta × spot change and 1% of the prior premium | 4 | 0 | 3 | +₹2,717.67 |
| Both sides show one lot and spread is at most 45 basis points | 0 | 0 | 7 | −₹4,511.72 |
| Bid holds above the earlier ask under the existing persistence rule | 4 | 1 | 2 | +₹207.36 |
| Opposite option fades | 2 | 0 | 5 | −₹1,346.59 |
| Queue pressure ≥ 0.10, advantage ≥ 0.18 and depth ≥ −0.15 | 4 | 2 | 1 | −₹2,289.54 |
| All five checks | 5 | 2 | 0 | ₹0.00 |

Premium strength avoided the one NIFTY loss and three of four SENSEX losses, preserving one winner on each. Summing the four blocked results gives −₹7,229.39. The estimated improvement remained +₹4,853.11 after removing the day with the largest avoided loss. It was +₹7,241.88 using the earlier study's two-tick cost stress with the original exit times. These are paired differences within seven cases.

**Counterchecks.** Capping the same setups at ten minutes turned both retained winners into losses and both shorter-horizon winners would have been rejected. Premium strength then retained three losses, net −₹1,012.75. In a separate 33-setup S3 controlled-pullback study, only two were measurable. Premium strength blocked both, including a profitable SENSEX example. In the separate 82-setup S4 rejection study, three had premium evidence and two had book evidence. Premium strength blocked the only measurable winner and kept two losers. The S3 and S4 winners were on the same SENSEX session. The one measurable S2 wider-selection example was a simulated loss. Do not pool these variants or double-count overlapping candidates.

## Repeat and validate

Use the local study folders before their scheduled retirement. The script verifies historical checksums for the baseline files, reconciles entry and exit arithmetic, then passes only the candidate ledger to a read-only process in the installed backend. It never reads trading accounts or sends requests to a broker.

```powershell
$root = "$env:LOCALAPPDATA/AlphaForge"
python -B tools/astra_flow_retrospective.py "$root/astra-history-20261224" "$root/astra-history-20261225/pullback/setups.csv" "$root/astra-live-study-20261224/setups.csv" "$root/astra-history-20261226"
```

`flow-cases.csv` gives rupee outcomes by contract, with unavailable outcomes blank. `flow-filters.csv` reports paired differences in paise. For the historical S5, directional, S3 pullback and S4 rejection cases, the model clock is candle close plus ten seconds. The older S4 baseline uses its original on-close timestamp. Original producer times are used only for the recorded group. The archive can overwrite frames with identical last-trade timestamps. Earlier simulations assumed contract availability and sometimes inferred historical input times, so the backtest cannot prove that any live trade was actionable.

Keep the [28 December observations](flow-shadow-20261226.md) separate. Report missing samples, delayed offer eligibility and winners missed by each condition. A session with no eligible fills remains unpriced. No threshold changes follow from this exploratory sample.
