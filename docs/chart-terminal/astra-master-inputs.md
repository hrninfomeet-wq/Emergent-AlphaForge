# ASTRA master signal engine · 24 December 2026

**Development checkpoint on `codex/astra-paired-receipts`.** The paired workspace remains installed separately. The changes here reconcile observations only. Original journal entries, strategy rules, alert preferences, order controls and the dated study remain intact.

## Inputs and evidence

The [SENSEX closing study](phase-2-close.md) recorded all 340 decision minutes in each mode but only 235 of 344 expected underlying input minutes. Only 10 slots had valid futures candles and seven had all supporting candles. Real-time availability of each bar matters more than the number of completed decisions.

| Strategy | Required observations | Blocker or check for the next session |
| --- | --- | --- |
| S1 · Straddle VWAP | Index, dated front-month future and both option legs. Traded minute volume on derivatives. Timed delta for the ATM and next listed in-the-money candidate. | Futures gaps affected both indices. NIFTY also recorded missing timed delta. |
| S2 · AVWAP and falling OI | Same future, pinned expiry cycle and prior option history, complete strike ranking and two OI observations 15 minutes apart. | NIFTY recorded missing timed OI. SENSEX lacked the futures sequence. A pinned study does not establish rank completeness. |
| S3 · Expiry CHoCH gamma | Continuous index candles through 14:00 IST, opening range through 13:55, India VIX, fresh spot and two-sided expiry option books, then consecutive option bars. | Strict SENSEX rejected the index history at 14:00. Only 47 of 84 requested keys had two-sided quotes. VIX was present at 13:55. NIFTY was outside the expiry-day scope. |
| S4 · Theta seller trap | The expiry inputs plus the selected pair, ATM book, time-stamped OI and inputs for the Greek calculation. | Strict mode lacked the same index history. The local range veto was a valid strategy decision and remains in force. |
| S5 · 50% premium breakout | Frozen opening universe, exact option minute closes, index reference and subsequent bid observations. | The 14 SENSEX contracts were in the configured discovery band. Of 572 observations, 382 were valid. The 190 failures were 160 rate-limit, 28 busy and two budget outcomes. They do not represent 160 broker HTTP errors. |
| S6 · Heavyweight divergence | Dated future and five validated cash constituents with minute volume, index and candidate option candles. | Only seven SENSEX minutes had all supporting inputs. The fixed cash study remains distinct from the strict basket. |

The installed optional producer for independently timestamped OI and delta was unconfigured at inspection. Local field observations remain a separate research source. The last SENSEX sample had OI on 272 and delta on 271 of 382 listed contracts. A missing value cannot be ranked as zero or stamped with the quote arrival time.

Each index had 284 of 285 timely warehouse spot bars leading into 14:00. The 09:15 bar was missing in both. The separate SENSEX capture had opening coverage with later gaps. Day rows had expired by the time of the post-close inspection. The exact number of original minutes that a combined reader would have recovered is unknown. No original decision was repaired.

## Decisions and checkpoints

- `77abfe4` keeps the shared socket supervised through the final verified option observation. It preserves manual suppression, authentication and the regular candle cutoff.
- `0c0f0dc` and `523d189` combine overlapping S5 GETs, keep separate claims and retries, and wait for an existing cooldown only within the original deadline. Independent workers retain their previous invocation.
- `9fb29db` assembles complete series by exact timestamp. A validated direct receipt has priority. Warehouse rows can fill uncovered slots only with matching identity, timing and volume. Missing, ambiguous, synthetic and late inputs cannot complete a series.
- `21637ca` and `2dfdc13` add bounded local support subscriptions and an independent full-feed minute view. [Upstox V3](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/) identifies I1 as one minute and 1d as daily. Only completed I1 buckets with actual broker and ingestion clocks qualify. A binary fixture distinguishes minute volume from day volume and last trade size. No change to strict field provenance, archival scope or the 10-second deadline.
- `10dcf64`, `e9a4645` and `c3bd17e` combine confirmed signals across both journals per index and minute. The API keeps all source IDs. A pending decision has no direction. Only after the expected journals have recorded that minute can it notify. Opposing active or same-minute observations veto actionable levels even when filtered. Watches remain separate. Equivalent strict and local observations notify once per mounted listener. Named studies keep their own identity.

## Validation

The isolated 52-file backend run passed 1,248 tests. The full client run passed 587 tests across 56 suites. Node passed 65. ESLint and the optimized build passed. The isolated browser used saved market responses, the development consensus function, the original publication clocks, and an intercepted option chain. It checked both paired charts and the Why panel without forwarding execution calls. The actual S5 publication preceded the final required observation by 10,007 ms for SENSEX and 10,010 ms for NIFTY. Both verdicts were pending one millisecond before the final check, then resolved to their original PE IDs. NIFTY retained the closed record and all seven gaps. The preview and disposable test database were stopped.

Evidence is local under `%LOCALAPPDATA%/AlphaForge/releases/20261224-astra-master`. See `master-backend-final.log`, `master-charts-final.log`, `master-node-final.log`, `master-validated.log`, `observed-clock.json` and `output/playwright/`.

## Next validation

1. Use the development candidate in a fresh observation session. Check both pre-open masters, the correct front future, the five eligible constituents and the actual source timestamps for OI and delta.
2. Inspect `ASTRA inputs` logs by symbol, minute and source. Separate no request, wrong minute, no volume, disconnect, cooldown and a genuine strategy veto. Compare timely local and strict coverage before the session cache expires.
3. Confirm aligned minutes at the opening, the 15-minute OI comparison, the 13:55 VIX observation and the 14:00 expiry transition. Check the latest tracked expiry cutoff before restarting services.
4. Keep the paired build and the development candidate separate until the input quality has been measured. No gain in live coverage, execution quality or trading edge has been established.
