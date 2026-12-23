# Phase J · Market evidence and six-strategy validation

The source checkpoint is `be65c05`. All inputs below are opt-in. The new collectors share AlphaForge's existing market access. ASTRA neither starts a broker session nor submits live or paper orders. [Phase I](phase-i.md) remains the reference for S5 opening evidence, the Signal Journal and retention of confirmed observations.

## Evidence from this release

The offline [acceptance matrix](../../tests/test_astra_phase_j_signals.py) runs the real observation clock, data adapters, reducers, persisted checkpoints and journal replay against disposable MongoDB. Each positive case produced one matching observation on its dated contract. The cases are independent synthetic sessions. The CE and PE columns do not describe simultaneous trades.

| Strategy | NIFTY CE / PE | SENSEX CE / PE | Separate rejection on each index |
| --- | --- | --- | --- |
| S1 straddle expansion | pass / pass | pass / pass | Stale delta |
| S2 premium reclaim | pass / pass | pass / pass | Prior OI received outside its cut |
| S3 expiry structure | pass / pass | pass / pass | Late option minute |
| S4 theta research | pass / pass | pass / pass | Missing OI update clocks |
| S5 premium confirmation | pass / pass | pass / pass | Only 19 of 20 opening contracts available |
| S6 heavyweight divergence | pass / pass | pass / pass | One missing member minute |

The tests check duplicate suppression, state reload, earlier replay prefixes, decision time and exact signal and contract IDs. S5 uses mocked market responses and the original S5 journal identity. S3 exercises the candle-close variant. S4 uses the existing independent parity and Greek checks. The PE cases for S1, S2 and S4 use supplemental timestamps. Results establish 24 positive paths and 12 vetoes. They cannot establish live availability, fills or strategy returns.

**Read-only market check.** On 23 December 2026 the installed warehouse contained the following normalized chain samples at 09:28:45 IST. The requested and returned expiries agreed. Applying the new strike check to the saved rows produced these results.

| Index | Expiry | Paired strikes | Unique leg tokens | Regular band and step in index points | Legs with OI clock | Legs with delta clock |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| NIFTY | 29 Dec 2026 | 185 | 370 | 20,000–28,700 by 50 | 0 / 370 | 0 / 370 |
| SENSEX | 24 Dec 2026 | 191 | 382 | 72,300–91,300 by 100 | 0 / 382 | 0 / 382 |

These are two stored snapshots. They cannot establish what every provider transmits. The installed database had no current S5 or shared ASTRA observation sessions at the preflight check. The earlier later-weekly tape was excluded. Neither of these dates was the sampled session's expiry, so this check cannot validate S3 or S4 live.

