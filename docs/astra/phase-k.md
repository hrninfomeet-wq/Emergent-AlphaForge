# ASTRA Phase K · Independent local WebSocket observations

Engine checkpoint `d498cbe` builds on Phase J `1f59989`. The operator approved an intraday frontend and backend release on 23 December 2026. No order routing, paper execution, new broker session or historical reconstruction is part of this change.

## Evidence and gates

The shared observer retains `astra-shared-v1` as the strict control. With both `ALPHAFORGE_ASTRA_OBSERVER=1` and `ALPHAFORGE_ASTRA_LOCAL_WS=1`, it also runs `astra-local-ws-v1` for S1, S2 and S4. The new switch defaults off. S3, S5 and S6 keep their own rules. S5 consumes the existing current-expiry writer once. Expiry conflicts block both research paths. Neither path borrows the other's missing timestamps.

The existing Upstox manager stamps each decoded frame with `ingest_ts` before broadcast. [Upstox V3 data feed](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/) describes the tick timestamp and last trade time. They do not establish the actual update time of an individual OI or delta value. Local mode records what AlphaForge observed. It preserves the feed frame time to detect lag and associate a quote with the same publication.

- `local_ws.Tracker` pins a current-expiry master and matches exact venue tokens. For each contract and field, `seen_ms` advances on valid publications, `changed_ms` advances only on a changed value and remains null until then. `first_ms`, connection, connection start, `feed_continuous` and `timestamp_source=local_ws_v1` document the basis of the decision.
- A connection change, queue overflow, startup or sustained gap requires a fresh baseline. Two distinct valid observations are required. Reject initial, inferred, future, stale, malformed, wrong-expiry or out-of-order updates. A missing field cannot borrow time from the other field. An exact duplicate adds no confirmation. Feed lag may not exceed five seconds. Last trade time never becomes a field clock.
- `local_ws.seal` freezes the sample at the boundary. One second is allowed for saving, never for including later data. The existing session cache TTL removes these temporary samples 30 minutes after the applicable close. The immutable strategy inputs required for replay are retained as compressed, content-addressed blocks. No new raw tick archive, external API, background broker login or provider file is introduced.

| Strategy | Requirements for local observations | Controls retained |
|---|---|---|
| S1 | Signed delta seen within one minute at the five-minute close. The unrounded absolute directional band is 0.50 to 0.60 inclusive. | Dated pre-open master, genuine bar prefixes, opening filters, straddle, spot and futures conditions, ATM then one ITM. |
| S2 | Positive OI seen within four minutes. Rank the whole eligible side. Compare the exact current and 15-minute earlier samples on the same uninterrupted run. | Dated cycle and full history, AVWAP, volume, top three, drop and opposite-side rules. Sparse wings block a ranking. |
| S4 | On the actual expiry only, use the pinned pair at the minute close plus ten seconds. Each OI value, feed frame time and ingest time must match its book. Both legs share a connection and receipts within one second. | Opening filter, VIX, fresh depth, liquidity, price-calibrated Greeks, OI dominance and break confirmation. Local records cannot reconstruct the expiry opening or a missed minute. |

## Shared resources and visibility

`observer.observe_once` uses independent state, arbitration, decision clocks, checkpoint hashes and atomic journals. Each signal keeps its journal-scoped ID on replay. The existing read-only observations response adds an optional `local` result. The ASTRA journal compares reasons, clock, counts and signal IDs using one request. Coverage summaries describe the most recent sample at or before the requested cursor. A repeated field on one contract does not certify all contracts or the exchange update time.

The viewer consumes the existing full stream. An intraday master first seen after the open allows passive timing checks only for S1 and S2. With a pre-open master the viewer can reserve the nearest 41 strikes, or the ladder if a matching pre-open cycle is present. Viewer batches are limited to 200 tokens, with 200 slots reserved below the existing 1,500-token ceiling. Without capacity the worker uses existing subscriptions. The S4 viewer and shared minute input batch remain independently bounded. Missing evidence suppresses the affected setup. No change to the execution subscriber or its persistent tape ownership.

## Minute boundary correction

An intraday preflight on the previous installation found 65 of 76 NIFTY and 55 of 75 SENSEX recorded minutes marked `DECISION_TOO_LATE`. All 120 late decisions fell between 69,995 and 70,021 milliseconds after their labeled minute. A timer returning just before the next ten-second boundary could select the previous minute, and the subsequent database read could cross the boundary.

Eleven offline checks reproduced early wakes in the existing schedule. Capture, S5, the shared observer and quote-window waits now recheck the target against wall time before proceeding. This changes the wake behavior only. It does not extend the evidence deadline, fill historical gaps, change the trigger or overwrite any recorded skip. The impacted regression run passed all 198 tests. Check the first new S5 minute and the strict and local journal clocks after switching.

## Dated master validation

On 23 December 2026, the independent Upstox daily NSE CSV and JSON files agreed by instrument key, expiry, strike, side and lot size on all 376 NIFTY contracts expiring 29 December. There were 187 calls and 189 puts. Six distant strikes had just one listed side. The older local inventory included one more put with no dated master snapshot. It was excluded. The BSE master for 24 December had 382 SENSEX contracts in 191 pairs. These are observations for one session, never constants.

`market.parse_master` preserves the entire current listing. It records the exact single-sided keys under `listed_wings_v1` only outside the continuous central grid, for puts below it and calls above it. Directional frames and replay verify that list, reject any unpaired core or absent attestation and retain every listed contract in its side's S2 ranking. A chain or missing quote cannot grant this exception. No missing leg is synthesized. S5 discovery and expiry book gates are unchanged.

## Checks and release

- The new acceptance matrix covers both indices, CE and PE, the three strategies and both evidence directions in 24 synthetic cases. It checks strict-only and local-only outcomes, duplicate calls, ID scope, replay and immutable prefixes. Additional cases cover reconnects, drops, delayed seals, arrival ties, stale values, matching expiry books, missing strict state, cursor reads, TTL and lease cleanup.
- The first full backend pass recorded 8,023 passes and four expected failures on isolated MongoDB. After review the targeted run passed 241 checks, including all 24 matrix cases. Frontend verification passed 387 React tests in 45 suites, 64 JavaScript tests and the production build. Release-specific evidence is recorded outside the source tree.
- Before installation, nine read-only samples on 14 current-expiry contracts per index showed repeated OI and changing delta for all 28. A longer 21-sample check observed OI changes on 14 of 14 per index. At the final sample, fresh delta was present on 12 of 14 NIFTY and 14 of 14 SENSEX contracts. These are sampled application observations. They cannot establish tick-by-tick continuity, complete market coverage, strategy profitability or execution quality.
- Release only the reviewed origin/main source. Verify both application revisions, feed reconnection, preserved S5 receipts, journal boundaries, coverage and existing routes. Disable the extra switch to withdraw only local collection. If the installed pair fails functional checks, restore the previous application images without replacing MongoDB or companion services.
- Next live checks require a regular opening with on-time master, strategy-specific history and actual expiry sessions. Missing pre-open evidence is never synthesized from the intraday deployment.
