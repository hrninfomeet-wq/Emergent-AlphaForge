# ASTRA loss review · 26 December 2026

**Prioritize S5 entry quality and SENSEX risk. Keep Premium Strength in shadow mode.** S5 and the original S4 together lost ₹26,912.69, or 91.0% of the original net loss. The old hypothetical Premium Strength filter made SENSEX S5 substantially worse. None of these results establish actual fills or the performance of the current six-strategy master.

## Where the two loss figures come from

The [original history](history-20261224.md) contained 131 independent reconstructed setups, with decisions dated 18 March 2025 to 24 December 2026. Two NIFTY S1 outcomes failed the five-paise price-grid check. Each priced setup assumes one dated lot, next full minute open, a ₹0.05 adverse tick on each side and dated charges. These sums ignore portfolio constraints, consensus, cooldowns and overlapping positions.

| Amount in INR | Original 129 | Old hypothetical filter, 89 retained |
|---|---:|---:|
| Change between simulated opening prices, before costs | −21,803.75 | −23,545.25 |
| Slippage | −462.00 | −334.00 |
| Brokerage and other charges | −7,309.63 | −5,069.76 |
| **Net** | **−29,575.38** | **−28,949.01** |
| Wins / losses | 28 / 101 | 19 / 70 |

The filter's ₹626.37 improvement came from ₹2,367.87 less friction against ₹1,741.50 worse price movement. It removed 31 losses worth ₹25,265.43 and nine winners worth ₹24,639.06. In SENSEX S5 alone it removed five winners and four losses, a net cost of ₹12,383.54. No new delta estimates were generated. The second column uses [previously frozen classifications](premium-strength-20261226.md) solely to explain the earlier number. This filter has no live vote.

### Original strategies by index

Each original cell gives wins / priced setups and net INR. The last two columns explain the old simulated filter. A dash means no priced observation.

| Strategy | Original NIFTY | Original SENSEX | Old filter NIFTY | Old filter SENSEX |
|---|---:|---:|---:|---:|
| S1 Straddle VWAP | 1/4 · −142.17 | 2/9 · −1,538.03 | −1,239.99 | +1,171.74 |
| S2 Anchored VWAP and OI | — | 1/1 · +487.15 | — | — |
| S3 Expiry reclaim | — | — | — | — |
| S4 Theta Trap | 2/10 · +1,950.95 | 1/34 · −9,795.34 | +1,184.54 | −4,795.39 |
| S5 Premium breakout | 11/30 · −6,355.62 | 10/40 · −12,712.68 | −173.69 | −25,096.22 |
| S6 Divergence | — | 0/1 · −1,469.64 | — | — |
| **Total** | **14/44 · −4,546.84** | **14/85 · −25,028.54** | **−229.14** | **−28,719.87** |

**Period bias matters.** Before 1 September 2026 the 64 priced cases came exclusively from S4 and S5 and lost ₹37,170.67. The 65 later cases gained ₹7,595.29. Screening and data coverage differed. The later period was already examined. It is not an independent validation set. The previous filter reduced that later gain to ₹2,125.95.

## Priority 1 · S5 protection and entry quality

The [S5 rule](../../backend/app/option_engine/strategies/s5.py) selects a morning premium reference, then triggers on a fresh closed-minute crossing of 150% of that reference. The [historical simulation](../../backend/scripts/astra_history_s5.py) starts from the next full minute open plus a tick. A touched floor exits at the next open. The live chart tracks subsequent bids from the signal reference. These clocks and prices differ.

All 70 exact contract price paths reconciled. S5 contributed the 31 largest individual losses. Its median simulated hold was 84.5 minutes. A STOP label alone is ambiguous because the protection level can be above entry.

| Last active protection or exit | Cases | Wins | Net INR |
|---|---:|---:|---:|
| Initial floor near 65% of entry | 39 | 0 | −83,553.43 |
| Floor raised to entry | 10 | 4 | +25.31 |
| Trail at 80% of peak | 12 | 12 | +53,767.05 |
| Time exit | 9 | 5 | +10,692.77 |
| **Total** | **70** | **21** | **−19,068.30** |

The [initial floor](../../backend/app/option_engine/simulation.py) risked ₹1,101–₹3,789.50 per lot before fees and exit slippage. Twenty-one initial-stop exits were below their floor after slippage, by up to ₹607.75 per lot. A bid touching a level does not establish a sale. Exit stages above are observations after entry and cannot serve as entry filters.

**Check the entry first.** On 19 setups the next opening premium was already below the original breakout threshold. Four won and the group lost ₹13,476.33. The other 51 lost ₹5,591.97. In a fixed ten-minute diagnostic measured from the entry open even if the strategy had already exited, the index moved in the predicted direction in 30/70 cases and the option rose in 26/70. Both happened in 24/70. The opening price was unknown when the alert fired. Record whether the first eligible offer still supports the breakout, how far it moved from the signal and the corresponding initial rupee risk. Never require a future candle before displaying a signal.

