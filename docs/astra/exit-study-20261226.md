# ASTRA · Historical exit corrections and S5 decision · 26 December 2026

**Keep the simulator correction. Reject the S5 redesign.** The corrected directional outcomes gained ₹2,216.28 relative to the old calculation. The S5 replacement lost an additional ₹6,077.02. No live strategy, signal, classifier, chart or order code changed. Premium Strength remains observational.

## Historical position management

[Pricing](../../backend/scripts/astra_history_price.py) now calls the [exit adapter](../../backend/scripts/astra_history_exits.py) on closed five-minute boundaries while the position is open, including midday and after the entry window. The adapter passes only the prefix available for that cut to the existing [directional strategy](../../backend/app/option_engine/strategies/directional.py). A cut at 10:45 plus ten seconds can exit at the 10:46 open. A resting stop touched in the previous minute has already taken priority. Updated candidates preserve the original entry reason and trade thesis separately from the exit.

- S1 uses the **original pinned call and put**. The purchased strike can differ. The combined premium must close below combined session VWAP twice after the required holding period.
- S2 checks a rise in the selected contract's OI of at least 5% versus 15 minutes earlier. Observations must cover the correct leg and sampling run. Missing OI makes the outcome unavailable. The SENSEX case used archived REST observations with estimated receipt times.
- S6 keeps the armed wick and opposite spot objective. The wick breach must exceed five NIFTY points or 15 SENSEX points. The opposite objective requires a completed partial sale. The original simulator uses one lot, so a 50% exit rounds down to zero lots. No fictitious sale, tightened post-partial stop or follow-on target was assumed.

Original signals are frozen. For older records without a saved thesis the adapter replays the entry through its original cutoff and checks the same time, contract, side, strike, premium, lot and structural stop. It uses recorded market inputs, including the original S1 chain delta when matching its entry. No Greek was estimated. This remains a historical candle simulation. Revised bars, assumed availability and approximate receipt times cannot establish live tradability.

### Net after costs · INR

| Strategy and index | Priced | Original | Corrected | Corrected at two adverse ticks |
|---|---:|---:|---:|---:|
| S1 NIFTY | 4 | −142.17 | +500.09 | +474.10 |
| S1 SENSEX | 9 | −1,538.03 | +445.22 | +427.24 |
| S2 SENSEX | 1 | +487.15 | +77.92 | +75.92 |
| S6 NIFTY | 0 | — | — | — |
| S6 SENSEX | 1 | −1,469.64 | −1,469.64 | −1,471.64 |
| **Original directional cohort** | **15** | **−2,662.69** | **−446.41** | **−494.38** |
| Additional S2 NIFTY reserve study | 1 | −673.24 | −673.24 | −679.74 |

The original 17 directional signals include two unpriced NIFTY S1 setups with invalid price grids. The NIFTY S2 reserve study is separate. A fresh S6 scan covering 78 sessions per index reached post-warmup evaluation on 69 NIFTY and 66 SENSEX sessions. Only the original 5 November SENSEX signal emerged. The premium stop exited before a wick invalidation. S6 performance remains unresolved.

| Changed outcome · 2026 IST | Original exit | New exit | Net change in INR |
|---|---|---|---:|
| S2 SENSEX 1 Sep | 15:10 | 14:56 | −409.23 |
| S1 SENSEX 2 Sep | 10:53 | 10:46 | +347.34 |
| S1 NIFTY 3 Sep | 10:27 | 10:21 | +642.26 |
| S1 SENSEX 7 Sep, first setup | 13:54 | 13:26 | +732.62 |
| S1 SENSEX 7 Sep, second setup | 13:54 | 12:26 | +903.29 |

The two 7 September positions overlap. The futures feed reported flat bars with zero trades at the 11:55, 12:00 and 12:05 checks. The strategy produced no new exit instruction at those cuts. The previous stop stayed active and evaluation resumed with trading. Omitting both setups reduces the matched improvement to ₹580.37 over 13 priced cases, from −₹769.98 to −₹189.61. This concentration limits the evidence for future profitability.

