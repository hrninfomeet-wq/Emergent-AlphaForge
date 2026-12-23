# Phase N · Daily preparation for NIFTY and SENSEX

## Release boundary

This source change builds on `e3c821b`. It adds an optional task to the [shared observer](../../backend/app/option_engine/observer.py). The task only prepares observations. It has no login, order, paper-trading, separate feed or deployment path.

The operator subsequently approved installation of `1499bed` on 23 December with daily preparation enabled. The 24 December SENSEX setup continues to use the [existing dated files and monitoring checklist](preopen-study.md). Preserve the read-only mount and the scheduled monitor. See [O1](phase-o1.md) for contract validation clocks, diagnostics and the 2027 calendar.

## Operation

1. Keep `ALPHAFORGE_ASTRA_OBSERVER`, `ALPHAFORGE_ASTRA_MARKET_INPUTS`, `ALPHAFORGE_ASTRA_LOCAL_WS` and `ALPHAFORGE_ASTRA_PREOPEN_STUDY` enabled. The additional backend switch is **`ALPHAFORGE_ASTRA_DAILY_PREP=1`**. It defaults off. Enable `ALPHAFORGE_ASTRA_LIVE_VIEW=1` to inspect the journal. The existing S5, coverage and expiry-book controls remain independent.
2. Start AlphaForge and sign in to Upstox before 08:45 IST. The task reads local session metadata. An existing session alone cannot certify the live feed, subscriptions or data entitlements.
3. In **Signal Journal → ASTRA Replay → Open live journal**, expand the coverage details for each index. Check the dated expiry, contract list, sign-in status, S2 history count, S6 member count, last check and any next retry. A missing or late catalogue blocks that index. A missing future gates the directional strategies.
4. Use the existing read-only `GET /api/option-engine/lab/signals?symbol=NIFTY&session=YYYY-MM-DD` endpoint or substitute `SENSEX`. Optional `as_of_ms` limits the result to checks recorded by that instant. The view reads persisted evidence only.

## Daily sequence

The [coordinator](../../backend/app/option_engine/daily.py) runs on regular sessions covered by AlphaForge's calendar. An unknown calendar year produces `CALENDAR_UNVERIFIED`. Review exchange holiday coverage before the year changes.

- From 08:45 until 09:14:50 IST, reuse each observer's first saved same-day master. Require its current expiry and front future. The old [manifest importer](../../backend/app/option_engine/manifest.py) remains independent and keeps its own open deadline.
- Check any operator input before starting and again before writing. Fill only absent sections. A rejected section retains its reason. An operator file or another process that has already pinned a section wins. Subsequent files cannot rewrite a pinned section. Supply overrides before the preparation window.
- Keep one expiring claim per index and session. Each attempt gets at most 120 seconds. Retry a missing master or sign-in after a minute and other incomplete work after three minutes, with a final shorter opportunity near the cutoff. Actual retries depend on completion and polling. No new automatic evidence is admitted at or after 09:14:50.
- The [reader](../../backend/app/option_engine/daily_sources.py) uses the same low-priority request budget as other ASTRA reads. A 429 response propagates the shared cooldown. Both indices reuse cash masters and corporate-action responses within each pass. There is no independent token renewal.
- Store compact validated sections in `astra_directional_manifest`. Only the shared session cache holds claims and the bounded history of readiness checks. Its existing expiry index removes these after the session close plus 30 minutes. The permanent observation journal retains decisions and evidence for replay. No raw download files are written to the project or operator directory.

| Journal status | Meaning |
| --- | --- |
| Waiting / Preparing | Awaiting prerequisites or working inside the preparation window. |
| Partially prepared | At least one section was locked in. Check remaining evidence and sign-in. |
| Blocked | The recorded reason identifies the failed dependency. Already valid sections are preserved. |
| Prepared | Both sections were pinned and a local Upstox session was present at the check. All intraday conditions still apply. |
| Preparation window missed | A recorded attempt remained incomplete when the automatic window closed. |
| No saved check | Evidence is absent or has expired. This cannot establish whether preparation occurred. |

