# ASTRA | 28 December 2026 closing report

**Keep ASTRA in paper mode.** The only master call, NIFTY S5, lost ₹3,107.14 in the one-minute simulation after costs. A separate NIFTY Range reversal TEST gained ₹2,187.53 on the same pricing convention. SENSEX had no confirmed call. These are two distinct observations. Neither establishes profitability or a fill. No thresholds, settings, orders or services were changed by this observation.

[Strategy counts, timing distributions, chart coverage and Flow by build](2026-12-28-observation-evidence.md) · [Measurement protocol](signal-latency.md) · [Opening rules](../ASTRA_OPENING_RANGE_2026-12-28.md). Times are IST. The second build starts at 10:11:24.413 for grouping by decision time.

## Paper outcomes and on-chart evidence

Confirmed against the original journals, dated contracts and 15:53 supplements. The warehouse returned ENTRY_GAP for both TEST entries and ENTRY_UNPRICED for S5. Those outcomes remain unpriced there. The separate Upstox intraday series priced only those already recorded contracts. Each model uses one lot of 65, adverse slippage of ₹0.05 per side at the base setting, modeled charges including ₹20 brokerage each side, and next-open execution after a trigger. Stress uses two ticks per side. All values below are rupees, with net values converted from integer paise. Both contracts expire 29 December.

| Rule and strike | Entry | Exit | Gross per lot | Costs | Net per lot | Stress net |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| S5 master 25,300 CE | 10:21 at 112.65 | 12:13 at 65.75, stop | −3,048.50 | 58.64 | **−3,107.14** | −3,113.63 |
| Range reversal TEST 25,200 CE | 10:11 at 86.15 | 10:17 at 120.80, target | 2,252.25 | 64.72 | **2,187.53** | 2,181.03 |
| Same TEST delayed one minute | 10:12 at 88.10 | 10:17 at 120.80, target | 2,125.50 | 64.78 | 2,060.72 | 2,054.23 |

**S5 master.** At 10:20:10.011, s5-current-close-v2:NIFTY:2026-12-28:620:CE:signal selected NSE_FO 63920. The closed premium was ₹106.45, floor ₹69.20, trailing exit with no fixed target. One observation-only master group, no pending group. A separate one-lot offer check saw ₹108.15 initially, a ₹108.30 limit and three qualifying later samples down to ₹106.10. Offers cannot establish execution.

The passive record contained 9,237 bids with zero recorded gaps. First ₹108.65, peak ₹153.30, low ₹98.55. That gives ₹46.85 favourable and ₹7.90 adverse per unit relative to the closed premium. At 10:51:40.928 a ₹149.05 bid moved the floor to ₹106.45. At 11:59:00.930 a ₹106.35 bid touched it. This is an observed stop touch. A temporary drop from 5,951 to 2,949 in an earlier cutoff view came from reconstruction at the last transition. Final ledger and quote counts agree.

**Why the exits differ.** The bid observer's 1.4× trigger was ₹149.03. The later model entry implies ₹157.71. The observed peak bid exceeded only the lower threshold. Bid ticks and one-minute traded prices can also differ. Use a common reference, clock and price source when comparing exits. Do not optimize against the apparent difference or infer an exit price from the touch.

**NIFTY Range reversal.** Seven no-setup checks preceded the 10:10:10.511 event forward-setups-v1:NIFTY:2026-12-28:failed on NSE_FO 63821. The suffix identifies a failed breakout. Two HTTP 503 checks left the fresh marker unverified. At 10:11:49 the replacement helper verified “TEST BUY CE · past” and opened the reasons on both one-minute panes. Marker prices matched the 10:09 one-minute candle on both panes, index 25,181.10 and option ₹87.95. Both showed ₹87.95 reference, ₹70.40 stop and ₹123.15 target. No correction was needed. The test did not enter master consensus.