## S5 frozen comparison

[Protocol](../AGENT_TODO.md) at `8841e39a`. One candidate for both indices. No expiry exclusions, parameter grid, fitted Greeks or re-selection after results. All 70 original decisions were reconciled on the original option contracts. Dates already examined in earlier studies are diagnostic.

1. Treat the original 150% crossing at minute m as a watch. At the next closed minute require that level to hold and the underlying index to move strictly in the intended direction. The original signal window still applies. Earliest simulated entry is the m+2 open.
2. While the initial stop is active, a close back below the breakout level schedules an exit at the first full minute open after that close plus ten seconds. A bar starting at k can therefore cause a sale at k+2. The old protective stops, trail and 15:10 cap take precedence.
3. Compare against the original and a timing control which waits one minute on every entry without changing exits. Preserve the original one-lot fees, one adverse tick per side and two-tick stress on fixed exit clocks. A rejected setup has no exposure in the paired comparison. An unknown outcome never receives a zero return.

| Index | Original net | Wait only | Redesign net | Redesign wins |
|---|---:|---:|---:|---:|
| NIFTY | −₹6,355.62 | −₹978.42 | −₹11,724.13 | 1/18 |
| SENSEX | −₹12,712.68 | −₹2,845.95 | −₹13,421.19 | 0/20 |
| **Both** | **−₹19,068.30** | **−₹3,824.37** | **−₹25,145.32** | **1/38** |

**What failed.** The combined entry check rejected 32 setups including 11 of the 21 original winners. Nine of the ten remaining original winners became losses. Keeping the exact same 38 entries with the original exits would have yielded 13 winners and −₹16,278.10. The failure exit reduced that result by ₹8,867.22. It triggered 34 times, including 12 cases where the original exit would have produced a gain at the same delayed entry. This comparison is attribution only.

**Stability checks.** Earlier than 1 September 2026, the redesign reduced the original ₹30,914.91 loss to ₹5,535.77. From 1 September it turned a ₹11,846.61 gain into a ₹19,609.55 loss. The redesign lost ₹25,303.15 at two ticks, ₹19,814.54 with another minute of entry delay and ₹28,175.84 without its best day. All five sampled expiry-distance groups had negative redesigned net.

Paired sampling of 25 calendar weeks containing opportunities, 10,000 draws with seed 20261226, gave a descriptive 95% range for change versus original of −₹50,327.43 to +₹34,075.93 for the redesign and −₹6,718.95 to +₹37,081.35 for waiting alone. Neither clears zero. Keep both out of live routing. Measure the first eligible offer and bid progression on future unseen signals before considering a new rule.

## Checkpoints and reproducibility

- `664546ea` corrected the original directional pricing path and S2 reserve runner. `bd295c49` added the [S5 experiment and paired diagnostics](../../backend/scripts/astra_exit_study.py). All 368 focused tests passed in the installed image with the changed scripts mounted and an isolated disposable database. Independent replays reconciled all changed exit times and the three S5 totals. The original case files remain unchanged.
- The local `astra-forward-20261226` results include `exits.json`, `s5.json`, `summary.json` and a separate `trade-review.csv` with 88 setup rows. Blanks denote unavailable outcomes or unconfirmed entries. All four files are registered for retirement on 20 February 2027. The study runner writes the three JSON files to a fresh location. The CSV was exported separately.
- Use the receipts worktree with the existing virtual environment, local warehouse, original unmodified December 24 history and an unused output path. The ledger checks stop on a changed baseline. The original records are independent trade simulations and do not account for concurrent portfolio limits.

```powershell
$env:PYTHONPATH = "$PWD/backend;$PWD"
$root = "$env:LOCALAPPDATA/AlphaForge"
& "../Emergent-AlphaForge/.venv/Scripts/python.exe" -B -m scripts.astra_exit_study "$root/astra-history-20261224" "$root/astra-forward-20261226"
```
