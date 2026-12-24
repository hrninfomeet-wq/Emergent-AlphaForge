# ASTRA live inputs and historical challenge · 24 December 2026

## Checkpoint 1 · design before outcome scoring

Build from 0f1ac6c. Live availability is the constraint. A stored candle can validate the closed-bar condition but cannot establish historical quote arrival or a fill. This study adds no warehouse series. The only extra instrument-level evidence belongs in the two local ASTRA study folders with a maximum 56-day retention from creation. Keep shared charts and original broker and audit records separate.

- S2. Check an expanded bounded reserve pinned before the open against the original prior-session strike selection. Keep all OI, basket integrity, volume and time checks.
- S3. Keep a separate bounded volume window per exact contract across rotations. Compare the original reclaim logic and a simpler confirmed high, pullback and volume reclaim with opposing weakness. Never combine two contracts' volume histories.
- S4. Test replacement of the very low premium, Greek-dependent setup with two mutually exclusive responses to a break of the 14:00–14:15 spot range. Require the first close outside from inside. At the next close test either further continuation or rejection back inside. Pick the nearest strictly OTM contract for that direction using the breakout close. Require a rising, traded premium candle at confirmation, a valid book and a one-lot ask within ₹2,500. No missing-strike substitution. Keep the first qualifying setup per rule per session before 14:50. Use an 80% signal premium floor plus the prior S4 one-lot simulation constraints, exit by 15:18. Compare two-tick friction, ten-minute exit, and wider books. Assess each index separately. Do not tune levels after seeing outcomes.
- S5. Keep the deployed breakout parameters fixed. Cross-check the saved decisions against quote evidence, losses under input dropouts, and costs.

Evaluate dated expiries through 24 December 2026. Use 1 September 2026 as the chronological split used by the previous study. Both periods have been inspected in prior work. No blind holdout or live profitability claim. New ideas are observation-only until forward evidence exists.

## Checkpoint 2 · data and live behavior

**Decision.** The installed observation engine now prepares more S2 histories. Keep the S3 redesign and S4 candidates out of the live router. S5 needs timely option receipts. No trading thresholds, sizing, alerts, or order paths changed. The original ASTRA observers remain available.

The 24 December local inventory showed index and VIX minute bars, dated contracts, option minute prices with volume and OI, occasional option-chain snapshots including Greeks, and ticks. On the two latest expiries, NIFTY on 22 December had 7,500 option-minute rows with positive volume and OI in the warehouse. SENSEX on 24 December had only 750. Counts include multiple contracts in the regular 09:15–15:30 window. Neither count implies full strike coverage. There is no assumption of continuous futures history in this warehouse.

