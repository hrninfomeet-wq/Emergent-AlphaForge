# ASTRA L and M · 23 December 2026

The observation release builds on `36cb500`. Phase L is `b4970e5` and Phase M is `004f915`. It adds no broker connection, execution route, order, paper trade, new database collection or raw tick archive.

## L · What coverage means

[WebSocket observer](../../backend/app/option_engine/local_ws.py) · [readiness](../../backend/app/option_engine/readiness.py) · [Phase K field semantics](phase-k.md)

- `ALPHAFORGE_ASTRA_COVERAGE=1` requires the shared observer and the local WebSocket switch. Default off. Lease the full dated list independently for NIFTY and SENSEX through the existing connected full feed. A late start can measure fields while the morning strategies remain blocked. Never manufacture a pre-open timestamp. The requested list includes one-sided wings but keeps the existing central pair checks.
- Limit each request to 200 keys and reserve 200 of the 1,500 working budget for other consumers. This is based on the [Upstox V3 feed reference](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/). Recheck the provider's limit before changing the budget. Under pressure retain existing owners, prefer nearby strikes where a trustworthy spot is available, and report the original denominator. Release only our own leases. Temporary viewer ticks do not opt an instrument into persistent recording.
- At a sealed boundary, `subscribed` counts keys in the manager's subscription set. This is not proof the feed delivered a value. `oi_seen` counts valid positive OI seen within four minutes. `delta_seen` counts valid delta within one minute. The CE/PE columns count fields with repeat observations. A changed value requires two distinct observations and an actual change. Frame, field receipt, change, connection and evidence cutoff remain separate. Strict timing still requires the original independent field source.
- `oi_pairs` compares repeated OI at a five-minute cut to the sample exactly fifteen minutes earlier, with the same connection and uninterrupted field baseline. Three earlier sets of continuity identifiers suffice. A restart, interruption or missing sample loses that comparison. A positive pair count alone cannot certify S2's ranking. Do not treat missing OI as zero or use the next series.
- Cache expiry remains session close plus 30 minutes. Preserve the verified decisions and their compressed evidence for audit. A missing session cache after cleanup cannot retrospectively prove morning readiness. Older receipts may have no side counts.

## Session checklist · Thursday 24 December 2026, IST

1. Confirm the normal Upstox session is valid and full stream is connected. Check the date and exact current contract in **Signal Journal → ASTRA Replay → Open live journal**. The existing observer starts looking for the dated master at 08:45. Before 09:15 verify **PREOPEN** for each index. SENSEX is expected to show **24 Dec, 0 DTE**. A changed contract list requires investigation. Never pin a weekday or advance to a later expiry as a fallback.
2. Review the [Phase J manifest contract](phase-j.md). S2 requires an attested prior expiry, complete cycle history, dated contracts, fresh OI ranking and uninterrupted comparisons. S6 requires five verified adjusted constituents, dated weights and matching bars. The input files are `SENSEX-2026-12-24.json` and `NIFTY-2026-12-24.json` in the read-only manifest mount. Missing sections gate their own strategies. A file delivered after open cannot make the session eligible.
3. Keep 09:15–09:25 for data collection. Check current-expiry S5 discovery and the exact traded 09:19 minute by the 09:20:10 deadline. Report valid over frozen and also the target of up to ten contracts per side. A smaller valid list is distinct from a twenty-contract result. A missing bar blocks the strict study. No LTP, later candle or expiry substitution.
4. At 09:30 check the first five-minute sample in the field table after observation processing. Compare both sides with the dated master, then look for uninterrupted 15-minute pairs from 09:45. S1 requires its eligible paired strikes, directional delta, complete opening history and confirmations. Strict and local paths remain separate. The timing mode describes the evidence, never a confidence level.
5. On expiry day check the 13:55 VIX filter, then the 14:00 SENSEX pair selection and actual quote/confirmation evidence. S3 and S4 stop accepting entries at 15:00 and 14:50 respectively. S4 needs matching OI, quote timing and validated Greeks. A coverage count cannot replace those checks. No new entries from 15:00. Retain the audit history after cleanup.

## M · Chart, journal and alerts

[Projection](../../backend/app/option_engine/live_view.py) · [API](../../backend/app/routers/astra_lab.py) · [client](../../frontend/src/lib/astraLive.js) · [live journal](../../frontend/src/components/journal/AstraLiveJournal.jsx)

