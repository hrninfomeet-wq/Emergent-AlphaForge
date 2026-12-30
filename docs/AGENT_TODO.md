# AGENT TODO — live plan, status, and takeover state

> **Purpose:** the single continuously-updated source of truth for the current work
> program, so ANY agent (Claude, Codex, Gemini, human) can take over with zero loss of
> context. **Update this file after every completed work unit** — flip statuses, add
> notes, never delete history (strike through instead).
>
> Companion files: [`learning_log.md`](../learning_log.md) (lessons per session, verified
> audit-finding evidence table) · [`docs/HANDOFF.md`](HANDOFF.md) (architecture/state
> entry point) · [`LIVE_VALIDATION_PLAN_2026-08.md`](LIVE_VALIDATION_PLAN_2026-08.md) (the next
> market session) · `CHANGELOG.md` (what shipped, per release).

### ASTRA · 30 December 2026

- [x] Combined settlement and CTS controls with replay, index switching and S7. The cash close stops cash recovery even when the quote socket stays open. Covered the segment boundary and a concurrent basket/cycle insert with regression tests.
- [x] Integration checks passed 231 focused backend tests and 680 frontend tests. Verify the running release separately from the branch before attributing session evidence to it.
- [x] Installed [S7 Adaptive Reversal](astra/s7-adaptive-reversal.md) in paired release `ad6d900a`. The SENSEX observer has its own journal and read-only shadow projection, independent of the six master strategies. Releases and rollback use the existing chart deployment with unchanged companion services.
- [x] Passed 2,077 ASTRA and option-engine tests on an isolated database and 667 frontend tests. The installed bundle `main.5e846cda.js` rendered synthetic ASGI output on both panes, including the original one-minute clock, strike, ask, stop and targets. No test record entered the app. Ten prior session records retained their checksums.
- [ ] Forward evidence remains outstanding. During a connected session, check `astra_s7_reversals` for worker status, matched identities on a turn, missing evidence, observed chart receipts and bid paths. Never count an unavailable premium or late book as a verified non-signal.

### Index derivative settlement · 29 December 2026

- [x] Separate the Upstox CTS and segment status observations from the option trade tape. Enforce the expiry-date cutoff in execution and replay. Reconcile official NSE and BSE expiry records and actual held paper positions. See [audit and checks](CTS_SETTLEMENT.md).
- [x] Isolated regression passed 8,702 backend checks with four existing expected IV failures, 533 React checks and 64 Node checks. Compiled the frontend and checked the chart and chain with synthetic data.
- [ ] Deployment requires approval. After an approved release, verify the first receipt of each field on actual NSE and BSE index expiries, the 15:30 and 15:45 IST boundaries and the exchange file against the resulting chain and any eligible paper records. Keep broker reconciliation independent.

### Charts · 29 December 2026

- [x] Installed `63971b49` from `codex/chart-replay-chain` on top of `e690c687`. Replay status now sits below the controls. Nifty 50 and SENSEX are selectable inside Option chain. Closing preserves the chart. Choosing a contract updates the matching pair.
- [x] All 659 frontend tests passed. Browser checks with fixture quotes and a delayed candle covered Classic and Paired at 890 and 1,720 CSS pixels, including Classic white. All 11 installed JS and CSS assets matched the candidate. Release evidence is in `%LOCALAPPDATA%/AlphaForge/releases/20261229-chart-controls-63971b49`. Live vendor quotes were outside the UI test.

### ASTRA · NIFTY expiry observation · 29 December 2026

- [x] S4 range rejection returned `NO_SETUP`. All 33 decisions from 14:17 through 14:49 IST returned `NO_REJECTION`. The 15:10:03 read agreed with all four final checkpoints. All 15 range bars and 49 spot minutes were available (45 primary, 4 WebSocket, 0 warehouse). No missing input or option veto. No decision book, next ask, stop or timed bid exit, fees or candle result to score.
- [x] The separate master S4 was blocked at 14:00 by an invalid strict spot prefix and a local range veto. S5 missed 09:20 before the 09:22:36 contract master. No eligible S5 recovery attempts. All 72 minute reports matched the retention registry, due 23 February 2027. No promotion.

### ASTRA · Post-close audit and release · 28 December 2026