An expired option can still have a historical OHLC, volume and OI record. That does not recover historical quote depth, when a Greek last changed, or what reached the workstation at a specific time. [Upstox expired candles](https://upstox.com/developer/api-documentation/get-expired-historical-candle-data/), [option chain](https://upstox.com/developer/api-documentation/get-pc-option-chain/) and [market data feed](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/).

The new tests reused the prior [historical study](history-20261224.md). There was no new bulk download. Historical setup detection uses final traded bars and assumed timestamps. A simulated book has one dated lot either side, with bids and asks one tick away from the close. S2 uses the existing sampled chain reconstruction. None of these reconstructions proves execution. Where available, both retained tick collections were checked separately. They can contain the same observation.

**S2.** The optional reserve uses the prior close to select up to 16 extra contracts around the existing ten, bounded by six strike intervals either side of prior ATM. It uses the existing pre-open market-data budget. It keeps complete per-contract summaries, segregates missing contract histories and never substitutes a different leg. A late, invalid or unavailable reserve leaves the verified core intact. A required leg outside that core then fails its history check. The same complete OI rank, 15-minute comparison and positive traded-volume requirements apply. There are no added live subscriptions.

| 1 September–24 December, 78 regular sessions per index | Post-warm-up decisions before → after | Sessions with at least one | Revised signal outcomes |
|---|---:|---:|---:|
| NIFTY | 89 → 127 | 6 → 8 | One extra PE, −₹673.24 |
| SENSEX | 51 → 102 | 4 → 11 | One unchanged PE, +₹487.15 |

The 140 → 229 comparison counts evaluations including legitimate rejections. It assumes the histories available in the historical study were obtainable by the pre-open deadline. No session lost evaluations in the paired comparison. On 24 December SENSEX still had 17 cuts missing the exact anchor and NIFTY lacked complete historical OI rankings. The live full-quote fallback needs actual timestamped observations. Never manufacture those from the candle close.

## Checkpoint 3 · expiry decisions

The 218 index-expiry sessions span 28 November 2024 through 24 December 2026, 109 per index. S3 had 216 usable morning windows. S4 range tests require only afternoon bars. All results use independent setups, one dated lot, one adverse tick per side, brokerage of ₹20 per order and the app's dated charges. A decision follows a closed bar. Simulated entry is the following full minute open. Bar-based stops exit at the next open. Stress changes costs at the same exit times unless noted. Unpriced setups stay out of P&L.

**S3.** The redesign keeps separate histories for at most 16 previously watched contracts. A missing optional bar restarts only its own window. A changed pair cannot signal immediately. The older four-pivot rule and the simplified high, pullback and volume reclaim are alternative observations. They can overlap. Retain the data-handling change in research. Reject both triggers for confirmation.

| S3 test | Sessions with warmed volume on both legs | Wins / priced | Net | Two-tick cost |
|---|---:|---:|---:|---:|
| Original reset behavior | 11 | No signals | — | — |
| Per-contract history, original trigger | 29 | 0 / 4 | −₹1,517.06 | −₹1,525.06 |
| Per-contract history, simpler trigger | 29 | 0 / 8 | −₹2,916.87 | −₹2,937.35 |

No signal in either revision had both fresh archived books. This does not evaluate the continuous bid-hold branch.

**S4.** A close outside the 14:00–14:15 range arms a setup. A return inside on the next close favors the opposite side. A further break favors continuation. Both variants require a rising traded candle on the specified option. The two rules were screened independently, with the first qualifying setup per rule per session. Each base test exits by 15:18. The alternate ten-minute cap was applied to both. These tests use different setups from the original Theta Trap. Do not interpret the change in total P&L as a paired improvement over that strategy.

| S4 alternative | Setups | Priced | Base exit net | Ten-minute cap net |
|---|---:|---:|---:|---:|
| Original Theta Trap | 44 | 44 | −₹7,844.39 | −₹1,965.08 |
| Continuation | 113 | 89 | −₹15,144.89 | −₹10,038.19 |
| Rejection | 82 | 67 | −₹2,433.72 | +₹3,188.78 |

**Lead candidate for research only.** The ten-minute rejection had 27 wins on the same 67 priced attempts. Seven other entries violated the stop or budget, five lacked an entry and three had gaps. Repricing at two adverse ticks per side gave +₹2,952.00. Repeating selection with wider simulated books gave +₹3,096.55 on 64 priced attempts. Removing the largest winner from the original 67 leaves +₹849.86. Only one of 82 candidates had a qualifying archived book at the decision cutoff. Even that observation cannot establish a fill.

| Ten-minute rejection | Through August 2026 | September–24 December | All dates |
|---|---:|---:|---:|
| NIFTY | +₹4,292.14 on 18 | −₹214.54 on 4 | +₹4,077.60 on 22 |
| SENSEX | −₹1,726.08 on 38 | +₹837.26 on 7 | −₹888.82 on 45 |
| Both, independent setups | +₹2,566.06 on 56 | +₹622.72 on 11 | +₹3,188.78 on 67 |

Without the best later result, that later sample falls to −₹160.67. The cap was selected from measured alternatives and has no independent holdout. Keep the rules frozen for prospective observation. No automatic substitution for S4 was made.

## Checkpoint 4 · S5 validation

The study recovered the same 46 recent candle triggers from the frozen pairs. Applying the failed-batch minutes from 24 December to every date preserved 36 trigger times, shifted eight and removed two. This tests dependence on one observed outage pattern. It cannot estimate typical outage frequency. Both indices had 95 blocked batches on 24 December, including 80 rate-limited batches each. Spot was available in the warehouse for those slots. The paired option bars were absent from the timely warehouse path. A separate NIFTY cache contained both timely legs on all 15 busy slots. The SENSEX session cache had expired, so coverage there is unknown.

| S5 recent results | Priced | Net | Excluding best session | Expiry-only net |
|---|---:|---:|---:|---:|
| NIFTY | 21 | +₹3,743.57 | −₹2,534.57 | −₹2,535.79 on 15 |
| SENSEX | 25 | +₹8,103.04 | +₹1,990.88 | +₹13,871.68 on 18 |

Of 46 proxy setups, 43 lacked a qualifying decision book, one was above the simulated limit and two had eligible offers. None of the three distinct journal signals on 23–24 December established an eligible shared fill. Keep live confirmation standards unchanged. Prioritize measuring whether an existing sealed paired receipt can cover a failed request, while preserving the source, timestamps and exact contracts. Never replay an old receipt as a new alert.

## Checkpoint 5 · operational handoff

- Code checkpoints are `26b2100` (design), `78a06b31` (S3), `9dbddc0c` (S4), `5a774d33` (S5), `264c7e1c` (S2) and `2bd7a8e1` (retention). The local backend and paired frontend serve `2bd7a8e1`. The Docker release under `%LOCALAPPDATA%/AlphaForge/releases/20261224-astra-coverage` includes the deployment plan, rollback preview, build identity and before/after checks. Previous images remain available under the adaptive release. No component beyond the two apps was replaced.
- The disposable MongoDB run passed 1,209 ASTRA tests. Two more retention tests passed separately. Installed replay matched all four index-day journal outputs from 23–24 December. Companion identities, original signals and dated collection hashes matched. With the earlier NIFTY master and the staged 28 December manifest, selection matched the ten original contracts plus 16 additional terms. The live pre-open cutoff remains unverified. The existing next-session check reports PENDING and includes the new S2 prior coverage when available.
- The temporary S2 reserve expires at session close plus 30 minutes. Existing operational audit journals retain their own deduplicated evidence. Local backtest-only data in the two registered study folders expires on 18 February 2027, 56 days from creation. The Windows task `AlphaForge ASTRA local study retention` runs daily at 17:45 local time with catch-up enabled. It only removes registered, unchanged outputs. An offline or signed-out PC delays cleanup. Modified files are protected and flagged. The shared warehouse, original recordings, trading journals and release material remain separate. The existing ticks collection has a 30-day TTL. The separate shared tick archive has no TTL and was not extended or pruned by this study.

### Reproduce the study

Use the paired receipts worktree, existing MongoDB snapshot, and the saved inputs before expiry. Replays depend on retained tick and session caches. Run in a new output folder so the dated evidence remains immutable. Register the new dated study after the run. A fresh run after receipts expire cannot prove old availability.

```powershell
$py = (Resolve-Path '../Emergent-AlphaForge/.venv/Scripts/python.exe').Path
$env:PYTHONPATH = "$PWD/backend;$PWD"
$h = "$env:LOCALAPPDATA/AlphaForge/astra-history-20261224"
$name = "astra-live-study-$(Get-Date -Format yyyyMMdd)"
$out = "$env:LOCALAPPDATA/AlphaForge/$name"
if (Test-Path -LiteralPath $out) { throw 'Preserve the original study folder' }
& $py -B backend/scripts/astra_history_s2.py $h "$out/s2/final"
& $py -B backend/scripts/astra_history_s3_reclaim.py $h "$out/s3"
& $py -B backend/scripts/astra_range_study.py $h "$out/s4"
& $py -B backend/scripts/astra_s5_resilience.py $h "$out/s5"
& $py -I -B tools/astra_study_retention.py --register $name
```

The dated `astra-live-study-20261224` folder contains the study summaries, logs and `reconcile.py`. The CSVs separate index sessions, signal scenarios and S5 stability checks. Each row in `setups.csv` describes one scenario. Never add across variants, book widths or exit caps. The S5 stress calculation reruns the trade path, while S2–S4 use the same exit clock.