**SENSEX Range retest.** All 60 checks through 14:30 returned no setup. No missing or invalid observations, no recorded call, no price or chart sample to score on either pane. These isolated TEST draws are separate from latency samples and the operator's screen.

## Six-strategy review

Confirmed against 340 of 340 scheduled journal rows in each strict and local lane for each index, without duplicate cuts. A recorded rejection may be a missing input. The local lane uses additional timed WebSocket evidence. It must not overwrite the strict record. S3 and S5 have no independent local decision series here.

| Rule | NIFTY | SENSEX |
| --- | --- | --- |
| S1 | Strict blocked on 61 futures prefixes and 2 timed deltas. Local 12 gaps, 6 warmups, 41 no expansion, 3 delta out of band, 1 direction failure. | Strict 63 futures gaps. Local 9 conflicts and 47 missing, 5 warmups, 2 no expansion. |
| S2 | Strict 57 futures gaps. Local 11 futures gaps, 4 incomplete ranks, 10 warmups and 32 no reclaim. | Strict 57 futures gaps. Local 50 futures gaps, 2 first-cycle checks, 4 no reclaim, 1 outside top three. At 12:15 the 82,200 and 82,100 puts ranked 6 and 11 of 268. |
| S3 | 60 ineligible checks. Expiry 29 December. No shadow test. | 60 ineligible checks. Expiry 31 December. No shadow test. |
| S4 | 50 ineligible per lane. No expiry test. | 50 ineligible per lane. No expiry test. |
| S5 | 11/11 opening contracts valid, 5 CE and 6 PE. Of 280 checks, 1 reference, 278 watching, 1 confirmed. | 17/20 opening contracts valid, 8 CE and 9 PE. Three missing previous bars blocked the reference. Later rules untested. |
| S6 | Strict 54 futures gaps. Local 9 gaps, 1 warmup, 38 no divergence, 2 arms, 2 waits and 2 expiries. The 25,300 PE armed at 13:05 and 13:55. Neither confirmed within 10 minutes. | Strict 54 futures gaps. Local 47 futures gaps and 7 basket gaps. Missing early member minutes and a 09:44 shared-stock OHLCV disagreement need reconciliation. |

NIFTY S5 primary data had 499/569 valid inputs. Continuity covered 35 disrupted checks (20 rate-limited and 15 busy) with 14 closed REST and 21 WebSocket observations, with none skipped. S5 watch-state counts above differ from discrete WATCH markers. There was no SENSEX winner or bid path to assess.

## Market data and recovery

Confirmed from 23 checkpoints excluding PENDING. Upstox was signed in at 08:24 and 08:50, unexpired through the close. All 20 open samples were connected with stream age 0–0.1 s. Both dated masters were ready with the front future, 5 pinned cash members and 10 cycle keys each. The fall from 945 to 54 subscriptions at the 14:51 check followed the 14:40 non-expiry lease end. At 15:53 the stream was stopped with 54 keys listed. Each local strategy snapshot had zero active subscriptions after its lease ended.