[Upstox's chain fields](https://upstox.com/developer/api-documentation/get-pc-option-chain/) describe OI and delta. The [V3 feed reference](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/) identifies `currentTs` as a tick timestamp. Neither establishes an independent update time for each field. Do not substitute receipt, last trade, file modification time, bar time or an unchanged value. The [V3 OHLC interface](https://upstox.com/developer/api-documentation/get-market-quote-ohlc-v3/) supplies the previous interval and its volume. Confirm exact interval boundaries, volume semantics and actual arrival against a recorded session before relying on coverage.

## Controls for a separately approved rollout

Keep `ALPHAFORGE_ASTRA_OBSERVER` off until an observation session is requested. All controls in this table also require that observer. Read-only directories must be visible **inside** the backend environment. The release does not install a data vendor, change a running environment or mount host directories.

| Setting | Behavior when configured |
| --- | --- |
| `ALPHAFORGE_ASTRA_MARKET_INPUTS=1` | One shared, bounded GET per eligible minute at most, over both indices. Uses the existing authenticated read transport and the S5 request budget. |
| `ALPHAFORGE_ASTRA_BOOKS=1` | Temporary viewer for the expiring index on the existing connected full feed. Cannot start or switch the connection. |
| `ALPHAFORGE_ASTRA_MANIFEST_DIR` | Absolute directory with per-index, per-session metadata for S6 and S2. |
| `ALPHAFORGE_ASTRA_FIELD_DIR` and `ALPHAFORGE_ASTRA_FIELD_SOURCE` | Absolute directory and trusted provider ID for separately timed OI and delta. The provider ID uses 1–64 ASCII letters, digits, dots, underscores or hyphens. |
| [Current S5 switches](phase-i.md#opt-in-controls) | S5 continues to discover and freeze its own nearest listed expiry. All frozen 09:19 IST traded bars must arrive by 09:20:10. The new collectors cannot complete, revise or replace its opening. |

### Before the session

The existing public catalogue establishes the nearest listed expiry independently per index and the dated front future. Start before opening. The observer attempts to load a catalogue from 08:45 IST. Deliver metadata early enough for pre-open polling and validation by 09:15. Receipt after the open cannot certify a morning snapshot. No later series is searched when an eligible contract is missing.

[Manifest importer](../../backend/app/option_engine/manifest.py) · use a UTF-8 JSON object in `SYMBOL-YYYY-MM-DD.json`, at most 16 KiB. The exact envelope fields are `schema` equal to `astra-manifest-v1`, `symbol`, `session`, `expiry` and either or both of the following sections. Each section requires `source`, `version` and `published_ms`. Publication must precede or equal the application's local receipt. First accepted versions are immutable per section. One rejection cannot replace a valid sibling section.

- **basket** requires `adjusted` equal to true, five unique `keys` in descending weight order and matching integer `weights_bps`. Use the correct venue's equity keys with ISINs. The trusted publisher certifies point-in-time membership and adjustments. The strategy counts participating members. Weights validate the supplied ordering.
- **cycle** requires `previous_expiry` and `keys`. Supply up to ten exact contract keys in the form `segment|token|YYYY-MM-DD` from the pinned master. Supply them from the first session of the cycle for subsequent-day history. Empty keys are legal only on the anchor day and retain no history for the next day. The importer derives trading days and checks for known intervening expiries. An incomplete warehouse cannot attest the prior expiry by itself.

See [manifest fixtures](../../tests/test_astra_manifest.py) for concrete envelopes. The directory is a trusted input boundary. Only the publisher needs write access. AlphaForge does not authenticate the publisher's economic claims. Keep these files outside Git.

### During the session

1. The [minute collector](../../backend/app/option_engine/market_inputs.py) takes one durable claim per minute. It waits until at least second 3 and defers to open S5 attempts. At 09:20 it requires both S5 claims to be sealed if S5 capture is enabled. Existing market consumers, a rate limit, timeout or lost writer may cost a minute. It never reissues that slot on restart.
2. A recent index observation selects the nearest 17 strikes per index for collection only. The request also includes the spot, dated future, optional basket, S2 history keys and active expiry pairs as applicable. The shared cap is 144 tokens. Only `prev_ohlc` for the exact completed minute is accepted by second 10. Traded series require positive integer volume. No LTP, forming bar or interpolated volume is accepted. The same complete series can also be supplied by the existing point-in-time warehouse. A strike moving into the collection band late can lack a full prefix and remain gated.
3. [Directional selection](../../backend/app/option_engine/strategies/directional.py) retains every paired current-expiry term for OI ranking. The dominant contiguous minimum-step range supports ATM selection. Wider, aligned wings are permitted only on both sides, with at least two gaps per side, each at least three regular steps. Missing central strikes, unpaired terms or spot outside that range block evaluation. The bounds come from that session's catalogue.
4. The [expiry viewer](../../backend/app/option_engine/quote_window.py) can acquire a temporary lease from 13:54 IST for up to 41 nearby strikes, spot and VIX. It reserves 100 full-feed slots for other consumers. A fixed viewer range can miss a distant scan after a large move. It samples the 13:55 VIX anchor and five-second windows ending ten seconds after each relevant minute from 14:00 through 14:59. Dropped queues, mixed connections, stale clocks, partial books and missing nearer strikes cannot establish a valid scan. The viewer releases its lease on exit. Existing independent warehouse evidence remains eligible.
5. The [field reader](../../backend/app/option_engine/field_clocks.py) polls for an atomically replaced `NIFTY.json` or `SENSEX.json` at most 1 MiB each. It uses the local arrival time and accepts a single packet per symbol and boundary within ten seconds. Supply five-minute boundaries from 09:30 through 14:40 and one-minute boundaries from 14:00 through 14:49 IST. Combine fields in a single packet where windows overlap.

A field packet has exactly `schema` equal to `astra-fields-v1`, `source` matching the configured ID, `symbol`, `session`, `expiry`, `end_ms` and `legs`. Dates use YYYY-MM-DD. Times use epoch milliseconds. Each leg requires `contract_key`, `side` and `strike_paise`, plus `oi` with `oi_updated_ms`, `delta_bps` with `delta_ms`, or both pairs. Use positive integer OI and signed integer delta basis points. No caller-supplied receipt clock is accepted. See [packet and rejection fixtures](../../tests/test_astra_field_clocks.py).

S1 requires delta within one minute of the close. S2 requires OI within four minutes, current and fifteen-minute-prior evidence from one provider, and the full applicable ranking. S4 needs a consistent pair with no more than one second of cross-leg OI skew, current executable depth and independent model checks. Conflicting timed values suppress the affected path. These controls cannot manufacture missing prices or timestamps.

### Retention, replay and recovery

- The existing session cache TTL releases disposable minute payloads, field packets, viewer samples and claims after the applicable close plus 30 minutes. Only nominated S2 cycle bars need longer retention, through the expiry session's cleanup. TTL expiration is asynchronous. The small source manifest and the immutable journal remain as audit records. No raw tape is stored in Git. The publisher owns its own input files.
- Inspect **Signal Journal → ASTRA Replay** or the read-only `GET /api/option-engine/lab/observations` with `symbol`, `session` and optional `as_of_ms`. Check intermediate times as well as the closing state. A closed window can obscure a prior gate in the latest status. Use [verified journal replay](../../backend/app/option_engine/observation_store.py) for equality of historical prefixes and final checkpoint after a restart.
- Validate both dates with a pre-open catalogue, current S5 shortlist count, exact per-token failures, timed-field coverage and receipt latencies. Check S3/S4 on each index's actual expiry. No trigger is required on a day without a qualifying setup. Compare replay decisions against the original journal, including suppressed observations.
- For rollback, disable the Phase J controls and remove the directory/provider settings on the next authorized rollout. The Phase I reader paths remain available. Leave irreversible journal evidence intact. Use a Phase J reader to verify observations with a sparse strike grid.

## Regression record

- The full backend suite on this change passed 7,999 tests with four existing expected IV round-trip failures, 32 warnings and no skips. The harness used disposable MongoDB 7, isolated application settings and a network guard. A separate run of `tests/test_greeks.py` identified the four expected cases.
- The [collector checks](../../tests/test_astra_market_inputs.py) include competing writers, S5 priority, a lost worker, rate-limit cooldown, current and prior-cycle identity, bad bars, temporary book cleanup, complete OI ranking and an S1 observation with empty warehouse candle collections. The [matrix](../../tests/test_astra_phase_j_signals.py) and [order-path guard](../../tests/test_option_engine_kernel.py) ran alongside them.
- All 373 React tests in 45 suites and all 64 Node tests passed. The production frontend bundle compiled with the existing size, browser data and Node deprecation notices. The build stayed outside the repository. No running service was rebuilt or restarted.

To repeat the checks, set `PYTHONPATH` to `backend`, disable dotenv loading, isolate application credentials and point `AF_DISPOSABLE_MONGO_URL` exclusively at a disposable database. The fixtures drop their own test databases. Run `python -m pytest tests` and `node --test tests/js/*.test.mjs` from the root. Run the frontend CRACO test script with `--watchAll=false --runInBand` and its build script from `frontend`.
