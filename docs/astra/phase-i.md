# Phase I · Shared observation and post-close maintenance

This change is for observation in the combined AlphaForge application. It does not deploy services or change installed settings. Signal Journal → ASTRA Replay → **Recorded current-expiry coverage and strategy observations** has separate actions for S5 coverage and the six observed strategies. A recorded setup is a research signal. The replay portfolio remains a separate simulation. Neither path submits orders.

## Opt-in controls

| Backend setting | Effect |
| --- | --- |
| `ALPHAFORGE_ASTRA_OBSERVER=1` | Starts the independent NIFTY and SENSEX clocks and cache maintenance. Enables read-only `GET /api/option-engine/lab/observations?symbol=NIFTY&session=YYYY-MM-DD` with optional IST cursor `as_of_ms`. Off by default. |
| `ALPHAFORGE_S5_CURRENT_OBSERVER=1` | Retains the original current-expiry judge and chart IDs. Leave off to observe the other five without an S5 writer. |
| `ALPHAFORGE_S5_CURRENT_CAPTURE=1`, `ALPHAFORGE_S5_CURRENT_INDEX=1`, `ALPHAFORGE_S5_OPEN_RETRY=1`, `ALPHAFORGE_S5_CURRENT_READS=1` | Existing S5 switches for the active front, same-batch index, bounded retry and journal reads. Capture requires its own observer. Shared observation alone does not authorize these requests. |
| `ALPHAFORGE_S5_FULL_STRIP=1` | Optional research. When both workers are enabled, override the default post-opening pair and retain every frozen contract. The mode is fixed on discovery. Older plans and the standalone current study retain their original full-list behavior. |
| `ALPHAFORGE_S5_CAPTURE` | Retired. Even a stale value of 1 cannot launch the later-weekly NIFTY recorder. Its historical data, diagnostic reader and fixtures remain available. |