- **NIFTY** had 217 REST and 298 WebSocket traded futures minutes, 307 distinct of 344. Of 33 saved five-minute windows, 26 were partial. Independent timely rows covered 23 tails. Seventeen were redundant and six supplied eight additional traded minutes, enabling six S1 evaluations that rejected on rules. After the switch 47/54 local S1 cuts had sufficient inputs.
- **SENSEX** had 19 REST and 31 WebSocket traded futures minutes, 31 distinct of 344 plus five explicit flat minutes in the minute sources. Of 45 saved windows, 35 were partial. Only three tails were covered, adding six traded and four quiet rows. Only 10:25 reached S1 pair warmup. At 11:00 and 12:25 earlier bars were missing. At 10:30 four of five bars were still present at +8.448 s, with the last zero-volume minute arriving at +26.397 s. Only 7/54 second-build local S1 cuts had sufficient inputs. No silent minute was manufactured.
- **Coverage limits.** Saved fallback windows contained 0 NIFTY and 97 SENSEX quiet rows, a separate series that cannot simply be added to the minute counts. Across both indices spot was present in 303/344 REST and 344/344 WebSocket minutes each. The appendix lists each cash input. S2 core prior history was available. NIFTY's extra reserve had 0/16 usable, one unavailable and 15 deferred.
- **OI and delta.** Both had 63 uninterrupted field samples. At 14:40 NIFTY subscribed 376/376, OI seen 358, timed pairs 356, delta 344. SENSEX subscribed 536/536, OI seen 249, pairs 249, delta 235. Both had pairs on 54/57 S2 cuts. At 10:15, 10:20 and 10:25 there were none, with earlier gates already blocking. No OI veto appeared among 64 NIFTY and 10 SENSEX comparisons. No Greeks were reconstructed.
- **Rank snapshots.** SENSEX had 57 complete chain ranks. NIFTY sealed 51, with five rate limits and one busy result. Four blocked S2 at 13:15, 13:25, 13:40 and 13:45. Two other cuts failed futures checks first.

## Paired display, build change and Flow

Confirmed against the paired release record, helper PIDs, latency receipts, forward draws and shadow records. All 539 original fingerprints matched after the switch and at close. No strategy journal cuts were lost. A missing 10:12 spot input left the rolling regime incomplete through 10:26 on both indices. Both recovered at 10:27.

| Pair | Health and limits |
| --- | --- |
| 67f06d28 / main.5e34be69.js | PID 16864 ready 08:24:46.142, last sample 10:10:42.419. NIFTY option lookup timed out. 55 degraded samples and 1,516 read failures. No original monitor option frame verified. The personal chart separately recorded one NIFTY option setup frame. |
| dc1680f5 / main.52eabd92.js | Backend and frontend started at 10:11:24 IST. PID 19064 ready 10:11:46.709, leaving 64.283 s between monitor samples across the switch. Closed 15:30:59.797. 334 running and 5 degraded samples, zero read, write or page errors. Two stale checks on both indices at minute boundaries and three on SENSEX at 15:13, 15:17 and 15:18. No active call identified at those checks. |

**NIFTY.** S5 waited 10,011 ms from candle close to decision. Availability followed 4 ms later and master projection 697 ms after decision. The one-minute monitor received the event 608 ms after availability on both preselected panes. First native frame estimates were 722 ms on the index and 723 ms on the exact option from decision, or 10,733 and 10,734 ms from close. The personal five-minute index received it after 606 ms from decision, with a first eligible frame estimate after 166,102 ms. No matching personal option receipt. From 10:36:56 to 14:05:13, 64 personal index IDs (40 EARLY, 10 WATCH, 12 INVALIDATED, 2 armed) had no eligible frame recorded. The independent one-minute monitor recorded all 64 on each pane. The personal tab's asset, filters, viewport and candle eligibility remain unresolved. These measurements cannot prove what appeared on the physical screen.

**SENSEX.** The one-minute monitor measured six index setup frames and three newly opened exact-option frames. Other options were untested. Neither personal pane had measured events. No WATCH, EARLY, INVALIDATED, S3 shadow or confirmed signal was available to time on SENSEX. The appendix separates preselected from newly opened options, real charts from the monitor and native estimates from badge draws.

**Flow shadow.** All 78 NIFTY and 6 SENSEX eligible producer IDs matched their shadow records, including every measured qualifying chart event and the one master winner. Zero mismatched or missing IDs. The six original NIFTY setups lacked uninterrupted book evidence. After the switch all 72 NIFTY and six SENSEX records had premium and book evidence. SENSEX supplied setups only. Invalidation is outside the shadow producer set.

