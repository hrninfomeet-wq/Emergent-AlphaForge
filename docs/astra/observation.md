# S5 · Current expiry and shortlist coverage · stages A–C

**[Phase I update](phase-i.md).** The later-weekly recorder is retired. With shared observation enabled, new sessions keep the full opening control and normally request only the selected call and put afterward. Earlier full-strip sessions and strict replay retain their original rules.

**23 December 2026 IST.** [Phase H](phase-h.md) combines the application sources. The current-expiry observer stays off by default pending a separate coverage check. No collection is scheduled by this change.

[Independent recorder](../signal-lab/s5-capture.md) · [Integration scope](#integration-scope) · [Acceptance record](#acceptance-record)

## Which contract can produce an observation?

| Session in test fixtures | Eligible underlying | Required expiry | Excluded |
|---|---|---|---|
| Tuesday 22 December 2026 | NIFTY 50 | 22 December 2026 (DTE0) | Every later NIFTY series, including 29 December |
| Tuesday 22 December 2026 | SENSEX | 24 December 2026 (DTE2) | Every later SENSEX series |
| Thursday 24 December 2026 | SENSEX | 24 December 2026 | Every later SENSEX series, including 31 December |
| Other regular sessions | Each index independently | Earliest listed expiry on or after the IST session | All expired and later series |

**Confirmed:** The [dated contract checks](../../tests/test_option_engine_terms.py) and [observer fixtures](../../tests/test_option_engine.py) cover expiry and non-expiry sessions. [Resolve the date](../../backend/app/option_engine/terms.py) before filtering by price or strike. Count trading days using the project calendar. Follow the listed date even when the expiry shifts or a monthly contract replaces a weekly one. Require consistent exchange, underlying, side, strike, token and expiry. An earlier known listing vetoes a rolled active book. If the chosen series is unusable, skip that index for the day. Never substitute next week.

**Separate studies.** Dot's original `nifty-s5-inputs-v1` selects a strictly later weekly expiry. The optional reader can annotate the opening with the IDs, dates, times and counts already visible in that study. A later expiry appears as `NOT_DTE0`. Neither its prices nor its subscription are used here. Failure to read those diagnostics cannot enable or veto an observation.

## What the observer actually measures

The current study is `s5-current-close-v2`. It measures the first qualifying close crossing per side. It models no account, position, order, fill, reversal, exit, return or profitability. The other strategies, delta selection, two-second hold and overnight mode remain outside this release.

| IST | Rule | Failure behavior |
|---|---|---|
| 09:15 onward | Read an existing dated index tick with the session open and previous close, plus a local ingestion clock. Reject an absolute gap strictly greater than 0.75%. | Missing open or prior close, or excess gap, closes the study for that day. |
| 09:17:00–09:18:40 | Resolve the nearest listing and freeze the first qualifying snapshot for that date. Require master evidence known by capture and at most ten seconds to receipt. Rank each side by distance to its midpoint, lower strike, then token. Keep up to ten CE and ten PE per index. | A conflicting date, duplicate, unmapped in-band contract or empty side prevents opening. If fewer than ten qualify on a side, retain the smaller set. Never pad it. |
| 09:20:10 | Use the completed 09:19–09:20 minute only. Require a final spot close and valid, traded OHLCV for every shortlisted contract, received by the deadline. Freeze one CE and one PE independently using the reference band and the same tie-break. | No replacement using 09:20, chain LTP, stale candles or later downloads. Record missing keys, counts, failure reason and unknown inputs where applicable. |
| Each subsequent minute, ten seconds after close | Check the two pinned contracts and closed index minute. Compare integer paise using `2 × close ≥ 3 × base`. Show the mathematical threshold to half a paise when needed. | A missing or late minute is retained as a gap. The affected pair needs an observed below-threshold close before a later crossing can qualify. Starting after the opening minute cannot recreate the opening. |
| 09:25 inclusive to 14:00 exclusive | A fresh upward crossing can produce one observation per side. The 09:24 candle can first confirm at 09:25:10. Discovery and early crossings are recorded during the opening block. | An early breach cannot queue a signal at 09:25. It needs a reset and new crossing. No 14:00 or 15:00 signal. Both directions can be observed together without allocating capital. |

| Underlying | Discovery LTP | Reference close | Target midpoint |
|---|---|---|---|
| NIFTY | ₹25–125 | ₹50–75 | ₹62.50 |
| SENSEX | ₹65–350 | ₹130–220 | ₹175 |

**Research choices.** The SENSEX discovery band is a provisional wider screen around the specified reference band. Both shortlists and the paired completeness rule are deliberately conservative. Exact listed prices are compared against the mathematical threshold. Tick rounding for any future executable order requires dated exchange terms. Never reuse these observation parameters as execution defaults.

## Evidence, state and API

| Stage | Code and contract |
|---|---|
| A · inputs | [Warehouse evidence](../../backend/app/option_engine/evidence.py) uses `chain_snapshots`, `option_contracts`, `ticks`, `candles_1m` and `options_1m`. The separately enabled [collector](../../backend/app/option_engine/capture.py) supplies the pinned list and option bars. A frozen choice can include a completed index quote in the same batch. Both modes need a locally timed opening index tick. Never switch sources in response to a gap. |
| B · decisions | [Coordinator](../../backend/app/option_engine/coordinator.py), [checks](../../backend/app/option_engine/features.py), [S5 rule](../../backend/app/option_engine/strategies/s5.py) and [events](../../backend/app/option_engine/events.py) consume one sealed input per clock step. Record the decision time after reads. |
| B · recovery | [Journal](../../backend/app/option_engine/journal.py) writes only to `option_engine_observations` when enabled. One document per version, symbol and day uses the existing unique MongoDB `_id`. Each successful append atomically adds the input and emitted events and advances the last-minute checkpoint. A losing writer cannot overwrite that minute. No legacy journal purge or TTL applies. |
| C · inspection | [GET routes](../../backend/app/routers/option_engine.py) expose `/api/option-engine/snapshot` and `/api/option-engine/replay`. Supply `symbol`, optional IST `session` and optional inclusive `as_of_ms`. Both validate the visible prefix using [the same reducer](../../backend/app/option_engine/replay.py). Replay returns regenerated records and a verification flag. An empty prefix is unverified. A mismatch returns HTTP 409 and no signals. Verification concerns stored normalized inputs, never external market truth. |
| C · charts | On a 1m or 5m NIFTY or SENSEX chart, enable [S5 current expiry](../../frontend/src/components/charts/S5Observations.jsx). Show spot in index points and premium only on the exact dated option. Mark the candle containing the decision. Never shift to a previous candle to fill a gap. Identical index points share a marker. The inspector lists both legs. |
| C · journal | [Signal Journal → Engine](../../frontend/src/components/journal/EngineLane.jsx) filters a session by side and status. Open a crossing, follow its opening reference and replay through the decision. The deployment journal and its retention effect are unmounted on Engine links. |

### Shortlist capture and coverage

1. At 09:17 IST read the [Upstox active contracts](https://upstox.com/developer/api-documentation/get-option-contracts/) for each index. Check earlier known dates and ambiguous tokens. At 09:17:54 look for an existing timely chain captured after this book arrived. Only when absent, request the [chain for the exact pinned expiry](https://upstox.com/developer/api-documentation/get-pc-option-chain/). Freeze before 09:19.
2. For each minute ending 09:20 through 13:59 inclusive, queue all frozen keys in one [OHLC Quotes V3](https://upstox.com/developer/api-documentation/get-market-quote-ohlc-v3/) batch per index from close plus one second. Use `interval=I1`, join by `instrument_token` and require `prev_ohlc` with the exact minute start, coherent prices and positive option volume. Ignore forming candles. Retry outstanding keys at most once from plus five seconds, subject to the shared budget. Never retry a rate limit or authentication failure within that batch. Seal by plus ten seconds.
3. Claim one document per version, index, session and slot in `option_engine_current_inputs` before a provider request. Keep the frozen identities, timed attempts, accepted bars and per-key failures. A second worker cannot replace an existing claim. Reject unsealed and late evidence. Leave the shared quote stream, warehouse and Dot's records unchanged.
4. All shortlisted bars must qualify at the reference. With 19 of 20, record a skip. After selection only the two pinned legs and spot govern a crossing. Continue collecting the entire shortlist through 13:59 even if the study finishes early. Keep missing bars in the denominator.
5. The chart and journal distinguish the decision inputs (e.g. 2 of 2 usable) from capture (e.g. 19 of 20 received). `capture_summary` covers slots through the visible decision, subject to the replay cutoff. Audit the input documents separately for minutes after the final decision. A full window has 280 slots per index, or 5,600 contract-minutes for a 20-contract list.

## Opening diagnostics and evidence policy

**Operator report, 22 December at 11:03 IST.** Dot's separate NIFTY recorder reported 104 of 104 minute slots, 2,065 of 2,080 valid bid/ask samples, 104 of 104 VIX samples and 14 of 20 exact 09:19 option candles by 09:20:10. Its expiry was 5 January. These are reported counts for another series, not measurements of current-expiry coverage. Six missing bars would disqualify a twenty-contract opening. The counts alone cannot identify why those bars were missing.

Filter the shared chain **before** sorting. Require the correct symbol, key, source, session and both requested and actual pinned expiry. Require capture after master receipt and receipt between capture and the earlier of capture plus ten seconds, query time and the discovery cutoff. If none match, allow a single bounded exact-expiry chain read. Reject invalid returned legs. The warehouse-only mode makes no extra request.

| Diagnostic | Interpretation |
|---|---|
| `MISSING_TOKEN`, `DUPLICATE_TOKEN` | No unique quote for the requested token |
| `MISSING_PREVIOUS_BAR`, `WRONG_OPTION_MINUTE` | No completed previous candle or its timestamp is wrong |
| `ZERO_VOLUME` | A bar exists but it has no positive traded volume |
| `INVALID_OPTION_VOLUME`, `INVALID_OPTION_OHLC` | Invalid values, including missing volume or inconsistent prices |
| `OHLC_TIMEOUT`, `LATE_OHLC`, `LATE_CAPTURE` | Request timed out, response arrived too late or the batch missed its seal deadline |
| `MARKET_BUSY`, `RATE_LIMITED`, `BUDGET_EXHAUSTED` | A priority reader is active, a cooldown applies or the shared lease cannot be obtained in time |

The opening failure receipt includes per-attempt issues on a timely sealed batch. A late or unfinished write cannot pass the decision cut. Inspect the separate capture document for subsequent diagnostics without revising the decision. A valid earlier attempt wins. The first failure may differ from the last, so keep both. A 19-of-20 opening skips even if the cheapest option arrived. No partial-universe study is enabled. Any future alternative needs its own version and denominator.

**Trade-tick fallback rejected.** [The feed normalizer and persistence key](../../backend/app/upstox_stream.py) lose clock provenance and can overwrite distinct trades sharing a timestamp. The regression test demonstrates this with two different prices and the same write key. A book sample, LTP, cumulative day volume or a later download cannot establish the traded minute. The observer records `TICK_TAPE_UNPROVEN` on an incomplete opening and never requests a substitute. A future adapter would need an exact dated identity, an uninterrupted exchange trade sequence with unique IDs and both boundary watermarks, positive quantities reconciled to independently bounded volume and local receipt by the decision cut. A disconnect, truncation, ambiguous sequence or late watermark would veto it.

### Concurrent market reads

[The budget](../../backend/app/option_engine/budget.py) shares one conditional MongoDB lease across both indices and workers on the same database. It spaces ASTRA GET starts by at least one second. The two per-index slot claims allow at most four OHLC GETs per minute combined, including targeted retries. A lost lease expires after eleven seconds. An unsealed input claim stays unusable. Budget waits reserve 350 ms for sealing. These are conservative application choices, not exchange limits.

Existing authenticated reads and the independent recorder's market transport run first. In-process pressure is advisory and does not cover unrelated clients outside this server. ASTRA never delays those readers or changes their retry policy. A capture [HTTP 429](https://upstox.com/developer/api-documentation/rate-limiting/) suppresses both indices for at least 60 seconds and honors a longer valid Retry-After. The shared cooldown survives a process restart. A lost write, clock skew between hosts and real provider latency still require isolated operational validation.

## Optional decision audit

[The kernel](../../backend/app/option_engine/kernel.py) appends `astra-observation-v1` market, regime and arbitration events alongside the unchanged S5 event identifiers. The audit mode is fixed at the first checkpoint. Retries cannot add another step. Replay regenerates the visible prefix, compares every event and checks the saved state at the end. An audit mismatch returns HTTP 409 without signals. Both GET endpoints expose `audit` and `strategy_state` only for audited sessions.

- Preserve both raw CE and PE observations. An opposite-side conflict selects neither direction. Same-side agreement records the contributing strategy IDs. A repeated identical ID is counted once, a conflicting reuse fails closed, and an empty candidate set stays empty.
- S5 is the only chart signal producer. The active observer supplies no external regime frame. Its timing, expiry and missing-data flags remain visible with direction unknown. The audit shares S5's session boundary and ends when the observer ends.
- [S1 and S6](../../backend/app/option_engine/strategies/research.py) are offline setup checks for sealed five-minute feature fixtures only. S1 requires consecutive fixed-pair observations, leg VWAPs, volume, directional contribution, opening-range futures confirmation, delta, breadth and VIX. S6 requires a dated five-member basket, prior six-bar extremes, a break then a later failed break, frozen pair, VWAPs, futures and VIX. These checks consume prepared features and cannot certify the upstream source or full strategy. Missing or late inputs prevent a setup. Neither has a live adapter. Neither can create a chart signal or order.
- S2 requires timed OI and anchored VWAP. S3 requires expiry structure, range and book evidence. S4 requires matched theta inputs and synchronized quotes. All three remain gated.
- A shared chart point opens a leg choice. The link pins the original event, token, expiry, strike, side, DTE, decision time and replay cursor. A conflicting receipt cannot stand in for the selected leg. The journal links to that leg's exact reference. [Kernel tests](../../tests/test_option_engine_kernel.py) exercise restart, prefix replay, changed input, conflict, missing data and order-path isolation.

## Disabled state and rollback

The [version and switches](../../backend/app/option_engine/config.py) are separate from Dot's capture flag. No switch was set for the running application. No database migration, automatic order trigger or startup subscription is included.

| Setting in a future reviewed environment | Effect |
|---|---|
| All flags absent | No worker or database read. The API returns a disabled response. Chart switches start off. |
| `ALPHAFORGE_S5_CURRENT_OBSERVER=1` | Read existing evidence and append observations. Reads default on. Warehouse coverage depends on the local master and available bars. |
| `ALPHAFORGE_S5_CURRENT_CAPTURE=1` | Requires the current observer too. Add the isolated shortlist batches using the existing authenticated GET transport. No new login, order route or streaming subscription. |
| `ALPHAFORGE_S5_CURRENT_INDEX=1` | With both current workers on, include one index key in each OHLC batch. Freeze this mode at discovery. A missing or wrong index minute blocks the decision without a warehouse substitution. |
| `ALPHAFORGE_ASTRA_AUDIT=1` | Opt into versioned decision audit alongside S5 when the observer starts a new session. No extra data requests. |
| `ALPHAFORGE_S5_CURRENT_READS=0` or `1` | Override read access independently. Without an override, legacy `ALPHAFORGE_S5_DTE0_READS=1` still enables inspection. When no v2 receipt exists for that session, replay can read `s5-dte0-close-v1`. |

Neither the old observer flag nor Dot's `ALPHAFORGE_S5_CAPTURE` enables the new workers. For a reviewed rollback, turn off both current workers and explicitly disable current reads at an approved restart. Retain dated receipts. Hiding a chart layer affects only that view. Preserve the original recorder hooks and runtime overrides during any future merge.

## Integration scope

This candidate is based solely on `65a7e2c`. The development line started with nine commits above local `b47e0c0`, which already contained 118 commits outside the remote branch. No merge parent brings those commits into this candidate. Only the observation path, tests, immediate dependencies, recorder and these handoff entries are in scope. The original design assessment and worktree-specific findings remain on the development branch.

| Local candidate commit | Scope and evidence |
|---|---|
| `30a7fe8` | Independent recorder copied byte-for-byte from the original working files with its tests, documentation and exact startup and shutdown blocks. Adds the minimum supporting market reads, as-of candle reader, single-key tick lookup and opt-in initial-snapshot marking. |
| `3bfaab8` | Current-expiry capture, read-only routes, versioned decision audit, opt-in closed index quote and regression fixtures. Preserves original server hooks. |
| `73d02e0` | Adapts S5 to the base chart surface. Includes the time helpers, cancellable reads and Jest alias required here. No unrelated terminal upgrade. |
| `cee1d97` | Displays arbitration only for the matched receipt. Adds the trade timestamp collision regression. |
| `6c5c82a` | Gives existing readers priority over the ASTRA collector, including the recorder's independent market helper. |
| Documentation checkpoint | Adds this operator guide and appends only ASTRA entries to the base work board and learning log. |

### Base-specific limitations

- The base's [index roller](../../backend/app/live_candle_roller.py) does not stamp the finality and availability used by the [strict reader](../../backend/app/candle_versions.py). For an approved isolated capture trial on this base, use the opt-in batch index source together with the current observer and capture flags. An ordinary warehouse bar without the metadata is ineligible. Dot's original recorder still uses the strict reader for its own opening spot diagnostics. Historical gaps there are possible. Do not infer a valid close from a query succeeding.
- The base chain writer lacks a receipt stamp. Untimed snapshots are excluded. A dated GET is the bounded alternative. The current application and its original providers were never used for testing.
- The base chart has no built-in bar replay control. Chart reads use the workspace clock and the Engine journal supports cursor replay. An explicitly supplied replay frame uses its own bars. The wider replay workspace remains on the development line.
- On the original checkout, preserve all pending edits. In particular, leave the recorder's existing task and cancellation intact. Do not replace the original board or log with the older base copies. The candidate adds the two S5 tasks independently and carries no unrelated pending source, runtime settings, captured data or rollout scripts.
- The recorder Python module and its test already end in an extra newline. The exact copies preserve those bytes. All other files must pass the default Git whitespace check.

## Acceptance record

**Confirmed:** The current-expiry selection and full shortlist path remain in place. Reliability work starts from `bbc7731` and the development code checkpoint is `20d7173`. The separate integration candidate starts at `65a7e2c`. The original dirty checkout remains outside both branches.

| Check | Offline result |
|---|---|
| Python | 365 selected tests passed on the integration branch. Four existing IV cases were expected failures and three warnings remained. Providers, time, in-process routes and BSON-backed stores were simulated. |
| Frontend | 209 tests passed across 28 Jest suites, plus 56 Node tests. The optimized local build compiled with bundle-size and dependency notices. |
| Browser | A Playwright check of the isolated integration build used a synthetic NIFTY session. The selected 09:25 PE followed its exact decision cursor to the journal, showed the CE/PE conflict and opened the matching 09:20 reference. No write request was observed. |
| Full windows | [Capture tests](../../tests/test_option_engine_capture.py) exercised separate NIFTY and SENSEX expiry fixtures. Each produced 5,600 distinct contract-minute pairs over 280 slots. A separate 19-of-20 opening produced a skip. These synthetic checks do not measure provider latency. |

The test entry points are [dated terms](../../tests/test_option_engine_terms.py), [observer and API](../../tests/test_option_engine.py), [chart scope](../../frontend/src/components/charts/S5Observations.test.jsx), [marker interaction](../../frontend/src/components/charts/ChartCanvas.test.jsx) and [journal isolation](../../frontend/src/components/journal/EngineLane.test.jsx). Repeat with disposable fixtures and no production credentials. Do not start AlphaForge to run these checks.

## What still blocks a market claim

**Confirmed:** The base lacks versioned spot candles. A true contract listing does not establish complete prices. This candidate has only synthetic verification.

**Risk.** A stale master, delayed previous bar, zero volume, missing index candle or slow write can prevent admission. A provider that omits the nearest series without any earlier local evidence can make its active book look complete. Reconcile against an independent dated listing before relying on results. Report missed minutes and rejected days alongside observations.

**Pending after Dot finishes and integration is approved.** Check the actual expiry and rollover for each index. Compare the frozen keys with every receipt, including the 09:19 bar, and measure latency and shared request limits. Validate restart, contention and replay against disposable MongoDB. Never loosen the cut, discard missing candidates or substitute a later expiry to improve coverage. The branch makes no claim about fills or strategy returns.