- `ALPHAFORGE_ASTRA_LIVE_VIEW=1` requires the shared observer. Default off. GET `/api/option-engine/lab/signals?symbol=SENSEX&session=2026-12-23` accepts an optional millisecond `as_of_ms` in that IST session, capped at now. It checks saved steps, scope and exact contract identity. Historical projections do not poll. Corrupt receipts fail closed. Versioned view events are included only in new observation packets. Keep older non-S5 decisions in the original shared report. S5 uses its existing replay IDs and original timestamps, including observations before the shared engine started.
- The chart switch **ASTRA Live** on supported one- and five-minute charts defaults off. Spot charts place markers at the recorded index value. An option marker also requires matching token, date, side and strike. Hover or select a point for its reasons and evidence. Coincident points share a marker. The S5 layer and ASTRA do not double-draw the same signal. Option guides only show recorded levels. Unavailable stop, target, regime or fill values stay absent.
- The live journal shows recorded setups, arms, confirmations and invalidations where emitted, plus the latest strategy gate per mode, coverage, search, sort and JSON export. Read-only chart links resolve the receipt first. An exact one-minute candle is required and the user's chart layout is untouched. Historical OHLC can include trades later in that minute. The marker uses the original receipt time and price. A missing chart annotation is flagged separately and cannot discard the underlying strategy decision.
- Settings in this browser filter visible strategies, direction, states, timing mode and indices. They never modify engine thresholds or block recording. In-app alerts and optional sound are opt-in. Only newly seen signal IDs up to 60 seconds old can alert. Initial history is silent. Deduplication is per tab. Sound depends on browser permission. Foreground subscribers share one read per identical scope, normally every five seconds, with backoff on failure. A closed browser cannot notify.
- Phase M describes observations. It neither invents exits and realized returns nor estimates edge. Offline replay and its settings remain separate. Use the shared journal for strategy arbitration. It cannot rewrite an earlier S5 receipt.

## Checks and recovery

Phase L passed 131 focused checks. The full isolated backend rerun recorded 8,100 passes, four expected failures and 32 warnings. The final pre-open display adjustment and additional pre-open test were covered by a separate 96-test rerun. These counts overlap. React passed 414 checks in 48 suites, Node passed 64 checks and the production client compiled. The earliest full run exposed the new read-only route missing from the API allowlist and four replay inconsistencies across S5 CE and PE on both indices. The corrected route test still excludes order and mutation methods. The corrected projection preserves each S5 receipt at its decision timestamp.

Use [coverage tests](../../tests/test_astra_coverage_l.py), [receipt tests](../../tests/test_astra_live_view.py) and [shared client tests](../../frontend/src/lib/astraLive.test.jsx) to reproduce boundary and failure cases. Fixtures demonstrate reproducible decisions. They do not establish tomorrow's opening coverage or profitability.

For rollout, build the reviewed remote main revision in a clean source directory. Compare immutable S5 prefixes, both app fingerprints, stream restoration, market timings, shared replay, chart links and companion identities. Keep local installation evidence outside the repository. To withdraw broader subscriptions or the UI, disable the corresponding switch. The prior K3 pair is the original L/M rollback target. For the timing follow-up, the previous L/M pair is dded8ca. Never rewrite journal evidence or roll back the database to change an application image.

## Local timing allowance

The opt-in `ALPHAFORGE_ASTRA_TIMING_GRACE=1` switch requires shared and local observations. The current release enables it for observation only. Each local sample and corresponding field carries `local_grace_v1`. Replay reads the recorded policy. The previous limits still apply to saved observations without the tag. No new field timestamp is inferred. This change leaves the strict control, S3, S5, S6 and the no-entry windows unchanged.

| Local check | Original limit | With allowance |
|---|---|---|
| Delta age at the cut | 60 seconds | 65 seconds |
| OI age at the cut | 240 seconds | 245 seconds |
| Provider frame to local receipt | 5 seconds | 7 seconds |
| S4 option quote age and CE/PE receipt skew | 1 second | 2 seconds |

These are starting limits for research. The live journal shows counts of repeated fields outside the original age or lag limit. A receipt after the cut stays excluded. A feed break, inconsistent dated contract, mismatched OI/book publication, absent side, unknown policy, invalid price or insufficient depth still fails its check. S4 retains the identical field/quote timestamp and OI value requirements on each leg. No local observation authorizes a trade. A clock allowance cannot fix a late morning contract list or an incomplete S2 ranking.

At 11:30 IST on 23 December, the first deployment subscribed to all 376 NIFTY and 382 SENSEX contracts. The respective repeated OI counts were 360 and 267. Delta counts were 360 and 264. Both fields were available on the nearest 42 contracts per index. The recorded chain at 11:29:45 showed zero OI for 14 of the 16 missing NIFTY readings and all 115 missing SENSEX readings. The other two NIFTY calls had positive OI with zero reported volume. This independent diagnostic did not supply any strategy input.

The stream stopped and started at 11:37. The 11:30–11:45 comparison returned zero pairs, as required. Rechecking the four saved samples from 11:40 through 11:55 confirmed uninterrupted OI for 358 NIFTY and 267 SENSEX contracts, including all 42 nearest contracts per index. This evidence predates activation of the timing allowance.

[Boundary tests](../../tests/test_astra_timing_grace.py) cover accepted and rejected time limits, old receipts, independent controls, reconnects, full signal IDs and replay. Both indices generated delayed S1 and S2 fixture signals at 6.5 seconds of lag and S4 observations on two-second quotes. The final full backend run passed 8,118 tests with four expected failures and 32 warnings. A focused run passed 155 tests. Frontend verification passed 414 React and 64 Node checks plus the production build. These are software checks. Strategy profitability remains unproven.