- [x] [After-close audit](astra/2026-12-28-live-validation.md#after-close-release-audit) complete. Installed `e690c687` with `main.7582129b.js` at 16:22 IST. Reproduced and fixed global header retry amplification and leading BSE trades in the isolated monitor. All 2,034 isolated tests passed. Verified the running images, source hash, eight zone views and unchanged hashes for 2,324 session records. Preserve the earlier market cohorts. No market samples exist for the closing repair.
- [x] The 10:12 gap was in the warehouse regime reader. Separate spot quotes agreed early. No backdating. No SENSEX producer overlapped the delayed 82,300 CE samples. One NIFTY master and one independent TEST remain paper observations. No promotion or tuning. End the 28 December monitoring and follow-up here.
- [ ] Remaining issues are the personal five-minute chart's missing frame reasons, eleven unexplained SENSEX monitor delays, SENSEX opening and futures gaps, S5 clock comparability and the seal-time requirements for any alternate regime source. No monitoring is scheduled by this item.

### ASTRA · Session close · 28 December 2026

- [x] Finished the [closing report](astra/2026-12-28-live-validation.md) and [evidence tables](astra/2026-12-28-observation-evidence.md). Both dated journals reconciled across the switch. One NIFTY S5 observation and one independent TEST. SENSEX had no confirmed event. Keep paper mode. No threshold changes.
- [x] Saved both same-day price supplements at 15:53 IST. The 16:10 review can reuse them without another request. No additional master winners. All 84 eligible Flow IDs matched. Only the post-switch cohort had complete book evidence.
- [x] Audited the five-minute frame receipts, quote contention, SENSEX inputs and S5 clock differences. The outstanding issues are listed under the post-close release above. No signals were replayed into the live journal.

### ASTRA · Futures volume revisions · 28 December 2026

- [x] 10:30 diagnostic. NIFTY had 75/75 minutes in local support. SENSEX closed only four of five by both +4.160 and +8.448 seconds. The fifth was explicit zero volume at +26.397 seconds, too late for this decision. Both rolling regimes were complete. Through this check SENSEX local futures passed two of the four post-release decision boundaries and blocked two. NIFTY S5 had 931 passive bid samples with zero recorded gaps at 10:30:13. A bid observation is not a fill.

- [x] Reproduced the 240 to 360 SENSEX post-close revision and tested [receipt-preserving reconciliation](chart-terminal/astra-adaptive.md#local-futures-reconciliation--28-december-2026). The local path accepts only complete combinations of closed minutes. The strict path remains unchanged. Focused regression passed 173 tests.
- [x] At the operator's request installed the clean paired revision `dc1680f5` at 10:11:24 IST. The new monitor acknowledged readiness at 10:11:46.709. Keep the two release cohorts and original decisions separate. Production proof in `%LOCALAPPDATA%/AlphaForge/releases/20261228-astra-futures/after.json`. Isolated backend regression passed 2,005 tests.
- [x] At 10:15 local futures support was complete for both indices (60 closed minutes, 12 five-minute bars each). Both S1 decisions found no expansion. NIFTY S2 was warming up, SENSEX S2 was in the first cycle. S6 found no NIFTY divergence. The SENSEX S6 constituent prefix still lacked the opening minute. At 10:20 only four of five SENSEX minutes were returned at +4.087s. Later history cannot repair that decision. The strict path retains the original missing futures evidence.
- [x] NIFTY S5 recorded a 29 Dec 25,300 CE at 10:20:10.011. Separate monitor native frames took 722 ms on the index and 723 ms on the matching option after decision. Both Flow sources observed. Personal chart frames unverified. SENSEX S5 lacked the morning reference. Do not reconstruct it.
- [x] Reproduced the options scan and the high-load Flow interruption on fixtures. Added the exact contract type predicate, bounded compact tape and explicit per-build chart checks. Preserve the separate READY receipts when changing builds.

### Adaptive Reversal Zones · 28 December 2026

- [x] Reproduced on both indices before the open. The 24 December chart still used 23 December pivots. The [calendar-aware preview](chart-terminal/adaptive-reversal-zones.md#next-session-preview) uses the full 24 December tape for 28 December. Verified both layouts and both 1m and 5m charts with archived data and a simulated first tick. Frontend 651/651 and Node 67/67 passed.
- [x] Reversal zones shipped in the same 10:11 build.
- [x] Verified the 29 December preview on both installed builds with 375 closed minutes per index. All 1m and 5m views in Classic and Index + Option agreed on the graded cards. The summary uses 28 December as its basis. See [pivot bands and source caveat](astra/2026-12-28-live-validation.md#reversal-zones).

### ASTRA · Published intraday ideas · 28 December 2026

- [x] Extended the existing 28 December heartbeat without changing its times or the installed app. It now runs `tools/astra_forward_checkpoint.py 2026-12-28 --save` after the other two checks. Premarket 01:38 IST returned NOT_DUE on each symbol. The 01:35 Upstox login expires at 03:30 IST. Verify fresh authentication through close before interpreting feed evidence.
- [x] READY at 08:24:46.142 and again at 10:11:46.709. NIFTY 29 Dec 25,200 CE TEST at 10:10:10.511 had no verified fresh frames after the original 503. Confirmed both past markers and prices after the switch. SENSEX Range retest had ten NO_SETUP observations through 10:20.
- [x] At 10:25 both indices supplied 70/70 closed futures minutes in the local observer. SENSEX combined four history minutes with the real 10:25 receipt. The extra diagnostic correctly skipped the GET. Both spot regime windows were missing the minute ending 10:12 over the release transition. At 10:27 both rolling windows were complete. The earlier evidence remains unchanged.
- [x] Matched original TEST and S5 contracts to the dated master, earlier observations and journal. S5 25,300 CE bid ledger and one-lot offer check verified independently. Passed 48 scorer/checkpoint tests. These audit scripts are outside the running build.
- [x] Completed at 15:53 IST, using both scheduled checks `python -B tools/astra_forward_supplement.py --session 2026-12-28 --save` and `python -B tools/astra_s5_supplement.py --session 2026-12-28 --save` in the receipts worktree. The 16:10 same-day review reuses both reports and checks missing results before 16:15. The second script covers only the 10:20 NIFTY S5 master call. Check any later signals separately. Distinguish input failures from no setup. Keep the exact-contract intraday simulation separate from warehouse results and actual bid evidence. See [the session checks](ASTRA_OPENING_RANGE_2026-12-28.md#live-checks-for-28-december).

- [x] Installed local paired build `67f06d28`. See [selection, sources and risks](ASTRA_OPENING_RANGE_2026-12-28.md). NIFTY Range reversal and SENSEX Range retest are observation-only. Keep them independent of all votes, orders and alerts. Rejected variants were removed. Prior observer flags, regime and 12 reference records unchanged. Rehearsed the rollback using the 26 December pair.
- [x] Verified 1,859 ASTRA tests against the release backend, 648 frontend tests, 30 installed browser checks with mock events, and two historical candle examples. Both APIs returned the one intended rule per index. Local research expires 22 February 2027. Observer TTL is 55 days.
- [x] Recovered from the earlier pre-open HTTP 401. Upstox was valid through the session. Scored the original IDs using the [recorded checks](astra/2026-12-28-live-validation.md), retaining missing warehouse prices and no-setup cases separately.
- [ ] Check December 14 NIFTY 25,950 and 25,900 calls and puts expiring December 15 separately once authenticated. Do not overwrite the frozen evaluation.

- [x] Pre-December selection locked after 39 regular sessions per index in October–November. Plain NIFTY range retest, failed break, EMA20 bounce, Supertrend flip, displacement gap and gap continuation. SENSEX retest and EMA20 require premium rise, Supertrend plain. No other finalists. Identical dates, costs, and stop rules for validation. The calendar split is a later sample for these rules, other ASTRA studies have already used these markets.

- [x] Additional price-action request before any scoring. Same calendar, selection and friction checks for four 1m patterns. Use existing 12-bar sweep reclaim with 0.1/0.8 prior ATR penetration/body, three-candle gap on 1.5 ATR middle displacement, gap-and-go above or below the first 15m range on gaps of at least 0.3%, and failed gap fade on 0.3–0.8% gaps on the opposite first 15m candle before noon, unfilled to prior close. No tick interpolation.

- [x] Freeze once before P&L. Test six spot adaptations separately by index using closed 5m bars from 09:35 to 14:30. First 15m close breakout, later retest after an outside close, failed break back inside, rising/falling EMA20 pullback and next close through the trigger, Wilder ATR10 ×3 Supertrend flip, Wilder RSI14 return through 30/70. Indicators start fresh each session. No optimization of times, indicators, weekdays, direction or expiry. No reconstructed Greeks.
- [x] Use the exact nearest-expiry ATM at decision, lower strike on a tie. First qualifying signal per rule and index each day. Require five traded option minutes. Compare plain vs requiring the selected premium to rise over that five-minute bar. Choose the higher two-tick net on Oct–Nov 2026 per rule/index, ties plain, at least 10 priced. Lock selection before December. No recovery of a loser by switching variants. Screen only positive after costs and stress. Test once through Dec 24, including delayed entry and removal of best day. Retain for chart-only testing only if December has at least 5 priced, positive base and two-tick net, and full-period net positive without best day. Report fragility. Never call this proof of profitability.
- [x] One dated lot. Premium stop 20% and target 40% from reference, rounded to tick. Close plus 10s decision then next full minute open, one adverse tick per side, dated fees, stop first in ambiguous bars, exit following open after touch or 15:10. No simulated entries outside the plan or on incomplete paths. Separate coverage gaps. No portfolio claim.
- [x] Keep only passing modules in the app. Test read-only forward persistence, independent chart markers on index and matching option, visibility toggles, paired installation, rollback, retention and learning log.

### ASTRA · Structural exits and S5 redesign · 26 December 2026

- [x] Repriced frozen S1/S2/S6 decisions with original contract, thesis and five-minute positional checks, including noon. Kept wider NIFTY S2 separate. Four S1 and one S2 exits changed. No synthetic Greeks, replacement strikes or fractional lots. Flag the two overlapping SENSEX observations with three explicit quiet future cuts. Exit, directional and expiry tests passed 72/72.
- [x] One S5 candidate on both indices. Keep the original one-minute crossing at 150% of the pinned premium as WATCH. At the next minute close require the premium still at or above that same level and spot strictly beyond its signal close in the trade direction. Respect the original signal window. Admit once, earliest simulated entry at the following full minute open (m+2). Exit on a completed minute closing back below the original breakout while the initial stop is active. Existing protective stop and trail take priority. Keep one lot, fees and 15:10 cap. Tested a one-minute wait alone as a control, no retuning.
- [x] Applied the fixed chronological, adverse tick, extra minute delay, best day and paired week checks. 70 original events reconciled. Rejected the redesign after 1/38 wins, −₹25,145.32. The delay control lost ₹3,824.37. No live change. A bar starting at k closes at k+1 and is available ten seconds later. Earliest full open for the new close-driven exit is k+2. Original protection has priority.
- [x] [Exit and S5 report](astra/exit-study-20261226.md) for `664546ea` and `bd295c49`. Independently reconciled changed exits and S5 totals. All 368 tests passed. Rechecked S6 across 78 sessions per index. Registered four local study files for 20 February 2027 expiry. No live changes. Observe future eligible offers and bid paths. Do not promote either the failure exit or the wait control.

### ASTRA · Loss attribution · 26 December 2026

- [x] Reconciled original 129 priced setups (−₹29,575.38) and previous hypothetical 89 retained (−₹28,949.01). Previous flags used only to reconcile totals. No new Greeks or live changes.
- [x] Replayed all 70 S5 paths, restored S4 entry reasons separately from exit labels and split at 1 September. Checked charges, one-lot risk, holding periods, sensitivity to outliers, time caps and costs. SENSEX S5 one trading day before expiry lost on nine distinct dates. Eight puts limit interpretation. New S3 and S4 remain separate. All 68 focused tests passed in the installed image with isolated Mongo.
- [x] [Loss review and priorities](astra/loss-attribution-20261226.md) in `c9948872` tooling. Independent ledger and candle checks matched. Premium Strength remains isolated in the shadow observer. No new raw files, trading changes or deployment.
- [ ] For prospective evidence, separate SENSEX S5 one trading day before expiry by side. Record the first eligible offer against the breakout level and rupee risk. Compare real bid paths with the initial and raised floors. Preserve displayed opportunities. Keep the older S4 and its replacement separate. Reconcile structural exits before drawing conclusions on S1, S2 or S6.

### ASTRA · Premium strength coverage · 26 December 2026

- [x] Audit the 131 frozen baseline candidates by exact option. Inspect the 72 dated-pair failures and 52 chain gaps separately. A first independent count found 7 with receipts, 25 with only capture clocks, 99 without a matching chain window.
- [x] Checked Upstox expired 1m candles for NIFTY 17 Nov, SENSEX 17 Sep and the two unpriced NIFTY 7 Sep decisions. All eight bars matched stored OHLCV and OI. Two original tick-grid failures remain unpriced. No database writes.
- [x] Ran the installed rule with real receipts and then on archived copies with capture plus 1 second. At 5 and 10 seconds, one SENSEX winner switched. The ObjectId end-of-second check agreed with all 25 one-second verdicts. No imputed clocks in the database.
- [x] Additional sensitivity after the fixed-delta check. Used the existing spot Black-Scholes solver at the earlier close, repo default 6.5% rate, exact calendar time to 15:30 IST expiry, no dividend or time floor. All 131 model decisions agreed with independent bisection, but just 3 of 7 agreed with the actual chain. No tuning.
- [x] Ran frozen 1% floor, fixed delta, one-bar lag, stress and shorter-exit checks. Kept S3 pullback and S4 rejection separate. Ran all 63 Flow and study tests in the installed image against isolated disposable Mongo. No voting changes.
- [x] [Premium strength results](astra/premium-strength-20261226.md) from `1060d528`. All 462 summary rows reconciled. The 23 additional priced chain estimates missed five winners. The 129 priced candle estimates missed nine and disagreed with four of seven recorded verdicts. Keep Flow observational. Both files in `%LOCALAPPDATA%/AlphaForge/astra-live-study-20261226` registered for 20 February 2027 expiry.

### ASTRA · Research panel and retrospective Flow checks · 26 December 2026

- [x] Reproduced the paired drawer clipping on installed `30c26452`. Verify both controls by visible content, including on the option pane. Check Classic separately.
- [x] [Flow comparison](astra/flow-retrospective-20261226.md) `5146ce37`. Preserve original clocks and fees. Only seven of 131 baseline cases had both studies. The S3 pullback and S4 rejection comparisons include missed winners. The three original S5 events did not establish an eligible master entry.
- [x] Kept the `d962701c` checks frozen. No change to voting. Detailed files registered for expiry on 20 February 2027 under `%LOCALAPPDATA%/AlphaForge/astra-history-20261226`.
- [x] Installed paired release `8998655c`. All 640 frontend tests passed and both offline comparison tests passed. Verified visible Research panels in both panes and Classic using isolated browser fixtures. Eight marker cases on 1m/5m matched the original index and exact contract only. Confirmed the expected Monday PENDING status. Release checks in `%LOCALAPPDATA%/AlphaForge/releases/20261226-astra-research`.

### ASTRA · Flow shadow and Charts cleanup · 26 December 2026

- [x] Confirm installed pair `01f6bcd5`, clean development base `c3ea99ff` and 28 December heartbeat. The two 24 December S5 signals require their actual contracts, even off ATM.
- [x] `d890a879` extracts nine pure validation and measurement functions. `30c26452` binds each producer to its own contract and decision clock. Original S5 IDs and the installed shadow replay agree with the archived cases on both indices. Receipt-only Greeks remain separate from strict evidence.
- [x] Charts `b338ec4c`. Independent studies and display preferences stay collapsed by default. 636 frontend tests and eight browser checks with installed assets and simulated data passed. Real trading was not exercised.
- [x] Paired local release `30c26452`. In isolated Mongo, 2,126 selected backend checks passed. The one Node-dependent case passed separately on the host. The two service builds, saved observation hashes and monitor smoke were checked. Release evidence lives in `%LOCALAPPDATA%/AlphaForge/releases/20261226-astra-flow`. Retain the prior paired image tags for `01f6bcd5`.
- [ ] Live observation. The existing 28 December heartbeat now includes the [Flow acceptance checklist](astra/flow-shadow-20261226.md). The weekend sample is PENDING for both indices. Compare distinct producer IDs against shadow evidence and visible signals. Report missing observations and later bid coverage separately.

### ASTRA · Monday input readiness and independent flow review · 26 December 2026

- [x] Baseline `e3ecb708` on both services. Preserve the installed paired controls, strategy rules, regime, observation journals, live timing and operator settings. The 24 December shared minute cache has expired. Do not rewrite that session.
- [x] `17a99aa5` prewarms the stream and roller, arms passive minute reads and separates observed flat futures from absent bars. Both indices passed busy REST, conflict, missing bar, reconnect and quiet interval checks. December 24 receipt replay matched 136 completed five-minute intervals with simulated clocks.
- [x] `6b77213` adds the single-snapshot large chain route and readiness evidence. `1b6c88bb` reconciles unarmed expiry periods with the actual opening decision. Keep strict fields and certified basket evidence separate from local studies.
- [x] [Independent Flow review](astra/flow-integration-20261226.md). No additional vote, signal or order path. Test firm bids and premium response prospectively first.
- [x] Paired local release `01f6bcd5`. 2,059 selected backend checks passed in isolation and the remaining Node-dependent check passed on the host. All 631 frontend tests passed. Both original S5 IDs and dated records survived the rollout. Weekend checkpoint PENDING. Monitor smoke had zero read or write failures.
- [ ] Follow the [28 December input checks](chart-terminal/astra-adaptive.md) with the existing heartbeat. Verify live arrival times, S2 rank coverage, S5 continuity and the daily basket. Record expiry eligibility separately from failures. No need to schedule another monitor.

### Charts · Session controls and cleanup · 26 December 2026

- [x] Baseline `f866fbbc`. Verified December 24 S5 observations for both indices and the separate Premium Signals and Order Flow studies. December 25 was closed.
- [x] Dated selection before master voting, tick previews, restart recovery and prior bid tracking. Changes affect both indices at the next minute, or at the open. All six remain recorded. The S3 controlled pullback study remains shadow only.
- [x] Paired controls and cleanup installed locally at `345c2975`, then spacing update `e3ecb708`. The 24 December evidence matched before and after. The scheduled Monday monitor remains active. No live performance conclusion from the browser fixtures.
- [x] 2,316 selected backend checks passed with isolated Mongo, the other 21 passed with Node added to the test environment. All 631 frontend tests passed. Local release checkpoints live under `%LOCALAPPDATA%/AlphaForge/releases/20261226-astra-controls` and `20261226-astra-spacing`.
- [ ] During the 28 December observation, record which strategies were selected at each cut. Keep research counts, master eligibility and on-screen markers separate. Leave operator choices alone.

### ASTRA · Signal latency · 28 December 2026 session

- [x] Preserve the paired build baseline `f4a5b482` and [define the evidence](astra/signal-latency.md). Reuse the existing 28 December heartbeat, no extra broker leases.
- [x] Verified generation, receipt, native frames and badge timing in isolation. Both chart pairs passed simulated tests on installed build `f866fbbc`. The existing Monday heartbeat includes [latency checkpoints](astra/signal-latency.md#checkpoint-3--independent-session-observation).
- [ ] Run the next live session read-only on NIFTY and SENSEX. Keep quiet cuts, stale data, warm-ups and missing marker samples distinct.

### ASTRA · Earlier chart decisions · 25 December 2026

- [x] [Lock the one-minute comparison and one regime alternative](astra/minute-study-20261225.md). Preserve the paired baseline for reproducibility.
- [x] Verified the sealed one-minute observations, compared both S3 schedules and the path description, and installed paired build `f4a5b48` locally. [Results, clocks and limits](astra/minute-study-20261225.md#checkpoint-5--installed-application). The routing classifier and full decision rules stay fixed.
- [ ] Next open session, reconcile the first eligible S1/S2/S6 levels with WATCH, original 1m close, EARLY or invalidation and the full five-minute decision on both chart panes. Record receipt and display delay separately. Missing levels or clocks remain unassessed.
- [ ] Next eligible expiry for each symbol, compare the first `s3-anchored-chart-v1` attempt with the original shadow. Separate earlier, new-only, missing evidence and failed books. Do not infer fills from chart labels. Review path v2 as context only.

### ASTRA · Intrabar chart markers · 25 December 2026

- [x] Trace the installed baseline. The fast chart stream originally required an active signal and ignored early setups. The shared clock used a fixed 20-second wait before 14:00. Preserve the 10-second input seal, dependent receipts, both evidence modes and consensus. Classifier Git blob `22c74d150ee40a5a3745bb39f78a895e785188e9`.
- [x] [Intrabar previews, S3 marker isolation, replay and deployment checks](astra/intrabar-watch-20261225.md). Installed paired release `6a00b20a`. Confirmed app identity, frozen classifier, unchanged evidence and read-only streams for both indices.
- [ ] On the next open session compare price transitions with the matching contracts and both committed clocks. Check the first eligible S3 shadow on each actual expiry against the separate pullback journal. Require a real setup before counting live validation.

### ASTRA · S3 shadow installed · 25 December 2026

- [x] [Candle clock repair, original-version replay and isolated shadow](astra/s3-shadow-20261225.md). Paired release `6bd5e189`. The S3 shadow worker is enabled for both indices. The legacy shadow router remains off. The classifier is unchanged. Research only supersedes the earlier offline-only status below.
- [ ] On the NIFTY 29 December and SENSEX 31 December expiry reviews, run `docker exec alphaforge_backend python -B -m scripts.astra_s3_status`. At 13:12 check fresh heartbeat, dated expiry and cut coverage. At 15:12 check 31 cuts, last minute 821, earlier gaps, both original books, first setup, quote path, comparison and candle revisions. Use the master for actual dates. Keep the existing 28 December S5 and S2 checks and both S4 reviews.

### ASTRA · S3 controlled pullback · 25 December 2026

- [x] [Frozen classifier and premium-confirmed pullback](astra/s3-pullback-20261225.md). Across 218 expiries, 32 priced trades earned ₹5,817.50 net, one was unpriced. Both control intervals crossed zero. The ASTRA suite passed 1,450 tests. Keep this candidate offline.
- [ ] For any future S3 evaluation use new dates and original index, option and book receipts. Do not optimize against this ledger. The existing 28, 29 and 31 December checkpoints remain unchanged.

### ASTRA · S3 reversal tests · 25 December 2026

- [x] [Frozen failed breakout and wick sweep studies](astra/s3-reversals-20261225.md). Replayed 109 expiry sessions per index. Neither rule passed the cost and stability criteria. The full ASTRA suite passed 1,418 tests. No replacement enabled. Keep regime v1 unchanged.
- [ ] Continue the existing 28, 29 and 31 December reviews below. Leave S3 research out of live confirmations. Avoid retuning these two rejection patterns on the same history.

### ASTRA · Shared market regime v1 · 24 December 2026

- [x] [Classifier, S3 gate and matched backtest](astra/market-regime-v1.md). The experimental filter lost ₹15,137.61 over 81 priced setups. The apparent improvement disappeared without sessions affected by gaps. Keep v1 descriptive only. No alert, deployment, retention or schedule changes. The full ASTRA suite passed 1,378 tests.
- [ ] Continue the 28, 29 and 31 December checks below. Any later prospective S3 comparison must preserve first setups and original book clocks. Do not enable this filter on the installed master or tune it against these results.

### ASTRA · S3 adaptive review · 24 December 2026

- [x] [Reproduced the compression ledger and tested two adaptive controls](astra/s3-adaptation-20261224.md). Both failed the promotion criteria. The rolling control opened only in 2026 Q4 and never admitted a trade when five October puts were left out of its input history. The observer now consumes the first setup even on a quote failure in research source only. No deployment.
- [ ] For any prospective S3 evaluation, retain the frozen first-opportunity rule, count skips, enforce both dated decision books and score the exit separately. Do not tune on the same 218 expiry sessions. The next scheduled work remains the 28, 29 and 31 December reviews below.

### ASTRA · S5 continuity and S4 expiry observations · 24 December 2026

- [x] [Deployment, backtests and review instructions](astra/continuity-20261224.md). Paired apps serve `2812f1ed`. Sealed alternate S5 option pairs require timely index evidence. All original quote-aware replays matched. No S3 candidate passed the full-period test. Keep the three alternatives outside live calls.
- [ ] **Monday 28 December**. Use the existing all-strategy checkpoints. Check both indices' `journals.s5_continuity` primary failures, recovered sources and skipped reasons. Verify restored signals have the original pin and receipt clocks. If no failures occur, leave recovery effectiveness unmeasured. Also check S2 reserve coverage.
- [x] **Tuesday 29 December NIFTY**. Reconciled the [S4 forward study](astra/continuity-20261224.md#checkpoint-2--s4-forward-validation) with the installed app. See the 29 December result above.
- [ ] **Thursday 31 December SENSEX**. Verify the dated task, expiry, input coverage and S5 continuity. Reconcile the S4 ten-minute quote path separately from candles. Compare with NIFTY, then end the follow-up. Do not promote.

### ASTRA · Live input coverage deployed · 24 December 2026

- [x] [Change review, historical results, risks and reproduction](astra/live-study-20261224.md). Installed `2bd7a8e1` for both app services. Paired journals and signals matched after rollout. S2 now attempts a bounded prior-history reserve. The S3 and S4 challengers remain isolated research code. S5 thresholds and capture rules remain unchanged.
- [x] Compared S2 over 156 index sessions, S3 and S4 over 218 index-expiries, and S5 over the 46 recent proxy triggers. Saved the dated ledgers and checks in `%LOCALAPPDATA%/AlphaForge/astra-live-study-20261224`. Both local backtest studies have 56-day retention. Preserve original application evidence.
- [ ] At the existing 28 December checkpoints below, inspect `s2_prior`, especially reserve selected, usable, deferred and gaps. Compare delivered paired S5 receipts to rate-limited or busy slots with their real cutoff clocks. Keep the S4 ten-minute rejection candidate out of confirmed calls pending prospective quote evidence. S3 remains trigger research.

### ASTRA · Historical review · 24 December 2026

- [x] [Six-strategy replay and previous expiry review](astra/history-20261224.md). Screened 109 dated expiries per index and reconciled 131 baseline setups, 129 priced, plus 25 separate sensitivity results. Local report at `%LOCALAPPDATA%/AlphaForge/astra-history-20261224/report/index.html`. Preserved the raw journals, input supplements and per-day results. No deployment or signal promotion.
- [ ] For the existing live checks below, prioritize S5 quote eligibility. Keep S3 bid continuity separate from the close test. Attribute follow-on expiry sequence errors to the initial state loss. Evaluate S2 strike coverage and per-contract S3 volume history in research before changing any rule.

### ASTRA · Adaptive inputs installed · next session Monday 28 December 2026

- [x] [Release record and validation handoff](chart-terminal/astra-adaptive.md). Installed backend and frontend `78e6468` on 24 December after close. Preserved the paired app configuration, enabled adaptive inputs, compared raw dated journals and checked both S5 signal IDs before and after rollout. Kept the prior images.
- [x] Reconciled 136 completed futures intervals against Upstox. Rehearsed the next listed OI universes. Staged 7,800 validated NIFTY prior option minutes in the dated S2 input mount. Monday's contract list and receipt clocks still govern admission.
- [x] Scheduled 16 read-only local checkpoints for 28 December, 08:23 through 15:52 IST. [Host wrapper](chart-terminal/check-astra.ps1) passed for both a closed day and the pending session. Keep the workstation and apps on. Upstox needs a fresh sign-in before 08:45 IST.
- [ ] On 28 December, verify current listings and compare all six strict and available local paths by index. Preserve snapshots before cache expiry. Report any input gap, no setup, veto, Watch or signal separately. S3 and S4 remain expiry-only. See the handoff for live times and evidence paths.

### ASTRA · Master signal inputs and conflicts · 24 December 2026

- [x] [Input matrix, fixes, evidence and next validation](chart-terminal/astra-master-inputs.md). Development checkout `Emergent-AlphaForge-astra-receipts`, branch `codex/astra-paired-receipts`, code through `2dfdc13`. The installed paired workspace was left in place.
- [x] Shared S5 reads, contract-specific feed cutoff, point-in-time minute assembly, local I1 observations and a common cross-journal decision for markers, Why, levels and notifications. Checked the final publication boundary on both dated signals and kept Watch separate.
- [x] Passed 1,248 backend, 587 frontend and 65 Node checks. Browser and optimized build checks passed. The temporary preview and disposable MongoDB were stopped.
- [ ] Validate a fresh market session against the candidate. Start with traded front-future minutes and the independently timestamped OI and delta source. Recheck the five cash constituents, ranking, VIX and expiry books. Measure causes before the day cache expires. Keep original vetoes and no-trade minutes intact.

### ASTRA · SENSEX pre-open studies · 24 December 2026

- [x] Stage the [two dated observation studies](astra/preopen-study.md). On 23 December the isolated rehearsal matched all 15,600 selected prior minutes and exercised both signal directions for S2 and S6. Earlier full regression recorded 8,142 passes and four expected failures. Final focused run passed 625 checks. React passed 426 checks and Node passed 64. The production client compiled.
- [x] [Closing report](chart-terminal/phase-2-close.md) completed with gaps. The first saved monitor check was after the open. Early login time and full coverage were not established. Original checklist follows. After renewing Upstox before 08:45 IST, confirm the actual session master, 24 December expiry, both studies and live feed before 09:15. Check S5 at 09:20:10, S1 at 09:30, S6 constituent prefixes, S2 comparison and ranking from 11:00, VIX at 13:55 and S3/S4 books from 14:00. Keep strict and research results separate.

### Paired Charts · local release and separate development · 24 December 2026

- [x] [Release candidate 744e301](chart-terminal/paired-workspace.md) on codex/charts-pair. Both Docker images match. The read-only UI is on port 3301. Phase U on port 3000 was left running.
- [x] [Phase 2 readiness](chart-terminal/phase-2.md). A genuine 09:46 SENSEX S5 decision matched across Journal, spot, option and stored bids. Both paired markers and Why resolved to its ID in an isolated browser. Both dry runs stayed within the two app services. Trading controls were tested with fixtures.
- [x] 24 December O2 and Phase U reconciled with input gaps. Installed 744e301 at 15:43 IST and verified both indices, paired markers, Journal and release settings. NIFTY closed at 15:45 with seven recorded gaps. Flattrade reported HTTP 401. Upstox remained authenticated. No broker actions.
- [x] First paired ASTRA and S5 resolver tested separately in 6cd18ba on codex/astra-paired-receipts. No changes to the installed 744e301. The development checkout is Emergent-AlphaForge-astra-receipts. React passed 576 tests and Node passed 65. Both index and option checks passed on isolated browser pages.
- [ ] Investigate missing futures and minute inputs, S5 rate limits and the difference between feed shutdown and individual option cutoffs. Keep strategy qualification and deployment review separate.

### ASTRA Phase U · Bid tracking and laptop recovery · 23 December 2026

- [x] [Phase U](astra/phase-u.md) tracks fresh, dated bids after confirmed journal writes. It retains compact outcomes, flags offline intervals and warms eligible local research after wake or a late sign-in. Keep the separate Phase T minute measurements and strict O2 receipts unchanged.
- [x] Exercised NIFTY and SENSEX against synthetic feed and recovery cases, including same-millisecond reversals, lost database acknowledgements, missed openings and an overnight shutdown. Verification logs are outside the checkout in `%LOCALAPPDATA%/AlphaForge/phase-u/verification`.
- [x] Final host run passed 8,631 tests with four expected Greeks failures. React passed 520 tests, Node passed 64, and the production client compiled. Chrome checked the compiled app on both indices and exact options with synthetic stream updates, plus a narrow viewport. Keep the local release record in `%LOCALAPPDATA%/AlphaForge/releases/20261223-astra-u/RESULTS.md`.
- [ ] Keep the pre-open checklist above. At a genuine O2 confirmation compare the timestamp and ID on both charts and in the journal. Check **Tick bids**, price extrema, gap count and retained target or stop events. A missed feed interval stays unknown. No confirmation means that live evidence is still pending. Do not start a second recorder, force a signal or change the dated monitor.

### ASTRA Phase T · Chart signals · 23 December 2026

- [x] `ef08ad6` adds [hover cards, exact option guides and optional bid observations](astra/phase-t.md). Chrome verified both indices and their options on synthetic inputs. The operator subsequently approved a paired rebuild for O2 with ASTRA Live and bid sampling enabled. Keep the dated SENSEX studies, monitor and schedule unchanged.
- [x] Full backend regression passed 8,494 checks with four expected Greeks failures. The final focused run passed 1,121 checks including both additional chart-to-journal cases. React passed 504 and Node passed 64. The isolated production client compiled.
- [x] Tested automatic display on eligible charts, passive quotes outside tick persistence, invalid books, reconnects and cancellation at normal and expiry wake times. Check the actual installed build and results in `%LOCALAPPDATA%/AlphaForge/releases/20261223-astra-t/RESULTS.md`.
- [ ] During O2, check a real signal on both charts against its journal ID and timestamp. Compare subsequent sampled bids separately from the fixed decision receipt. Record gaps if no timely bid was seen.

### ASTRA P1 and offline Q–S · 23 December 2026

- [x] `342f9d3` adds [opt-in shadow decisions, replay lifecycle, performance and research profiles](astra/phase-ps.md). Keep P1 off during O2 even with Phase T tracking enabled.
- [x] Both indices passed the 1,058 focused checks. The full backend suite passed 8,433 tests with four expected Greeks failures. React passed 485 and Node passed 64. The isolated production client compiled. The browser handoff from Strategy Library to Signal Journal reconciled the synthetic receipts and net.
- [ ] After O2, review the actual evidence and decide when to enable prospective P1 observations. P2 tuning and multi-session performance studies need fresh independent samples. Missing live inputs cannot be inferred from a replay.

### ASTRA O1 · Observation quality · 23 December 2026

- [x] `e20b0dc` adds [session diagnostics and feed recovery](astra/phase-o1.md) and the verified 2027 regular calendar. The last saved SENSEX signal predates the shared journal. Check its own receipt and expiry. Do not treat pre-open evidence failures as strategy rejections.
- [x] Backend regression passed 8,344 tests with four expected implied-volatility failures. The final focused run passed 971 checks including two additional retry cases. React passed 441 tests and Node passed 64. The production client compiled.
- [ ] O2 needs a real market session. Follow the 24 December checklist above. Confirm the deployed revision and release checks in `%LOCALAPPDATA%/AlphaForge/releases/20261223-astra-o1/RESULTS.md`. Review the 2027 Muhurat notification before adding special hours.

### ASTRA N · Daily preparation · Installed 23 December 2026

- [x] `2190700` adds [opt-in daily preparation](astra/phase-n.md) to the existing observer for NIFTY and SENSEX. Verify dated history and membership, preserve operator sections, isolate failed dependencies and show the evidence in the journal. All new work defaults off.
- [x] The backend suite passed 8,281 tests with four expected implied-volatility cases. After final readiness refinements the ASTRA and option-engine suites passed 756 tests. React passed 438 tests and Node passed 64. The isolated production frontend compiled.
- [x] The operator subsequently approved deployment. Installed `1499bed` on both services with daily preparation enabled. Preserved the 24 December SENSEX monitor and its mounted inputs. Release checks are in `%LOCALAPPDATA%/AlphaForge/releases/20261223-astra-n/RESULTS.md`.
- [ ] Check an authenticated opening for both indices. Verify current expiry, front future, S2 history, S6 membership, intraday gates and matching signal IDs when signals occur. O1 extends the calendar through 2027.

### ASTRA L and M · Bounded timing allowance · 23 December 2026

- [x] Verify both indices after a stream break. The 11:30–11:45 comparison rejected a crossed connection. At 11:55, the 11:40 baseline yielded 358 NIFTY and 267 SENSEX continuous OI pairs. Each nearest 21-strike sample had 42/42 pairs.
- [x] Give the local WebSocket observation path a versioned timing allowance. Keep strict timing, dated scope, live and paper execution settings unchanged. See [timing limits and replay checks](astra/phase-lm.md#local-timing-allowance).
- [ ] Verify the next opening with a valid Upstox session. Review counts of additional fields, S4 quotes and gated decisions. Incomplete OI ranking, missing cycle history or missing adjusted constituents remain separate issues.

### ASTRA L and M · Current-expiry coverage and live journal · 23 December 2026

[Scope, validation and next-session checklist](astra/phase-lm.md) · `b4970e5` and `004f915`. Observation only. This supersedes the earlier Phase J release plan.

- [x] Request the current dated universe with temporary leases. Distinguish leased, seen, repeated, changed and continuous 15-minute observations per index.
- [x] Link the same observation IDs across live charts, journal, historical cursor, scoped filters and optional in-app alerts. No order or paper activation.
- [ ] For 24 December check the normal Upstox session and pre-open masters. Confirm the SENSEX expiry, dated cycle and adjusted basket independently. Check opening capture, real OI and delta breadth, then VIX and expiry books. Never substitute later inputs. Release evidence is kept in `%LOCALAPPDATA%/AlphaForge/releases/20261223-astra-lm`.

### ASTRA K · Local WebSocket observations · 23 December 2026

[Research controls and validation](astra/phase-k.md) · engine checkpoint `d498cbe`. The approved intraday update supersedes the earlier after-close plan.

- [x] Separate S1, S2 and S4 receipt-time evidence, decisions and IDs from strict observations. Keep current-expiry S5 and all six strict paths.
- [x] Test both indices, both directions, missing clocks, replay, restart, viewer cleanup and local/strict isolation. Use the existing ASTRA journal to compare.
- [ ] At the next regular open verify the master and required manifest parts were known before the open. Check OI ranking breadth and continuous 15-minute pairs, then validate S4 on each index's actual expiry afternoon. Leave all failed gates visible.

### ASTRA J · Market evidence and signal validation · 23 December 2026

[Phase J controls, inputs and checks](astra/phase-j.md). Backend and offline acceptance checkpoint `be65c05`. Source release only. The running application and broker sessions remain unchanged.

- [x] Added opt-in shared minute reads, an expiry quote viewer, pre-open basket and cycle intake, and separate OI and delta timestamps. S5 retains priority. All current-expiry gates remain in force.
- [x] Verified both CE and PE on both indices for every strategy in disposable MongoDB with synthetic inputs. Rejected 12 damaged cases. Checked the strike ranges against two stored chains. Both lacked field timestamps in the saved records.
- [ ] For a later approved observation session, arrange a trusted publisher for membership, previous expiry, OI and delta times. Verify arrival, complete minute prefixes, exact opening coverage and restart replay on both exchanges, including each index's expiry. Leave unproven paths gated.

### ASTRA I · shared observation · 23 December 2026

[Activation, storage and validation](astra/phase-i.md). This update supersedes the Phase H plan to retain the active later-weekly recorder. It is a source release only.

- [x] Retired the standalone task. Kept S5 current-expiry discovery and complete opening evidence. Added independent clocks, reason-coded observations for S1–S6 and a manual journal view for both indices.
- [x] Tested bounded post-session maintenance against disposable MongoDB. Verified that the opening and selected-pair replay remain usable after raw copies are compacted. The backend and frontend checkpoints are 015abf1 and 24c9160.
- [ ] On a separately authorized rollout, check the public pre-open master and the observed gate reasons. Verify timed OI and delta, supporting futures volume, dated basket and cycle provenance and expiry quote quality before making claims about availability. Never substitute another expiry or treat missing data as a zero reading.

### ASTRA H · combined source ready for review · 23 December 2026

[Scope, checks and handoff](astra/phase-h.md). Checkpoints 55d4af6 (service integration), 9b4236c (charts and authoring) and a836d37 (existing safety checks) follow f5934a7. The original 118 local commits and private operational notes stay separate. This entry supersedes earlier instructions to keep the two application variants in parallel.

- [x] Brought forward both Signal Lab modes, the two index presets, conditional entry groups, replay, chart labels, option journals, order flow and candle recovery. Retained the separate S5 hook. The operator's 22 December report confirms the original recorder ran, with only 14 of 20 opening option candles. Its later expiry cannot qualify the current-expiry study.
- [x] Verified disposable database recovery, in-process API wiring, chart controls and exact receipt links. Regression and frontend compilation results are recorded below and in the handoff.
- [ ] At a future rollout, verify both components identify the same clean revision. Check the alternative CE and PE groups in New strategy, Signal Lab, Bar Replay, Adaptive Reversal Zones and Signal Journal → ASTRA Replay. Preserve installed settings and existing worker ownership. No running app change in Phase H.
- [ ] Independently validate both nearest-expiry openings with complete receipt evidence. Keep observation gates off until scheduled. No activation of automated or paper execution.

### ASTRA H3 · existing safety and regression contracts

H2 frontend checkpoint 9b4236c. Reproduced 19 failures in an isolated copy of f5934a7. Kept execution code intact. The tests now distinguish the conditional submit boundary from the single shared manual/deployed path, enforce limit-only defaults, isolate the paper stop, hold the signal retention clock fixed, follow the current bounds helper and rederive research charges from configured rates. All database cases ran with disposable storage. The complete test run passed 7,790 tests with the four existing deep-wing IV expected failures, zero skips and 32 warnings. It used a separate MongoDB, Windows launcher stubs and blocked provider access.

### ASTRA H2 · combined chart and research UI

H1 backend checkpoint 55d4af6. The current chart tile uses the real Bar Replay hook and bounds both observation layers on date jumps, while keeping the existing chart option journal, order flow, Strategy Research, AI authoring and Dot's indicator. Both Signal Lab study modes and the separate ASTRA journal remain reachable. Verified with 363 React tests, 64 Node tests, a production bundle in the integration worktree and headless Chromium with isolated responses. Both synthetic chart receipts matched their original journal IDs after export and replay. No broker calls or application rollout.

### ASTRA H1 · AlphaForge service and recorder integration

Reconciled the application changes from local main with the origin-based ASTRA build. The source for Dot's recorder, its independent flag, its tests and its documentation remain unchanged. The chart journal, warehouse, candle integrity and premium feed retain their existing lifecycle alongside the separately gated current-expiry observer. S4 now passes the dated index expiry into the shared session calendar. Both expiry fixtures reject the longer segment close.

The focused integration run passed 181 checks including real disposable MongoDB, seeded history, recovery, timestamp and opening-capture tests. Tests must use a dedicated AF_DISPOSABLE_MONGO_URL. A separate in-process check mounted the real API without startup and exercised both chart and journal routes. No new ASTRA worker activation. No rebuild of any running service.

### ASTRA chart integration · 23 December 2026

Merged Dot's 2eaa3a1 with the published ASTRA tip b398fa6 in ae37df0. [Adaptive Reversal Zones](chart-terminal/adaptive-reversal-zones.md) stays optional. The ASTRA and S5 overlays keep independent receipt IDs. Added coverage checks for missing trailing and interior candles, the replay window and the dated continuous session boundary. No changes to the running app, backend, broker, execution or recorder.

The combined production bundle compiled. Offline results were 664 backend passes with four existing expected IV failures, 234 React passes and 63 Node passes. A fully mocked Chromium session exercised the indicator, daily request cutoff, exported and reloaded replay, and exact NIFTY and SENSEX chart-to-journal links. Keep the 118 local-only commits separate.

### ASTRA Final offline review · 23 December 2026

[Replay contract, validation boundaries and recovery](astra/replay.md). The reviewed origin-only sequence starts after b71faa3. Opening coordination 1bb26e6, event/risk kernel 4e705d0, directional research 952401f, expiry research 02154a1, journal and charts f963744, frozen-list and archive checks 87ec899. A–C and Dot's separate S5 hooks stay intact.

- Final impacted regression suite passed 664 backend tests with four existing zero-information IV expected failures, 230 frontend tests and 56 Node tests. Production build compiled with size and Browserslist warnings. Mocked Chromium exported and reopened the synthetic journal and followed each index's exact chart receipt. No network to the application or a broker.
- Independent compatibility rehearsal in a disposable copy of local frontend sources with Dot's indicator passed 360 tests across 45 suites and compiled. Local ChartCanvas needs both reversalModel and receipt props and both overlay mounts. ChartTile needs both reversal history bounds and the ASTRA target. In the scratch test, inject the local useBarReplay hook and isolate the pre-existing option journal request. Do not drop either feature or publish local history as part of this work.
- Next evidence is a separately authorized current-expiry recording with a timely 20/20 opening, clock provenance, market depth and OI update times. No live performance claim, new worker activation, schema change or deployment. Do not infer recovery of the missing six bars from successful mock retries.

### ASTRA G · offline lab, coverage and chart journal

After 02154a1, added on-demand replay, configurable controls, input coverage and simulated receipts. The opt-in ASTRA Replay chart layer requires a matching candle, instrument and dated master. Current recorder diagnostics require the existing read flag. Offline regression passed with 509 backend passes and 4 expected failures, 228 Jest tests, 56 Node tests and a production build. Isolated Chromium followed one synthetic NIFTY ID from the journal to the chart and back. No service restarted.

### ASTRA F · expiry research and full routing

After 952401f, added separate S3 close and sequenced bid variants, S4 forward/Greek sensitivity checks and [expiry evidence](astra/expiry.md). All 47 expiry tests and 22 end-to-end routing cases passed. Both sides of both indices use synthetic fixtures. Source clocks, full bid sequences, verified OI and actual historical depth remain data gates.

### ASTRA E · gated S1, S6 and S2

Added directional reducers after 4e705d0. Require full prefixes, frozen listed terms, causal futures and per-strategy evidence. The parent owns midday windows and all simulated fill decisions. See [directional evidence](astra/directional.md). All 50 directional fixture tests passed offline. Missing provider evidence still prevents admission.

### ASTRA D · offline replay and portfolio checks

Checkpoint after 1bb26e6. Both indices share a bounded IST clock, current-expiry master, replay digest, regime and conflict rules, delayed ask/bid simulation and loss limits. S5 v2 remains independent. Opening evidence requires all 20 traded bars. Synthetic only. Checks on 23 December 2026 include 19 replay tests and 7 observer kernel tests. The new lab has no execution path or worker.

### ASTRA opening diagnostics · 23 December 2026

Published `65a7e2c..b71faa3` to `origin/main` by fast-forward. The independent recorder's final 22 December operator report was 281/281 slots, 99.07% valid quotes, 281/281 VIX, 5/5 opening spot bars, 14/20 opening option bars and a full quote gap at 13:14 IST followed by recovery. The later weekly premiums cannot support a current-expiry decision. The missing reasons are unknown for that recording.

Added a default-off opening-only third targeted attempt behind `ALPHAFORGE_S5_OPEN_RETRY` with both current flags. Freeze at discovery. Queue at +1, +4 and +7 seconds under the shared lease with a +10 second hard cut. Max six OHLC reads across both venues that minute. Preserve the first valid traded candle. Cursor-bounded coverage retains individual keys, failure windows and recoveries. The 44 offline capture tests passed, including both six-missing fixtures and a persistent zero-volume veto. No rollouts.

### ASTRA observation candidate · 2026-12-22

- **2026-12-22 — [ASTRA reliability and integration review](astra/observation.md).** The current-expiry control remains strict. Capture diagnostics, shared rate limits, exact chart links and the gated observation audit passed offline checks. The candidate starts at `origin/main` commit `65a7e2c`. Preserve Dot's separate recorder. No publication, activation or Docker change. Next evidence needed is independent dated listings, clock and receipt latency, and disposable database recovery before a separate rollout decision.

### Repository consolidation - 2026-11-19

- [x] Current chart status added to HANDOFF/CHANGELOG; all outstanding source,
  tests and supporting records reviewed for publication. No deployment or orders.
- [x] Selected verification: 410 Python passed, 8 failed; 47 React and 34 Node
  passed. Failures and commands: publication-checkpoint-2026-11-19.md.
- [x] Consolidation commit 7f5e05a pushed normally; GitHub main and local main
  match via ls-remote. Working tree clean before this completion-note update.

### Terminal upgrade — deployed locally 2026-11-05

- [x] Item 1: shared conditional chart trading and blotter; isolated paper fill,
  P&L, confirmed drag and cancellation passed. Commits 9894d7d and 398a955.
- [x] Item 2: all 17 layout variants, active context, shared stream recovery,
  maximize/search and isolated restart persistence passed. Commit 0548405.
- [x] Item 3: Mongo watchlist + quote ownership backend committed 4ddacbe;
  41 selected backend and 20 frontend checks pass. Chrome add/edit/reorder/delete
  survived isolated process restart with identical Mongo response digest.
- [x] Item 4: option chain implemented/tested and integrated into local main 68d5acb.
  Real read-only chain schema and isolated Chrome updates passed; market-hours
  acceptance remains pending. See chart-terminal/option-chain-acceptance.md.
- [x] Item 5: research overlays, forecast journal/scoring and two read-only strategy
  previews integrated at f8b6823. Clean tests/build, Chrome + Mongo, and a real
  NIFTY forward forecast checked; see chart-terminal/analysis-acceptance.md.
- [x] Item 6: review-only ranked proposals in ../FEATURE_PROPOSALS.md. None built.
- [x] Local rollout: deployed cac2f8f, source fingerprint matches across the app.
  Two-tab Chrome acceptance for both option chains, full screen and order types
  passed. Watchlist edits survived actual recreation and the normal launcher.
  See [rollout checks](chart-terminal/rollout-acceptance.md) and [progress](../PROGRESS.md).
- [ ] Operator: compare moving prices on the deployed screen during the next
  session. Actual real-order acceptance remains exclusively the user's check.

### Private chart terminal — 2026-11-01 deployed locally; market acceptance pending

- [x] 2026-11-02 session-change header deployed after fresh flat-account confirmation. Previous-close based points/% matches actual SSE arithmetic and stays identical on 1m/5m/1d in Chrome. Source fingerprints match; Mongo untouched. Market-hours moving-tick check remains separate. [Checkpoint](chart-terminal/session-change-checkpoint.md).

- [x] 2026-11-02 requested extension: independent indicator instances and persisted settings; arrows/rays/ruler/vertical lines; drawing color/width/dash controls. 22 Node + 22 React checks and builds pass, Chrome save/reload verified. Frontend-only deployment preserves the running backend; captured-source badge mismatch expected. [Evidence](chart-terminal/tools-extension-checkpoint.md).

- [x] Operator approved implementation after research; any supported NSE/BSE symbol, saved index history, read-only paper/broker overlays, no chart orders. Branch `codex/chart-terminal` preserves unrelated dirty work.
- [x] Data/chart/indicator/drawing source and route/nav written; temporary feed ownership tests pass. Detailed current state: [chart-terminal/implementation-checkpoint.md](chart-terminal/implementation-checkpoint.md).
- [x] Independent review findings corrected with regressions. Root selected verification: 112 Python, 19 React, 18 Node checks passed; production build passed. Public Upstox master search confirmed broader indices/equities/futures.
- [x] Safe local rollout and browser verification. Operator confirmed flat; authenticated books, guard and conditional orders empty. App services rebuilt; Mongo stayed running. Host/frontend/backend captured source matches. Real index/equity/F&O history, indicators, pagination and drawing/P&L fixture checked in Chrome. Earlier Docker-stopped/approval-pending checkpoint is superseded. No broker session/order mutations.
- [ ] Open-market acceptance remains separate; this work does not certify existing execution controls.

### Conditional Quick Trade — 2026-10-26 source checkpoint

- [x] Operator superseded the audit stop and requested implementation only. Panel, durable engine, rules, adapters, API/lifecycle, mode-specific kill integration and watchdog source saved. [Implementation and gaps](quick-trade-audit/IMPLEMENTATION.md).
- [x] Python compilation, frontend source parsing and whitespace checks completed. These are syntax checks, not trading acceptance tests.
- [ ] Behavioural tests, per-index paper runs, browser/API/DB integration, restart/failover, broker acceptance and concurrent legacy exits: **not verified**, deferred under revised scope.
- [x] Deployment completed after explicit user instruction: local-main feature commit, app images rebuilt, backend/frontend/watchdog running, new panel verified in Chrome and embedded browser; metadata loads for all supported underlyings. Mongo stayed running. No order or broker-session action. [Evidence and limits](quick-trade-audit/ROLLOUT.md). Remote origin/main not pushed; unrelated dirty work preserved.

### Quick Trade safety audit — 2026-10-25 checkpoint (historical)

- [x] Read-only application audit delivered: [report and stop decision](quick-trade-audit/REPORT.md), full field dictionary, official broker rules, public instrument sample, and executable no-network reproductions.
- [x] Existing selected backend checks: 320 passed; React ticket/capability: 6 passed. New audit characterizations: manual flow 9 passed, recovery/outage 4 passed. Passing characterizations reproduce defects; they do not fix them.
- [x] **Historical Part B stop, superseded by explicit implementation authorization:** restart replaces original protection with a default stop, manual exits have no resting broker stop, fixed exits use reference rather than fill. New conditional lifecycle is separate; it does not certify or silently replace the legacy manual path.
- [ ] Current Quick Trade has no executable paper-order path; app-paper E2E and live broker acceptance remain unverified. No live orders, account changes, rebuilds or restarts were performed. Pre-existing dirty work preserved.

### Durable receipt storage — 2026-10-25 checkpoint

- [x] Operator approved the single additive receipt collection. Capture, append-only storage, sanitized reads and persisted-evidence UI are implemented; 320 selected Python, 36 React and 17 Node checks pass. See [current checkpoint](PROPOSAL_IMPLEMENTATION_2026-10-24.md).
- [x] Rollout completed after Docker startup, renewed flat-account confirmation and safe app-state checks. Both images rebuilt; unique receipt index, running source parity, receipt API and the user's Edge tab verified. Mongo stayed running; both broker connections show connected. Evidence: `proposal-progress/durable-rollout-verification.json`. No real order or new protected-control action.
- [ ] Full exit reconciliation/partial-fill journal accounting remains separate. Current captures are best effort from existing cockpit reads; pending work can be lost on a crash and historical missing evidence stays unknown.

### Additive proposals — 2026-10-24 (rebuilt and browser-reviewed)

- [x] Running build identity, saved research comparison, read-only execution
  receipts and NIFTY/SENSEX capability display. Source review and focused tests
  pass; final images are running and checked in Chrome. Shared checkpoint:
  [PROPOSAL_IMPLEMENTATION_2026-10-24.md](PROPOSAL_IMPLEMENTATION_2026-10-24.md).
- Receipts do not close the partial-fill journal accounting issue or certify
  current broker fills. Original unreproduced reports and live validation remain
  open. No protected-control code or strategy logic changed in this feature pass.
- [ ] Full durable approval/fill/exit reconciliation: the read-only receipt
  exposes missing evidence but does not create a durable approval or fill ledger.
  Existing 21 order records have no stored order-specific fills. The additive persistence
  design now has explicit approval; never fabricate historical
  evidence or certify a journal mark as an exit fill.
  - Current broker-book comparison now reuses the cockpit's existing snapshot,
    with identity/freshness/contradiction checks and no extra broker requests.
    Final frontend/Node checks: 29 React + 17 Node. Rebuilt and Chrome-reviewed.
  - Schema proposal approved; implementation checkpoint above:
    [DURABLE_RECEIPT_SCHEMA_PROPOSAL.md](proposal-progress/DURABLE_RECEIPT_SCHEMA_PROPOSAL.md).

### Audit-fix checkpoint — 2026-10-23

- [x] Local audit fixes reviewed: manual-ticket fidelity, saved-run execution-policy transfer, dated default STT and optimizer control clarity. Final isolated checks: 406 pytest cases, 3 React confirmation cases, production frontend build. Exact scope, commands and unresolved reports: [AUDIT_FIX_CHECKPOINT_2026-10-23.md](AUDIT_FIX_CHECKPOINT_2026-10-23.md).
- [x] 2026-10-24: operator approved the paper-only Stop ALL, existing kill-switch rollout and supplemental completion-reporting diff. Backend/frontend rebuilt and restarted after flat-account confirmation and a clear app-state check. Final 443 selected tests pass; running backend hashes and served frontend sources match. MongoDB stayed running. See checkpoint for evidence and validation limits.
- Future protected kill-switch/latch/deploy-validation changes still require a shown diff and explicit approval. Current mode remains LIVE_OFFLINE, with no live deployments or guarded positions; the broker session is reported expired. Original unreproduced issues remain open.

### Onboarding checkpoint — 2026-10-21

- [x] Read-only onboarding review completed: [evidence register and workflow](ONBOARDING_REVIEW_2026-10-21.md). Architecture, six owner-reported issues, isolated checks, reproduction gaps and approval boundaries recorded. No application source or trading state changed.
- Confirmed: local Docker engine and API were unavailable. Historical fixes and passing offline checks do not close the owner's running-app reports.
- **Safety finding for the operator:** the paper page's `Stop ALL paper trading` button and confirmation call `/deployments/stop-all`, whose source includes live flattening/disarming. Source mapping checked; action never invoked. Do not use this button for paper-only testing. No fix applied; safety-related changes require a proposed diff and approval.
- Confirmed in isolated execution: indicator toggle OFF keeps Confluence's declared EMA periods searchable; ON adds catalog periods. Bounds overrides affect the helper's effective search space. Exact old-preset/new-job comparison remains unverified.
- [ ] On the next owner-selected improvement, reproduce the specific symptom with recorded inputs and confirm running-code parity safely. Keep existing market-session validation and other open items open; this onboarding did not execute them.

**Previous summary update:** 2026-10-06 (Claude Opus 5.5 — the market-session checklist now lives only in
`LIVE_VALIDATION_PLAN_2026-08.md` §1; stale blocks below reconciled with the 2026-09-30 state).
Previously 2026-09-30 (repo cleanup, docs refresh, open items after the Live Deployments uplift).

### Scalper lab — NIFTY / SENSEX sub-minute option buying (2026-10-07): NO-GO, awaiting operator decision

Record: [`scalping/README.md`](scalping/README.md) (deliverables 01–06). Paper/replay only; no broker path exists.
- [ ] **Operator decision** ([`scalping/06-go-no-go.md`](scalping/06-go-no-go.md)): (1) stop, keep the tape archive;
  (2) S1-E paper falsification run (`SCALP_PAPER_ENABLED=1`, rebuild with nothing open; stop at 12 SENSEX expiry
  Thursdays and apply the doc-03 criteria); (3) measure first (Flattrade depth WS rate + LPP, futures in
  the tape, record a SENSEX expiry Thursday).
- [ ] **Operator decision:** update app-wide statutory constants in `backend/app/option_costs.py` (STT 0.001 → 0.0015,
  NSE 0.0003503 → 0.0003553) — reprices every saved result by ~+21.6 % of charges.
  - 2026-10-24 update: the dated STT portion is implemented, checked and in the rebuilt stack; automatic rates follow the sale date, explicit saved rates remain pinned, and no saved result was rewritten. Exchange-fee verification/change remains open. The earlier aggregate repricing estimate is not the behavior of this fix.
- [x] ~~Spun-off task: live guard slow-cycle starvation under continuous ticks (REAL-MONEY; reproduced).~~
  **Fixed and pushed to `origin/main` 2026-10-07** (CHANGELOG "Live guard: the slow cycle no longer
  starves"). The slow-cycle deadline is fixed and a tick no longer moves it. Pinned by
  `TestSlowCycleUnderLiveFeed`.
  - [x] ~~Operator: merge and rebuild with no live position open.~~ Completed 2026-10-24 after explicit approval/flat-account confirmation; running guard source matches the corrected checkout. No new merge was needed for this existing local fix.
- [ ] Spun-off task: live-path integrity (non-200 PlaceOrder as indeterminate, 40/min order budget, freeze 3,510,
  holiday gaps 2026-10-20 / 11-10 / 11-24, `REJECT` spelling in `order_sm`).
- [x] Tape preservation: 3,201,938 depth ticks archived to `tick_archive` on 2026-10-06; daily archive loop (default on).
- [x] Adversarial review of `app/scalping` (17 findings, all reproduced and fixed test-first) + exit livelock fix; stage-2
  replay re-run on the corrected simulator: **N1 KILLED** (−₹15.5/trade). Paper runner now defaults to S1-E only.

### ★ Next gate: market-session validation of the Live Deployments uplift

**The checklist is [`LIVE_VALIDATION_PLAN_2026-08.md`](LIVE_VALIDATION_PLAN_2026-08.md) §1
(U1–U8), then the rest of that plan.** It is the one canonical copy. The checklist that stood here
until 2026-10-06 duplicated it with a different pass rule. It is kept struck through below (also
recoverable with `git show 9fc1203:docs/AGENT_TODO.md`). The operator runs §1 on the Flattrade **static IP**. The
one-time cloud reminder (routine `trig_015gQkZhxcrRmVnN14CEDrNU`) fired Tue 2026-10-06 09:00 IST.
Context is in [`HANDOFF.md`](HANDOFF.md) §2.6. This gate stays open until the plan's §11 outcome
table is written.

Realized-P&L pass rule (plan U7 / L6): the guard journals its exit at the last-seen broker mark.
A journal-vs-broker difference therefore reads `ESTIMATED_EXIT`, not PASS. Until O1 below lands, a
partial fill is journalled on the ORDERED quantity.

<details>
<summary>Superseded 2026-10-06 — the checklist that stood here until then (struck through; do not run it: its realized-P&L rule is wrong, use plan U7 / L6)</summary>

~~**★ Future action: Live Deployments uplift — market-session validation (reminder 2026-10-06)**~~

~~The operator will run this as soon as they are back on the Flattrade **static IP**. A one-time
cloud reminder fires **Tue 2026-10-06 09:00 IST** (routine `trig_015gQkZhxcrRmVnN14CEDrNU`).
Context: [`HANDOFF.md`](HANDOFF.md) §2.0h. Every item below shipped and was unit/mutant-tested
and checked in the browser pane on 2026-09-29, but **none has run in a market session** — the
broker token was expired and the operator was off the static IP.~~

- ~~[ ] Log in to Flattrade **from AlphaForge** after 06:00 IST (never `mcp__flattrade__login` /
  `logout` — last-login-wins would kill AlphaForge's token). The execution strip must drop
  its "Flattrade session expired" alert.~~
- ~~[ ] With **nothing open**, `docker compose up -d --build`. The backend log must show the startup
  reconcile ending `ok` or `flat_confirmed`, then `live recovery: completed`.~~
- ~~[ ] Live Deployments pane: cap headroom and the binding chip per live row; `blocked: …` reason
  when it cannot trade; session countdown to the entry cutoff.~~
- ~~[ ] Enable **one** deployment live at **1 lot**. Tighten caps (a lower loss cap is accepted;
  raising any cap must 409 with "disable and re-enable").~~
- ~~[ ] When it takes a position: expand the row (positions, distance to stop, timeline). Restart
  once while it is open — the rehydrated guard entry must still belong to the deployment
  (Flatten finds it; it is not listed under `unguarded_open_tsyms`).~~
- ~~[ ] **Flatten & hold** → the toast says "exit submitted — awaiting fill confirmation", never
  "flattened". After the guard confirms flat, journal `realized_pnl` must match the broker's
  own P&L for that trade, and the Day Stop card must have counted the open loss.~~
- ~~[ ] Resume; optionally turn on the opt-in alerts. Then continue with
  [`LIVE_VALIDATION_PLAN_2026-08.md`](LIVE_VALIDATION_PLAN_2026-08.md).~~

</details>

### ★ Open items after 2026-09-30 (verified against the code on 2026-09-30)

State: `origin/main` = `13f06f4`; local and unpushed: `6c949ad` (signal retirement) plus the
2026-09-30 cleanup/docs commits. Suite 6586 passed / 0 failed; frontend CI build compiles.

| # | Item | Why it matters / what to do |
|---|---|---|
| O1 | **Partial fills: the guard's confirmed-flat close journals realized P&L on the ORDERED quantity** | `runtime._live_guard_on_close` calls `close_live_trade` with no `quantity`, so `close_loop.realized_fields` uses the journal row's `quantity` (what was ordered). The boot reconcile proves filled qty from the trade book, but a live-session guard close does not. Pass the guard's observed held qty (or the trade-book fill) into the close. The 2026-09-16 partial fill was corrected by hand. |
| O2 | The 15:00 unactioned-signal sweep leaves bars after 14:45 CONFIRMED | They are < 15 min old at 15:00 and wait for the next boot or the next day's sweep. The Journal chip already reads EXPIRED, so the display is truthful. A 15:30 latch would close it; low priority. |
| O3 | `tests/test_premium_momentum_entry_recheck.py::test_guard_on_close_marks_premium_lock_done_exited` fails when run alone | Also fails on clean HEAD outside the full suite: it needs the strategy registry loaded by an earlier test. Make the test load the registry itself. |
| O4 | `PositionMonitor.jsx` is unmounted — wire it or delete it | An L2-era manual test-order panel; nothing imports it, yet `LiveDataProvider.jsx:90` still polls `getLiveTestSession` at `FAST_MS` for it. Deployed-position exits do not depend on it. |
| O5 | 112 test files assert on SOURCE TEXT | A conversion backlog (drive the code / node for frontend libs), not a removal list. Specimen: `tests/test_intraday_backfill.py` "..._are_wired" only checks a route is declared. |
| O6 | Flattrade TPSeries fallback vs Upstox | Implemented and live-verified, but Upstox stays primary: the two vendors disagree on the `open` of ~2 bars in 60 (max 1.85 pts), so mixing sources within one day mixes conventions. |
| O7 | No same-day candle source for OPTION contracts | Upstox intraday serves only the 3 index keys. Live exits are unaffected (the guard marks from the broker position book). |
| O8 | Warehouse integrity hash has two implementations | `routers/warehouse.py` hashes only the incoming chunk; `warehouse.persist_candles_df` re-reads the whole IST day — the same day ingested two ways gets two different `integrity_hash` values. Make one call the other. |
| O9 | Scripted live readback harness (not blocked on the static IP) | Turn `live-readback-checklist.md` into one command + a checklist so the market-session validation is repeatable. |
| O10 | Market-session validation of the 2026-09-26..30 live controls | Checklist: [`LIVE_VALIDATION_PLAN_2026-08.md`](LIVE_VALIDATION_PLAN_2026-08.md) §1 (U1–U8), then the rest of the plan. The reminder fired 2026-10-06 09:00 IST. Open until the plan's §11 records an outcome. Realized P&L follows U7 / L6: a difference is `ESTIMATED_EXIT`, and a partial journals on the ordered qty (O1). |

Authoring stack — do not rebuild (from the retired capability plan): Spec mode compiles
deterministically (no eval/exec, literals `repr()`'d, columns pre-whitelisted — `ai/compiler.py`);
Full-Python mode uses an AST allowlist plus a subprocess smoke test with an `RLIMIT_AS` cap
(`ai/py_sandbox.py`); feasibility is decided by `classify_rule`, never the LLM; install rollback
restores the previous file / deletes the orphan (`routers/strategies_admin.py`).

### ★ Open follow-ups from the 2026-08-30 session

Checkpoint before this work: `cd6521e` / tag `checkpoint/pre-optimizer-perf-2026-08-30`.
Context and evidence: [`HANDOFF.md`](HANDOFF.md) §2.5 T13 / T16 (formerly §2.0f; see the
"Former section numbers" note in HANDOFF §2.5).

**Done this session** (all verified against the running app, not just unit-tested):
- [x] **Backtest Lab `Trades.csv` and `Save as preset`** — the export read the raw spot list
  while the pane read the joined option rows; the preset read the request echo instead of the
  resolved sizing envelope. Both fixed; `Config`/`Result`/`Deploy` checked and left alone.
- [x] **Optimizer incumbent seeding** (`backend/app/incumbent_seed.py` + `study.enqueue_trial`)
  — a known-good preset inside the search space was never evaluated. Same clean config went
  from **-19,957 to +148,602** INR.
- [x] **Bounds transparency** — effective bounds now visible in the setup form AND on a finished
  job (`param_space` was also being stripped from the job export; it is 2% of the payload while
  `trial_log` is the large field, so that was inverted).

**Also landed 2026-08-30, not previously on this board:**
- [x] **Reported units (`ff5e5a0`).** `best_so_far.value` was labelled "spot obj" but holds
  the OPTION figure after promotion (wrong on 12/12 jobs); and `best_value_metric` labelled a
  calmar RATIO as `option_pnl_value` (jobs `fbf72695`, `427a5cb5`). Both fixed at the source —
  the label is now chosen in the same expression as the value — and the renderer refuses to
  assert a unit the figure contradicts. A reconciliation pass over 40 runs + 40 jobs found
  **0 backtest-run failures**, confirming the engine was fine and only reporting was wrong.
- [x] **Deploy gate (`39e5f4f`).** Deploy was hard-blocking on `parameter_schema` min/max,
  which is the OPTIMIZER'S SEARCH RANGE — 4 of 12 saved presets were undeployable. Now an
  acknowledgeable warning on the existing chain; only genuine infeasibility blocks. See
  HANDOFF §2.5 T15 (formerly §2.1(4)).

**Proposed next, in the order I would do them.** Nothing below is started; none of it is in the
checkpoint commit. Ordered by value-to-risk, with the measurement behind each.

- [ ] **1. Stop recomputing the spot backtest in Stage 2 (the keystone).** `_evaluate`
  (`optimizer.py`) runs a full backtest per trial, uses `trades` only for `pnl_abs_sum`, then
  **discards them**; `_option_rerank` re-runs the identical backtest per candidate to get them
  back. The code's own timing note measures that re-run at **93% of the analyzing stage**
  (60 candidates x 37.63s ~= 38 min) while the option sims took ~2 min total. Caching Stage-1
  trades makes today's re-rank much faster AND removes the class of bug where Stage 1 and
  Stage 2 disagree about the entry window (already hit once). *Shared engine — needs
  confirmation before applying.*
- [ ] **2. Option-native trial scoring — BLOCKED on #1 and on a loader.** `net_pnl_inr` is
  `total_pnl_pts x a constant lot_size`, so it ranks identically to `total_pnl_pts` and models
  no premium; only the top-K finalists ever see real option money. Measured divergence: the
  best-ranked trial had MORE spot points (2548) but **-75,636** option P&L, while a lower-spot
  config (2269) made **+77,129**. Blocked by data volume — **4.38M option rows / 4,294 keys**
  for NIFTY over the 10-month window vs `_option_rerank`'s **4M-row cap** — so it needs a
  chunked/cached candle loader, not a bigger query. Do NOT attempt before #1.
- [x] ~~**3. Surface the 4M-row candle cap.**~~ **DONE `2b47ed6`.** Lands on the job as
  `rerank_coverage` and renders a warning naming the row/contract counts and the direction of
  the error. Implemented as an optional `coverage_out` dict rather than a 6th tuple element,
  because `_option_rerank` + `_option_rerank_premium_trigger` share a 5-tuple across six
  return sites; the premium path is untouched. ORIGINAL: `optimizer.py` logs a warning and continues; trades
  past the cap silently go unpaired, so results quietly understate. It should land on the job
  document and render in the UI (same fail-loudly principle as the omitted drawdown/CI).
- [ ] **4. Collapse or fix the duplicate objective.** `net_pnl_inr` and `total_pnl_pts` are the
  same search. Either make it real (via #2) or remove one, so the dropdown cannot imply a choice
  that does not exist. Changing the stored `objective` string affects saved jobs — check first.
- [x] ~~**5-6. Small frontend wins.**~~ **DONE `2b47ed6`.** Run duration reads
  `started_at`/`finished_at` and shows per-trial cost ("Took 2m 9s for 210 trials ·
  0.61s/trial"); `lot_size` sits beside the ₹ headline and is omitted on jobs predating the
  field. ORIGINAL: `started_at` / `finished_at` / `timing` are persisted and
  unused (no run-duration readout); `lot_size` is what converts points to rupees and is not shown
  beside the ₹ headline.
- [ ] **7. Optimizer poll payload.** Job detail is **77KB polled every 2s** while running, and
  **83% is the static `rerank` blob**. Polling correctly stops on terminal status, so this is
  bounded — only worth doing if it feels sluggish. A `?fields=` projection fixes it.
- [ ] **8. Remaining orphaned job fields.** `best_survival_qualified` (a promotion-safety signal,
  currently invisible), `best_exit_controls`, `best_daily_caps`, `finite_candidate_available`.

**Scope note, stated plainly:** there is no roadmap beyond this list and the existing boards. The
program is still "fix and harden what is here", not a feature plan.

### ★ Open follow-ups from the 2026-08-20 session

- [x] ~~**`deployment_evaluator.py` still bypasses the drift gate at its call site.**~~
  **DONE 2026-08-20.** The `if pinned_sha:` pre-filter is gone; `detect_drift` now runs on
  every evaluation. The three failing states are journalled under DISTINCT reasons —
  `strategy_source_never_pinned`, `strategy_source_unreadable`, `strategy_source_drift` — so
  an operator can tell "never verified" from "the file changed under a running deployment".
  Two test fixtures (`test_deployment_evaluator.make_deployment`,
  `test_premium_momentum_evaluator.make_deployment`) were omitting the pin that real creation
  always sets and so had encoded the bypass; both now pin like reality.
- [x] ~~**5 pre-existing `test_bootstrap_contract.py` failures** — `'start-app.bat' is not
  recognized`, a working-directory assumption in the test rather than a broken launcher. They
  are the only red in an otherwise 4,973-passing suite, which makes a real regression easy to
  miss.~~ **DONE 2026-08-23 (`d035e1c`).** The test now invokes `start-app.bat` by absolute path
  (`NoDefaultCurrentDirectoryInExePath`). The 2026-09-30 baseline is 6,586 passed, 4 xfailed and
  0 failed.
- [ ] **Re-pin 3 drifted deployments** (1 `atr_sigma_router`, 2 `confluence_scalper`) via
  `POST /deployments/{id}/repin-source`. The other two PAUSED deployments are unaffected.
  *2026-10-06 note:* this is **unverified since 2026-08-20**. No re-pin is recorded in git,
  CHANGELOG or `learning_log.md`, and Mongo was down on 2026-10-06, so the database was not
  checked. Check it read-only with
  `docker exec alphaforge_mongo mongosh alphaforge --quiet --eval 'db.strategy_deployments.find({drift_reason:{$exists:true}},{_id:0,id:1,strategy_id:1,status:1,mode:1,drift_reason:1,drift_detected_at:1}).toArray()'`.
  Since 2026-08-20 a deployment can also pause as `strategy_source_never_pinned` or
  `strategy_source_unreadable`. Re-pin resumes only a `strategy_source_drift` pause
  (`strategy_source_hash.build_repin_update`). A re-pin changes deployment state, so it is the
  operator's call. Then close this item or restate it with a date.
- [ ] **`atr_sigma_router` has no edge** and should not be deployed to real money on current
  evidence — four optimizer runs failed their holdout. See
  `docs/atr-sigma-router-optimizer-results-2026-08-16.md` before spending time on it.

---

## ★★ NEXT OPEN GATE: A CONTROLLED MARKET SESSION

**Plan: [`LIVE_VALIDATION_PLAN_2026-08.md`](LIVE_VALIDATION_PLAN_2026-08.md). Read it first.**

> *2026-10-06 note:* the session now **starts with the plan's §1 (U1–U8)**, the Live Deployments
> uplift checks, and then continues from its §4 schedule.

The planned 2026-08-12 session did not close the gate. A real trade on 2026-08-14 exposed
the live/paper `exit_controls` split and the mid-session candle-recovery gap; read
[`HANDOFF.md`](HANDOFF.md) §1.2, §4.2 and §4.4 (formerly §2.0c). The 2026-08-15 takeover pass then found a scheduled paper
square-off call-site error, NIFTY-only evaluator wakeup, swallowed stand-down errors and a
duplicate-order risk in resolved lost-ACK responses. Those are regression-tested and rebuilt,
but were found on a holiday/weekend and therefore are not market-session proof.

Order of the day: pre-open readiness → paper observation (proves position MARKING, the
field every other risk control rests on) → restart test → **one lot, operator-armed**
(the only way to prove the fill/charges chain) → failure drills.

**Open policy decision for the operator, blocking a rupee-accurate rehearsal:** paper
replays the pinned sizing policy, live uses a flat `risk.live.lots` **by design**. So every
rupee figure a paper cohort certifies — drawdown, ruin, the promotion checks — is produced
at a lot count live will not use. Not a bug; a decision. See item 7(b).

**Offline work selected while the market is closed:**

| # | Item | Decision |
|---|---|---|
| P0 | Split the supervisor's 15:30 spot clock from the 15:40 option exit-monitor clock; add risk-supervisor read-only telemetry | Small pre-Monday hardening only if red regressions, full suite, rebuild and review all finish; otherwise preserve the frozen baseline |
| E1 | **Durable live execution episode ledger + fail-closed admission reservation** | **NEXT substantial development.** The broker can accept before `live_trades` exists; caps currently count that projection, not the unresolved accepted intent |
| 7(c) | ~~Paper clock exits are price-gated~~ | ✅ STALE/DONE: `_clock_exit_fill` handles stale ticks and nine behavioral regressions cover both clock exits (`df423b1`) |
| 7(b) | Paper/live sizing divergence | Operator policy decision, not a bug |
| — | `AutoUpdateState` is an in-memory global; a restart erases the run history | Needs a db handle threaded into a pure module |
| E2 | Append-only Experiment/Cohort Ledger + deterministic next-action controller | After execution truth; this is the evidence/autonomy prerequisite before adding more strategy plugins |
| — | Stage 2 Dashboard v2 | Build from the durable episode/cohort status so the decision surface cannot report a false green |
| — | 38 still-UNVERIFIED cockpit-audit claims | Verify each against current behavior before fixing; the raw audit is a hypothesis register |

Detailed design and binary checks:
[`AUTONOMY_DEVELOPMENT_PLAN_2026-08.md`](AUTONOMY_DEVELOPMENT_PLAN_2026-08.md).

---

## Historical: the state of play on 2026-09-09 (superseded; was "★ START HERE")

> **Superseded (2026-10-06 note).** For the current state, read [`HANDOFF.md`](HANDOFF.md) §2 and
> the "Open items after 2026-09-30" block at the top of this file. As of 2026-09-30:
> `origin/main` = `13f06f4`, and local `main` is ahead by `6c949ad` plus the cleanup/docs commits.
> The suite was 6,586 passed, 4 xfailed and 0 failed. The next development is E1, and the open
> gate is the market session ([`LIVE_VALIDATION_PLAN_2026-08.md`](LIVE_VALIDATION_PLAN_2026-08.md)
> §1). The capability phase is no longer the active program (board row 9). The stale state lines
> are struck through below and kept as history. The non-negotiables at the end of this block
> still hold. HANDOFF §4.1, §2.5 (T12, T13) and §2.1 / §5.2 (no demonstrated edge) now carry them.

~~**Repo:** `main` at `0cc3969`, **in sync with `origin/main`, clean working tree.**~~
~~**Suite:** 5,702 passed · 4 xfailed · 0 failed (host `.venv`; the container run reds
pre-existing path-contract tests — use the host run as the gate).~~
~~**Version:** v0.58.0 + unreleased live-integrity work.~~

**Landed 2026-09-08/09, after a long-uncommitted working tree was audited and split:**
- `f2aa106` — the broker OCO never rested; it is now opt-in via
  `LIVE_BROKER_OCO_ENABLED` (**default OFF ⇒ there is NO PC-down net**), plus
  exchange-band clamps on both exit paths.
- `f33ff8c` — reversible live hold (`risk.live.paused`, gated in
  `is_deployment_live_allowed`, does **not** demote `mode`); the typed-`ENABLE`
  gate replaced by an always-rendered consent checkbox; Live Deployments pane
  moved onto the page.
- `0cc3969` — audit fixes: operator copy no longer promises the disabled OCO,
  band clamp only toward the market, `/live/resume` CAS-guarded, docs caught up.

**Deferred and specified, not built:** the Market Pulse / S-R rework —
`docs/superpowers/specs/2026-09-08-live-controls-and-market-pulse-design.md` §4.

### Where the project actually is

~~The **capability phase** (board item 9) is the active program: make backtesting, paper
and live fully usable, and make a plain-English strategy deployable end to end.~~ Phase 0
(unlock built-but-unreachable features) and Phase 1 (config-block generalization) are
COMPLETE. **Edge hunting is parked by explicit user decision** — do not start a new
strategy search. *(2026-10-06: board row 9 is superseded by the market-session gate and E1.)*

~~Real money has traded **twice**.~~ *(2026-10-06: as of 2026-09-30, `live_trades` held 13 rows
on seven days, 2026-08-04 → 2026-09-16, all CLOSED; see HANDOFF §2.1.)* That does not clear the
release gate: both sessions counted on 2026-09-09 exposed defects, and most of the current live-integrity changes have
no market-session runtime evidence.
The remaining broad gate is still operational: registered static IP plus the controlled
market-hours plan, with live activation exclusively under operator control.

### The three highest-value things to do next

The four verified HIGH and all eight confirmed MED optimizer findings are **DONE in the
current working tree** with regression proof and the full suite green. MED #14/#23 were
stale audit rows already subsumed by HIGH #18/#28; disputed LOW #31 remains separate.

1. **Market-hours validation** (board row V) — still pending, still the main event, and
   the only thing that converts "the code is correct" into evidence. Posture stays
   **PAPER + READ-ONLY**.
2. **Durable execution episode ledger** in
   [`AUTONOMY_DEVELOPMENT_PLAN_2026-08.md`](AUTONOMY_DEVELOPMENT_PLAN_2026-08.md):
   make broker-accepted exposure counted, restart-recoverable and linked to its exact
   exit plan before adding strategy surface area.
3. **Experiment/Cohort Ledger, then real-LLM acceptance:** freeze evidence identities
   and holdout consumption, then drive one ordinary and one premium-trigger strategy
   through author → install → backtest → optimize → paper on synthetic/selection data.
   Do not spend an untouched holdout or enable live merely to prove plumbing.

### Non-negotiables a new agent must not rediscover the hard way

* **Never** call `mcp__flattrade__login` / `logout`, and never place/modify/cancel an
  order through the MCP. It shares AlphaForge's single API key; last-login-wins would
  invalidate the app's own token. Read tools are fine. Recover a stale MCP session with
  `backend/scripts/resync_mcp_session.py --clean`.
* **Push only with per-changeset user approval.** Commit freely; ask before pushing.
* **A saved backtest from before 2026-07-30 is not evidence.** Re-run it.
* **Read `result.option_backtest.*` for premium-native runs** — `result.metrics` is a
  deliberate zero stub and reading it produces a plausible wrong answer.
* No strategy has a demonstrated edge. Three campaigns have failed a holdout. Report
  results honestly; never promise profitability.

## 0. Standing decisions (user-confirmed 2026-07-21 — do NOT relitigate)

1. **Deployment freedom is policy.** Any saved/optimized preset may be deployed to paper
   or live after express consent + warning acknowledgment. Evidence gates (forward
   validation, quality warnings) are ADVISORY ONLY — never hard blocks. This is already
   implemented: consent override at `backend/app/routers/deployments.py` (~line 1095,
   `accept_unvalidated_live`); paper create gated only by `acknowledged_warnings`.
2. **The Codex diff is the baseline.** The ~2.7k-line uncommitted ChatGPT/Codex session
   work (consent-override live gate, forward-validation advisory, option-data
   provenance/integrity, docs, tests) is committed as-is, fixes land on top. No revert.
3. **The pre-real-money code blockers are closed.** H2/H3/C1/C2/C4/H1/C3 have landed;
   do not treat green code as broker validation. The remaining prerequisite is operational:
   registered static IP, market-hours PAPER/read-only Gate A, then a user-authorized live
   readback if the user decides — see §2 and [`live-readback-checklist.md`](live-readback-checklist.md).
4. **Current priorities:** dated market-hours PAPER/read-only Gate A → durable execution
   episode ledger → Experiment/Cohort Ledger → real-LLM
   author/install/backtest/optimize/paper acceptance. Edge research and live activation
   remain explicitly decision-gated.
5. **Checkpoint work into small green commits.** Use scoped parallel review only when the
   user requests orchestration and the work units are independent; review every delegated
   result against source and isolated tests before accepting it.
6. **Push policy:** commit locally; push only with per-changeset user approval
   (long-standing project rule).
7. **Broker safety (permanent):** never call the Flattrade MCP login/logout; never
   place/modify/cancel broker orders from an agent; AlphaForge's own OAuth is the only
   login. Never refresh Flattrade OAuth while `LIVE_AUTOPLACE_ARMED` is on.
   *~~2026-10-06 note — OPEN for the operator~~* **DECIDED 2026-10-06 by the operator: the rule
   stands — never refresh Flattrade OAuth while `LIVE_AUTOPLACE_ARMED` is on.** Procedure (also in
   HANDOFF §4.1 and LIVE_VALIDATION_PLAN U1): Before ANY Flattrade login (including the daily U1 login) check the running flag: `docker exec alphaforge_backend printenv LIVE_AUTOPLACE_ARMED` (Git Bash: prefix `MSYS_NO_PATHCONV=1`). If it is on (1/true/yes/on): do not log in — set `LIVE_AUTOPLACE_ARMED=0` in `backend/.env`, recreate the backend (`docker compose up -d --force-recreate backend`; the flag is read from the container's environment, so a plain restart keeps the old value; recreating stops the guard until boot recovery — check for an open live position first, HANDOFF §3), log in, and only then re-arm the same way. OAuth is always the operator's act, never an agent's. On 2026-10-06 the running backend had
   `LIVE_AUTOPLACE_ARMED=1`.

---

## 1. Master status board

| # | Work item | Status | Notes |
|---|-----------|--------|-------|
| A | Commit Codex baseline (suite-gated) | ✅ DONE | `d301272` (3,524 passed) + docs `4b441fd` |
| B1 | H2: reject non-finite monetary values | ✅ DONE | `f9a2482` governor `invalid_daily_loss_cap` guard; route checks pre-existed in the Codex diff (deployments.py:1029) |
| B2 | H3: safety-config fail-closed (no 20-lot default) | ✅ DONE | `f9a2482` — unreadable/invalid config → live disabled for the cadence |
| B3 | C1-lite: loopback port bindings in docker-compose | ✅ DONE | `f9a2482` — ⚠️ run `docker compose up -d` to apply |
| B5 | C4: daily-loss breach demotes mode→paper | ✅ DONE | `f9a2482` (bonus — turned out to be a 1-line fix, not half a day; resume can no longer re-authorize live) |
| B4 | C5: live activation dialog — Continue didn't open confirm step | ✅ FIXED + browser-verified | REAL cause = HTML5 step validation: daily-loss input `min={1} step={100}` → default 4000 is stepMismatch-invalid → native form validation silently blocks submit → handleFormSubmit never runs (button looks enabled b/c the JS guard ignores step). Fix `step="any"` on loss + both catastrophe %-fields; ALSO collapsed the two sibling Radix dialogs into one stepped dialog (robustness). Verified E2E in Chrome (caps→Continue→typed-ENABLE renders; ENABLE gated; Back preserves values). Commit `3f3b457`. NOT the two-dialog theory the Codex audit guessed |
| C2 | Transmit fence (stale authorization) | ✅ DONE `62e9457` | Executor Gate 7: async `recheck_fn` invoked AFTER the armed check and BEFORE the throttle, so NO await remains before transmit; fails CLOSED. auto_live supplies it — re-reads the deployment + current clock, and requires `status == ACTIVE` **and** `is_deployment_live_allowed` (pause writes only status, so the status check is load-bearing). Blocks as `stale_authorization:<why>`. 10 tests; suite 3,623/0. NOT yet market-validated. |
| H1 | Compare-and-swap transitions | ✅ DONE `f3aa9cf` | `/live/enable` write is now conditional on `{id, status: ACTIVE, updated_at: <read value>}` (optimistic-concurrency token) → 409 `deployment_changed_during_enable` if a Stop/pause/archive landed during the preflight. `_set_deployment_status` switched from read-modify-`replace_one` (whole-doc clobber) to a targeted `$set`, and stays UNCONDITIONAL by design: safety transitions must always land, so a concurrent Stop beats a late Enable. 5 tests; suite 3,628/0. NOT market-validated. |
| C3 | Account-global caps | ✅ DONE 2026-07-27 (`d8ef559`) | **The last pre-real-money blocker is closed.** New `check_account_caps()` in `live_deploy_governor.py` queries `live_trades` with NO deployment filter → account-wide open count + today's realized+unrealized, then delegates the verdict to the EXISTING pure `evaluate_guardrails(mtm, open_count, config)` so account semantics live in exactly one place. Refuses as `account_<action>`; on `broker_stop_loss` it calls `engine.guardrail_tick(...)` — which trips the latch (`_config_store.trip()`) + halts the engine, finally giving `guardrail_tick` its FIRST production caller. Honours the `blocked_until_reset` latch via `is_entry_blocked`. Wired ahead of the per-deployment governor in `auto_live` (account is the broader constraint); config threaded `build_live_deploy_context` → evaluator allowlist → `auto_live_trade_for_signal(account_safety_config=...)`, with a source-contract test so the gate can never silently become dead code. **Adversarial find, fixed:** delegating blindly meant one NaN in a journal row (json.loads accepts NaN) hit evaluate_guardrails' non-finite fail-safe → `broker_stop_loss` → latch tripped + engine halted until a human reset — a DATA DEFECT escalating into an account-wide halt. Now split: non-finite MTM → refuse entry as `account_exposure_invalid`, pause=False, no engine call. 10 tests (6 unit + 3 orchestrator wiring + 1 contract). v2 (atomic reserve-then-place) still deferred. |
| C | (was: deferred pre-real-money fixes — C2/H1/C3 ALL DONE) | ✅ COMPLETE | MUST land before first real-money session — §2 |
| 2 | Lazy-leg contingency (Phase 5 design → ship) | ✅ DONE | Was already shipped in backtest+live; built the only gap = **paper-mode lazy arming** (`ab453fa`) + H4 nullable-param deploy fix (`3639009`). Suite 3,549/0. See §3 item 2 |
| 3 | Strategy builder + AI authoring audit/completion | ✅ DONE | H5 preset/backtest validation parity (`10f8ce7`) + AI-install file rollback (`6e8861d`); wizard audited = already robust. Suite 3,557/0. See §3 item 3 |
| 4b | ↳ Page audit + fixes (2026-07-25) | ⚠️ ~~LIVE REGISTER~~ HYPOTHESIS REGISTER (verify before acting) | The original five audit dimensions were completed, but raw findings were not all verified. On 2026-08-15 three consequential claims were behaviorally reproduced and closed: manual stand-down failure, unknown placement outcome, and stale Flattrade token state. **38 rows remain `UNVERIFIED` hypotheses**; verify each against current code before fixing. Register: `docs/live-cockpit-audit-2026-07-25.md`. *2026-10-06: that file is a source register, not a backlog. This board is the only work board, and it tracks the register through this row.* |
| 4 | Live-trading page redesign | ✅ DONE (both phases) | **Phase 2 landed 2026-07-22**: read-only `GET /market/analysis` engine (`market_analysis.py` pure primitives + `market_analysis_build.py` assembly, ~8s single-flight cache) + `GET /live-broker/holdings`; MarketPulse (structure/regime meter/confidence/multi-TF trend/S-R range bar), MarketAnalysis (PCR·max-pain·IV-rank·straddle·net Δ,Θ + chain) and the Holdings tab all wired. Honest degradation everywhere (PCR suppressed without OI; IV rank declares `vix_proxy`). Commits `e0fb250`,`df6ebe3`,`afbd24b`. Suite 3,610/0; verified against live data. Phase-1 detail below |
| 4a | ↳ Phase 1 (shell) | ✅ DONE | Design+plan approved+committed (`c524ddf`,`e94d9cc`). **Phase 1 SHELL BUILT + Chrome-verified** on branch `feat/live-cockpit` (`3511874`): always-on cockpit (command bar + market-status pill + Upstox/Flattrade connection module + MarketHeader ticker), always-on core (risk KPIs, positions, kill, guard, quick-trade, deployment summary), config drawer (deployments/backstop/overall), tabbed account panel (Funds/Holdings/Orders/Trades). LiveDashboard retired→liveHelpers.js; 3 tests repointed; 7 new contract tests; suite 3,564/0. Historical note: the original row ended with **Phase 2 PENDING**; Phase 2 was later completed and is recorded in row 4 above. |
| V | **Market-hours validation** | ⏳ NEXT MARKET SESSION | Current plan: [`LIVE_VALIDATION_PLAN_2026-08.md`](LIVE_VALIDATION_PLAN_2026-08.md). The 2026-08-14 real session found defects rather than closing the gate; see HANDOFF §1.2, §4.2 and §4.4 (formerly §2.0c). Posture remains **PAPER + READ-ONLY unless the operator explicitly performs a live action**. Validate the 2026-08-15 scheduler/evaluator/cockpit changes before stacking further live-path capability. *2026-10-06: the session starts with the plan's §1 (U1–U8, the 2026-09-26..30 Live Deployments uplift). The reminder fired 2026-10-06 09:00 IST, and no outcome is recorded yet (plan §11).* |
| E1 | **Durable live execution episode ledger** | ⏳ NEXT OFFLINE DEVELOPMENT | Persist signal/deployment/intent/exact exit plan and reserve worst-case exposure before broker POST; make `live_trades` an idempotent projection; reconcile every nonterminal episode before admitting another entry. Plan and fault matrix: [`AUTONOMY_DEVELOPMENT_PLAN_2026-08.md`](AUTONOMY_DEVELOPMENT_PLAN_2026-08.md). |
| E0 | **Pre-Monday supervisor hardening** | ⏳ BOUNDED | Split 15:30 spot-feed and 15:40 option-monitor clocks; add risk-supervisor heartbeat/status. Do not rush onto the frozen Monday build without red regressions, full suite, rebuild and adversarial review. |
| T | **2026-08-15 takeover integrity pass** | ✅ VERIFIED WORKING TREE | Fixed scheduled paper EOD square-off argument ownership, per-instrument evaluator wakeups, loud manual stand-down failure, terminal/non-retryable lost-ACK approvals, and one shared Flattrade token-state decider. Host **4,896 passed / 4 xfailed / 0 failed**; focused 121 passed; compileall, optimized frontend build, adversarial re-review, rebuilt backend/frontend, `/api/health` db=ok and frontend HTTP 200 passed. No broker write/login/live-mode change or push. Market-session verification remains open. |
| 5 | New strategy plugins / edge hunting | ⏸ **PARKED BY USER 2026-07-27** | Direction B ran and was **KILLED AT VALIDATION** (`docs/POOLED_REGIME_VERDICT_2026-07.md`, `d6ef472`): 0/36 NIFTY configs had positive GROSS on train; every survivor was SENSEX-only; holdout NEVER touched and stays clean. **User decision: stop going deeper on edge findings.** Strategy hunting (incl. internet research for an index-option-BUYING edge) is deferred to a LATER phase, explicitly after the capability work below. The one open research question — whether to spend the clean holdout on a SENSEX-only retest — stays OPEN and my recommendation stands: DON'T (a survivor is ~₹380/month on 1 lot; friction is a % of premium so lots scale reward and cost together). |
| **9** | **CAPABILITY PHASE (new user priority 2026-07-27)** | ~~➡ **ACTIVE**~~ ⏹ **SUPERSEDED 2026-09-30** by the market-session gate (row V) and E1 | *2026-10-06 note:* Phases 0 and 1 are complete (rows 9.0 and 9.1). The phase plan doc was retired in the 2026-09-30 cleanup (recover it from git, see HANDOFF §5.3). Its "do not rebuild" authoring notes are kept under the "Open items after 2026-09-30" block. ORIGINAL: User's stated goal, verbatim intent: (a) make **backtesting, paper trading and live trading fully usable WITHOUT CONSTRAINTS** and fit to hand to a user; (b) build the **strategy builder** so a strategy defined in PLAIN WORDS becomes a plugin that backtests, optimizes, and deploys to paper and/or live. Edge hunting comes AFTER. Focus = high-value additions. Plan being assembled from two audits (authoring pipeline end-to-end; backtest/paper/live friction). |
| 9.0 | **Phase 0 — unlock built-but-unreachable capability** | ✅ **COMPLETE** 2026-07-27 (`e1bfd4c`, `6d89370`) | Four backend features were fully built + tested with **ZERO frontend callers**. **0.1 safety-latch reset** — `blocked_until_reset` halts ALL live entries and never self-clears; the reset endpoint had no caller, so the only exit was a raw API call. **Newly urgent because C3 gave `guardrail_tick` its FIRST production caller that same day** — the latch became trippable and I opened that reachability. Backend now records `latched_at`+`latched_reason` in the SAME write as the flag (they can never disagree); `reset()` clears provenance so a stale cause can't mislead the next operator; `put_config` still refuses all three keys so a halt can't be relabelled. Banner is two-step (clearing re-authorises real money). **0.2 recovery banner** — `/live-broker/recovery-status` existed to drive a UI strip per its own docstring; severity now follows exposure (unrecovered + open positions = danger). **0.3 deploy from a backtest run** — backend always accepted `source_type="backtest_run"` with full H5 validation parity; the wizard never offered it, forcing a save-a-preset detour on EVERY deploy. Now a third source + Deploy button + guarded `?backtest=` deep link. **0.4 pipeline chips** — `/strategies/{id}/pipeline` was built to power exactly these; distinguishes `live_ever_count` from `live_armed_count`. All contract tests assert components are **MOUNTED, not merely imported** (how `ExecutionStateStrip` was silently dropped). Suite **3682/0**, frontend build clean. |
| 9.1 | Phase 1 — config-block generalization (strategy builder) | ✅ **COMPLETE** 2026-07-28 (`1abc3a9`) | All 7 steps. `classify_rule` promised BUILDABLE_NOW for premium-trigger concepts and NOTHING could build them; now end-to-end. **1** dispatch routes on CONFIG PRESENCE + fixed a silent 6-field loss (`stop_pts`/`target_pts`/`trail_x`/`trail_y` were dropped by `merged_params`' allow-list while the run reported numbers as if applied) + split absent-vs-invalid. **1b** optimizer ×5 + coverage preflight route on `is_premium_trigger_strategy` (literal count in optimizer 6→0; predicate matches exactly the 1 strategy the string did, measured across all 12). **1c** classifier stopped promising fields that don't exist (`expiry` never existed; `side` had no `BOTH`) — ~51 tests touched `classify_rule` and none pinned message text to the schema it cites. **2** deployment carries a validated `premium_trigger` block, refused at CREATION. **3** Track B routes on capability, configured by the deployment — a block can NEVER flip a strategy's capability, which is what stops it silently bypassing an ordinary `evaluate()`; principle recorded: **entry strict / exit permissive** (a too-strict exit gate STRANDS a position). **4** `StrategySpec` emits a config; end-to-end test proves the generated plugin IS premium-native. **5** both generators taught; field list DERIVED from the model. **6** wizard carries + displays it (fixed silent data-loss: the config was discarded at Install). **7** paper honours `exit_time`; sizing replays the config's lots. **Suite 3902/0; the `premium_momentum` parity test stayed green and untouched throughout (invariant #1).** NOT yet validated against a live broker, and no AI-authored premium strategy generated end-to-end with a real LLM call — both are validation, not implementation. Log deleted after completion; recover with `git show 23ccfed:docs/PHASE1_CONFIG_BLOCK_LOG.md`. |
| 9.2 | Four verified HIGH optimizer defects + promotion-freedom policy | ✅ **DONE 2026-07-31, published 2026-08-01** | #11 one finite-result path across Grid/sequential/parallel/resume, including running snapshots and zero-param strategies; finite guardrail/survival failures remain saveable and deployable with explicit warnings, while recursively non-finite params/metrics/signals are refused. WFO calculates finite unqualified windows OOS; failed/running backtest status is advisory after executable-config validation. Deployment competency is rechecked on resume/live-enable, optimizer indicator params share a runtime catalog, AI-authored Python must reproduce a canonical smoke pass, and nullable/direct/deep-linked wizard sources preserve their configs. #18 truthful evaluated/finalist/not-evaluated counts; #22 owner-only fork-pool teardown; #28 exact tell-time params+metrics. Focused promotion/deployment/evaluator set 264/264; full host **4,326 passed / 4 xfailed / 0 failed**; container route/Motor set **212 passed / 4 source-layout tests deselected / 0 failed**; compileall, frontend build, rebuilt-service health and hard-refreshed browser smoke green. |
| 9.3 | Next-stage product/evidence assessment | ✅ **DONE 2026-07-31** | Source + runtime + three delegated audits converged: the bottleneck is reproducible prospective evidence and a truthful decision surface, not strategy supply. Staged plan: market-hours PAPER/read-only validation → 8 MED optimizer + Dashboard truth/performance fixes → Dashboard v2 + bounded transient live index chart → experiment ledger → real-LLM E2E. Edge research, arbitrary-stock expansion and live activation remain decision-gated. See [`NEXT_STAGE_ROADMAP_2026-07.md`](NEXT_STAGE_ROADMAP_2026-07.md). |
| 9.4 | **Stage 1 — truth + optimizer integrity** | ✅ **DONE AND PUBLISHED 2026-08-01** | All 8 MED rows closed (#14/#23 already subsumed; #17/#20/#25/#26/#29/#30 implemented independently). Full serial/parallel risk-objective parity; truthful early-stop/robustness/control evidence. Dashboard summary bounded and dispatch-aware; stale phase text removed; async errors/config/static-IP guidance actionable; spot Check → shared Ingest → auto-recheck added without gating deterministic runs. Host **4,354 passed / 4 xfailed / 0 failed**; container **142 passed / 9 source-layout deselected / 0 failed**; compileall/build/services/API/runtime/browser green. Dashboard runtime **1,857 bytes / 348 ms** vs prior 62,924 bytes / 3,087 ms. |
| P1 | Lot-size single source of truth | ✅ DONE 2026-07-27 (`da4e85b`) | **Pre-flight for the pooled campaign.** Two independent lot sources disagreed: `option_backtest.py:750` reads the CONTRACT's lot (correct, data-driven) while `premium_momentum_backtest.py:342` + `premium_trigger_dispatch.py:194` read hardcoded `UNDERLYING_META`. NIFTY(65)/SENSEX(20) agree so it was invisible; **BANKNIFTY contracts say 30, the map said 35 → 16.7% error in every quantity/₹ figure** on those (backtest-only, not live placement). New `instruments.resolve_lot_size()` resolves from contract data + returns warnings; surfaces `lot_size_changed_in_window` (BANKNIFTY really was 35 Jul-Dec-2025, 30 after) instead of silently picking. Did NOT assert a number — broker MCP unauthenticated on this IP and its login must never be called — removed the hardcode so both paths agree by construction. Closes the long-standing BANKNIFTY lot OPEN ITEM. **Context: BANKNIFTY has had 0 backtest runs EVER (NIFTY 225, SENSEX 31)** — the untested path is where the bug lived. |
| P2 | C2 fence test was wall-clock dependent | ✅ DONE 2026-07-27 (`da4e85b`) | My own C2 test asserted the authorised case while the fence deliberately uses a FRESH clock (re-checking the time IS half the fence's purpose — a deployment can cross the 15:00 IST cutoff during broker round-trips). Passed when written, failed every afternoon; surfaced only because this run was at 15:30 IST. Production behaviour UNCHANGED and correct; clock now injectable, only the test pins it. |
| P3 | C2 fence: the post-cutoff branch was never tested | ✅ DONE 2026-07-27 | **P2 made the test deterministic but never tested the property the fresh clock exists FOR.** The suite had NO assertion that the fence *refuses* after 15:00 IST — the only `clock_fn` use pinned it PRE-cutoff and asserted the authorised case. Proved by mutation: reverting `auto_live.py:493` to the frozen `now_utc` is caught by exactly ONE test (the new one) while the other 54 in the file stay green — so production could have regressed to the frozen clock, opening a real position minutes before the EOD square, with a green suite. Added `test_transmit_fence_refuses_when_entry_cutoff_passes_mid_flight` (both clocks pinned → deterministic at any hour). **Suite 3,649/0 verified at 15:52 IST**, i.e. after-cutoff AND outside-market-hours branches live; docs' "3,639" baseline is stale (HEAD was 3,648). Swept the rest of the suite for the same class — none found; details + the faked-clock dead end in `learning_log.md`. Residual (not a bomb, but untested): `_in_market_hours` is triplicated across `live_exit_monitor.py:23` / `live/live_position_guard.py:97` / `live/live_sl_monitor.py:55` and is only reachable from `run()` loops NO test drives. |
| C-blocked | Friction measurement (analysis direction C) | ~~⛔ NOT MEASURABLE~~ ⚠️ **STALE 2026-10-06: measurable now, small n** | *2026-10-06 note:* as of 2026-09-30, `live_trades` held **13 rows on seven days, 2026-08-04 → 2026-09-16, all CLOSED** (HANDOFF §2.1; not re-counted 2026-10-06, Mongo down). Auto-placed rows carry `entry_price` (the reference LTP at the signal, written by `auto_live`). Fills since 2026-08-14 also carry `entry_fill_price` (the broker's `daybuyavgprc`, which blends every entry), so entry-side slippage can be measured on a small n. The exit side is the guard's last-seen-broker-mark estimate (plan L6), except on a stale OPEN row the startup reconcile closed at a trade-book-proven exit (`reboot_reconcile._match_close`); later rows journal `total_charges` / `net_realized_pnl`. Not started. ORIGINAL: ~~`live_trades` is EMPTY — zero real fills ever.~~ Paper trades carry `entry_slippage_pts`/`entry_spread_pts` which ARE the friction model's own outputs, so measuring them against the model is circular. Blocked behind a real-money session → blocked on a registered IP. Do not fake it. |
| 6 | Profit-leverage ideas write-up | ✅ DONE 2026-07-27 (`bb06e9f`) | Deliverable **`docs/PROFIT_LEVERAGE_ANALYSIS_2026-07.md`**. Structural finding: the app is LONG-PREMIUM ONLY by construction (`base.py:21` no side; `option_backtest.py:749` long P&L; `auto_live.py:483` `side="B"` always), so all three failed campaigns searched ONE family — the one that PAYS the variance premium. **Decisive measurement (Mongo, not the manifest): every day for every index stores exactly ONE expiry (100% of 408/392/410 days); median strikes/day 6/8/9 spanning ~±1-1.5% of spot.** → calendars untestable, verticals barely; the only DEFENSIBLE short experiment (defined-risk spreads) is the one the data can't support, and the one it can (naked) the executor blocks by design. Direction A = ~20 files + novel offline margin model (`GetOrderMargin` is live-only, unreplayable) + multi-leg (doesn't exist — premium_momentum's "both" is two independent trades) + a data campaign. **Reduced to a scoped procurement question; no experiment authorised.** **RANKING: F (wire existing signal) → B (pool 3 indices: 1,210 option index-days vs 408 = 2.97×, ZERO engine changes, the one signal already judged +EV-but-sample-starved), C (realized-fill vs model) in parallel.** D reframed — front-expiry-only storage is fatal for calendars but is exactly what 0DTE trades. Kill criteria pre-registered for all. Side findings: VIX exists for 280 sessions (67.6% of history) so `capability.py:27 has_vix_history: False` is PROVABLY WRONG (AI wizard refusing rules against real data); BANKNIFTY option gap 2024-11-28→19 must be excluded from any pooled study; long P&L convention reimplemented in FOUR places with no chokepoint; OI written per candle and read by NOTHING; six ICT/SMC structural features have ZERO consumers; `explosive_reversal`'s `vix_boost_threshold` is a DEAD optimizer knob → chip `task_ff707a16`. |
| 7 | End-to-end deep audit | ⏸ BLOCKED | Needs multi-agent budget (spend-limit reset) or several lean sessions |
| 8 | Handover documentation refresh | ✅ ~~CURRENT 2026-08-15~~ REFRESHED 2026-09-30 | *2026-09-30 (`9fc1203`):* HANDOFF, README, the takeover prompt, AGENTS, DEVELOPER_GUIDE, this board and `learning_log.md` were refreshed against the 6,586-test baseline. The takeover checklist was retired in the same cleanup, and its rules now live in HANDOFF §4.1 / §4.2. On 2026-10-06 the market-session checklist was consolidated into `LIVE_VALIDATION_PLAN_2026-08.md` §1. ORIGINAL: ~~HANDOFF, takeover checklist/prompt, live board, cockpit register, changelog and learning log agree on the 4,896-test working-tree baseline and residual market-session gate.~~ The Stage 1 checkpoint remains dated historical evidence. |

Legend: ⬜ not started · 🔄 in progress · ⏸ deferred/blocked · ✅ done

---

## 2. Safety fixes — verified findings and exact implementation plans

Full verification evidence (file:line, verdict per finding): `learning_log.md` §2026-07-21.
Paper trading in live market hours is NOT blocked by any of these — the paper path
transmits no broker orders. These matter for real money.

### Quick wins (doing now)

**B1 — H2 non-finite values (~30 min).**
- `backend/app/routers/deployments.py` `_LiveEnableBody` (~line 246): add a pydantic
  `field_validator` on `daily_loss_cap`, `catastrophe_stop_pct`, `catastrophe_target_pct`
  rejecting non-finite floats (`math.isfinite`). Python's json parser ACCEPTS `NaN`.
- Defense in depth: `backend/app/live_deploy_governor.py` `_float_or_none` → return
  `None` for non-finite input, AND treat a live deployment whose configured
  `daily_loss_cap` is non-finite as `live_caps_missing` (refuse, pause) rather than
  silently uncapped (`NaN > 0` is False — that's the bug).
- Tests: NaN/Infinity daily_loss_cap → 422 on `/live/enable`; governor with NaN cap
  refuses entry.

**B2 — H3 fail-closed safety config (~30 min).**
- `backend/app/live_deploy_context.py` (~line 263): on `get_config()` failure, do NOT
  default `account_max = 20`; log + `return None` (live disabled this cadence — same
  fail-soft-to-paper path as a broken connection). Test: config store raising →
  `build_live_deploy_context` returns None.

**B3 — C1-lite loopback binding (~15 min).**
- `docker-compose.yml`: `"127.0.0.1:27017:27017"`, `"127.0.0.1:8001:8001"`,
  `"127.0.0.1:3000:3000"`. Container-to-container networking unaffected (backend reaches
  `mongo:27017` internally). Cuts LAN exposure of credential-less Mongo + unauthenticated
  API. `docker compose up -d` to apply. Full API auth + Mongo credentials: only needed at
  VPS migration (do together with H7 then).

**B4 — C5 dialog verification (browser, ~15 min).**
- Rebuild frontend if needed, HARD refresh (Ctrl+Shift+R — stale-bundle gotcha), open
  Live page → Deploy panel → fill form → Continue. If the typed-ENABLE dialog opens:
  Codex's C5 was a stale-bundle artifact; record and close. Either way, consider making
  the two dialogs sequential (`setFormOpen(false)` before `setConfirmOpen(true)` in
  `handleFormSubmit`, reopen form on confirm-cancel) — sibling modals both-open is
  fragile in Radix.

### Deferred — REQUIRED before first real-money session (C2 + H1 + C3) — ✅ ALL LANDED 2026-07-27

> These were THE gate to real money. **All four are now fixed** (C4 `f9a2482`, C2 `62e9457`, H1 `f3aa9cf`,
> C3 2026-07-27). What remains before a first real-money session is no longer CODE but
> VALIDATION: none of these fixes has been exercised against a live broker, because the
> current IP is not registered with Flattrade. See row V.

**C2 — transmit fence (~1 day).** `backend/app/live/executor.py` Gate 1 (~line 459)
checks `allow_fn()` once; `backend/app/auto_live.py` (~line 409) builds `allow_fn` over a
STALE deployment doc + frozen `now`. Fix: immediately before the actual `place_order`
transmit, re-fetch the deployment doc from Mongo and re-evaluate
`is_deployment_live_allowed` with a fresh `now`; abort as `blocked:stale_authorization`
if it no longer allows. Also re-check after every await that can take >~1s (margin call,
throttle wait). Test: flip deployment to stopped between margin gate and transmit (mock
broker) → order NOT sent.

**C4 — breaker re-consent — ✅ ALREADY DONE (`f9a2482`, see board row B5).** Kept for history: `resume` endpoint
(`routers/deployments.py` ~852) must check WHY the deployment paused: if
`risk.live.last_block_reason == "daily_loss_cap"` (or any breaker pause) AND
`mode == "live"`, resume must either (a) demote to `mode: "paper"` + require a fresh
`/live/enable`, or (b) require an explicit `acknowledge_loss_breaker: true` body flag.
Option (a) is cleaner and matches stop-all semantics. Test: breach → PAUSED → plain
resume → deployment is ACTIVE but mode==paper.

**H1 — compare-and-swap transitions (~half day).** All mode/status transitions
(`/live/enable`, `/live/disable`, `stop`, `pause`, `resume`, `stop-all`) currently do
plain `$set` by id. Fix: conditional `update_one({"id": id, "mode": expected_mode,
"status": expected_status}, ...)` and 409 on zero matched count. Test: concurrent
stop-during-enable → one of the two gets 409, final state is stopped.

**C3 — account-global caps (~1–2 days, pragmatic version).** Governor
(`live_deploy_governor.py` ~105) counts only its own deployment's trades. Fix v1:
add an account-scope pass (query live_trades WITHOUT deployment filter) enforcing the
account-level `max_open_positions` + `daily_loss_limit` from the safety config store;
wire `engine.guardrail_tick` (currently test-only, `live/engine.py:264`) into the
evaluator cadence. Fix v2 (atomicity): reserve-then-place via a Mongo
`findOneAndUpdate` reservation doc so two concurrent entries can't both pass
`max_concurrent`. Single-deployment usage makes v1 the priority.

### Explicitly neglected (user-ratified)

- H7 server-verifiable consent — moot until an auth layer exists (VPS phase).
- H8 confirmation completeness — fold into item 4 redesign.
- H6 OCO-failure tolerance — deliberate design; add loud "no broker backstop" UI badge
  in item 4; do NOT unwind filled entries on OCO reject.
- Codex promotion-gate regime (60 sessions/120 trades/bootstrap) — advisory panel only.
- npm build-chain CVEs (prod image = nginx, no node_modules) — revisit at VPS phase.
- H4 (Premium-Momentum deploy rejected: nullable defaults vs "must be numeric") and
  H5 (preset validation parity) — UNVERIFIED claims; verify + fix inside items 2 and 3
  respectively.

---

## 3. Feature items — plans and junior-agent prompts

### Item 2 — Lazy-leg contingency (opposite-side activation on primary-leg SL)

**GAP ANALYSIS DONE 2026-07-21 (verified against code, not memory/docs).** The design
doc (the Phase 4-5 contingency design spec, since removed; see CHANGELOG [0.53.x]-[0.55.0])
was STALE — its "nothing implemented" header predates the 2026-07-17 Phase 5B build. The
lazy-leg contingency IS shipped on two of three rails:

| Rail | Lazy-leg status | Evidence |
|------|-----------------|----------|
| Backtest | ✅ FULL | `premium_momentum_backtest.py`: `leg_mode="both"`, `lazy_enabled`, fresh opposite-side strike lock at the stop-out bar, all `lazy_*` params, moneyness-band preload (C1 fix), 1 reversal/primary/session; adversarially reviewed |
| Live | ✅ SHIPPED | `runtime.py::_live_guard_on_close` (~L288-319) arms `lazy_armed_<side>` on a STOP-class PRIMARY confirmed-flat close (never target/EOD/basket); `premium_momentum_live.py` does the fresh strike pickup + lazy monitor; `premium_lock_store.set_lazy_armed` is the idempotent one-shot |
| **Paper** | ❌ **NOT SHIPPED** | Lazy arming rides the LIVE-guard close hook (`_live_guard_on_close`), which matches a broker `norenordno`. Paper trades have no broker order and no live guard, so a stopped PRIMARY in paper never arms a lazy leg. Paper CAN run both PRIMARY legs (`deployment_evaluator.py` L738/L786 `leg_mode=="both"`) — only the lazy contingency is absent. This matches the known limitation in memory ("guard-side 5B exits are LIVE-only in paper") |

**So the ONLY real remaining work for item 2 = paper-mode lazy arming** — a paper-side
trigger that, when a PRIMARY paper leg closes STOP-class, arms + enters the opposite lazy
leg with a fresh snapshot, mirroring `_live_guard_on_close`. Value: lets the user
forward-test the lazy contingency by paper trading BEFORE risking real money (directly
serves the user's stated goal). **Caveat to state when deciding:** the premium-momentum
edge hunt CLOSED / FAILED (validation +₹103.5k → −₹153.8k holdout; `forward_metrics.py:530`
comment, `docs/PREMIUM_MOMENTUM_EDGE_VERDICT_2026-07.md`) — building paper-lazy is pure
capability, not an edge bet (user already ratified capability-over-edge for 5B).

**RESOLVED 2026-07-21 — user chose (A): build paper-mode lazy arming. DONE.**

Implementation (`ab453fa`): the pickup/entry/latch/exit are all mode-agnostic
(`deployment_evaluator` + `evaluate_premium_momentum_bar` run for paper); the ONLY
live-only piece was arming (it rode `_live_guard_on_close`). Fix:
- `premium_momentum_live.lazy_arm_side()` — PURE shared arming-gate predicate; both
  rails call it so they can't drift. Each rail classifies its own stop reasons
  (`LIVE_STOP_CLASS_REASONS` = stop/breakeven_stop/trailing_stop/spot_stop_hit;
  `PAPER_STOP_CLASS_REASONS` = stop_hit) and passes `is_stop_class` in.
- `runtime._live_guard_on_close` refactored to call it (behavior-identical; live suite green).
- `paper_auto.build_auto_trade` stamps `pm_leg`; `_maybe_arm_paper_lazy_leg` hook in
  `mark_open_deployment_trades` arms the opposite lazy leg on a PRIMARY paper stop-out.
- Tests: `tests/test_premium_momentum_paper_lazy.py` (16). Best-effort — never breaks the
  exit marker; no-op for non-pm / first_to_trigger / non-stop closes.

**H4 DONE (`3639009`):** `runtime._load_deployment_source` now accepts `None` for a param
whose schema default is `None` (nullable), so premium_momentum (and any nullable-param
strategy) deploys directly; required params + non-None values still fully validated.
3 tests in `test_strategy_deployments.py`.

### Item 3 — Strategy builder + AI authoring audit/completion ✅ DONE 2026-07-21

**Audit result:** the authoring stack is in good shape; two concrete gaps fixed.

1. **H5 — preset/backtest validation parity (`10f8ce7`).** `_load_deployment_source`
   fully validated a `strategy` source (registry existence, 1m/timeframe + instrument
   compat, unknown/invalid params) but returned `preset`/`backtest_run` sources straight
   from the DB unvalidated → a preset referencing a deleted strategy / bad timeframe /
   unknown params became a dead ACTIVE deployment. Fixed by extracting a shared
   `_validate_strategy_deployment_config` chokepoint (carries the H4 nullable tolerance)
   and running it for EVERY source type. 6 tests.
2. **AI-install file rollback (`6e8861d`).** `author_install` (spec→code) left a broken
   `.py` on disk when the generated strategy failed to load → broke every future
   `reg.reload()` + next boot. `author_python_install` removed the orphan but destroyed a
   working strategy on a failed overwrite. Fixed with a shared `_write_plugin_with_rollback`
   (restore previous / remove orphan / reload clean / 500). 2 tests.
3. **Frontend wizard (`components/strategy/AuthoringWizard.jsx`) audited — robust:**
   persistent error panels (not vanishing toasts), provider-status gating
   (`aiReady`/`configuredProviders`; AI buttons disabled + "set GEMINI_API_KEY…" hint when
   unconfigured), capability-explainer panel, installedId next-step panel, spec+python
   modes. No risky changes needed; the earlier authoring-UX work holds up.
4. H4 (premium-momentum nullable-param direct deploy) — already fixed `3639009` (item-2 session).

Residual (non-blocking, deferred): live-Gemini end-to-end wizard validation remains a
user manual step (needs a funded key + real market). The H5 unknown-param check is a HARD
reject for parity — if a legit old preset with schema-drifted params ever needs to deploy,
consider softening unknown-params to a quality WARNING rather than a 400.

### Item 4 — Live-trading page redesign

User verdict: current page "not-so-helpful for a trader". Goals: modern UI, easy
deployment control, market context at a glance, Flattrade MCP read-tools as data
sources, optional price-based analysis aids. Constraints: read-only broker calls only;
keep rate budget sparse while deployments armed; include H8 (show complete frozen
config in the enable confirmation) and an H6 "no broker backstop" badge.

Junior-agent prompt:
> Redesign `frontend/src/pages/LiveSignals.jsx` (and `components/live/*`) into a
> trader-first cockpit: (1) deployment cards with mode/status/caps/last-block-reason and
> one-click enable/disable/stop with the consent flow; (2) positions + OCO/backstop
> status with a loud "software-guard-only" badge when oco_al_id is null; (3) market
> context strip (spot, VIX, expiry countdown) from existing backend endpoints; (4) an
> account panel (funds/margin via existing Flattrade read endpoints); (5) the enable
> confirmation must display the complete frozen config that will trade (params,
> timeframe, source SHA, sizing, friction, exits — H8). Do not add new broker-mutating
> endpoints. Chrome-verify with hard refresh.

### Item 5 — New strategy plugins

Honest framing (standing project verdict): no current strategy has proven edge;
optimizer optimizes spot unless option-net mode is used; survival gates exist. Candidate
directions from prior research: regime-routing (EV-positive but sample-starved), ORB
variants, VWAP mean-reversion with option-net objective, IV-crush/theta-aware entries.

Junior-agent prompt:
> Build 2-3 new strategy plugins on the standard StrategyBase rails (registry,
> capability_report, optimizer-compatible params, paper/live deployable). For each:
> backtest 2025-11→latest warehouse, optimizer run with option-net objective, WFO, and
> an untouched holdout check. Report results HONESTLY (edge or no edge) in a verdict
> doc. Do not promise profitability; the deliverable is deployable candidates +
> truthful evidence.

### Items 6/7/8 — cross-cutting

- **6 (ideas):** brainstorm doc — leverage angles: regime router as meta-strategy,
  paper-cohort A/B harness, MCP-fed morning briefing, signal-quality dashboards,
  option-flow features from Full feed (five-level depth + Greeks now captured).
- **7 (deep audit):** wait for spend-limit reset (multi-agent) or run as several lean
  single-file passes; seed list = learning_log.md findings table + Codex remediation
  order §"Required remediation order" in the transcript.
- **8 (docs):** rolling — this file + learning_log.md; final pass = HANDOFF/CHANGELOG/
  takeover-prompt refresh once items land.

---

## 4. Session log

- **2026-08-15 (Codex + scoped adversarial reviewers) — takeover integrity pass.** Verified
  the 4,887-test inherited baseline, then found that the scheduled 15:00 paper square-off
  passed `honour_allow_overnight` to `latest_tick_map` and raised `TypeError`; a source-text
  test had missed argument ownership. Added a driven scheduler regression and fixed it.
  Replaced the NIFTY-only evaluator wakeup with independent NIFTY/BANKNIFTY/SENSEX bar
  timestamps. Closed three behaviorally reproduced cockpit claims: rejected stand-down writes
  are loud, lost broker acknowledgements remain UNKNOWN even when returned in HTTP 200, and
  all cockpit consumers agree on the post-06:00 token cutoff. The lost-ACK approval is terminal,
  non-retryable and cannot replay its token. Full host **4,896/4 xfailed/0**; focused 121;
  compileall, two optimized frontend builds, adversarial re-review, rebuilt services and health
  checks green. No broker operation, login/logout, deployment-live mutation, commit or push.
- **2026-08-01 (Codex) — Stage 1 published.** User explicitly authorized the push.
  Pruned stale remote-tracking refs, confirmed the only local/remote branch is `main`,
  preserved archive tags, and pushed the complete HIGH/MED/Stage-1/takeover chain with a
  normal non-force update. Local and remote main matched after publication. No broker or
  deployment state changed.
- **2026-08-01 (Codex) — Stage 1 takeover package refreshed.** Added the authoritative
  session checkpoint with the eight-finding closure map, commit/file/test routing, verified
  runtime and real-money state, residual risks, ordered roadmap and exact resume commands.
  Reconciled the live board/HANDOFF/takeover prompt and removed stale claims that optimizer
  analysis ignored pause/cancel or that completed pre-real-money blockers were still
  deferred. Documentation contracts 33/33; no source/runtime/broker mutation. Publication
  occurred later under the user's explicit approval, as recorded above.
- **2026-08-01 (Codex + three scoped reviewers) — Stage 1 integrity complete.**
  Classified all eight MED optimizer rows before editing: #14/#23 were already fully
  subsumed by HIGH #18/#28; the other six received isolated fixes and red regressions.
  Full-suite review then exposed and closed the adjacent #29 serial/fork-worker denominator
  mismatch. Dashboard projection/KPIs/operator copy, async error parity, Fernet/static-IP
  guidance and the spot-data preflight are complete. The spot preflight is advisory:
  Check never fetches, Ingest delegates to the existing audit/fill/re-audit helper, and Run
  remains enabled. Host **4,354/4 xfailed/0**, container **142/9 deselected/0**, compileall,
  frontend/Docker build, health, runtime summary/preflight and canonical-localhost browser
  checks pass. One cosmetic `favicon.ico` 404 remains outside Stage 1. No broker write,
  live-mode change or push occurred.
- **2026-07-31 (Codex) — four verified HIGH optimizer defects + operator promotion
  competency closed.** Added pre-fix-red regression coverage for #11/#18/#22/#28 and the
  former qualification vetoes. Finite guardrail/survival failures now retain exact
  params and deterministic metrics for acknowledged paper/live choice; running snapshots
  and zero-param strategies are valid, while recursively non-finite params/metrics/signals
  remain refused. WFO still calculates finite unqualified OOS
  windows, incomplete backtests warn rather than veto, survival truncation is truthful,
  pool teardown is owner-only, and parallel winners bind their own params+metrics.
  Deployment competency is rechecked before resume/live-enable; shared indicator metadata,
  deterministic AI smoke validation, nullable form parity, older-backtest exact fetch, and
  acknowledgment recovery close the deploy → paper → live handoff. Focused 264/264, full
  host **4,326 passed / 4 xfailed / 0 failed**, container route/Motor set **212 passed /
  4 source-layout tests deselected / 0 failed**, compileall, optimized frontend build,
  rebuilt services, health checks and browser smoke green. Committed locally; not pushed.
- **2026-07-29 → 07-31 (Claude Opus 5) — backtest & optimizer integrity audit.**
  Triggered by a user report: an optimized premium strategy showed `lots: 100` for a form
  that said 5, blank KPI cards, an empty Trades pane and a +197% headline. Root cause was a
  **defect class** — one surface reading another's data envelope — found in eight places,
  plus one critical bug (`contract_key` NaN collapse) that had invalidated **every saved
  paired-option backtest in the database**. ~20 fixes across `option_backtest.py`,
  `optimizer.py`, `premium_trigger_dispatch.py`, `walkforward.py`, `routers/research.py`
  and the results/journal frontend; suite 3,972 → 4,271. A train/holdout study
  (train Jan–Apr, holdout May–Jul) proved `algotest_option_buy_nifty` has **no edge**:
  +60.83% / Sharpe 4.49 in train → **−1.65% / Sharpe −0.27** out of sample. A full
  claim-verification pass (23 claims, 0 disputed) plus the never-audited
  `result-persistence-display` dimension (9 findings, all fixed) closed the cycle.
  Register: [`BACKTEST_INTEGRITY_AUDIT.md`](BACKTEST_INTEGRITY_AUDIT.md) — at that date it
  contained **13 verified-but-unfixed findings** plus 10 generalisable lessons; the HIGH/MED
  rows were closed later. Documentation audited
  and consolidated the same session (40 → 29 doc files; four running logs replaced by the
  one register). All work merged and **pushed** to `origin/main`.

- **2026-07-21 (Claude Opus 4.8, item 3):** item 3 DONE — H5 preset/backtest validation
  parity (`10f8ce7`, 6 tests) + AI-install plugin-file rollback (`6e8861d`, 2 tests);
  authoring wizard audited and found robust. Suite 3,557/0. Local main `6e8861d`.
  NEXT: item 4 (live-page redesign).
- **2026-07-21 (Claude Opus 4.8, cont.):** C5 dialog fixed + browser-verified (real
  cause = HTML5 step validation, `3f3b457`); item 2 lazy-leg gap-analysed then the
  paper-mode arming gap BUILT (`ab453fa`, 16 tests) + H4 nullable-param deploy fix
  (`3639009`, 3 tests). Full suite 3,549/0. Local main `3639009`, ~13 ahead of
  origin, UNPUSHED. Checkpoint per user ("one more item then checkpoint"). NEXT: item 3
  (strategy-builder + AI authoring audit; fold in H5 preset-validation parity).
- **2026-07-21 (Claude Fable 5):** Codex audit triaged; 11/13 findings verified inline
  (evidence in learning_log.md). User interview locked decisions §0. LANDED: Codex
  baseline `d301272`, orchestrator docs `4b441fd`, safety quick wins `f9a2482`
  (H3 fail-closed, H2 governor guard, C4 breach demotion, C1-lite loopback ports)
  — suite 3,530 passed / 4 xfailed. Local main is 3 commits ahead of the last doc
  state (`7ced6e6`) and 10 ahead of origin/main — UNPUSHED (per-changeset push
  approval rule). KEY discoveries: the Codex diff itself already fixed H2 at the
  route level and stop-demotion; its audit apparently reproduced C4/C5 against the
  RUNNING CONTAINERS (old build), not the patched tree — so C5 needs a browser
  retest after rebuild + hard refresh before treating it as a code bug. Deferred:
  C2 (transmit fence), H1 (CAS transitions), C3 (account-global caps) — before
  first real money. Next up: B4 (C5 browser check, needs Docker rebuild) then
  item 2 (lazy-leg).

---

## ★ Issue register from the 2026-08-23 → 08-27 capability review (Claude Opus 5)

Every item below was **verified in code or measured on the warehouse**, not inferred
from a doc. Evidence lives in `docs/INTRADAY_OPTION_BUYING_CANDIDATES_2026-08.md`
§§11–12 and the capability review. Ordered by irreversibility first, then value per
unit of effort.

| # | Issue | Effort | Status |
|---|---|---|---|
| 1 | `chain_snapshots` had an index and **no writer** — option-chain history is the one dataset that cannot be backfilled | S | **DONE** (`feat/chain-recorder`) |
| 2 | Vendor `pcr` is per-strike, not chain-level — first capture returned 789.09 | S | **DONE** — found by smoke-testing against the live API |
| 3 | `capture_once` would store an off-hours read under today's `session_date` | S | **DONE** — writer now gates too, `force=` escape hatch |
| 4 | `signal_threshold` documented as pinned, wasn't — took 80.2% of parameter importance | S | **DONE** 2026-08-23 |
| 5 | Trade-frequency knobs searchable by the optimizer (exposure, not alpha) | S | **DONE** 2026-08-23 |
| 6 | Live entry window hardcoded 09:25–14:50 vs backtest default 09:25–15:00 — every default backtest counts signals live refuses (§7.2) | S | **DONE** — one resolver (`app/entry_window.py`) now serves live, backtest, optimizer, WFO and the screen; per-deployment override with hard bounds. The frontend hardcoded 15:00 in 3 places too — a backend-only fix would have changed nothing a user could see. |
| 7 | Screen CLI's `--entry-from/--entry-to` select the ATM strike only; **13.6%** of measured entry bars fall outside the window (§11.7) | S | **DONE** — the window is now a `screen_condition` mask. Measured 11,800/88,500 bars (13.3%) excluded; horizons now share one entry set, so they are directly comparable. |
| 8 | Option-chain analytics (PCR, max pain, ATM straddle, IV rank) reach **exactly one UI route** and nothing in the decision path | S–M | OPEN — unblocked by #1 |
| 9 | `choch`, `fvg_zones`, `order_block` are `stateful_unbounded` → **backtest-only**; an SMC strategy built on them cannot deploy | M | **DONE** — carry-forward bounded by `SMC_MAX_AGE_BARS` (90). All six structural features are now live-feasible; a rolling 200-bar window reproduces full history on the final bar, asserted directly. The AI authoring layer follows automatically: an ICT/FVG strategy now returns BUILD instead of ADVISE. |
| 10 | Option-side flow (CE/PE volume, OI) does not reach `evaluate()` — blocks Candidate A (§7.1) | M | **DONE 2026-08-28** — 11 columns through the existing `required_data` seam (`app/option_flow.py` + a second source kind in `warehouse.attach_required_data`); no new declaration surface, so the AI authoring stack works unchanged. The 20-session baseline is computed in the DATA LAYER, not the strategy: verified on the real warehouse that a 1,000-bar live frame and a 15,000-bar backtest frame give **identical** values for all 11 columns. Bars joined by identity, never token. 45 tests; mutation sweep 34/34 killed (first sweeps had 14 survivors, and fixing them found a real defect — the fetch had its own copy of the ATM-anchor rule, so the contract QUERIED could drift from the one MATCHED). Three findings in deliverable §15.4: one session (2026-08-27) has zero option bars; **61% of SENSEX same-minute OI-delta baselines are flat**, so `flow_imbalance` is unavailable on ~61% of SENSEX bars; volume z-scores are one-sided (never below −1.5). **Candidate A screened 2026-08-28: REJECTED on both indices** — see item #18. |
| 18 | **Candidate A (ATM Premium-Flow Scalp) — SCREENED and REJECTED** | — | **CLOSED 2026-08-28.** Screened against §4.1's pre-registered kill thresholds on the TRAIN slice only, holdout guard armed and untouched. Conditioned MFE/MAE at 10 min = **0.856 (NIFTY) / 0.703 (SENSEX)**, both must exceed 1.15; session-level t-stat on net% = **−2.81 / −2.24**, both must exceed +2.0. **REJECT on both binding tests, both indices.** In 11 of 12 conditioned cells the ratio is BELOW the unconditioned base rate on the same series — the condition selects worse-than-average bars. All three pre-registered `flow_z_threshold` values {1.0, 1.5, 2.0} fail, and loosening makes it worse. Two checks run before believing the negative: the unconditioned base rate reproduces (0.856–0.900 vs the documented 0.90–0.95, §5.2's gate), and a sign-inversion falsification also fails (0.950, t −2.28), so it is not a wiring error. **No plugin written** — the screen cost hours and built nothing, which is the point. Deliverable §16; probe `backend/scripts/screen_candidate_a_flow.py`. |
| 19 | Candidate A shipped as a plugin ANYWAY, by operator decision | — | **BUILT 2026-08-28, UNVALIDATED.** `atm_premium_flow_scalp`, written after item #18 rejected the hypothesis, at the operator's explicit instruction and to be hand-optimized by them. **It carries no edge claim and its own docstring leads with the rejection.** First strategy in the repo to declare `required_data` (the seven option-flow columns). Frozen §4.1 budget: six searchable dimensions, `signal_threshold` pinned, cooldown/ATR-mult/liquidity-mult are module constants so the search cannot grow. `live_lookback_bars=400` so the session VWAP anchor and the session trade budget are identical live and in backtest. 43 tests; mutation sweep **27/27 killed** (4 survivors on the first pass, one of which — the missing-z-score guard — was covered by both callers and needed a direct unit test). End-to-end on the real engine, NIFTY train window: 174 trades, **PF 0.745, win rate 31.0%, avg −2.01 pts** at defaults, i.e. negative exactly as §16 predicted. `tests/test_data_columns_wiring.py`'s "nothing declares required_data" tripwire was narrowed deliberately rather than deleted. **Do not deploy to real money on current evidence.** |
| 11 | Live window hard-capped at **1,000 bars** (`max(200, min(requested, 1_000))`) — any multi-session baseline computes differently in backtest vs live, invisibly | M | **DONE** — a declaration above the cap is now REFUSED (a coding error no data fixes); a short window is REPORTED as `window_note` and still evaluates (missing data must degrade, not disable). Also fixed: the insufficiency gate compared against `MIN_BARS_FOR_EVALUATION=50` instead of the strategy's own declaration, so ten strategies declaring 400 bars would evaluate on 50. |
| 12 | Option engine is **long-only**; the only `SELL` is exiting a long. No short leg, no credit structure, no multi-leg | L | **NOT JUSTIFIED** — the short-side screen came back negative for every defined-risk vertical tested (deliverable §14). The gate did its job: no engine was built. |
| 13 | Ingestion gaps: NIFTY expiry 2024-12-26 has no bars for any strike within ±300 of 23900 (3 sessions); SENSEX 80400 exp 2024-11-29 missing on 2024-11-26 | S | **CLOSED — UNFILLABLE.** Upstox's expired-contract endpoint answers for the NIFTY gap and returns **zero rows**: the vendor does not have it, so this is the source's gap, not an ingestion defect, and it will never be repaired. What matters is behaviour ON the gap, now pinned: a missing leg can never be counted as a paired trade, the coverage arithmetic always balances, and every unpaired trade states why. |
| 14 | A SENSEX optimizer job (`cac0151c`) referenced by a saved backtest run is **absent from `optimization_jobs`** — that result's search space and trial count are unauditable | S | **DONE** — a `DELETE /optimize/jobs/{id}` endpoint and a bulk-delete UI exist, so an ordinary deletion is the likely cause, not a persistence bug. Deleting now COPIES the job's audit trail (param space, importance, eligibility, quality warnings) onto every referencing run first, so deletion stays allowed and stops being destructive. `cac0151c` itself is gone. |
| 15 | `HANDOFF.md` §2.0e stale — describes a closed defect as open | S | ~~OPEN~~ **CLOSED 2026-09-30, moot.** The HANDOFF rewrite removed §2.0e. Its still-live content (the live window must reach 09:15; safety gates fail closed) is now HANDOFF §2.5 T10 / T11. |
| 16 | **Two saved `atr_sigma_router` runs no longer reproduce — ROOT-CAUSED, no code change needed** | S | **CLOSED 2026-08-28 (audited).** My first note guessed the entry-window unification; that was WRONG. The real cause is `fc424a1` (2026-08-19 19:39), which fixed two real plugin defects — the strategy was **level-triggered** (re-firing while a setup stayed active) and **did not enforce its own `signal_threshold`** — followed by `34d5b69`, `56bc3a9`, `4d91e80` and `1cc6ce2`. Both runs were saved 2026-08-19 **16:10 and 16:35**, i.e. hours BEFORE that fix. Proven by worktree replay at `34d5b69~1`: SENSEX `4e728b42` reproduces its stored trade_count exactly (147) there and not at HEAD. A third `atr_sigma_router` run saved after the fixes (`73184cc1`, 08-27) reproduces byte-identically at HEAD, as does the strategy's own documented ORIGINAL row (286 / 58.04 / 1.649). **Already documented**: `docs/atr-sigma-router-optimizer-results-2026-08-16.md` carries a STALE banner for exactly this, added by `8ffcade`. The failed-holdout verdict is unaffected. **Nothing to fix — the saved runs are stale evidence, correctly flagged.** |
| 17 | Saved-result staleness is systemic and invisible in the UI | S | **OPEN — measured 2026-08-28.** A sweep of all stored results: **112 saved backtest runs — 38 predate their own plugin's newest fix and 18 disagree with `merged_params` on the params they claim to have applied**; **12 of 31 optimizer jobs** likewise predate a fix to their strategy. The app shows every one of these metrics with no indication they no longer reproduce, which is how `b264b038` came to be read as a live result. A `params_applied` vs `merged_params` comparison plus a plugin-mtime check is enough to badge them; ~~the probe is `scratchpad/audit_saved.py` from this session.~~ *2026-10-06 note:* that probe was a session scratchpad file and was **never committed. It is not in the repo**, so rebuild it. Its logic, as recorded here: (1) for each saved backtest run, compare the stored `params_applied` with the strategy's `merged_params(...)` of the same params; any difference means the run no longer reflects what the plugin would apply. (2) Flag every run or optimizer job created before its strategy plugin's newest change (file mtime or newest commit). Also: optimizer job `06d90d75` (atr_sigma_router NIFTY, 08-19) is stale but is NOT one of the four the doc covers. |
### What #1 unlocks that was not obvious

The Upstox `/v2/option/chain` response carries **`bid_price` / `ask_price` per strike**.
That is the only stream that can ever clear the optimizer's own
`research_eligibility` blocker `no_point_in_time_execution_surface`, and it calibrates
the flat **1%-of-premium-per-side** spread constant — which was **54% of gross P&L** in
the 2026-08-23 SENSEX run and is the least-validated number in the system. The
recorder is therefore not only a research capture; it is a prerequisite for any
promotion-grade result.

### Deliberately NOT done

- **Widening the live WS option universe.** It is sized from active deployments,
  hard-clamped to ATM ± 5 / 60 keys, and changing it RESTARTS the stream the live
  trading path depends on. The recorder uses a separate REST read instead and touches
  nothing the trading path uses.
- **Deriving anything at capture time.** PCR, max pain and OI walls are all
  recomputable from a faithful snapshot; a derived value stored today freezes today's
  definition into a record that cannot be re-derived.


### Chart display and watchlist request - 2026-11-18

- [x] B1 RSI hover/latest values, B2 consecutive watchlist additions, B3 maximized drawer, B4 White/Default, B5 prominent current premium/discount bands. Integrated locally through 113ab16.
- [x] 31 selected Jest tests passed in the final two runs. Browser evidence covers six real-history cases in two themes and a changed-range response.
- [x] 2026-11-18 frontend-only rollout and existing Chrome verification completed. User reported Docker already running. Backend/watchdog/Mongo IDs and start times unchanged. Served main.aa7ea55c.js has source acbe8be7ea07; the visible FE/BE source mismatch is expected because backend was not restarted. Drawer persistence, White/Default, RSI/zone rendering and search ticks/+ checked; final page remains PAPER. No orders placed. See root PROGRESS.md for rollback and evidence.
- Resume from root PROGRESS.md. Order logic and backtest/optimizer were excluded. Broker live testing remains operator-only.

### Individual chart full screen - 2026-11-19

- [x] Toolbar expand/restore button in every chart. Works from normal and maximized layouts without remounting charts; keeps shared confirmations above the viewport overlay.
- [x] 11 terminal tests, production build, isolated Chrome canvas/settings/modal checks, and existing Chrome two-chart acceptance passed. Native browser fullscreen events only unit-tested; Chrome used window-maximize fallback.
- [x] Frontend-only release 2457b41 deployed, source e120da446694. Backend/watchdog/Mongo identities and start times unchanged. Original NIFTY 5m/1h layout restored. No orders or backend/order-code edits. See root PROGRESS.md for evidence and rollback.