For S5 the premium rose ₹11.05 versus ₹6.72155 from prior signed delta 0.5555 × 12.10 points, excess ₹4.32845. Chain age was 24,923 ms, book age 881 ms. Bid/ask ₹107.90/₹108.15, spread 23.12 bp, one lot available both sides, bid did not persist, opposite leg faded. Queue imbalance 0.0594, opposite −0.1212, depth −0.3484. The diagnostic finished 1,725 ms after availability, after both monitor frames. No evidence of an extra vote, altered alert or blocked decision. A causal timing effect or predictive edge cannot be measured from this sample.

## Priorities and risks

1. **Reproduce the five-minute frame gap** with the event clock, active bundle, bar range, filters and visibility recorded. A fast receipt can coexist with a late or missing marker.
2. **Protect the shared quote budget.** Confirmed from backend logs, 1,402 HTTP 429 response lines across six bursts involved four GLOBAL_INDEX header symbols on /v2/market-quote/quotes. Counts were ^N225 445, IXIX 433, ^HSI 292 and ^GDAXI 232. These are log lines, including retries. Likely contributor to the NIFTY interruptions because the two-second header cache shares the client's cooldown with ASTRA. This does not explain every gap. Defer or cache nonessential header reads under pressure and audit retries before changing any strategy rule.
3. **Resolve missing SENSEX opening and futures evidence** before judging S1, S2, S5 or S6. Keep late revisions out of past decisions. Compare S5 bid and minute paths on common entry assumptions before any tuning. Keep Flow and standalone TEST calls observational.

Saved under %LOCALAPPDATA%/AlphaForge/astra-checkpoints/2026-12-28, including the 15:53 master, latency and forward snapshots, monitor.ndjson, forward.ndjson, forward-supplement and s5-supplement. Both supplements completed before the 16:15 cutoff. Release evidence is in %LOCALAPPDATA%/AlphaForge/releases/20261228-astra-futures/after.json. Use the saved measurements for this date.

## After-close release audit

**Decision for 28 December.** Continue paper validation. No approval for real orders. The NIFTY master and TEST each supplied one priced observation with different strikes and exits. SENSEX supplied zero calls in either category. Keep the S5 result, separate TEST result and unpriced warehouse rows above unchanged. No bid series was measured for the TEST. No proof of execution, daily expectancy or predictive power.

### Reversal Zones

The installed main.52eabd92.js passed eight isolated browser checks with the actual clock and completed 28 December chart history. Both Classic and Index + Option showed the 29 December 2026 preview on 1m and 5m for both indices. The app calendar covers 2026, with no closure on Tuesday 29 December. For each index 375 consecutive one-minute candles from 09:15 to 15:29 and 75 five-minute candles produced identical session OHLC. The 180 earlier daily bars ended on 24 December. All four views per index had the same six cards, visible canvas labels and no stale cue. This check used the installed assets, with a temporary profile and only chart and calendar reads. It excluded accounts, real streams and writes. The earlier holiday simulation on main.a6ab9322.js remains a separate test.

| Index | Open | High | Low | Last one-minute close | Calculated pivot | Grade A band containing pivot |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIFTY | 25,280.80 | 25,373.55 | 25,163.55 | 25,351.20 | 25,296.10 | 25,289.95–25,311.68 |
| SENSEX | 82,198.13 | 82,570.60 | 81,864.40 | 82,458.30 | 82,297.77 | 82,248.46–82,322.04 |

The pivot is the mean of high, low and last minute close. Separately, the same-day daily chart endpoint returned closes of 25,390.65 and 82,519.08 respectively. These differ from the minute tape. The preview uses the complete tape by design. This check establishes consistency with that tape only. An official exchange close and the next session's actual opening display were not verified.

### What the saved clocks establish