For an authorized future rollout start before the open. The master reader starts trying at 08:45 IST, with five minutes between failed attempts. It uses the same public venue files and CSV option parser as the existing shadow journal. It checks publication date, arrival, exchange, dated tokens, lot and tick size, the nearest eligible expiry, earlier known listings and the front future. A late master cannot certify the opening. See the [instrument catalogue](https://upstox.com/developer/api-documentation/instruments/) and [market adapter](../../backend/app/option_engine/market.py). No extra quote lease, account read, login or order service is started.

## How the data flows

1. [S5 discovery and capture](../../backend/app/option_engine/capture.py) resolves the current listed expiry independently on each index. The 09:19 IST traded option minute must be available by 09:20:10 for **every** frozen contract. A smaller eligible list remains smaller. Strict ASTRA tape replay still requires ten calls and ten puts. Missing, late, zero-volume or wrong-date bars fail closed. The observation retains its own gap and entry rules.
2. After opening only the selected CE and PE are requested in pair mode. Collection stops after S5 completes. The [shared observer](../../backend/app/option_engine/observer.py) accepts the existing journal's S5 signals with their original ID, side, timestamp and dated key after checking replay. The legacy audit version stays pinned on sessions already started. New shared sessions avoid running the old S5-driven audit in parallel.
3. Each index advances through 14:59 IST independently. Before 14:00 the shared reader wakes at second 20, after S5's ten-second seal and eight-second coordinator budget. From 14:00 the expiry arms wake at second 10.25. The evidence cutoff stays at second 10. The recorded decision time is the actual observation clock. No later retry backdates an observation. Missing boundaries clear active confirmation state and the next receipt records a gap.
4. The [journal](../../backend/app/option_engine/observation_store.py) stores one versioned document per index and date. A conditional checkpoint and a single atomic append prevent duplicate advances. Immutable inputs are compressed, with repeated half-hour bar blocks and common data stored once per session. Receipt checksums cover the observable result and input reference. Offline `report(..., verify=True)` recomputes visible decisions and the final checkpoint without querying mutable market history. The GET route projects only receipts. The UI clears stale results on symbol or date changes.
5. All six can report independent observations. An opposite-side conflict is recorded as such and cannot select an order. Entry windows, midday restrictions and evidence checks apply. No simulated position, account risk allocation or portfolio winner is implied by an observation. The replay lab continues to own hypothetical costs and trade simulation.

## Evidence gates

| Arm | Shared input and behavior when incomplete |
| --- | --- |
| S1 | Five-minute spot and futures prefixes, dated paired premiums, minute-delta volume and timed delta. A price-only chain or undated future cannot confirm. |
| S2 | Same directional data, a certified previous-expiry anchor, required full dated history, current and prior independently timed OI. The chain fetch time cannot replace the OI update time. |
| S3 | Expiry only. Requires the causal opening range through 13:55, 14:00 close, fresh index, VIX, executable book and traded option minutes. Uses the close variant. Last-trade updates cannot prove the alternative tick hold. |
| S4 | Independent expiry state, paired books, separate OI clocks, valid parity and Greek model evidence. A missing OI clock blocks confirmation. |
| S5 | Current-expiry reference and a fresh 50% premium close crossing. A failed opening, disabled writer or end of S5 does not stop another strategy. |
| S6 | Dated, adjusted five-member basket and complete constituent and futures volume prefixes. No static stock list or broad-index proxy. |

[Directional reads](../../backend/app/option_engine/directional_data.py) use versioned `candles_1m` by dated future identity and equity key, `options_1m` by dated contract, and matching `chain_snapshots`. [Expiry reads](../../backend/app/option_engine/expiry_data.py) share one current tick query per cut plus the historical VIX anchor when needed. A partial depth update cannot refresh old quotes. The adapters preserve field-level timestamps when present. They cannot create timestamps missing from the upstream feed.

**Data still needed.** The default chart cache alone does not certify minute-delta futures or adjusted member prefixes. Optional pre-open evidence in `astra_directional_manifest` is keyed by `SYMBOL:YYYY-MM-DD` with symbol, session, expiry and known_ms. An S6 basket needs those scope fields plus version, adjusted and five venue keys. S2 cycle metadata needs expiry, previous_expiry, anchor, known_ms and stable dated keys for prior sessions. Supporting rows need certified minute-delta volume. This release reads that evidence when available. It does not invent a membership or cycle producer, infer timed OI from snapshots or claim that live data is complete. A verified market session is still required to establish real availability for each arm.

## Storage and recovery

- MongoDB stores session cache and journals outside Git. No market tape or build output belongs in the repository. The new session cache has a TTL on `astra_discard_after`, scheduled 30 minutes after the later applicable session close. MongoDB expiration is asynchronous.
- [Maintenance](../../backend/app/option_engine/maintenance.py) runs at startup and every 30 minutes while shared observation is active. It checks at most 600 due records per pass and advances past protected entries. It verifies the saved S5 replay, both identities, receipt and request times, the exact prices used and index evidence before compacting a single-attempt pair batch. The update must still match the inspected document. It releases redundant raw OHLCV, index and request copies. Slot counts, selected keys, closing evidence and decision history remain.
- Never purge the opening, failures, retries, unfinished or mismatched evidence, optional full-strip research, the previous standalone archive, shared warehouse, ticks, journals or broker data. Other existing retention policies are unchanged. Reclaimed database space is reusable. Files need not shrink immediately.
- In a later approved rollback, switch off shared observation and restore the prior app images outside the session. Keep the old recorder flag off. Never overwrite the day's frozen mode or reset the collections. A pre-Phase-I reader cannot interpret pinned-pair counts. Keep this revision for historical pair reports. Compacted raw payloads cannot be reconstructed from the retained closes.

## Offline storage check

On synthetic NIFTY and SENSEX sessions the 280 eligible S5 slots used 20 opening contracts and two contracts in each of the 279 remaining slots. That is 578 option-bar samples per index versus 5,600 with the full strip. This measures samples, not network call count. In a disposable MongoDB the serialized input records went from 444,420 to 140,310 bytes for NIFTY and from 444,720 to 140,889 bytes for SENSEX after compaction. Complete coverage reports and S5 replay matched before and after. These are fixture sizes, not a production disk or strategy performance estimate.

## Release verification

- Backend checkpoint `015abf1`. With an isolated MongoDB 7 and external connections blocked, the full Python suite reported 7,876 passes, four existing expected failures in the IV round-trip cases, 32 warnings and no skips. The [shared observer tests](../../tests/test_astra_shared_observer.py) exercise restart, prefix replay, contention, stale data, exact IDs, premature compaction and delayed writes. Both index adapters use synthetic evidence through the real reducers.
- Frontend checkpoint `24c9160`. All 373 React tests in 45 suites and all 64 Node tests passed. The production build completed with the existing bundle size, browser data and Node deprecation notices. In an isolated browser the compiled journal displayed both index reports, cleared stale selections and preserved exact IDs using fixture responses. Rechecking with the unrelated event stream disabled in the test harness produced zero console errors.
- No production connection, deployment, trading action or deletion of historical market data was needed. The worker is still opt-in. The next validation is a separately authorized market session with real coverage and gate reporting.