## Evidence rules

**S2 · Prior days + WS.** The [cycle builder](../../backend/app/option_engine/daily_cycle.py) traces consecutive dated nearest-chain observations back to a matching expiry session. If incomplete it requests the [Upstox expiry list](https://upstox.com/developer/api-documentation/get-expiries/). Unsupported access, ambiguous prior dates or intervening contracts leave the study gated. No weekday inference is used.

The previous session's final spot minute selects a small fixed universe. A missing finalized warehouse reference can be read from [Upstox historical candles](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) for that exact day. Select the nearest central strike, preferring the lower strike on a tie. Include one ITM strike, ATM and three OTM strikes per side. These ten contracts belong to the current series. This list is independent of S5's opening shortlist.

The [history reader](../../backend/app/option_engine/daily_history.py) checks the exact token, expiry, strike, side, timestamp and receipt of each prior minute. For each affected contract it requests one prior date range per attempt, compares all overlapping candles and uses whole verified days. Stored zero volume needs confirmation because the importer can normalize missing values to zero. Missing minutes, conflicting values and empty traded sessions cannot pass. The first session after expiry needs no prior-minute history. The cycle retains its study label and live ranking requirements even then.

The digest covers the normalized payload. Five-minute groups preserve exact AVWAP numerators, volume, lows and closes. At evaluation time the full-chain rank, live OI comparison and existing strategy windows remain mandatory. Intraday movement outside the prepared strike range can gate S2.

**S6 · Daily NSE cash.** The [basket builder](../../backend/app/option_engine/daily_cash.py) checks the configured HDFC Bank, Reliance Industries, ICICI Bank, Infosys and Bharti Airtel ISINs against each index's full membership. It uses the same-day cached membership or the existing public resolver. SENSEX also requires matching listings on both exchanges and corroborated membership. Each of the five [corporate-action histories](https://upstox.com/developer/api-documentation/get-corporate-actions/) must be available and clear for that day. Unavailable data, changed membership, a conflicting date or an action on the session blocks this version.

Both local studies use NSE cash observations. Option contracts stay on their own venue. `daily_cash_v1` is a fixed membership study without an adjusted-weight claim. The older SENSEX `fixed_cash_v1` and strict weighted basket retain distinct identities.

**S1, S3, S4 and S5.** Preparation checks the master and highlights missing collection switches. S1 still needs current straddle and delta evidence. S3 and S4 still require same-day expiry, VIX, quotes and their separate intraday evidence. S5 retains the exact opening controls, including the complete shortlist and its own 09:19 traded bars. No historical data can repair today's opening gap. See [coverage and timing](phase-lm.md) and the [six-strategy validation matrix](phase-j.md).

## Verification and recovery

Code checkpoint `2190700`. The full backend run passed 8,281 tests with four expected implied-volatility edge cases in [test_greeks.py](../../tests/test_greeks.py). The final focused run passed 756 tests after the cache-status and scheduling refinements. These counts overlap. The final client run passed 438 React tests and 64 Node tests. The isolated production build compiled.

- [Preparation and replay tests](../../tests/test_astra_daily.py) use disposable MongoDB, synthetic sessions and isolated readers. [Cycle history](../../tests/test_astra_daily_history.py) and [membership checks](../../tests/test_astra_daily_cash.py) cover corrupted inputs independently. The journal and chart tests verify the shared signal ID, variant and option venue.
- A read-only rehearsal using saved 23 December data reproduced the existing ten SENSEX contracts and five verified cash names. The saved history contained 15,600 validated prior minutes. This checks compatibility with those inputs. Live provider availability and future strategy triggers remain unverified.
- For a rollback, omit the new switch on the next approved startup. Previously pinned observations and their variant interpreters remain available. Never rewrite a session to repair an earlier miss. Continue to use the existing operator import path where required.