- **10:12 spot.** The warehouse bars ending at 10:12 became available at 10:13:28.661 on NIFTY and 10:13:30.462 on SENSEX. Re-evaluating the original cutoff with the stored versions produced missing-minute results for both regime calculations through 10:26. Both were complete at 10:27 when the minute rolled out. The separate market-input records had matching OHLC from WebSocket at +245/+645 ms and REST at +3,084 ms on both. The gap was specific to the regime reader. Do not backdate the warehouse repairs or change the frozen classifier. A future substitution needs proof of timely sealing, identical scope and deterministic arbitration.
- **10:30 SENSEX future.** The saved four bars arrived at +4.160 s. The earlier one-off comparison still had four at +8.448 s. The flat fifth row with zero volume arrived at +26.397 s, outside the ten-second allowance. The blocked observation stands.
- **Selected option.** The 31 December 82,300 CE (BSE_FO 821721) had its setup frame at 10:25:10.877 after the index frame at 10:25:10.796. At 10:30:42.401 and 10:31:42.404 the option reported a previous bar while the index remained current. The latest stored trade was respectively 116 ms and 181 ms ahead of each response cutoff. The earlier eligible trades were at 10:30:39.729 and 10:31:39.122. Coverage returned by 10:32:42. No SENSEX producer event coincided with either delayed minute. The NIFTY events then were unrelated.
- **Broader sample.** Of 338 pre-close SENSEX monitor samples after the switch, 17 had no option selected, 293 were current and 28 were delayed. In the persisted tick comparison, 17 of 28 delayed samples and 0 of 293 current samples had the leading timestamp plus an eligible earlier trade. This is consistent with the reproduced failure. Stored ticks cannot fully reconstruct the live memory cache. Eleven delayed samples remain unexplained. No producer minute on SENSEX coincided with a delayed sample.
- **Personal five-minute pane.** The 88 NIFTY index receipts from a page opened at 10:04:09.758 span the rollout. The first S5 frame came after two EARLY badges in its bucket. The last recorded draw was at 10:36:56.094. The subsequent 64 unframed receipts were from 10:45:11.646 through 14:05:13.045. The independent one-minute monitor recorded both frames for every one. Missing candles, a scrolled viewport and off-screen prices can all suppress a frame. The personal bundle and reason are unrecorded. Forcing the viewport or classifying these as missed trades would be unjustified.

### Installed repairs and checks

- **Rate limiting.** Reproduced retry amplification using two mocked header snapshots. The previous reader made eight upstream requests with six retry sleeps. The new reader made one attempt, retained the provider's cooldown and displayed labeled fallback data. Global REST tiles now share a refresh lock, reuse successful reads for 30 seconds and defer under priority load. The primary header cache remains two seconds. Fresh WebSocket quotes retain precedence. Other clients keep their prior retry policy. The reduction in real rate limits is unmeasured.
- **SENSEX option monitor.** Reproduced both 82,300 CE delays with their recorded clocks and synthetic prices. When a valid BSE frame leads the cutoff, the monitor can retain a fresh earlier print from the same contract, connection and minute. No future price is eligible. A stale, mismatched or absent tape remains unavailable. This affects the isolated monitor only.
- **Regression and release.** The isolated MongoDB run passed 2,034 tests with seven warnings. Only three backend files changed in the paired runtime. At 16:22 IST both services passed the installed checks on e690c687 with main.7582129b.js. The eight browser checks passed again with identical OHLC, pivot bands and all six cards in every view. The closing build had no live-market observations. Neither repair is a measured increase in trading performance.
- **Evidence integrity.** The original 539 fingerprints and the final intraday journal prefixes reconciled. The after-close switch preserved all 2,324 records across seven dated collections byte for byte, including 2,228 timing records and 84 shadow records. The same MongoDB, paper worker and conditional watchdog continued running. The frozen classifier, strategy logic, settings and observation flags are unchanged. No orders or logins were requested. Both original paper supplements were reused without another quote request.

The installed pair and checks are under %LOCALAPPDATA%/AlphaForge/releases/20261228-astra-close. Browser results, screenshots, regression output and input timing evidence are under %LOCALAPPDATA%/AlphaForge/astra-checkpoints/2026-12-28/release-audit. The first browser pass is in installed-zones.json and the closing pass in after-repair/installed-zones.json.