### S5 by trading sessions to expiry

| Sessions remaining | NIFTY wins / priced · net INR | SENSEX wins / priced · net INR |
|---|---:|---:|
| 0 | 6/17 · −4,428.06 | 8/27 · −149.95 |
| 1 | 4/8 · +4,931.58 | 0/9 · −16,962.49 |
| 2 | 1/3 · −3,550.87 | 2/4 · +4,399.76 |
| 3 or 4 | 0/2 · −3,308.27 | — |

All nine SENSEX cases one trading session before expiry fell on separate dates. Five earlier cases lost ₹8,374.02 and four later cases lost ₹8,588.47. Eight were puts and eight hit the initial stop. Only one had already fallen below the breakout threshold at the simulated entry. Monitor this subgroup separately across both sides. The small, put-heavy sample cannot establish that expiry proximity caused these losses. Do not optimize or exclude the subgroup on the same dates.

**Avoid a blanket exit change.** The 24 earlier S5 trades lost ₹30,914.91. The 46 later trades gained ₹11,846.61. Remove the best two later winners and the result becomes −₹543.69. A ten-minute cap reduced the full loss to ₹10,609.86 but turned the later gain into a ₹5,474.18 loss. Compare fresh bid paths, missed winners and losses before the first trail adjustment before changing stops or hold time.

## Priority 2 · Separate original and replacement expiry rules

- **Original S4.** All 34 SENSEX entries were pivot breaks, 32 hit the stop and only one made money. NIFTY loses ₹1,529.33 after removing its largest winner. The original Theta Trap used modeled books and Black forward Greeks. It had no verified decision books. Exclude it from claims about observed edge. The earlier study with a wider assumed book lost on all 18 qualifying setups.
- **Original S3.** No close trigger. Only 11 of 59 selected pairs reached the required volume history on both legs. Preserve history per dated contract across strike changes. The two-second bid path cannot be assessed from candles.

The alternatives below are independent ten-minute studies. Never add them to the original ledger or directly substitute their P&L. Both used revised historical prices.

| Alternative | NIFTY wins / priced · net INR | SENSEX wins / priced · net INR | Unpriced |
|---|---:|---:|---:|
| [S3 controlled pullback](s3-pullback-20261225.md) | 8/17 · +2,948.83 | 8/15 · +2,868.67 | 1 |
| [S4 range rejection](live-study-20261224.md) | 10/22 · +4,077.60 | 17/45 · −888.82 | 15 |

S3 loses ₹731.26 without its two largest winners. Requiring originally observed index bars produced gaps on 216 of 218 sessions and one setup without timely option and book confirmation. Keep the distinct shadow signals. For S4 rejection, only one of 82 setups matched a decision book. NIFTY's four later priced cases lost ₹214.54. SENSEX made ₹1,439.00 before friction across the full study, then paid ₹90.00 in slippage and ₹2,237.82 in charges. Test after-cost feasibility on actual quotes before any promotion.

## Priority 3 · Correct the directional comparison

The [offline price model](../../backend/scripts/astra_history_price.py) uses premium stops and time limits. It omits [strategy-specific exits](../../backend/app/option_engine/strategies/directional.py). A one-lot simulation cannot take fractional exits. Run a matched whole-lot comparison using only evidence available by each decision.

- **S1.** Replay straddle failure below VWAP. Fourteen of 15 original triggers relied on inferred chain timing. Two NIFTY prices failed the original tick grid. NIFTY gross after slippage was +₹123.50 before fees of ₹265.67. SENSEX was already negative before fees.
- **S2.** The single winner gives no useful win-rate estimate. Audit prior-session strike coverage and actual OI observations through the reversal exit. Keep missing values unknown.
- **S6.** One SENSEX loss cannot justify removal. Reproduce trap-wick invalidation and spot-objective handling, with contemporaneous constituents and futures. Keep partial exits distinct from whole-lot simulations.

## Checkpoints

- Protocol `82e9b0a5`, [reconciliation and independent S5 replay](../../tools/astra_loss_attribution.py) `c9948872`. Entry reasons for original S4 come from the candidate ledger because scoring replaces the reason with the exit label. Two independent calculations tied the ledger and retained amounts. Focused tests passed 68/68 with disposable Mongo in the installed backend image. The observer and strategy code were unchanged.
- Run `python -B -m tools.astra_loss_attribution "$env:LOCALAPPDATA/AlphaForge" --paths` in the receipts worktree before the dated inputs expire. It checks the original hashes and contract identities. Optional path replay reads local OHLC data through the backend container. Outputs are aggregates in paise. No new raw archive, live orders, broker requests or changes to voting.
