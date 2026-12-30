# Learning Log

## 2026-12-30 · Merging the chart, S7 and settlement changes

- Keep the quote connection separate from cash candle and recovery hours. A settlement consumer can still need the socket when a cash candle would be outside its session. Test both sides of the close with and without a consumer.
- A duplicate insert can mean the other pre-open section won the race. Retry once against the same session, expiry and missing field without upserting. The test forces both insertion orders, a competing writer and a vanished record.
- Freeze source files for the duration of a regression run. Editing runtime.py during pytest displaced the line numbers used by six source inspections. A fresh process read the correct functions. The focused rerun passed 231 tests on a disposable database. A chart fixture tests rendering only and provides no evidence of a fill.

## 2026-12-30 · SENSEX S7, pre-open

- Installed `ad6d900a` at 01:49 IST. S7 is a chart-only observation that reuses the existing data connection. Keep the independent dated Windows alerts separate. A master status of “No signal observed” can coexist with a visible S7 marker.
- Lesson. Dated strike and side alone do not identify a contract. Match the active option ID across the full OI window. Twenty-two of 536 active legacy contracts lacked a first-seen field. The dated master snapshot supplies a conservative first observation for those rows when available before the decision.
- Confirmed. The archive matched all 536 legs in each of 359 minutes on 29 December. Comparing 89,760 option windows to the existing scanner produced 9,503 matching premium patterns. A disposable database and ASGI test verified the complete S7 worker, persisted receipt, cursor and response. The installed app rendered the synthetic event on the correct index and option candle. Its real observer remained idle before the open.
- Avoid importing the chart service into ASTRA, treating premium patterns as executable trades, or adding a shadow observation to master arbitration. No live-market performance was measured. Request limits and stale quotes can leave a reversal unpriced.

## 2026-12-29 — Index expiry settlement

- Core lesson. A closing price, a quote, and a cash exercise can all have different values for one contract. Preserve both the source and the time each became available.
- Confirmed approach. Match actual expiry and identifier in the exchange derivatives file. All 376 NIFTY expiry rows on 29 December agreed on 25,177.65. The 25,100 CE traded last at ₹77.50 and settled at ₹77.65. Independently matched the SENSEX expiry on 24 December and the weekly NIFTY expiry on 22 December. [Evidence and commands](docs/CTS_SETTLEMENT.md).
- Dead ends. The NSE clearing file alone has blank OPTIDX expiry. A segment close flag cannot certify a price. A delayed archive must never appear in an earlier replay. Freeze the same simulation clock at the evaluator, amendment, square and reprice checks or historical integration tests depend on wall time.
- Checkpoint. The compiled client was tested using an isolated synthetic feed. Live field timing and the installed app remain unverified pending deployment approval.

## 2026-12-29 — Chart replay and option chains

- Lesson. Measure every control while a candle request is pending. On the old build, Next bar moved 45.17 CSS pixels sideways at 1,720 pixels wide. At 890 pixels in Paired it also moved 29 pixels vertically. Comparing only settled frames missed the jump.
- Confirmed approach. Keep replay actions above the status and let only the actions size the bar. In Classic and Paired, all six controls stayed fixed at both widths. The Classic white theme passed too.
- Avoid carrying the previous chain’s pending request, expiry or strike window across index changes. An empty expiry response could otherwise leave Refresh disabled. Keep browsing separate from chart selection and validate the contract against the browsed index before updating the pair.

## 2026-12-29 — NIFTY expiry

- A breakout alone cannot qualify for the S4 rejection study. The 14:00–14:15 range was 25,199.50–25,244.05. The 14:16 close of 25,195.20 broke below it and the 14:17 close of 25,184.80 continued lower. No fresh break returned inside on the next close across 33 checks. No option path was triggered.
- Reconcile the dated reports against the live reader and retention hashes. Task Scheduler showed one missed run, yet all 72 minute files and their hashes were present. Count the decisions once. Keep this complete no-setup result separate from the master S4 opening blocks and S5’s missed reference.

## 2026-12-28 — Post-close release

- Separate market time, receipt time and the cutoff of the consuming reader. A leading BSE print hid a valid previous trade in the monitor. Testing both recorded clock sequences reproduced it. Keep the same-minute, fresh, same-connection trade until the leading price becomes eligible. A delayed pane alone cannot establish a missed signal.
- The 10:12 spot bars were late in the warehouse despite timely matching REST and WebSocket prices. Verify seal times and arbitration scope before considering any substitution. Never backdate the repair. Likewise check each zone preview against its complete minute tape and next calendar date. The same-day daily close can differ.
- Reproduce quote pressure through the real client with mocked 429 responses. Two header snapshots went from eight requests to one while preserving cooldown. Do not shorten provider cooldowns or loosen strategy gates. [Evidence and remaining limits](docs/astra/2026-12-28-live-validation.md#installed-repairs-and-checks).

## 2026-12-28 — Closing evidence

- Match the contract, entry time, reference and price source before comparing a trail to a paper exit. The S5 passive bid peak of ₹153.30 cleared the ₹149.03 trigger derived from the closed premium. The next-minute model's trigger was ₹157.71. Keep the observed stop touch separate from the simulated exit. Never combine S5 with the 25,200 CE TEST.
- Verify browser receipt and first eligible frame independently. The personal five-minute index received 64 later events with no recorded frame, while each one-minute monitor pane recorded all 64. A working helper cannot certify the operator's screen.
- Audit shared API traffic before weakening a missing-input gate. Four header symbols accounted for 1,402 rate-limit log lines. Preserve the distinction between retries, unique requests and actual blocked strategy checks. See [the session evidence](docs/astra/2026-12-28-live-validation.md).

## 2026-12-28 — Installed paired monitor and pricing

- A later request inside grace does not guarantee the final minute. At the SENSEX 10:30 cut the original history response at +4.160 seconds and a single budgeted read-only comparison at +8.448 seconds contained the same four completed rows. REST returned the wrong minute and WS had no closed minute. Recovery first recorded the last minute with explicit zero volume at +26.397 seconds. Leave the cut blocked. Do not add a permanent retry or assume zero volume for absent minutes.

- Verify a rolling regime window separately from the futures input check. Both 10:25 futures prefixes were complete, while the missing 10:12 spot candle still made both regime windows unknown. Rechecking the first clean window at 10:27 confirmed recovery without rewriting earlier decisions.

- Verify each signal against the exact option and decision clock. At 10:20 the NIFTY S5 25,300 CE rendered in both monitor panes. A later snapshot showed 25,200 CE again. Looking only at the most recent contract would miss both timing receipts. A past TEST marker cannot establish a fresh frame.
- Keep original bid observations, warehouse pricing and independent same-session simulations separate. Check the dated contract and the recorded reference before using an alternate series. Do not blend conflicting prices or relabel a stop touch as a fill.
- An opening gap can coexist with later disagreement. For the shared S6 cash key the opening matched an independent read, while all five OHLCV fields disagreed for the minute ending 09:44. Copying one index's cache to another would hide the conflict.

## 2026-12-28 — Live validation across releases

- A healthy underlying feed cannot establish option chart health. Verify the exact dated contract query plan. The partial index needs the string type guard. The isolated 600-document test examined only the 34 matching documents with the guard.
- A 945-key burst fixture reproduced Flow buffer interruption with no drops. Compact samples retain only fields used by liquidity checks. Real feed gaps still disqualify measurements. Never mix samples from old and new monitors or infer that an old chart loaded a new bundle.

## 2026-12-28 — Futures volume revisions

- Check the minute end, publication, receipt and request times before classifying a conflict as an unfinished candle. The SENSEX opening volume changed from 240 to 360 between two post-close reads.
- Preserve the first accepted row byte for byte. A later, same-price positive volume revision can coexist with it in local gap recovery. Replacing it changed VWAP by 12.66 points in this replay and would rewrite earlier decision inputs.
- A saved window alone does not prove usable coverage. Verify each minute against the decision clock and re-run both strict and local paths. The 09:20 repair did not resolve the SENSEX gap that began with the 09:21 close.

## 2026-12-28 — Reversal zone rollover

- The last visible candle identifies the input day after close. Deriving the target day from it left both charts one session behind. Use the session clock and exchange calendar for live previews and preserve the replay cursor.
- Both 375-minute tapes for 24 December matched their archived daily OHLC. The preview pivot inputs gave 25,337.68 on NIFTY and 82,407.70 on SENSEX. Test a chart left open across the close as well as a fresh load before the next session.
- Avoid using the 15:15 index cutoff beyond 6 December 2026, treating Friday as the next session without checking holidays, or carrying yesterday's intraday cues into tomorrow's levels.

## 2026-12-28 — Verifying forward overlays

- Check the reported Upstox expiry against market hours. The login around 01:35 IST returned a 03:30 expiry. A stored connection alone cannot establish live readiness.
- Confirmed on installed assets with simulated input that both independent candle hits, click details and freshness labels can be checked from the original event and two passive price series. The old latency route alone cannot attest TEST BUY overlays. Keep its timing samples and the isolated paired rendering check separate.
- Record gaps, late verification and price corrections separately. No observed marker is a fill. No setup is conclusive only if every required window had usable evidence.

## 2026-12-28 — Opening range paper calls

- A one-tick increase in slippage barely taxed these premiums. Stress both by tick and by percentage. December SENSEX retest fell from +₹1,035.64 to −₹45.54 at 0.5% per side. Removing each rule’s best December date erased both gains. Keep the two shortlisted setups paper-only.
- Freeze the index and premium variant before later data. Reuse identical rules in the observer and replay, then recompute independently. All 74 attempts matched. Never turn a missing ATM pair into a different strike. Skip the December 14 NIFTY gap unless the exact contracts are recovered.
- Delete failed trial code after retaining aggregate results. Test the allowed GET route, mock every infinite worker in lifecycle tests and run against a disposable database. Price recorded events directly after close. Rerunning a signal on repaired candles changes what the observer could have seen.

## 2026-12-26 — Whole-lot exits and S5 counterfactuals

- Lesson. A signal and a position have different evaluation windows. Carry the original pair or wick into management, keep position checks running at midday, enforce whole lots and sell only after the relevant cut. Count explicit quiet futures windows separately from missing data.
- Worked. The frozen entry ledger and the independent replay agreed on four earlier S1 exits and one S2 exit. Two overlapping SENSEX setups drove most of the improvement. Excluding them left a ₹580.37 improvement. A timing-only control separated the S5 exit effect from the delayed entry.
- Avoid. The first close below the breakout level removed 12 winners on otherwise identical delayed entries. Never promote a rule based on a single period or tune around these same failures. [Reproducible comparison](docs/astra/exit-study-20261226.md).

## 2026-12-26 — ASTRA loss attribution

- Lesson. Reconcile the basket and simulator before interpreting a net total. The earlier filter saved ₹2,367.87 of trading friction while worsening price movement by ₹1,741.50. The original ledger contained neither replacement expiry rule.
- Worked. Join frozen contract and decision identifiers, recover S4 trigger reasons from the original candidates, and replay S5 from actual minute bars with the previous floor checked before the high. All 70 S5 paths matched. Of 61 stop exits, 16 made money.
- Avoid. Counting all STOP labels as losses or choosing a live exclusion from nine SENSEX cases. Eight were puts. Preserve entry and exit reasons separately. Keep diagnostics on post-entry moves out of the signal decision. [Loss review](docs/astra/loss-attribution-20261226.md).

## 2026-12-26 — Premium evidence and closed candles

- Lesson. Coverage can remain unchanged while the actual decision flips. Every assumed delay gave 25 usable chain windows, but five changed their selected snapshots. The 8 October SENSEX winner changed the sign of the estimated effect.
- Worked. Rejoin the exact option without an unrelated book requirement. Count receipt clocks separately from request clocks. Check original timing against the recorder's insertion order and compare every outcome to the frozen ledger. Independent delta calculations and SQL totals agreed.
- Avoid. A matching candle and a converged delta estimate do not reproduce a chain observation. Four of seven recorded decisions differed from the minute estimate. Keep recording early enough to collect three observations before a setup. [Study](docs/astra/premium-strength-20261226.md).

## 2026-12-26 — Visible panels and Flow eligibility

- Lesson. An expanded button or a mounted panel can still leave the entire result outside a scrollable drawer. Check actual visible height and interact with one control inside each panel.
- Worked. Test the selected index and exact option separately from Classic. Repeat on the installed bundle with mocked APIs. Use paired positive and wrong-strike controls for arrows. For Flow, compare the same priced cases before and after each test and check counts independently against the original ledger.
- Avoid. A shared strike is not a shared signal clock. The reconstructed NIFTY setup preceded its recorded call by 12 minutes. Never substitute a candle result for an absent executable quote. Both shorter-horizon winners would have failed the premium check.

## 2026-12-26 — Candidate-specific Flow measurements

- Lesson. Keep the option and decision time fixed. Both archived S5 puts differed from the nearest ATM strike. Their premium and bid-persistence readings disagreed, so report both measures independently.
- Worked. Extract pure calculations shared by the legacy tools and ASTRA. Consume producer receipts in a separate worker. A passive, bounded stream buffer includes chart-only leases that can be absent from persisted ticks. Compare producer, shadow and visible IDs separately. The installed replay and the two source replays agreed.
- Avoid. The first implementation imported a legacy module into the observer. The import-isolation regression caught it. Keep that test intact. Never interpret a later snapshot, a missing window or an empty dashboard as proof a candidate passed or failed.

## 2026-12-26 — Market data at the decision boundary

- Lesson. A chart can later show a complete session even when the first bar arrived too late. Trace the stream connection, receipt and decision times before classifying a missing prefix.
- Worked. Pre-arm the existing listener, then retest admissions against the post-close plan. Verify individual OHLCV rows against independent five-minute bars. Only explicit unchanged zero-volume minutes with a matching preceding close can bridge local continuity. Replay matched 68 intervals per index and rejected four wholly quiet SENSEX intervals.
- Avoid. Never join incomplete OI rankings from different times or count the minutes following a single expiry veto as new outages. Strict Flow v2 repeated seven standard paper attempts. Compare unique candidate IDs before judging incremental value.

## 2026-12-26 — Session strategy selection and chart visibility

- Lesson. Select eligible strategies at each original decision minute, before voting. Keep all source observations for research and restart recovery. A missing marker must never cancel an active opposing vote.
- Worked. An isolated database reproduced a delayed save, a missing opposing marker and pauses before and after a decision. The installed app reproduced the two December 24 S5 calls. Simultaneous WATCH and buy markers on both charts exposed an overlap missed by shape and color checks. Reserve the wick and the arrow hit area before placing badges.
- Avoid. Do not infer engine membership from a research toggle or blame a quiet session on shadow mode. Check the minute-by-minute reasons. Verify mounted optimizer plugins separately from image contents when checking a release.

## 2026-12-25 — Timing ASTRA signals

- Lesson. A committed decision, an API response and a marker frame have different clocks. Separate cold option selection from an already visible contract. Keep the user's own chart timings separate from the automated monitor.
- Worked. A bounded queue, a separate writer, a stalled-writer test and a real localhost smoke check covered both slow storage and the installed browser path. The monitor borrows the ASTRA stream and local tape without importing the app runtime into the observer.
- Avoid. The frontend proxy handles the tick stream only for this feature. Send batches to the configured API. Use the allowed localhost UI origin and select one Node executable in Windows PowerShell. See [session steps](docs/astra/signal-latency.md).

## 2026-12-25 — ASTRA early prices and market context

- Lesson. Moving the whole S3 window changes both the set of setups and the entry time. Holding the anchor fixed made it possible to separate gains on earlier matches from losses on extra attempts.
- Worked. Keep the original aligned control, match by exact contract and compare the first qualifying minute. Test passive coverage when the next ATM moves past the old wings. Use simulated data with the installed chart bundle and verify both panes after a timeframe change.
- Avoid. A smoother regime label can classify fewer trends without improving direction. Revised history and successful chart clicks cannot establish live opportunities or fills. [Evidence and next checks](docs/astra/minute-study-20261225.md).

## 2026-12-25 — Intrabar ASTRA markers

- Lesson. The clock for a provisional display can differ from the clock for a confirmed signal. A BSE trade timestamp can lead the provider frame. Keep the bounded preview allowance out of the sealed decision path.
- Worked. [Replaying the retained prices against S5's sealed state](docs/astra/intrabar-watch-20261225.md) reproduced all three recorded confirmations with an earlier WATCH. Two independent chart panes shared a single live reader. The browser tests covered clicks over indicator lines and loss of a fresh quote.
- Avoid. A new candle must never refresh an expired watch. Do not equate a crossing with a confirmation, count the two tick collections twice or assume a holiday stream proves live delivery.

## 2026-12-25 — Live index clocks and the S3 shadow

- Signal timing before the intrabar release. The original bid watcher registered confirmed signals only. The controlled pullback uses a separate shadow journal, so an S3 label alone cannot validate it.

- Lesson. A price time, a feed frame time and the time a candle becomes available answer different questions. Assign the price by event time and enforce availability separately at each decision. Keep eventual corrections for chart history.
- Worked. [Replaying ingestion order and deferred writes](docs/astra/s3-shadow-20261225.md) matched 1,321 of 1,332 closes against later intraday data. Original bars matched 757. The VM also woke 1 ms early on a scheduled check. Rechecking wall time with the existing wait helper prevented a one-minute delay.
- Avoid. Do not count a revised-only pattern as live, a missing book as a zero return, or a holiday heartbeat as a validated signal. Preserve the first opportunity across restarts. Observe both expiry legs prospectively.

## 2026-12-25 — S3 controlled pullback

- Lesson. A price revision can create a pullback. On 22 December the historical NIFTY move of 0.30 points was flat on the originally recorded closes. This was the only [pullback](docs/astra/s3-pullback-20261225.md) with two qualifying decision books.
- Worked. Freeze the earlier breakout at its own decision clock. Audit the entire 25-minute window, rerun shared pricing against prior ledgers and independently reconcile every signal. All 32 priced trades matched. Removing April 2026 left ₹23.37.
- Avoid. Do not round an off-tick path into a fill, optimize thresholds against revised candles, or assume the 1 September split is unseen. Preserve the historical result and separately score prospectively observed evidence.

## 2026-12-25 — S3 failed breakouts and wick sweeps

- Lesson. Across the [166 common expiry sessions](docs/astra/s3-reversals-20261225.md), wick sweeps lost ₹1,578.55 less than premium compression and still lost ₹8,820.42. Require a comparison against staying out as well as the previous strategy.
- Worked. Freeze the two patterns, rescan every boundary, preserve first opportunities and compare dates with sufficient inputs. Independent checks matched all 292 simulated paths. Use explicit string type and existence constraints for partial-index queries on the dated option key. MongoDB explain showed the index scan after the change.
- Avoid. A wick cannot prove a liquidity event. Do not promote the near-break-even NIFTY subset, infer live fills from candle opens or retune the regime classifier against these results.

## 2026-12-24 — Shared ASTRA spot regimes

- Lesson. A responsive label is not an entry edge. Only 146 of 318 expanding held breaks moved favorably after ten minutes. The filter lost ₹247.78 more than S3 alone on the subset without known earlier option gaps.
- Worked. Freeze one rule, share session and receipt validation, then compare regime labels from truncated and extended tapes. Verify the same accepted dates independently and include zero returns for skipped opportunities. See the [v1 evidence](docs/astra/market-regime-v1.md).
- Avoid. Promoting a filter because it traded less and lost less overall. Exclude the closing auction even when session bounds include it. Never replace the existing master priority field with an unvalidated research label.

## 2026-12-24 — S3 premium compression

- Lesson. A feedback rule can look profitable because a short winning cluster both turns it on and pays for its later losses. Without five October puts the rolling control never selected a trade. See the [S3 evidence and replay](docs/astra/s3-adaptation-20261224.md).
- Worked. Rebuild from dated contracts, verify the opposite leg at the actual simulated exit, compare underlying moves over fixed horizons and rerun the control after removing a month from its inputs. Use the same warm-up dates for both sides of a comparison.
- Avoid. Removing only the selected month's P&L while retaining it in subsequent rolling decisions, or searching for a later setup when the first one lacks fresh quotes. Neither historical test warrants live promotion.

## 2026-12-24 — S5 continuity and expiry checks

- Lesson. A missing primary spot row can reflect a failed combined request. Both indices had timely warehouse spot on all 95 blocked minutes each. A usable paired option receipt remained for only 15 NIFTY minutes in the conditional drill.
- Worked. Preserve the failed batch, verify a single independent paired receipt at its original cutoff and compare the signal IDs through replay. Count actual recoveries separately in the next session. The [verified rollout and schedule](docs/astra/continuity-20261224.md) include S4 exit observations beyond the last decision time.
- Avoid. Calling absent expired evidence a proven outage or fresh candles a guaranteed fill. The S3 compression test gained ₹8,351.06 in the later sample and lost ₹16,390.19 overall. Stop selection here and keep all three alternatives in research.

## 2026-12-24 — ASTRA live inputs and historical challenge

- Lesson. Better input coverage can expose a weak rule. S2 reached 229 post-warm-up evaluations versus 140 before, while the extra candidate lost ₹673.24. S3 reached 29 volume-ready sessions versus 11 and lost on each simplified trigger.
- Worked. Pin prior-session contracts from the prior close, isolate invalid histories, keep clocks and volumes exact, run a chronological comparison with higher friction, and replay the original journals after rollout. Use the [dated report](docs/astra/live-study-20261224.md) and register local research files with the 56-day cleanup task.
- Avoid. Inferring quote availability from a final candle or collapsing a failed batch into a missing spot diagnosis. Only one S4 rejection in 82 had a qualifying archived decision book. One best result reversed the sign of the later sample. Do not promote or retune from that evidence.

## 2026-12-24 — Historical ASTRA decisions and expiry coverage

- Lesson. Count each stage separately. Of 218 expiry sessions, S3 had enough volume history on both legs on only 11. The close variant never fired. Neither that result nor the 44 simulated S4 entries establishes what a live bid would have done.
- Worked. Replay raw journals separately, use dated contracts, isolate discovery data from later targeted downloads, check both archives at the decision time and reconcile each priced row after costs. See the [dated review](docs/astra/history-20261224.md).
- Avoid. Holding the 14:00 S3 pair restored six signals but all six lost. Counting 49 follow-on S4 sequence gaps as independent failures obscured the original range veto. Keep the first cause and leave unpriced attempts visible.

## 2026-12-24 — ASTRA futures coverage and the next cycle

- Lesson. Separate a provider candle, a timely receipt and actual trading activity. On the dated SENSEX future, 344 chart rows included 151 unchanged, explicitly zero-volume minutes. The older observer's ten accepted minutes measure a different property.
- Confirmed approach. Check each complete five-minute interval against independent provider bars, allow verified quiet minutes zero weight only in the local study, and resume after a traded interval. Both series reconciled across 136 intervals. The installed app also verified all 7,800 prior option minutes for NIFTY after combining historical and intraday dates. Use the [validation handoff](docs/chart-terminal/astra-adaptive.md) and capture the original input counts before pruning.
- Avoid. A whole chain and a full-quote request have different coverage. The next SENSEX listing exceeds the 500-instrument quote limit but its 536-leg chain was complete. NIFTY needed the full-quote path. Never splice snapshots with different clocks, infer an OI update from a quote time or treat an ineligible expiry arm as a live test pass.

## 2026-12-24 — ASTRA master inputs and consensus

- Lesson. A complete decision journal can coexist with severe market input gaps. Count exact dated candles by source and instrument, then measure how many consecutive minutes a strategy could actually use.
- Confirmed approach. Join whole candles only inside their own receipt deadlines. Keep a separate local stream source. Check the unfiltered journals before displaying or alerting a direction. On both saved indices, the original S5 event led the final observer by about ten seconds. The one-millisecond boundary check caught the period where an early alert was possible.
- Avoid. Do not let a filter hide an opposing signal, confuse a V3 minute with a day bucket, equate a quote arrival with an OI update, or use a later candle to reconstruct a past decision. Keep per-source gap reasons in the application log before temporary rows expire. See the [master input checklist](docs/chart-terminal/astra-master-inputs.md).

## 2026-12-24 — Paired ASTRA and S5 reconciliation

- Lesson. A filtered list is insufficient for deciding whether another layer may draw a signal. The paired canvas now has one owner when ASTRA Live is enabled.
- Confirmed approach. Reproduce hidden, delayed and conflicting observations in the actual chart component. Preserve standalone S5 detail while matching receipt identity, suppressing disputed lifecycle marks and checking both real marker targets. The final isolated run passed all 576 frontend tests.
- Avoid. A new callback on every quote can detach marker listeners. A blanket conflict warning can mask unrelated valid signals. Check that a failure to refresh cannot erase a known disagreement.

## 2026-12-24 — Paired Charts rollout

- Lesson. Check the latest cutoff of every tracked option before a future restart. The expiry report and the headline feed had closed while NIFTY still had an observer through 15:45.
- Confirmed approach. Keep immutable decisions separate from moving bid summaries. The closing projection matched a direct stored-track restore. Both real marker clicks and Why matched the original SENSEX receipt on port 3000.
- Avoid. Do not hide the additional disconnect gap or infer broker availability from Upstox authentication. Preserve the initial mismatch evidence and the later, settled check.

## 2026-12-24 — Phase 2 release preparation

- Lesson. A dated study depends on the installed build and its chart routes. A scheduled wake alone cannot establish completion.
- Confirmed approach. Compare the original decision digest and bid ledger first. Then click both paired markers and Why with the same cutoff. The SENSEX 82700 PE check matched all three IDs. The historical projection held one sample while the separate live checkpoint had 1,083. The stale-level guard stayed active.
- Avoid. Keep recovered data and missed monitor wakes visible. Compare Windows build paths as paths while checking image identities and other Compose settings exactly. Keep the matched rollback pair.

## 2026-12-24 — Paired Charts implementation

- Core lesson. Focus selects chart tools. The pinned, verified dated option owns the trade ticket. Never let focus or a reused venue token transfer an Instant preview.
- Confirmed approach. Start on the installed ASTRA revision. Test delayed previews across unmounts and history. Use the same archived S5 decision to check Journal, both candle markers and Why. At 1440 × 900 the side inspector preserved 650 px on each plot. The final 744e301 run passed 559 frontend tests in 55 suites.
- Avoid. A stacked inspector reduced plot height. Long data notes broke vertical alignment. A frontend-only production swap would change the O2 browser path and produce a source mismatch. Keep the paired preview on port 3301 and the existing app on port 3000 until the scheduled study is reconciled. Recheck a genuine Phase U receipt separately.

## 2026-12-23 — ASTRA Phase U

- Core lesson. Track the bid at the first committed confirmation and keep the decision immutable. An unchanged last-trade time can conceal multiple bid changes. A simulated target, reversal and stop with the same quote millisecond survived on both indices. The existing minute path alone cannot recover their order.
- Confirmed approach. Filter the existing broadcast locally and lease only confirmed contracts. Test the real normalizer, queued burst, delayed acknowledgement, cancellation and restart with a disposable database. Freeze the pending write across retries so a newer bid cannot turn an uncertain acknowledgement into a duplicate or a permanent revision conflict.
- Avoid treating an intraday download as timely opening evidence. Preserve its actual receipt and admit it only into a later eligible local evaluation. With no raw tape, historical inspection between checkpoints can show only retained prices and level changes. A later high cannot be projected into an earlier cursor.

## 2026-12-23 — Phase T alongside O2

- A temporary quote viewer can see a bid that the warehouse never saves. Testing only persisted ticks misses that gap. Passing normalized full-feed frames through the existing local broadcast proved that the chart can observe the bid without adding a broker subscription or changing the other consumer.
- Keep the original decision and later bid measurements separate. A delayed listener was cancelled at the normal and expiry observer deadlines on both indices. Reconnects and missing depth must leave gaps. Never reconstruct these observations from a later update to the same trade.
- Test the compiled chart from a fresh browser profile. Enabling server sampling alone leaves the chart switch off. The opt-in frontend build setting and the independent server setting are documented in the [Phase T guide](docs/astra/phase-t.md).

## 2026-12-23 — ASTRA Phase T

- Moving from a canvas marker directly to a DOM button can fire a canvas leave after the button starts its preview. Keep their hover states separate. Verify the transition with the compiled chart in a browser, since a component test alone missed it. Anchoring the card to the viewport preserved the candle position and kept the stop visible on a narrow screen.
- Preserve the exact dated tick with the signal. Both indices retained the same price plan and original ID after the test master was cleared. Reconstructing an old decision from a later master can change the displayed thresholds.
- A sampled bid can demonstrate a threshold touch. Only the replay ledger can establish a simulated fill. Keep [these chart labels](docs/astra/phase-t.md) separate and inspect both receipts when an entry and signal share one chart point.

## 2026-12-23 — ASTRA P1 and offline Q–S

- Shared inputs still need independent approval. The 1.1% pre-move fixture passes S3 and fails S4 on both indices. Preserve the strategy name on each opening check and require its own current frame.
- Commit raw observations before comparing them. Replaying 340 synthetic cuts per index with one deliberately omitted comparison retained four unmatched signals per index. Expose both counts and compare the exact signal ID at the journal cursor.
- A delayed partial can fill below the new stop. Arm the remaining units immediately and wait for the next eligible bid. Reusing that bid twice, triggering on a stale bid or treating unresolved exits as closed would distort the research.
- A browser check with intercepted requests verified the profile handoff, two-index replay and net after costs in the compiled client. Keep [O2 observations](docs/astra/phase-o1.md) separate from [P1 comparisons](docs/astra/phase-ps.md). Synthetic results do not measure coverage or profitability.

## 2026-12-23 — ASTRA O1 · Observation continuity

- **Lesson.** A connected feed can still contain values from a previous socket. Compare the manager session and reconnect count even on silent cuts. Drop ambiguous buffered data and rebuild continuity from fresh observations.
- **Verified.** [Recovery fixtures](tests/test_astra_feed_recovery_o1.py) exercise both indices, silent restarts, rapid reconnects, first-write seals and the uninterrupted S2 comparison. [The saved-session review](docs/astra/phase-o1.md) found one S5 signal before the shared observer started. Its independent receipt preserves the ID and arrival time. Check trading minutes and auction eligibility as well as expected candle counts on closed dates.
- **Avoid.** Counting repeated five-minute waits inflates rejection totals. A cleared cache cannot prove a failed pre-open download. Use each manifest section's known time when rewinding. A later section must not hide earlier evidence.

## 2026-12-23 — Phase N installed on AlphaForge

- **Lesson.** Test the latest coverage state and historical evidence independently. Both after-hours API reads had no field sample. The 14:30 IST cursor returned recorded field counts and the timing policy for both indices.
- **Verified.** Both installed builds match `1499bed`. The earlier S5 histories were unchanged. A browser check matched the saved SENSEX signal to its journal ID and exact spot and dated option candles. The pre-open file rehearsal used an isolated clock and mock store.
- **Avoid.** Never infer missing intraday coverage from a blank after-hours table. Do not infer live availability from an isolated pre-open rehearsal. Check the actual dated master after login.

## 2026-12-23 — ASTRA daily preparation

- **Lesson.** A prepared session and a confirmed intraday setup answer different questions. Retain separate evidence for each. Once temporary checks expire, show their absence without inferring a missed opening.
- **Verified.** The [daily selector](backend/app/option_engine/daily_cycle.py) reproduced all ten dated SENSEX contracts. The [cash basket](backend/app/option_engine/daily_cash.py) matched the five saved names. The history validator checked 15,600 prior minutes offline. Simultaneous indices, late operator input, restarts and replay passed against disposable MongoDB.
- **Avoid.** The warehouse importer can store a missing volume as zero. Require provider confirmation for those days and compare overlapping candles. Keep stored timestamps in UTC when reading BSON, including on an IST host. Preserve every manual section and its live monitoring schedule during source-only releases.

## 2026-12-23 — ASTRA pre-open history and cash constituents

- **Lesson.** A completed earlier session downloaded before today's open can seed an explicitly dated AVWAP study. Its receipt time cannot prove historical intraday availability.
- **What worked.** Check every expected minute and its exact series, compare overlaps, use the full stored chain for ranking and reserve continuous live observations for OI changes. All 6,630 overlapping records matched across the chosen history. Same-ISIN NSE listings covered all 1,875 tested constituent minutes in the regular session.
- **Avoid.** Do not count silence as zero, carry a synthetic close through empty periods or infer current adjusted weights from an older factsheet. The [fixed basket and history studies](docs/astra/preopen-study.md) remain separately labelled.

## 2026-12-23 — ASTRA receipt age and feed continuity

- **Lesson.** Small publication delays and a broken stream require different responses. A fresh field on each endpoint alone cannot prove a continuous fifteen-minute comparison.
- **What worked.** Compare frozen field identities at all four five-minute cuts. The 11:37 feed stop/start invalidated the first window. The next full window confirmed 358 NIFTY and 267 SENSEX pairs. A bounded, recorded timing allowance admitted delayed fixture signals and preserved older replay rules.
- **Avoid.** Do not reuse a prior connection, infer a zero from silence or replace missing field clocks with chain snapshots. An earlier stored chain showed zero OI for 115 missing SENSEX records. That explains why searching for more subscriptions alone is insufficient.

## 2026-12-23 — [ASTRA field coverage and immutable chart links](docs/astra/phase-lm.md)

- **Lesson.** Subscription, field receipt, repeat observation, change and a continuous 15-minute pair measure different things. Show the full dated denominator and preserve strict field clocks separately.
- **What worked.** Compare a receipt at its exact millisecond to the same receipt after later decisions. Both indices and both directions exposed an S5 annotation that changed when shared arbitration arrived later. Keeping that decision in the shared report fixed all four cases.
- **Avoid.** Never attach newer metadata to a confirmed point or turn a missing opening input into a retrospective admission. A presentation failure must not discard a valid strategy decision.

## 2026-12-23 — ASTRA minute clocks

- A monotonic sleep can finish a few milliseconds before its wall-clock deadline. Observations clustered near 70 seconds after the minute gave the clue. Simulating a five-millisecond early wake reproduced the previous-slot read on both indices.
- Recheck the absolute target after sleeping. Keep the deadline and the old receipts unchanged. Never solve an early wake by broadening the admission window or replaying the missed decision as live.

## 2026-12-23 — [Phase K local WebSocket evidence](docs/astra/phase-k.md)

- **Lesson.** A new field observation may repeat the old value. Track last seen, first seen in this run and last observed change independently. Preserve provider evidence as a separate control.
- **Worked.** Run identical dated setups through two journals and remove each source in turn. Verify replay and prefix IDs, including the expiry book's frame and local receipt. In a short read-only sample both indices showed changing delta with unchanged OI. A longer sample also showed OI changes.
- **Avoid.** Treating a reconnect snapshot as a change, borrowing the tick's last trade time, carrying a 15-minute comparison over a gap, or calling partial coverage a complete feed. A mid-session install cannot recover pre-open evidence.

## 2026-12-23 — [Phase J market inputs](docs/astra/phase-j.md)

- **Lesson.** A complete price ladder can still lack independent OI and delta timing. The 09:28:45 IST warehouse samples had 370 NIFTY and 382 SENSEX legs and no usable field clocks. This limits what those records can prove.
- **What worked.** Check the dominant contiguous strike grid, retain all listed terms in OI ranking and resist a missing middle strike. Share one minute claim across indices, wait for S5's opening attempts and verify accepted and rejected paths with replay from MongoDB.
- **Avoid.** Never relabel quote time as field time or a later series as the current expiry. A synthetic signal demonstrates the software path. It cannot establish real feed coverage or an edge.

## 2026-12-23 — [Phase I shared observations](docs/astra/phase-i.md)

- **Lesson.** The S5 opening shortlist, selected pair and afternoon observation clock have different lifetimes. Sharing the S5 stop time would silence the expiry strategies.
- **What worked.** Retain exact opening receipts and the normalized decisions. Check replay, keys, prices and timestamps before discarding redundant payloads. Both full-session fixtures kept identical coverage and replay after compaction.
- **Avoid.** Never infer OI freshness from quote time. A slow writer needs its whole commit budget. Rotate cleanup pages past unverified rows so that records retained for investigation cannot starve later sessions.

## 2026-12-23 — [Phase H consolidation](docs/astra/phase-h.md)

- **Lesson.** A generic derivative close can change S4 time-to-expiry even when each branch passes its own tests. Pass the actual dated expiry and test both indices with an independent clock. Verify the opening minute and receipt time separately.
- **Worked.** Compare the current application tree with the published tree, then check each shared file. Exercise real chart replay, Signal Lab and both receipt IDs. Reproduce failures against a clean copy of the earlier source before interpreting them. Explicitly set a disposable test database and give the simulated paper stop a fake conditional service.
- **Avoid.** Never fall back to a developer's MongoDB during collection. A test clock fixed in the input but left at wall time in the retention route ages the control rows. Preset comparisons also need the same session calendar and dated contracts, including shortened sessions. A later-weekly price or a complete quote series cannot prove a traded opening candle for the nearest expiry.

## 2026-12-23 — [Adaptive Reversal Zones and ASTRA](docs/chart-terminal/adaptive-reversal-zones.md)

- A contiguous candle list can still be stale. At 09:20 an uninterrupted prefix ending at 09:18 originally produced projections. Compare the count with all completed intervals due at the cursor and keep pre-gap cues.
- Check both ancestry and patch equivalence before publishing a feature from a rollout. The earlier compatibility build contained the indicator while the remote source lacked it. Integrate the remote-based feature commit and test the chart-to-journal links for both indices.
- Keep the local deployment record separate from the portable feature documentation. Check worktree junction targets before cleanup because a disposable frontend can share its dependencies with an active checkout.

## 2026-12-23 — [ASTRA offline replay](docs/astra/replay.md)

- A count of 20 cannot prove the same 20 contracts were observed. Compare the exact dated keys against a shortlist fixed before the reference minute. Never infer trades from a recovered quote feed.
- A pending reservation can understate risk after a price gap. Reserve the greater of marked loss and initial risk, block new exposure during unresolved exits and recheck pending simulations when limits change. Direct timeout tests caught an event-loop assumption.
- Verify chart linkage with the same signal ID across export, reload, chart and journal. Test local-only indicators in a disposable combined copy. The origin chart accepts a replay prop while the later local chart owns its replay hook. Passing the prop to both concealed the local cursor in the first rehearsal.
- Avoid treating synthetic coverage or model round trips as evidence of profitability. The next useful evidence is a genuine dated, fully timestamped session with verified depth, volume and OI clocks.

## 2026-12-22 — [ASTRA receipt integrity](docs/astra/observation.md)

- A complete set of quotes cannot certify a complete traded minute. Two different trade prices can map to the same persisted key. Treat unknown trades as missing.
- Filter by contract and receipt clock before taking the earliest chain. Pin the opening list, keep all misses, and test both symbols against one clock and one request budget.
- A direct push of the development branch would include unrelated local history. Rehearse against the actual remote base, compare the recorder files byte for byte and verify a chart receipt through replay. Keep synthetic and live results separate.

## 2026-11-02 — Session-change rollout

Core lesson: verify a displayed financial value against the exact served quote,
then change the chart timeframe to detect accidental candle-based calculations.

Confirmed approaches: after fresh operator flat-account confirmation, recreate
only app services; preserve Mongo identity/start time; compare host and running
source fingerprints. Decimal arithmetic from actual SSE fields matched the
Chrome header on 1m/5m/1d. Tooltip retained the reference and quote time; browser
reported no errors. Current broker position/order books were empty after rollout.

Dead ends: do not guess provenance endpoint names (`/api/version` is absent;
the documented source route is `/api/build-info`). Do not count an after-hours
snapshot as proof of moving live ticks. Screenshot and rollout evidence are in
docs/chart-terminal/session-change-checkpoint.md.

## 2026-11-02 — Chart day-change reference

Core lesson: a candle return is not a trading-day return. Keep the header quote
and previous session close together; never derive the day change from the
selected timeframe's candle open.

Confirmed approaches: pass the already-decoded Upstox close reference through
the chart's sanitized stream, validate exact instrument identity, expose the
reference in a tooltip, and label old quotes with their actual India date.
Focused tests cover arithmetic, missing data and midnight; a memory-only mutation
proves the stream regression detects the omitted field. Independent review traced
the same field through the existing market header. Production build passes.

Dead ends: a test helper's default argument replaced explicit `undefined`, so
the missing-field fixture had to assign it after construction. A prior day's flat
confirmation and an empty local guard are not proof of current broker exposure.
Deployment checkpoint: docs/chart-terminal/session-change-checkpoint.md.

## 2026-11-02 — Independent indicators and styled drawings

Core lesson: indicator type is not indicator identity. Keying series by `ema`
silently discards a second EMA; assign stable instance IDs and derive child
series/pane IDs from them, while keeping calculation type separate.

Confirmed approaches: independent linear-series fixture verifies EMA20/EMA50;
React tests change/remove one peer without touching the other; the installed
drawing library parser is a second check on saved semantic anchors/styles.
Real Chrome reload confirms persistence and visual appearance. Tests passed:
22 Node and 22 React, plus production builds. Frontend-only rollout avoids a
trading backend restart when broker exposure cannot be freshly read.

Dead ends: exact floating-point equality for recursive EMA; mistaking a browser
background-tab fullscreen refusal for a renderer bug; trusting an agent handoff
after its usage limit before checking files. Agent wrote no source; root finished
the scoped work. Current checkpoint is docs/chart-terminal/tools-extension-checkpoint.md.

## 2026-11-01 — Chart terminal rollout and visual acceptance

Core lesson: a DOM assertion does not prove that a trading overlay is visible.
The P&L chip existed in React tests but the chart canvas painted above it. An
isolated, clearly synthetic browser fixture exposed this; isolating the canvas
stacking context made the chip visible, verified before the final app rebuild.

Confirmed approaches: inspect authenticated empty books plus guard/conditional
state after operator flat confirmation; recreate only app services; preserve
Mongo; compare host/running source fingerprints; check real index/equity/F&O
history and UI pagination; check viewer lease cleanup separately from execution
ownership. Final selected checks: 112 Python, 19 React, 18 Node; production builds
pass. The real app is deployed locally and the next gate is an open-market run.

Dead ends to avoid: attempting broker login in the synthetic preview (it has no
broker backend), or repeatedly starting the feed outside market hours. Existing
feed supervision intentionally stops it when MARKET_CLOSED. Do not alter that
policy merely to make a Sunday test display a green live badge. Source and UI
evidence are saved in `docs/chart-terminal/implementation-checkpoint.md`.

## 2026-11-01 — Chart terminal source and independent review

Core lesson: desired subscription ownership is not proof that a transport send
reached the provider. An uncertain chart subscription must be explicitly retried
when execution takes ownership; otherwise a live position can appear covered
while receiving no price updates.

Confirmed approaches: scoped agents wrote chart data, math and UI files while
root owned shared feeds and integration. Fake sockets and the real stream loop
exposed failed-send promotion, recycled derivative identity, REST/SSE ordering,
and cross-product protection bugs. Each has a regression and correction. Root's
selected run passed 112 Python, 19 React and 18 Node checks; CI production build
passed. Public-master search confirmed symbols beyond the stored indices.

Dead ends to avoid: treating a token as permanent contract identity, a fresh
price as proof of a fresh broker book, or a browser REST refresh as sufficient
when the server accumulator still holds old extrema. Never replace missing index
volume with a mean labelled VWAP. Repeated usage limits were recovered from
file-owned checkpoints without restarting research or discarding prior work.

Remaining limit: Docker and the API were stopped. No running-app or market-session
pass is claimed, and no broker/session/order action was performed. Await the
flat-account confirmation required by HANDOFF.md before restarting trading services.

## 2026-10-26 — Conditional rollout to local main

Core lesson: distinguish a feature commit from a build made from the whole dirty checkout. Selectively stage feature hunks while preserving unrelated user work, then disclose that the running image also contains retained local changes.

Confirmed approaches: fetched origin and confirmed local main matched; staged only conditional hunks in shared executor/router/server files, plus feature files and build dependencies; committed feature as 91a5977. Production image build passed; recreated app services with --no-deps, preserving Mongo's identity/start time. Verified actual conditional Python hashes, API heartbeat, all supported metadata responses and rendered paper-default panel. Evidence: `docs/quick-trade-audit/ROLLOUT.md` and `rollout-verification.json`.

Dead ends: Windows subprocess text-mode newline translation made a selective Git patch fail; byte-preserving input applied it without modifying working files. Browser indices/locators became stale when the user moved the embedded tab into Upstox login; inspected the current tab and left the authentication flow intact. No speculative login or trading action. Behavioural tests and live acceptance are still unverified; configuration readiness is not authenticated-session readiness. Remote origin/main not pushed under the local-main interpretation.

## 2026-10-26 — Running Quick Trade page checked in Chrome

Confirmed: the user's existing localhost Live Broker tab renders the legacy Quick Trade form, without conditional/manual tabs. The displayed frontend/backend source capture is 2026-10-25T06:12:11.779174+00:00 with matching prefix fbe29b83e58a; matching means the two running builds agree, not that they include current checkout changes. The checkout QuickTrade component contains the new tabs. The startup script explicitly skips rebuilding a healthy stack.

Core lesson: source completion and deployment are separate checkpoints. Starting an existing image does not import new source. Dead end avoided: do not treat this as a browser-cache problem or rebuild a trading backend blindly. The page reports both broker/data sessions expired and broker exposure unknown. This inspection made no trading, login, build or restart changes; a browser-panel open was requested in Codex.

## 2026-10-26 — Conditional Quick Trade implementation

Core lesson: durable intent includes amendments and cancellation state, not just the original entry. Save the exact pending stop-price pair before modifying it; otherwise a lost acknowledgement makes the legitimate new broker price look foreign after recovery.

Confirmed approaches: file-owned rules/adapter/UI work integrated by the primary; existing transmit boundary retained; root source review identified canceled-preview redemption, exit-band rounding and latest-tick-only crossing gaps and implemented corresponding guards. Python compileall, Babel parsing and whitespace checks passed; evidence is in `docs/quick-trade-audit/implementation-syntax-checks.txt`. These are not behavioural checks.

Dead ends: a helper's usage limit prevented final UI follow-up; primary completed it from the shared checkpoint. Do not treat an accepted cancel as a zero fill, an unavailable book as flat, historical audit tests as new-feature evidence, or a process-local mutex as cross-process protection. An initial documentation patch failed on a mismatched anchor; corrected the anchor before retrying, with no partial success claimed.

Checkpoint: source saved, no deployment/live orders/session changes. Operator deferred tests; behavioural correctness, runtime integration and live acceptance remain not verified. Full status and limitations: `docs/quick-trade-audit/IMPLEMENTATION.md`. Next session starts with isolated tests/paper runs, not real-money experimentation.

Orchestrator session log: one core lesson, confirmed approaches, and dead ends per execution,
so the next session starts smarter. Newest entry first.

---

## 2026-10-07 — Live guard slow-cycle starvation under continuous ticks (Claude Opus 5.5)

**CORE LESSON — an event-woken loop tested on a frozen clock cannot show starvation.** The guard's tick wake
restarted the 1.5 s timeout of its only broker read. A held contract ticks ~1/s, so the read never ran and the
fast pass went blind once its cached book passed 5 s. Every loop test injected `now_fn=lambda: _NOW`, so the cached
book never aged and a guard with zero broker reads still squared. The storm test bounded reads only from above
(`<= 5`), and zero passed it.

Confirmed approaches:
- **Pin the timing with a virtual-clock event loop at production constants.** A `SelectorEventLoop` whose
  selector advances `time()` by the select timeout when idle runs 15 s of 1.5 s / 0.2 s / 5 s timers in
  milliseconds and in a fixed order. The guard's `now_fn` follows the loop clock, so the cached book ages for real.
  A wall-clock run of the same driver confirmed it agrees.
- **Bound a rate-limited read from both sides.** An upper bound protects the shared budget. Only a lower bound
  catches the read that never happens.

## 2026-10-06 → 10-07 — Sub-minute option-buying scalping, NIFTY and SENSEX: NO-GO (Claude Opus 5.5)

**CORE LESSON — best-of-grid on a small discovery sample is a hypothesis generator, never evidence; pre-register
and the answer usually flips.** On 6 recorded depth sessions, "fade a 30-s index impulse" topped both indices
(SENSEX +2.66 %/trade gross, t 2.28, 5/6 sessions). Written down with thresholds and kill rules BEFORE touching
the 22-session June–July holdout, it went **0/12 cells net-positive on both indices**; the NIFTY mirror even
flipped sign. A second pre-registered idea (joint NIFTY+SENSEX impulse) died the same way. The regime simply
differs between Sep–Oct and Jun–Jul, and nothing measurable predicts which regime a session is in. Full record:
`docs/scalping/` (README → 01–06).

Confirmed approaches:
- **Preserve before you measure.** The only full-depth option quotes this app ever recorded (6 sessions) sat in
  `ticks` under a 30-day TTL; the 09-07 session would have been deleted the next morning. Copying them into
  `tick_archive` (no TTL, no date field) was the first act; `recorder.py` now does it daily (default on).
- **Measure the feed before designing for it.** Upstox `full` is a ~1 Hz snapshot (index p50 1,046 ms), not
  tick-by-tick; the NIFTY index print is ~1 s stale on arrival and the options-implied synthetic forward leads it.
  "Same-minute scalping" therefore means ~60 observations a minute — nothing sub-second is testable.
- **Measure friction instead of assuming it.** ATM spreads are ~0.23 % of mid on BOTH indices (SENSEX 5× wider in
  ticks only because its premium is 5× larger). The app's 1 % round-trip spread assumption is ~4× too pessimistic,
  but STT rose to 0.15 % on 2026-04-01 and the app still charges 0.10 % — statutory costs are ~21.6 % too LOW.
- **Verify capability claims at the broker-product level.** "CO/BO for NIFTY but not SENSEX" was false for the
  API: Flattrade blocks CO/BO/MKT on every segment; LMT/SL-LMT work on both; and a resting SL-LMT sell for a long
  option is margin-rejected on this account — so protection is software-only on both indices.
- **Adversarial verifiers earn their cost.** The exec-map verifier reproduced a real-money defect in the EXISTING
  live guard (continuous ~1 Hz ticks starve the 1.5 s broker cycle; a stop breach went unenforced for 5 s) — spun
  off as its own task. The broker-caps verifier corrected "SL-LMT not verified live" (it was — margin-rejected).
- **Fuzz the order state machine against a fault-injecting simulator.** The seeded fuzz found a reconcile storm
  (archived orders re-read on reconcile re-triggered reconcile — 120,960 reconciles in one run) that 28 scenario
  tests missed. After the fix: 300 seeds, 12,621 trades, 25 % dropped/duplicated events, 0 shorts.

Dead ends (measured, do not re-run without new data): sub-minute index-impulse fade and momentum; synthetic-forward
impulse; touch order-book imbalance (no information); passive inside-spread entry (adverse selection > spread
saved); NIFTY→SENSEX lead–lag (real, ~0.1 % of premium vs ~0.46 % friction); joint-impulse SENSEX momentum. The
last spec standing (N1, NIFTY synthetic impulse, 30-s hold) was KILLED by its stage-2 replay gate: −₹605 over 39
trades (−₹15.5/trade, median −₹36, 1 of 4 sessions positive).

**Second lesson — audit the simulator before believing a replay.** The first replay said N1 made +₹745. An
adversarial review found the fill model optimistic in three ways (a resting limit filled at a better displayed
price; one 1 Hz snapshot re-consumed every second; first match on the wrong snapshot). Correcting it turned +₹745 into
−₹605 on the same tape — a ₹1,350 swing from fill assumptions alone, bigger than any edge claimed. The same review
found latent safety holes that only a real broker would hit (one missing order-book read treated as "never
accepted" → a possible double SELL; a refused cancel never re-sent; unpriced fills valued at ₹0), and verifying the
fixes exposed an exit livelock (re-price interval shorter than exchange latency cancels every exit before it lands).
A fault-injecting simulator plus a 300-seed fuzz with a "long held > 5 min" check is what caught it.

Open for the operator: stop vs paper falsification run vs measure-first (`docs/scalping/06-go-no-go.md`); the
app-wide STT update; the two spun-off live-path tasks.

---

## 2026-09-26 → 09-30 — the Live Deployments uplift, and what real data said about green tests (Claude Opus 5.5)

**CORE LESSON — a test suite is evidence about the code, not about the data.** A subagent built
the Signal Journal's EXPIRED chip and an unactioned-signal sweep with 160/160 mutants killed and
the suite green. Both did nothing on the real database: every fixture put the bar on `bar_ts`,
while a real signal doc stores it as `candle_ts` (+ `context.candle.ts`). `bar_ts` lives only on
the evaluation AUDIT record — **0 of 4020** real signals had it. The same blind read had also
emptied the Journal's date filter and zeroed "Signals today" for every deployment for weeks. The
subagent's sandbox could not reach Mongo, so it could not have known. **Sample one real document
before trusting any fixture** — `find_one` costs a second; the miss cost three features.

Confirmed approaches:
- **Deepcopy the signal-time doc in fixtures.** Two transmit-fence mutants ("read the STALE doc")
  survived because the fake stored `dict(dep)`: a shallow copy shares `risk`, so a mid-flight
  tighten also rewrote the "stale" doc and the wrong read looked right.
- **Never edit files while the full suite runs.** Five source-inspecting tests went red because
  `runtime.py` changed under them mid-run; a clean re-run was 6312/0.
- **Housekeeping transitions keep the doc's own `updated_at`.** `updated_at` is read as a refusal
  time (Live strip `last_entry.at`, timeline "Entry refused") and as the age for "purge older than
  N days". A sweep that stamped it would have moved every refusal to the sweep instant and
  re-dated June's signals to today. The retirement time lives in `audited_at` + the event.
- **Model designed idleness.** The guard skips every cycle outside the options session on purpose;
  `guard_health` read that as STALLED — a red fault every evening. It now says OFF HOURS.
- **Audit consumers before a bulk state change.** Retiring 1366 CONFIRMED signals looked like a
  relabel; a three-angle consumer audit found the Journal retention (built when AUDITED meant
  "blocked") would have started deleting clean history. Retention is now blocked-only.
- **A fix that newly reaches a hook changes that hook's behaviour.** Keying a restart-recovered
  guard entry by its real order number (G1) made the premium-momentum close hook reach it for the
  first time — including lazy-leg arming off a DEFAULT-level stop. Gate new reachability explicitly.
- **Reproduce against clean HEAD before believing a regression** (again): a failing
  premium-momentum test also failed on HEAD outside the full suite — an order dependency, not ours.

Earned rules carried over from the retired `TAKEOVER_CHECKLIST.md` (§5), kept here so they survive:
- **Test frontend logic through node, not by reading JSX** — put logic in `frontend/src/lib/*.js`
  and drive it. Specimen: a card used a `text-warn` class this theme does not define; it would have
  rendered colourless and no grep would have shown it.
- **Suspect the fixture before the code.** Four separate false failures: a wrong epoch constant, a
  stub missing `prd`, a clock mismatch, an assumed field.
- **When two modules must agree, make one call the other** — do not translate between them. Live
  spoke a different `exit_controls` dialect than paper/sim and silently discarded the config; the
  fix delegates to the shared decider.
- **Verify a claim before repeating it.** An audit agent reported "the per-position Square is
  unreachable, FLATTEN is your only manual exit". The backend showed that route squares the manual
  **test** position; deployed exits were never affected.

Dead ends: running 15-60 subagents at once repeatedly exhausted the usage window mid-run (three
workflows died with all agents failed, after partial edits that then had to be verified by hand).
Run agents in batches of three with one consolidated checker per batch, and verify any partial
edits a failed agent left behind (for code: compare the AST with docstrings stripped).

---

## 2026-08-28 — option flow into `evaluate()`, and what the mutants found (Claude Opus 5)

**CORE LESSON — when the same rule is written twice, the second copy is the bug, and only
a mutant will tell you.** The option-flow fetch decides which contract to QUERY; the pure
builder decides which contract to MATCH. Both anchor the ATM strike on the session's first
spot bar, and I wrote that rule in both places. Every test passed, because every fixture held
spot constant — so "first bar" and "last bar" pointed at the same strike and the two copies
could not disagree. A mutation flipping the fetch's anchor survived. The failure it was
hiding is the nastiest shape this project knows: the query returns a contract the builder
then discards, the column goes all-NaN, and that is *indistinguishable from an empty
warehouse* — the exact §11.1 misdiagnosis that once cost a day. Fixed by deleting the copy,
not by testing it: both now call `option_flow.first_close_by_session`.

**14 survivors out of 32 on the first sweeps.** Eleven on the pure module, three on the
fetch. Not one was a wrong assertion; every one was an assertion that was *true but not
discriminating*, because the fixture could not distinguish the guard from its absence — one
strike so identity did not matter, one expiry so the calendar did not matter, constant spot
so the anchor did not matter, 21 sessions so the growing-window branch never ran. **Write the
decoy into the fixture, or the identity test proves nothing.**

**Two guards that no test could ever pin, both found by mutation, both deleted rather than
tested.** A `k <= min_count` early return that the loop's own `range(min_count, ...)` already
covered — two guards where one does the work means neither can be killed. And a `try/except`
around a value the layer below had already coerced: unreachable, and worse than useless,
because if a future field *did* arrive uncoerced it would have converted a schema bug into
silent NaN — putting a code defect behind the same face a real data gap wears. It raises now.

**`bool(NaN)`'s cousin: the 0.0 fallback.** `app.vix.build_asof_index` does
`float(c.get(field, c.get("vix", 0.0)))` — a row that LACKS the field it is asked for silently
becomes **0.0**. Harmless for VIX (the projection always includes it), lethal for a z-score,
where 0.0 reads as "perfectly typical". Every emitted row therefore carries every field
explicitly, NaN where unknown. Verified by experiment before writing a line, not by reading.

**The guard that fired hardest was the one I nearly did not write.** `std == 0 → NaN` looked
like pedantry. On the real warehouse **60.8% of SENSEX same-minute 20-session OI-delta
baselines are literally flat** (63.1% of its OI deltas are exactly zero; NIFTY: 0.0% flat).
Returning 0.0 there — the natural-looking alternative — would have told a SENSEX strategy
"perfectly typical option flow" on six of every ten bars. Instead `flow_imbalance` is honestly
unavailable on ~61% of SENSEX bars, which is now a documented no-trade condition for
Candidate A instead of a future mystery.

**Confirmed approach: prove the constraint with an equality, not an assertion.** The whole
item exists because the live window is capped at 1,000 bars and a frame-derived 20-session
baseline would differ between backtest and live *while both looked healthy*. That is not
testable by inspection. It is testable by computing the same bar from a 1,000-bar frame and a
15,000-bar frame and demanding the numbers be identical — which they are, on the real
warehouse, for all eleven columns on both indices. A frame-derived baseline passes every
other test in the file and fails only that one.

**Dead end, and a hazard worth naming: never run two mutation sweeps concurrently.** A sweep
*writes the file it is testing* and restores it from a copy read at its own start. I ran the
pure-module and fetch sweeps at once; one restored a stale snapshot and left `warehouse.py`
mutated on disk, which then produced one bogus survivor and one bogus missing anchor and sent
me investigating a regression that did not exist. Run them serially, and diff against HEAD
afterwards. Related: `git checkout HEAD -- <file>` during a revert-and-compare experiment
silently discarded an *uncommitted* improvement I had made after the last commit — the full
suite caught it two steps later. Commit before experimenting on the tree.

**Confirmed approach: answer "did I break this?" by reverting and rebuilding, not by
arguing.** The determinism replay found 2 of 14 saved runs no longer reproducing. Rather than
reason from "my change is opt-in", I checked out the four changed files at `bd943e8`, deleted
the new module, rebuilt the container and re-ran: the new numbers reproduced *exactly* without
my work. Pre-existing, filed as register item #16, ten minutes to settle beyond doubt.

**Not done, deliberately:** Candidate A itself. The columns unblock the screen; the screen has
not been run. Four campaigns have failed and the unconditioned ATM baseline is NO_EDGE on both
indices. Screen against the pre-registered kill thresholds in §4.1 before writing any plugin —
that ordering is exactly why the short-side campaign cost one day and built no engine.

---

## 2026-08-19 → 08-20 — the gates that were documented as conservative (Claude Opus 5)

**CORE LESSON — in any gate, find the ALLOW answer first, then check that every
"cannot verify" path returns the DENY one.** Two independent defects this session had the
identical shape, and both carried a docstring calling the behaviour "conservative".
`detect_drift` returned `False` — *no drift*, the allow answer — whenever either hash was
missing, so a deployment with no `strategy_source_sha` read as verified forever with zero
protection; six such rows existed in the production database, one pinned to the literal
string `FAKE_PINNED_FROM_TEST`. And nine strategies read `vwap` through a 200-bar live window
that stops reaching 09:15 after 12:34, so "the session anchor" silently became "the window
anchor" and momentum/fade signals INVERTED for ~40% of every live session. Absence of
evidence was being treated as evidence of safety in both.

**Why a green suite could not see either.** The fixtures omitted a field production always
sets. The live-route tests built deployments with **no pin**, which real creation
(`routers/deployments.py:530`) never does — so they exercised only the fail-open path.
Fixing the fixture to match reality repaired **14 unrelated pre-existing failures** in that
file. And the VWAP defect is structurally invisible to backtesting: `run_backtest` passes the
whole frame, so the anchor is always correct there. **A defect that only exists in the live
window cannot be found by any backtest, however thorough.**

**Confirmed approaches.**
- **Property tests beat case tests for gates.** Per-case assertions let the next
  "conservative default" reopen the hole. The replacement is exhaustive over the input shape:
  *any* `False` from `detect_drift` must imply both sides present and equal.
- **Mutation-test the claim, not the code.** The scale-freeness test that justified this
  session's new plugin was a tautology — it scaled ONE bar shape by a constant, so three
  mutants reintroducing hardcoded index points passed it on all three families. A fixture only
  proves transfer if the two legs straddle an absolute threshold.
- **Measure before building.** Five option-buying hypotheses were killed against the warehouse
  in an afternoon, before any plugin existed. The ATM buyer's MFE/MAE is 0.90–0.95 — negative
  before costs — which is why three prior campaigns failed. Register:
  `docs/OPTION_BUYING_MICROSTRUCTURE_2026-08.md`.

**Dead ends — do not repeat.**
- **0DTE is the WORST day to buy, not the best.** Gross-move-vs-friction favours it (premium
  ~4× cheaper, same absolute point-move, 8.4× volume) and that metric ignores theta. Net cost
  of a 5-minute ATM hold: −4.43% at 0DTE vs −1.48% at 1DTE. I recommended 0DTE on the wrong
  metric and the user's own 1–2 DTE preference was right.
- **Never change a strategy's meaning to tidy a parameter.** An adversarial review flagged
  `band_atr_mult` as a dead search dimension for one family; "fixing" it by adding a
  displacement requirement cost **89%** of a real saved preset's return (PF 1.649 → 1.056)
  while barely changing the trade count — it selected different, worse bars. Reverted. A dead
  dimension is a docs-and-pinning matter.
- **Do not narrow a searchable range that saved presets already occupy.**
  `_validate_strategy_deployment_config` REJECTS out-of-range params rather than clamping, so
  raising `signal_threshold`'s minimum made two saved presets undeployable with HTTP 400.
  Only the harmful end of a range should ever be trimmed.

**Operational.** `builtin/` is NOT volume-mounted — only `plugins/` is — so editing
`confluence_scalper` needs a full image rebuild; a restart silently keeps the old code and the
API still reports the old value. And never `Start-Process` Docker Desktop directly: it died on
a stale `dockerInference` socket. Use `start-app.bat`.

---

## 2026-08-07 → 08-11 — the live path learns what it holds (Claude Opus 5)

**CORE LESSON — audit your own commits with the machinery you use on other people's.**
Two adversarial passes each found a real bug in code I had written, reviewed, and shipped
green against 4,500+ tests. `358fcc3`: an ownership gate and a `source`-based filter landed
in the SAME commit, and the gate made the filter's premise unreachable, so it excluded the
exact opposite population — restart-recovered positions silently left the account basket
stop. `58ef491`: making charges "always reported" I changed the config as well as the
guard, discarding the deployment's own cost schedule and moving `realized_pnl` — the caps
basis — by Rs 47.20 per round trip. **Both times my commit message asserted the change was
safe.** The claim is what made it look safe.

### Confirmed approaches that worked

- **A fixture that only exercises DEFAULTS cannot see code that ignores non-defaults.**
  Every friction fixture left all six rates at defaults, so a defaults-substitution bug was
  structurally invisible. New tests use a non-default schedule for exactly that reason.
- **Prove red by reverting**, especially when the fix landed before the test harness was
  right. Did this four times this stretch; twice it exposed a test that passed for the
  wrong reason.
- **Make each test prove it REACHED the code under test.** `assert client.place_calls == 1`
  caught that the margin gate was silently blocking at the fixture's default lot size.
- **AST over grep for behavioural claims.** A "never squares" test failed on the word
  *flatten* inside its own docstring; an overview test failed against a CORRECT
  implementation that bound the collection to a variable. Both rewritten to walk the AST.
- **Runtime-verify when the chance appears.** Rebuilding with brokers connected proved the
  boot reconcilers on real data (9 stuck runs, 19 stranded trades) and the readiness check
  end-to-end. Everything else remains honestly labelled unverified.

### Dead ends to avoid

- **Do not follow a plan step without checking it.** Three of them were wrong: the audit
  said to copy `avgprc` from `order_sm` (that path has NO production feed), to translate
  `exit_controls` into the monitor's trail contract (lossy — paper COMPOSES via `max()`,
  the monitor has one exclusive mode), and to switch the headline readers to net (would
  have silently changed the caps basis).
- **Do not grep domain vocabulary to prove a subsystem was idle.** "No square/transmit
  lines" is not evidence of no order — the placement appears only as an `httpx POST`.
- **Do not edit test files with a regex.** Produced a `SyntaxError`; restored from git and
  edited precisely. Same "verify each call site" discipline as source edits.
- **Do not model an empty broker book to test an age-out.** `book_is_known` requires a
  NON-empty list, deliberately, so an empty book exercises nothing.
- **A skip buried in a shared function is invisible to tests of any single caller.**
  `allow_overnight` exempted positions from the basket STOP because the skip lived inside
  `square_off_open_paper_trades`, which has six callers.

### The through-line

The 2026-07 audits found the app **strong at deciding to enter, weak at knowing what it
holds**. Nearly every fix this stretch was an instance: unrealized P&L never marked, entry
price an intent not a fill, charges never applied, the guard adopting positions it did not
own, orphans never reconciled. A trading bot is not primarily an entry engine — it is a
position-state machine.

## 2026-08-04 (cont.) — fixing the blockers, and auditing my own fixes (Claude Opus 5)

**CORE LESSON — when you add a gate, re-read every filter that was written before it.**
`ce82ba6` added an ownership gate to guard adoption AND a `_basket_members` filter dropping
`source == "rehydrated"`, in the same commit. The filter's rationale ("a position the strategy
never opened") was true when written and **made unreachable by the gate beside it**: after the
gate, "rehydrated" means exactly *AlphaForge's own restart-recovered position*. So the filter
removed the precise opposite of its intent, and the operator's account-level overall SL silently
stopped evaluating after any restart. A filter is a claim about a population; changing what can
enter the population invalidates the claim. **The full suite passed throughout.**

### Confirmed approaches that worked

- **Audit your own commits with the same adversarial machinery you use on others'.** An
  11-agent blast-radius pass found this; I had reviewed the same code and missed it. The
  verifier reproduced it with a scratchpad test before I touched anything.
- **Prove red in BOTH directions on a behavioural fix.** Restoring the old filter made the new
  end-to-end test produce zero squares; restoring the fix squared the whole basket. Neither
  direction alone would have been convincing.
- **Extract the safety predicate into a pure function.** `app/live/ownership.py::resolve_owned_tsyms`
  is host-testable with plain dicts, so over-claiming and under-claiming are both directly
  assertable — which is how I caught the carry-forward regression I had introduced.
- **Ask "what does this field mean AFTER my change?"** `source="rehydrated"` and the
  `entry_price_is_mark` distinction only became visible by asking what the string denotes now,
  not what it denoted when it was named.

### Dead ends to avoid

- **A hook is not wired until a test says the PRODUCTION object has it.** `on_expire` shipped
  defined-but-unwired (4-space vs 8-space indent) and the suite passed 4,388, because every
  behavioural test constructs its own guard. Same class as the old `ExecutionStateStrip` drop.
- **Do not model an empty broker position book to test an age-out.** `book_is_known` requires a
  NON-empty list, deliberately, so an empty book is never read as flat. An empty-book test
  exercises nothing.
- **Do not resolve ownership from today's order book alone.** A carry-forward NRML position's
  entry order is in yesterday's book; the intent store (`intent.tsym`) is the durable source.
- **The audit's proposed fix can be wrong.** For finding #6 it said "translate exit_controls into
  the monitor trail contract". Paper COMPOSES breakeven+trailing via `max()` and scales pct off
  the running peak; the monitor has one exclusive `mode` and a fixed `gap`. Translation is lossy
  exactly when both legs are on or unit=="pct". Correct approach is parity by SHARED CODE — an
  `overlay` mode calling `effective_premium_stop` directly. Spec in scratchpad FIXPLAN.md.

### Known trade-off accepted (not a defect)

Refusing to adopt SHORT positions also removes their 15:00 EOD square — previously a short got a
long-only stop (fires on profit, never on loss) but did get flattened at EOD. With ownership
enforced an AlphaForge-owned short should not exist (entries are option BUYS only), so this is
logged at ERROR and left visible rather than papered over.

## 2026-08-04 (live market) — Gate A attempt + autonomous-live audit (Claude Opus 5)

**CORE LESSON — an always-on automation must define what it OWNS, or it owns everything.**
`rehydrate_from_broker` iterated the broker position book and adopted every non-flat row.
It was written to recover AlphaForge's own positions after a restart, and for that it was
correct; nobody asked "what else is in this book?" In a live market it adopted a position
the operator opened by hand on the Flattrade mobile app, gave it an invented 50% stop, fed
it into the overall basket, and squared it for real money 24 seconds after the buy. The
ownership marker already existed — `record_intent` writes `remarks == client_order_id` on
every order — the adoption path simply never consulted it. **When code acts on shared
external state, the ownership predicate is part of the feature, not a refinement.**

### Confirmed approaches that worked

- **Read the logs before believing any account of a real-money event.** The operator
  believed I had squared their order; I believed the guard had not acted (my first grep
  matched guard-vocabulary, and the placement only appears as an `httpx POST .../PlaceOrder`
  line). Both wrong. The order book settled it: `src=MOB` for the buy, `src=API2` +
  AlphaForge's timestamp for the sell.
- **Reconstruct the mechanism from config, not inference.** `live_overall_settings` held
  `target: mtm 180`. On the adopted position's ₹11,099 premium that is a 1.6% move — which
  turned a "+₹180 target" into a **−₹178.75 realised loss** after exit slippage. The number
  explained the event; the narrative alone would not have.
- **Adversarial refute pass on every BLOCKER.** 24 agents: 20 findings, **11 overturned**,
  9 confirmed. Three of the overturned were first-pass BLOCKERs. Shipping those would have
  burned a day each.
- **Prove red by reverting, when the fix landed first.** I patched `executor.py` before the
  test harness was right. `git show HEAD:<file> > <file>` → 5 red → restore. Without that
  step I would have had six green tests and no evidence they test anything.
- **Make each test prove it reached the code under test.** `assert client.place_calls == 1`
  caught that the margin gate was blocking at the default 2 lots — every lost-ACK test was
  passing for the wrong reason.

### Dead ends to avoid

- **Do not grep for domain vocabulary to prove a subsystem was idle.** "no square/reprice/
  transmit lines" is not evidence of no order. Grep the HTTP layer.
- **`get_page_text` on this app returns one ticker `<article>`** — useless for the cockpit.
  Screenshot or `read_page` instead.
- **The Live Broker banner "SAFE — NO LIVE ENTRIES ARMED" does not mean the env flag is
  off.** `LIVE_AUTOPLACE_ARMED=True` all morning; the banner reflects *0 live deployments*.
- **Executor tests silently dry-run.** Default `capped_lots=2` fails the fixture margin gate
  (₹27,300 vs ₹16,552), and without `autoplace_armed=True` you get `dry_run` and
  `place_order` is never called. Both failures look like a passing test.
- **A test fake that documents a field as "never queried" is a contract that will move.**
  `_DB.live_orders = object()  # never queried` broke the moment recovery needed ownership.

### What landed (2 commits, unpushed)

- `ce82ba6` — guard adopts only proven-owned tsyms (fails closed), refuses SHORTs outright
  (the monitor is long-only, so a short's stop fires on profit and never on loss), and
  `_basket_members()` keeps rehydrated entries out of the aggregate basket.
- `be04cca` — a lost ACK from `place_order` is INDETERMINATE: claim retained, engine halted,
  `indeterminate: True`. Previously an `httpx.ReadTimeout` escaped unhandled, leaving a
  possibly-real position unguarded with no journal row — so caps read zero and **the next
  bar could place again**.

## 2026-08-04 — Orchestrated: promotion-warning split + docs cleanup (Claude Opus 5)

**CORE LESSON — verify the delegated claim you were most afraid of, not a random sample.**
A Sonnet 5 subagent produced an excellent, heavily-cited dossier recommending DELETE on
three docs. I verified four of its citations. Three were verbatim-accurate. The fourth —
its *strongest affirmative* argument, that a red-team spec had gone stale and "would
actively mislead" — was wrong: the spec does not disagree with the code, it **contradicts
itself inside a single bullet**, and the code resolved that contradiction with reasoning
the spec never contained. Had I spot-checked the easy claims only, I would have deleted a
live-guard design record on a false premise. **Pick the verification target by what the
decision hinges on, not by convenience.**

### Confirmed approaches that worked

- **Split the work by risk, not by size.** The promotion-warning change touches the
  real-money seam ⇒ done in-house. Reading 100 KB of docs to check whether tasks shipped is
  mechanical ⇒ delegated. The junior burned 155k tokens on the part where being wrong was
  cheap and recoverable.
- **One agent, not seven.** The previous 7-agent fan-out died wholesale on the monthly spend
  limit and returned literally nothing. A single scoped agent with an exact file list, an
  exact question and an exact output format finished in 5 minutes.
- **Deny the junior write access in the prompt.** "You are NOT authorized to delete, move or
  edit any file. Your output is a dossier a senior reviewer will use." The irreversible act
  stayed with the reviewer who could weigh it.
- **Ask the junior to argue against itself.** Requiring a "strongest single argument to KEEP
  it — state this even when you recommend DELETE" field is what surfaced the red-team
  provenance point that ultimately overturned one of its verdicts.
- **Demand measured ratios, not adjectives.** "Sample 5-8 unchecked boxes and grep whether
  each shipped" produced "7 of 7" and "8 of 8" with file:line proof — checkable in seconds.
- **Red-then-green on the real-money seam.** 4 of 6 new tests failed before the fix; the 2
  that passed pinned what must NOT change. That ratio is the evidence the fix is targeted.
- **Checkpoint to disk before delegating**, not after. `scratchpad/ORCHESTRATION.md` carried
  the step table and findings, so a limit hit mid-delegation would have cost one agent call.

### Dead ends to avoid

- **Do not fan out 7 agents on this account.** It is a hard wall: 7/7 died, `agents_done: 0`,
  580k tokens spent for zero output. Sequential or single-agent only.
- **Do not trust a doc's own status header.** The Layer-2 spec says "FINALIZED after a 4-lens
  adversarial red-team" and still shipped a self-contradictory clause.
- **Unchecked `- [ ]` boxes are not open work.** 15 of 15 sampled boxes across two "unfinished"
  plans had shipped; the trackers were simply never ticked. Counting boxes as a staleness
  signal would have kept ~97 KB of dead scaffolding.
- **Do not add a gate at `_score_trial`.** It returns a bare float used across grid /
  sequential / parallel / resume; the failure *class* was already recoverable from the metrics
  at the warning site. Changing the scorer's signature would have touched every path for a
  presentation-layer distinction.

### What landed

- `zero_trade_result` warning split out of `missing_trade_count` — a MEASURED zero
  ("ran, fired nothing", the `_DISQUALIFY` condition at `optimizer.py:138`) is a definite
  finding, no longer reported as "does not report a trade count. Cannot assess". Matters
  because operator-directed promotion (`0fd005b`) made such a candidate promotable to paper
  and separately live-enableable. `optimizer_guardrail_failed` now carries `trade_count`.
  Premium routes on `paired_trade_count`, not the spot stub. No frontend change needed —
  warnings render generically with no switch on id. (`0fbecdb`)
- Deleted 2 superseded premium-momentum plans (~97 KB, zero inbound refs, 15/15 sampled tasks
  shipped). **Kept** the live-guard Layer-2 red-team spec against the junior's advice and
  fixed its self-contradiction in place: it is the only unified decision log (4 defects +
  OQ1–OQ6, provenance `wf_cd41c541`) for the most safety-critical subsystem in an app that
  has never traded real money and whose Gate A validation is still pending.

## 2026-07-21 — Codex release-audit triage (Claude Fable 5 session)

**Task:** Assess the ChatGPT-5.6 Codex session's "release audit failed" verdict (5 critical
blockers, 8 high-risk findings) against the real codebase; decide implement vs. neglect,
with focus on paper-trading-in-live-market and real-money readiness.

### Core lesson

**Verify an external agent's audit against the actual code before acting on it.** The Codex
audit cited file paths that don't exist in this repo (`backend/app/api/`,
`backend/app/services/`, `backend/app/live/auto_live.py`), yet most of its capital-safety
findings verified TRUE at the real locations. Neither blind trust nor blind dismissal
survives contact with the code — every claim needed a file:line confirmation, and one
critical claim (the "broken" activation dialog) looks likely to be a test artifact
(stale frontend bundle — a known, documented gotcha of this project) rather than a code bug.

### Confirmed findings (verified inline, file:line)

| ID | Claim | Verdict | Where |
|----|-------|---------|-------|
| C1 | No auth / network isolation | CONFIRMED (predates Codex) | `docker-compose.yml:7,35` publishes Mongo+backend on all interfaces, credential-less Mongo, no API auth |
| C2 | Stop doesn't fence in-flight orders | CONFIRMED (predates Codex) | `executor.py:459` single `allow_fn()` check; `auto_live.py:409` closes over stale doc + frozen `now` |
| C3 | Limits per-deployment, not account-global/atomic | CONFIRMED (predates Codex) | `live_deploy_governor.py:105` queries by `deployment_id` only; `engine.py:264` `guardrail_tick` has test-only callers |
| C4 | Loss-breaker resumable without re-consent | CONFIRMED (predates Codex) | `routers/deployments.py:852` resume→ACTIVE with no pause-reason / mode check |
| C5 | Live activation dialog broken | UNPROVEN | Code reads correct (loaded-flags always set, button disabled matches submit guard). Likely stale-bundle repro or Radix double-modal stacking (`DeployToLivePanel.jsx:241` + `:427` both open simultaneously). Needs browser retest after hard refresh |
| H1 | Enable/stop race, no compare-and-swap | CONFIRMED | `routers/deployments.py:1166` plain `$set` by id |
| H2 | NaN accepted, disables loss breaker | CONFIRMED | `routers/deployments.py:249` no finiteness validator; governor `loss_cap > 0` is False for NaN |
| H3 | Safety config fails open to 20 lots | CONFIRMED | `live_deploy_context.py:264-269` |
| H6 | OCO failure tolerated | CONFIRMED but DELIBERATE | `live_deploy_context.py:167-217` documented design: never unwind a filled+guarded entry |
| H7 | Consent not server-verifiable | TRUE but moot | Single-operator local app; meaningless until an auth layer exists (C1) |
| H4/H5 | Premium-momentum deploy rejection; preset validation parity | NOT YET VERIFIED | Check during lazy-leg / strategy-builder work |

### Key facts that reframe the Codex verdict

- **The user's deployment-freedom request is ALREADY implemented** in the uncommitted diff:
  `routers/deployments.py:1095-1129` makes forward-validation advisory with explicit
  `accept_unvalidated_live` consent override. Broker/capital gates stay hard. Paper deploys
  are gated only by warning acknowledgment (`:404-431`) — never blocked.
- **Most confirmed blockers predate the Codex session** — they are v0.56.0 gaps in files the
  Codex diff never touched (executor.py, live_deploy_governor.py, docker-compose.yml).
  Reverting the Codex diff would fix nothing and lose the consent flow + option-data
  provenance work.
- Nothing found blocks PAPER trading in live market hours: the paper path transmits no
  broker orders; C2/C3/C4-class risks are live-only.

### Confirmed approaches

- Targeted inline verification (Grep for the mechanism → Read ±40 lines) confirmed/refuted
  11 of 13 findings in ~15 tool calls without burning subagent budget.
- Reading the transcript tail-first (verdict section) + grep for section headers beat
  reading 16k lines linearly.
- Checking `git status` provenance per finding ("is the vulnerable code in the uncommitted
  diff or in HEAD?") instantly settled the keep-vs-revert debate.

### Dead ends to avoid

- **23-agent workflow fan-out died on the monthly spend limit** (17/23 agents failed;
  ~1.3M subagent tokens spent for 6 chunk digests). Until the limit resets/raises: work
  inline, single-threaded, lean. Don't retry workflows this month.
- Codex's cited file paths are unreliable — always re-locate by mechanism (Grep), not path.
- Don't judge C5-class UI bugs from code reading alone; this project's frontend serves
  stale bundles after rebuilds (hard-refresh first, then test).

### Addendum (same session, after fixes landed)

- **The Codex audit tested the RUNNING CONTAINERS, not its own patched working
  tree.** Its diff had already fixed H2 at the route level
  (`deployments.py:1029` finite+positive `daily_loss_cap` mandatory) and made
  stop demote live→paper — yet the audit reported both as broken. Corollary: C5
  (the "broken" activation dialog) was very likely reproduced against the old
  bundle; retest in a browser after rebuild + hard refresh before touching the
  component.
- **C4 was real but tiny:** the breach path paused without demoting `mode` —
  while the enable route's docstring already CLAIMED "pauses and demotes". A
  1-line `$set` addition + tests closed it (estimated half a day, took minutes).
  Lesson: when code contradicts its own documented contract, the fix is usually
  the missing line, not a redesign.
- **Dead end:** adding a pydantic `field_validator` for finiteness broke the
  existing test contract (tests construct the body model directly with NaN and
  expect the ROUTE to raise 400). Route-level checks already existed; the right
  defense-in-depth layer was the governor (protects against DB-crafted docs).
  Reverted the validator, kept the governor guard.
- **PowerShell gotcha:** a here-string commit message containing double quotes
  got re-tokenized and split into bogus pathspecs. Write commit messages to a
  temp file and use `git commit -F <file>`.
- Landed: `d301272` (Codex baseline), `4b441fd` (orchestrator docs), `f9a2482`
  (H3 fail-closed + H2 governor guard + C4 breach demotion + C1-lite loopback).
  Suite 3,530/0. Unpushed.

### C5 — TWO wrong diagnoses before the browser gave the real one

The activation dialog's "Continue does nothing" bug took THREE hypotheses. Only the
last, forced by direct browser event-inspection, was correct. A cautionary tale in
not trusting plausible theories (mine or another agent's) without instrumentation.

- **Hypothesis 1 (mine, wrong):** "stale bundle — the code reads correct." Killed by a
  fresh rebuild that still reproduced.
- **Hypothesis 2 (Codex's + mine, wrong):** "two sibling Radix `<Dialog>`s; the confirm
  layer eats the submit's pointerup." Plausible, and I even refactored to a single
  stepped dialog to fix it — but after that refactor the confirm step STILL didn't open.
  If I'd stopped at "it compiles + looks right," I'd have shipped a non-fix.
- **Hypothesis 3 (correct, found by instrumenting the DOM event):** attached a capture
  `submit` listener + `click` listener to the form/button → **`click-fired` but
  `submit-fired` NEVER fired.** A type=submit click that doesn't submit ⇒ native HTML5
  form validation is blocking it. `form.checkValidity()` = false; the daily-loss input
  (`min={1} step={100}`, value 4000) reported `stepMismatch:true` — "nearest valid values
  3901 and 4001." Valid values are 1+100n, so 4000 (and every round rupee amount) is
  natively invalid. Submit never fires → `handleFormSubmit` never runs. The button looks
  enabled because `canProceedToConfirm` (JS) checks `>0`, not step validity.
- **Fix:** `step="any"` on the loss field + both catastrophe %-fields (same latent trap:
  `min={0.1} step={0.5}` → "50" invalid). Kept the single-dialog refactor as a genuine
  robustness win. Verified E2E in Chrome. Commit `3f3b457`.
- **Lessons:**
  1. When a `type="submit"` button "does nothing," check `form.checkValidity()` and each
     input's `.validity.*` FIRST — native validation silently swallows the submit with no
     console error. A capture-phase `submit`-vs-`click` listener pair localizes it in one probe.
  2. `<input type="number" step={X}>` with a `min` that isn't a multiple of `X` makes most
     human-entered values invalid. Use `step="any"` unless you truly want a discrete grid.
  3. A JS "can I proceed" guard that gates a button's `disabled` does NOT replace native
     form validity — the two can disagree, and native wins at submit time.
  4. Don't stop at "compiles + looks right." My dialog refactor was correct code that
     fixed the WRONG bug; only re-running the real user action proved it insufficient.
- Contract tests grepping the JSX (`accept_unvalidated_live`, `api.deploymentMetrics(dep.id)`,
  `armAdvisories`, the consent label) still pass (74) — consent strings untouched.
- **Docker/OneDrive footnote:** three "FIX-ABSENT" scares were ALSO measurement errors —
  I grepped the *minified* `main.*.js` for the original identifier `closeConfirmBackToForm`,
  which CRA renames in production. The `.js.map` (original names preserved) is the correct
  check. And `docker compose build` from the repo root read a stale build-context for this
  OneDrive path while a direct `docker build` from `frontend/` read fresh — build directly
  from `frontend/` and verify the served bundle hash + `.map`, not a minified grep.

### Item 2 (lazy-leg) — the premise was wrong; verify against code, not docs/memory

- The user (and the committed design doc dated 2026-07-13) said lazy-leg was "not yet
  shipped." **It was shipped in backtest + live** (the doc predates the 2026-07-17 build).
  Only PAPER arming was missing. Lesson (again): a design doc's "nothing implemented"
  header is a point-in-time claim — grep the actual code before scoping "finish it" work.
- **Architecture insight that shrank the task 5×:** the lazy pickup/entry/latch/exits are
  all mode-agnostic (`evaluate_premium_momentum_bar` + `deployment_evaluator` run for paper
  too); leg-resolution gates on `<prefix>_triggered` which the evaluator latches for paper.
  The ONLY live-only piece was ARMING (`set_lazy_armed`), called from the live guard-close
  hook `_live_guard_on_close` (matches a broker `norenordno` paper never has). So "build
  paper lazy contingency" reduced to "call set_lazy_armed when a paper primary stops out."
- **Reason strings differ per rail** — a real trap. Live guard emits
  stop/breakeven_stop/trailing_stop/spot_stop_hit; the paper marker's premium stop is
  `stop_hit` (execution_policy.tick_exit_reason default). A naive shared STOP-class set
  would have silently never armed in paper. Fix: shared PURE gate predicate
  (`lazy_arm_side`), per-rail reason classification passed in as `is_stop_class`.
- Refactoring the working LIVE hook to call the shared predicate was de-risked by the full
  suite (existing premium-momentum + live arming tests) — green after = safe. Single source
  of truth beats duplicated gate logic that can drift.
- **H4 fix pattern:** a general numeric validator that rejects `None` breaks any strategy
  with nullable params. The principled signal for "nullable" is `schema default is None`.
  Gate on that, not on a param-name allowlist.
- **PowerShell here-string commit messages with embedded double-quotes get re-tokenized
  into bogus pathspecs — AGAIN.** Always `git commit -F <tempfile>`. (Third time this
  session; it is now muscle-memory: never inline a quoted commit body in PowerShell.)

### Item 3 (strategy builder + AI authoring) — audit findings

- **H5 was a validation-parity gap, not a wizard bug.** The wizard itself is solid; the
  hole was downstream: `_load_deployment_source` validated a `strategy` source thoroughly
  but returned `preset`/`backtest_run` docs from the DB unvalidated. Lesson: when one code
  path validates and a sibling doesn't, extract ONE shared chokepoint rather than copy the
  checks — I made `_validate_strategy_deployment_config` the single validator for all three
  source types (it also absorbed the H4 nullable tolerance for free).
- **Two install paths, two different post-write-failure behaviors** — a classic drift bug.
  `author_python_install` cleaned up the orphaned .py on load failure; `author_install`
  (spec) did NOT. And neither restored the previous file on a failed overwrite (silent loss
  of a working strategy). Unified into `_write_plugin_with_rollback`: snapshot → write →
  reload → on failure restore-or-remove → reload → 500. General lesson: any "write file then
  reload/validate" needs an explicit rollback, or one bad write poisons every future reload.
- **Auditing ≠ rewriting.** The frontend AuthoringWizard turned out well-built (persistent
  error panels, `aiReady` provider gating, capability panel). The right audit outcome was
  "verified robust, no change" for the frontend + two precise backend fixes — not churning
  a working 973-line component. Resisted scope creep.
- `git commit -F <tempfile>` used for every commit body this session — zero PowerShell
  here-string mangling incidents once I stopped inlining quoted messages.

### Item 4 (live cockpit) Phase 1 — build lessons

- **Brainstorm-before-build paid off.** The FIRST mockup (tabbed cockpit) was rejected by
  the user ("rethink the layout") — tabs hid positions/market behind clicks. Iterating the
  mockup 3× (tabbed → always-on-core+drawer → +broker module +account tabs +compact regime)
  BEFORE writing code saved a large wasted implementation. The design skill's hard gate
  (no code until approved) is worth the ceremony for a page redesign.
- **Fast host build beats Docker for the edit loop.** The frontend uses **craco** (not raw
  react-scripts) — `node_modules/.bin/craco build` on the host compiles in ~30s and resolves
  the `@/` alias (raw react-scripts does NOT — it fails on `@/App`). Use craco for the
  compile loop, Docker rebuild only for the final Chrome verify. Confirm the served bundle
  hash matches the host build hash to prove freshness (dodges the OneDrive stale-context trap).
- **CRA/CI treats unused vars + bad imports as errors.** Removed unused state/imports
  proactively; verified lucide icon names against the installed version (`node -e "'X' in
  require('lucide-react')"`) before relying on them — cheaper than a failed build.
- **Retiring a component means repointing its source-contract tests.** LiveDashboard.jsx was
  pinned by 3 grep-the-JSX tests (degraded banner, kill switch, trade stats). Deleting it
  without repointing = 3 red tests. Moved the assertions to the new homes (AlertRail,
  liveHelpers, LiveCockpit, AccountTabs) and confirmed the asserted safety features actually
  moved (caught that I'd dropped the `live-hero-asof` STALE stamp — restored it).
- **`git add <deleted-and-git-rm'd path>` aborts the whole add** ("did not match any files"),
  silently leaving new files unstaged. Don't re-add a path already staged for deletion; amend
  if the first commit came out partial.
- Phase 1 on branch `feat/live-cockpit` (`3511874`), suite 3,564/0, Chrome-verified.

### Item 4 Phase 2 (market-analysis engine) — the orchestration lesson

**Core lesson: delegate the specified, keep the integrated — and NEVER accept a
subagent's self-report as verification.** Both juniors reported clean passes; both
had a real defect that only my own adversarial probe found. The review step is not
ceremony, it is where the bugs are caught.

**Confirmed approaches (repeat these):**
- **Tiering by risk worked.** Pure, fully-specified TDD functions and pure
  presentational components → junior agents (Sonnet). Anything touching the broker
  client, live routes, shared provider state, or real-money paths → me. Zero rework
  was needed on the delegated slices beyond the two review fixes.
- **Recon-first delegation.** Dispatching a READ-ONLY Explore agent to produce an
  exact reference sheet (signatures, collection names, row shapes, cache patterns)
  BEFORE writing the endpoint corrected three wrong assumptions in my own plan:
  there is no daily candle collection (resample or aggregate), the indicator columns
  are `ema9/21/50` (no `ema_20`), and the "option chain" is assembled client-side
  from two calls — but full-mode ticks DO carry `open_interest`. Writing the endpoint
  against guesses would have cost far more than the recon.
- **Parallel juniors + my own work.** Recon and the UI components ran in background
  while I built the broker holdings path — three work streams, no file conflicts
  (they were scoped to disjoint files, and I told each agent exactly which files it owned).
- **Give juniors the failure semantics, not just the happy path.** The prompts that
  specified "never raise / return this sentinel / declare provenance" produced code
  that degrades honestly; the one gap (below) was where I under-specified.

**Defects the review caught (both would have shipped):**
1. `put_call_ratio` raised `ValueError` on a non-numeric OI — inside an endpoint that
   renders a live risk surface, one malformed chain row would have 500'd it. Fixed
   with a shared `_f()` coercion + 4 regression tests.
2. Live output showed `label: "CHOPPY"` with `kind: "trending"` — a self-contradiction
   on screen, plus an unrounded `ADX=27.904506321486576` in the human "why" string.
   Only visible by calling the real endpoint against real data, not from tests.

**Dead ends / traps to avoid:**
- **Testing a rebuilt frontend against a stale backend.** I rebuilt the backend, THEN
  fixed the ADX rounding, and the browser still showed the old string. Rebuild the
  container for the tier you just changed, and re-verify the value you actually fixed.
- **Case-sensitive text probes against CSS-uppercased UI.** My verification probe
  reported `Intraday: false` / `Confidence: false` purely because Tailwind's
  `uppercase` makes `innerText` return `INTRADAY`. Dump the surrounding text before
  concluding a panel failed to render.
- Don't recompute what the page already polls: net greeks come from the existing
  `/live-broker/greeks` slice merged client-side, avoiding a duplicate broker read
  and keeping the panel alive while disconnected.

Landed `e0fb250` (primitives) + `df6ebe3` (holdings) + `afbd24b` (engine+wiring);
suite 3,610/0; endpoint + cockpit verified against live market data.

### Live Cockpit page audit (2026-07-25) — measure the bug, don't theorise it

**Core lesson: reproduce a UI bug with MEASUREMENTS in the real browser before
touching code.** The user reported "the Configure drawer can't be scrolled or
modified". Reading the code suggested the classic missing `min-h-0`. The actual
DOM said something more specific: the drawer body had `scrollHeight === clientHeight`
(so no scrollbar could ever appear) while each section reported
`clientHeight 231 / scrollHeight 653` — the sections were flex children with the
default `flex-shrink:1` AND `overflow-hidden`, so they SQUASHED and silently
clipped 422px of their own content instead of the body scrolling. The user
"couldn't modify" because the editor chips were inside the clipped region. Fix =
`shrink-0` on the sections + `flex-1` + inline `minHeight:0` on the body.
Verified after: sections at full height, `scrollHeight 1215 > client 507`, editor
opens (+1 input).

**Confirmed approaches:**
- A 20-line browser probe that prints `clientHeight/scrollHeight/computed flex`
  per node localises a layout bug in one shot. Ship the probe, not a hypothesis.
- Re-run the SAME probe after the fix as the acceptance test — before/after
  numbers are the proof.
- `git commit` immediately after each verified batch. Two spend-limit interrupts
  hit mid-session and cost nothing because the work was already committed.
- Recovering a dead workflow's output from `journal.jsonl` salvaged 20
  critical/high findings from agents that completed before the limit — a killed
  workflow is not necessarily lost work.

**Dead ends / traps:**
- **A workflow that dies on the spend limit reports `survived: []` and a nonzero
  `refuted_count` — that is NOT a clean bill of health.** The "refutations" were
  verify agents that errored. Always check the failures list before believing a
  green summary.
- **React silently drops the `inert` JSX attribute** (verified: the closed drawer
  still had 16 tabbable controls with `inert=""` in JSX). Set `el.inert = true`
  on the node in an effect instead.
- Focusing an element in the same commit that un-inerts it silently fails —
  defer with `requestAnimationFrame`.
- **Case-sensitive text probes lie** against Tailwind `uppercase` (innerText
  returns "INTRADAY"); and a self-reported "N passed" from a subagent is not
  verification — my own adversarial probe found the crash its 27 tests missed.

**Regression worth remembering:** replacing LiveDashboard with LiveCockpit
dropped `ExecutionStateStrip` entirely — the page lost its "will a signal
transmit a REAL order right now" verdict, the exit-gap warning and Stand-down.
When retiring a container component, enumerate what it RENDERED, not just what it
computed.

### Open items carried forward

1. Safety-fix sprint (pending user decision on scope): H2+H3 (trivial), C1 loopback
   binding (trivial), C4 resume re-consent, C2 transmit fence, C5 browser verification,
   H1 CAS, C3 account-global wiring.
2. User's items 2-8: lazy-leg Phase 5, strategy-builder audit, live-page redesign, new
   strategy plugins, profit-leverage ideas, end-to-end audit, handover docs.
3. Uncommitted Codex diff (~2.7k lines, 50 files) needs a commit decision + full suite run.
4. H4/H5 verification.

---

## Session 2026-07-27 (cont.) — C3 account-global caps: the last real-money blocker

**Core lesson: when you delegate a verdict to an existing shared function, you inherit
its fail-safe — and a fail-safe that was proportionate at its original call site can be
wildly disproportionate at a new one.**

`evaluate_guardrails` returns `broker_stop_loss` for a genuine loss breach AND for
non-finite inputs ("don't trade on an unknown P&L"). Reusing it was right — account
semantics should live in one place. But I also forwarded its verdict to
`engine.guardrail_tick`, which *persists* the latch and halts the engine until a human
resets it. So a single NaN in one `live_trades` row — and `json.loads` accepts `NaN` —
would have escalated a DATA DEFECT into an account-wide, manual-reset halt. The fix is a
two-way split the shared function can't make for me, because only the caller knows what
its side effect costs:

- numbers **unknown** (non-finite) → refuse THIS entry (`account_exposure_invalid`), no latch
- numbers **known and breaching** → refuse AND halt the desk (the real stop)

Generalised: reuse the *judgement*, but decide the *escalation* at the call site. Ask of
every delegated verdict, "what does this function's worst-case answer make me DO, and is
that proportionate to what could have caused it?"

**Confirmed approaches:**
- **A gate is not done when it works; it's done when it can't become dead code.** The
  gate was correct and fully green while still being unreachable in production — the
  config never left `build_live_deploy_context`. Three behavioural wiring tests through
  the real orchestrator plus one source-contract test (`inspect.getsource` asserting the
  evaluator's `live_kwargs` allowlist forwards `account_safety_config`) close that gap.
  The allowlist is the trap: adding a key to the context dict does nothing unless the
  copy loop also names it, and nothing fails when you forget.
- **Order the gates by breadth, not by convenience.** The account check runs BEFORE the
  per-deployment governor: a deployment can be well inside its own caps while the account
  is already at its limit because of siblings.
- **Verify the semantics you're relying on, don't infer them from a passing test.** I read
  `evaluate_guardrails` (`>=` on open count, `mtm <= -abs(limit)`, priority order) and
  `guardrail_tick` (`trip()` + `_halt`) before trusting either. The staleness question
  ("is my per-cadence config snapshot safe?") only resolved by finding that the executor
  re-reads the latch fresh via `can_trade()` at the chokepoint — a snapshot that can only
  under-block, behind a fresh authoritative check, is fine. That reasoning is now a
  docstring, so the next reader doesn't re-litigate it.

**Dead ends / traps:**
- Source-contract tests must name the *enclosing* function: the `live_kwargs` allowlist is
  in `evaluate_active_deployments`, not `evaluate_deployment_on_close`. Two wrong guesses
  before grepping the `def` line numbers.
- `tests/test_live_deploy_governor.py` is `asyncio.run`-style, not `pytest.mark.asyncio` —
  appending in the wrong idiom breaks *collection* for the whole file, so every other test
  in it disappears rather than failing loudly.
- `_float()` does NOT sanitise non-finite values: `_float(float("nan")) == nan`. Any sum
  built from journal rows can be NaN.

**Status:** suite 3639 passed / 0 failed. C2, C4, H1, C3 are all closed — the pre-real-money
blocker list is CODE-complete. What now stands between the app and real money is
VALIDATION, not implementation: none of these four has been exercised against a live
broker, because the current IP is not registered with Flattrade.

---

## Session 2026-07-27 (cont.) — Item 6: what a capability inventory is actually for

**Core lesson: before searching harder inside a family, check whether the tool can express
anything outside it. Three expensive campaigns had a shared cause that no parameter sweep
could ever reach.**

`direction: "CE"|"PE"|"NONE"` (no side), `pnl_pts = exit - entry`, `side="B"` always. Every
one of ~600 premium-momentum configs, and the three families before it, was a variant
inside the single family the engine can express: PAY premium. The verdict's own line —
"gross points on the holdout are −798 **before a single rupee of friction**" — reads as a
scorecard but is really a *measurement*, taken from one side only.

**Confirmed approaches:**
- **State the counter-argument before the idea.** The naive inference from "long premium
  loses" is "so short it", and that inference is wrong: friction is two-sided, short gamma
  inverts the distribution into the many-small-wins/rare-ruin shape that specifically
  flatters a 20-month backtest, margin replaces premium outlay, and the risk machinery
  assumes max-loss = premium paid. Writing that *first* is what made the next step
  (defined-risk spreads only) forced rather than optional — and it is what made the
  warehouse measurement decisive instead of merely interesting.
- **Measure the load-bearing fact; never accept a manifest for it.** The whole
  recommendation hinged on strike depth. `capability.py` documents "ATM ±1 band" — and the
  same inventory had already caught that file being wrong about two other fields. Querying
  Mongo directly gave the decisive number (exactly ONE expiry per day, 100% of days;
  median 6/8/9 strikes) *and* proved `has_vix_history: False` false against 104,685 stored
  VIX candles. A stale manifest is not a cheap error here: it drives what the AI authoring
  wizard permits, so it was silently refusing rules against data that exists.
- **Let the measurement overturn the ranking.** The short side was the most interesting
  idea and it finished LAST — deferred to a procurement question — because the only
  defensible form of the experiment is the one the data cannot support. The cheapest
  option (pool three indices: 2.97× sample, zero engine changes) finished first. Ranking
  before measuring would have inverted this.
- **Delegate inventory, keep synthesis.** Three Sonnet agents did file-and-line and
  database inventory well and flagged their own uncertainty honestly (one explicitly said
  "recommend checking a live sample before relying on either claim" — and it was right).
  The judgement calls — what the counter-argument is, what the ranking should be, what to
  refuse — stayed with me. Two of their concrete claims I re-verified myself before
  building on them; both held.

**Dead ends / traps:**
- **Editing a doc by replacing a section HEADER leaves the old body stranded.** Replacing
  "## 4 …header + pending note" inserted new §4-§7 *above* the old §4 body, producing two
  §5s and two §6s. The first cleanup fixed only half of it. When restructuring a document,
  cut to the next *sibling* boundary, and re-`grep "^## "` afterwards — the header list is
  the cheap proof the structure is right.
- Assert on the boundary before deleting text (`assert "…" in s[:i]`) — a wrong index
  silently destroys the new work instead of the old.

**Standing conclusion recorded in the deliverable:** if pooled regime routing fails its
pre-registered criterion, that is a real result and the honest reading is that this app's
value is as a research and risk-control instrument rather than a source of directional
alpha. Loss avoidance is already banked: the survival gate has refused three families,
one of them sourced from a vendor PDF claiming +₹2.79L that assumed ZERO slippage.

---

## Session 2026-07-27 (cont.) — pre-flight checks before a research campaign

**Core lesson: before running a campaign on a new instrument, verify the constants that
silently scale every number it produces. A wrong lot size does not fail — it reports.**

Heading into the pooled-index campaign, my stored memory and an inventory agent disagreed
on lot sizes (BANKNIFTY 30 vs 35). Checking resolved more than the disagreement: there were
**two independent lot-size sources in the codebase**, and they disagreed with each other.
`option_backtest.py:750` reads the selected contract's `lot_size` (data-driven, correct);
`premium_momentum_backtest.py:342` and `premium_trigger_dispatch.py:194` read the hardcoded
`UNDERLYING_META`. NIFTY (65) and SENSEX (20) agree in both, so the bug was invisible for
two of three instruments — it only showed on the one nobody had ever backtested
(**BANKNIFTY: 0 backtest runs ever**, vs NIFTY 225).

**Confirmed approaches:**
- **Fix the architecture, don't assert the number.** I could not confirm the true current
  NSE lot: the broker MCP is unauthenticated on this IP and its login must never be called.
  So instead of hardcoding a different constant, I removed the hardcoding — both paths now
  resolve from contract data and agree *by construction*, and they track reality as the
  exchange revises lots. Being unable to verify a value is an argument for deleting the
  hardcode, not for guessing a better one.
- **Don't paper over the genuinely hard case.** BANKNIFTY really did carry 35 (Jul–Dec 2025)
  and 30 after, so a run spanning that boundary cannot be sized by any single number. The
  resolver takes the most recent expiry's lot *and returns a warning*, surfaced in the
  backtest summary. A silent "pick one" would have made every rupee figure in such a run
  quietly approximate.
- **Ask what a disagreement between two sources means, not just which is right.** The
  valuable finding was not "30 vs 35" — it was that two sources existed at all.

**A defect I introduced, caught by the clock:** my C2 transmit-fence test asserted the
*authorised* case while the fence deliberately uses a **fresh wall clock** (re-checking the
time is half its purpose — a deployment can cross its 15:00 IST late-entry cutoff during
broker round-trips). So the test passed when written and failed every afternoon. It
surfaced only because this run happened to be at 15:30 IST. The production behaviour was
correct and stayed unchanged; the clock is now injectable and only the test pins it.
**Any test whose subject reads `datetime.now()` is time-dependent until proven otherwise —
and a suite that runs green all morning is not evidence against it.**

**Dead ends / traps:**
- `live_trades` is EMPTY — zero real fills ever. So direction **C** (realized fill vs
  model friction) from the profit-leverage analysis is **not measurable**: paper trades
  carry `entry_slippage_pts`/`entry_spread_pts`, which are the friction model's own
  outputs, so measuring them against the model is circular. C is blocked behind a
  real-money session, itself blocked on a registered IP. Recorded rather than faked.
- Patching a test body by exact-match string replace failed twice on indentation. Read the
  real lines first; do not reconstruct them from memory.

---

## Session 2026-07-27 (cont.) — a deterministic test is not a tested property

**Core lesson: fixing a flaky test removes the symptom; it does not add the coverage the
flakiness was pointing at. Ask what the flaky assertion was *failing to assert*.**

The entry above recorded pinning the C2 fence's clock so the test stopped failing every
afternoon. Re-examining it showed the pin closed the symptom and left a hole: the suite
asserted only the *authorised* case (clock pinned PRE-cutoff), and **nothing anywhere
asserted that the fence refuses once the 15:00 IST cutoff passes** — which is the entire
reason the fence re-reads the clock instead of reusing `now_utc`.

Proved by mutation rather than by argument: reverting `auto_live.py:493` to the frozen
`now_utc` is caught by exactly **one** test — the new one. The other 54 in the file stay
green. So the C2 safety property could have regressed silently, opening a real position
minutes before the EOD square, with a fully green suite.

- **Mutation-test the safety-critical line, not just the failing one.** "The suite is
  green" says nothing until you have broken the code on purpose and watched it go red.
- **A pinned clock cuts both ways.** Pin it on BOTH sides of the boundary and assert each
  branch; pinning only the convenient side is how the untested half hides.

**Sweep for the same class — no other instance found.** `test_live_mode.py`'s cutoff tests
all pin fixed datetimes; the wall-clock read at `live_broker.py:1661` feeds a deployment
scan no test exercises (tests target the pure `compute_arm_state`); the three *duplicated*
`_in_market_hours` gates (`live_exit_monitor.py:23`, `live/live_position_guard.py:97`,
`live/live_sl_monitor.py:55`) are reachable only from `run()` poll loops that **no test
drives at all**; `resolve_token_expiry`'s fixture JWT `exp` is already two months past but
benign (returned verbatim, never compared against now). The **date-rollover** class is
empirically excluded: fixtures hardcode `2026-06-25` and still pass on `2026-07-27`, so no
hardcoded-fixture-vs-floating-clock coupling survives anywhere the suite touches.

Verified **3,649 passed / 0 failed at 15:52 IST** — i.e. with the after-cutoff AND the
outside-market-hours (>15:30) branches both live. The weekend path takes the same
`_in_market_hours` False branch. NB the docs baseline of "3,639" is stale: HEAD was 3,648
before this test.

**Dead end, recorded so it is not retried:** I tried to prove "green at any hour" by running
the suite under a faked process clock. Swapping `datetime.date` stack-overflows through
zoneinfo/pandas C paths; swapping `datetime` alone still crashes. The safe narrow variant —
rebinding only `app.*` module globals — would silently miss the function-level
`from datetime import datetime` that `mode.py` itself uses, so a green run would have been
false assurance. Abandoned rather than reported as proof. There is **no `freezegun` /
`time_machine` in the venv**; if an hour-sweep is ever genuinely needed, install one rather
than hand-rolling it.

---

## Session 2026-07-31 — promotion freedom is a capability boundary, not an evidence gate

**Core lesson: represent candidate availability explicitly. Job status, qualification,
objective score and parameter-dict truthiness are all lossy proxies for whether a concrete
configuration can execute.** A legitimate strategy can have zero tunable parameters, a
finite optimizer candidate can exist while its job is still running, and a disqualified
research result can still be technically executable. The promotion decision must inspect
the exact params+metrics tuple and keep research evidence separate from operator authority.

**Confirmed approaches:**
- One recursive finite-value check now guards optimizer candidates and deployment execution
  values, while the shared `Strategy.validate_signal` boundary guards every backtest,
  authoring smoke run and paper/live evaluation. This catches nested NaN/infinity instead
  of checking only the optimizer objective or a few monetary fields.
- Runtime competency is re-established at state transitions, not assumed from creation:
  strategy loaded, source SHA unchanged, instrument/timeframe supported, schema/ranges
  valid, and signal output finite. Resume and live-enable both repeat this check; live
  consent, capital, broker, account and transmit gates remain separate and unchanged.
- AI-authored Python is treated as untrusted executable logic: random/current-time APIs are
  blocked and the same canonical smoke input must produce the same outputs twice.
- Backend/frontend schema parity matters at the promotion seam. A shared indicator catalog
  prevents optimizer-only keys becoming deployment vetoes; nullable UI defaults are kept
  null instead of silently becoming zero; old deep links use exact fetch; acknowledgment
  errors return the wizard to the actionable step.
- For local browser verification, use the configured `localhost` origin. The production
  bundle bakes that backend origin; opening `127.0.0.1` creates a different browser origin
  and can mimic empty strategy data without exposing a product defect.

**Dead ends / traps:**
- `if params` is not a validity check: `{}` is the correct config for a zero-parameter
  strategy. Likewise, a terminal job status is not proof that no promotable snapshot exists.
- Objective-only finiteness is insufficient; params, nested metrics and emitted signals can
  independently contain non-finite values.
- Frontend default coercion, list-only deep-link resolution and a 400 acknowledgment dead end
  can nullify a correct backend policy.
- Repository-layout/source-contract tests cannot run inside the stripped backend image;
  run them on the host and deselect only those explicit cases from the in-container Motor
  route pass rather than describing the container subset as the whole suite.

---

## Session 2026-07-31 (cont.) — capability breadth is not the next bottleneck

**Core lesson: AlphaForge already has enough strategy, backtest, optimizer, paper and live
execution machinery to learn from the market. The next unit of value is a reproducible
prospective-evidence loop and a truthful decision surface, not another strategy family.**

**Confirmed approaches:**
- Separate three programs that answer different questions: product capability, edge
  research and broker/execution validation. A pass in one never substitutes for a pass in
  another.
- Freeze hypothesis, source hash, parameters, data manifest, costs, split boundaries,
  trial budget and kill rules before selection. Treat validation and one-use holdout as
  named states, not a generic `OOS` label.
- Make Dashboard a decision and workflow surface. Fix premium-result routing and bound the
  summary payload before adding new visuals; otherwise a polished page can display the
  wrong result more quickly.
- A live index chart does not require persistent candle storage: bootstrap the current day
  from Upstox intraday candles, aggregate subsequent ticks into a bounded in-memory ring,
  and stream only the selected instrument. Label the view transient and expose stale/feed
  state.
- Use binary gates for every roadmap slice: deterministic replay, immutable evidence hash,
  one-use holdout audit, fixed-config forward cohort, and broker reconciliation.

**Dead ends / traps:**
- The Dashboard's static phase/roadmap text is stale and cannot be used as project state.
- `result.metrics` is not authoritative for premium-native backtests; use the dispatch-aware
  option result envelope.
- A latest-tick map is not chart history. Without an intraday bootstrap or an ephemeral bar
  buffer, a live chart starts empty and cannot recover after reconnect.
- Adding stocks is not a universe toggle: instrument assumptions cross data, strategy,
  optimizer, backtest, expiry/strike metadata, live execution and frontend selectors.
- More optimizer objectives, charts or strategy plugins cannot turn in-sample selection
  into evidence. Historical option coverage also cannot manufacture point-in-time spread,
  depth or IV data that was never recorded.

---

## Session 2026-08-01 — a normalized metric is a cross-path contract

**Core lesson: changing an optimizer metric is incomplete until serial evaluation, every
parallel worker, persisted/resume evidence and the UI all carry the same definition.** The
unitless drawdown fix passed its new direct test but the full suite caught WFO worker parity:
the serial evaluator emitted `pnl_abs_sum` while both fork workers dropped it. That omission
would have ranked risk objectives differently by execution mode even though each path looked
internally plausible.

**Confirmed approaches:**
- Classify audit rows against current source before editing. MED #14/#23 were not open
  defects; they were stale descriptions already covered by the HIGH #18/#28 regressions.
  Documentation closure was the correct fix.
- Keep surviving defects in isolated commits with their own red/green proof. It made the
  full-suite parity regression attributable to #29 without entangling controls, robustness
  or early-stop behavior.
- Use an inclusion projection for bounded API summaries. Excluding known root arrays missed
  premium-native nested arrays; selecting only scalar fields reduced the live response from
  62,924 to 1,857 bytes and preserved the authoritative option envelope.
- Reuse the production ingestion helper in preflight. Check is read-only; Ingest calls the
  same audit → fill → re-audit function as sync/async backtests, so a certification panel
  cannot silently diverge from the workflow it certifies.
- Review delegated changes from a clean repo-root command. One delegated dashboard test
  passed only when another test had already modified `sys.path`; isolated execution exposed
  the hidden dependency before commit.

**Dead ends / traps:**
- Do not stop at a new objective's unit test. Run serial/parallel exact-dict parity and the
  whole suite; execution-mode-dependent rankings are more dangerous than an obvious crash.
- Do not guess test filenames. Two guessed WFO files did not exist and caused zero tests to
  run; enumerate with `rg --files` and then invoke only returned paths.
- Run repo-root commands from the repo root. A compile command launched from `frontend/`
  could not resolve `.venv`; this was command-context failure, not source evidence.
- Browser origin is part of the test. Opening `127.0.0.1:3000` while the bundle targets
  `localhost:8001` creates a CORS failure and fake empty Dashboard. Re-run on the configured
  canonical origin before diagnosing product behavior.
- Backend-container source-contract tests that read `/frontend` or `/backend/server.py` are
  repository-layout checks, not container behavior. Keep them green on the host and deselect
  only those exact cases from the container behavioral gate.

---

## Session 2026-08-01 (handoff refresh) — a milestone is not complete until the resume path agrees

**Core lesson:** updating an audit row and changelog is insufficient when the normal takeover
prompt still carries a now-false operational warning or a conflicting priority. A resumable
milestone needs one session checkpoint plus links from every entry point.

**Confirmed approaches:**
- Verify drift-prone state directly before documenting it: Git heads/ahead count/stashes,
  Docker service health, `/api/health`, `live_trades`, and live-mode deployment count.
- Separate permanent truth (`BACKTEST_INTEGRITY_AUDIT.md`) from time-specific session state
  (`STAGE1_INTEGRITY_SESSION_HANDOFF_2026-08-01.md`) and the mutable queue
  (`AGENT_TODO.md`). This gives the next agent one file for evidence without turning a
  snapshot into an evergreen claim.
- Reconcile all next-action lists. Gate A is the next validation during market hours;
  Dashboard Stage 2 is the productive alternative when that gate cannot run.

**Dead ends / traps:**
- Do not preserve a stale warning merely because it once prevented a real bug. The takeover
  claim that optimizer analysis ignored pause/cancel became harmful after #17/#20 fixed it.
- Do not record a commit-ahead count without accounting for the documentation checkpoint
  itself. Re-run `git rev-list --count origin/main..main` after committing.
- Do not describe after-hours healthy containers as market-hours or broker validation.

---

## Session 2026-08-01 (publication) — publishing is a state change that invalidates handoff text

**Core lesson:** a push can make accurate takeover documentation stale even when it changes
no product code. Synchronize current-state markers after publication and push that small
status commit under the same explicit authorization.

**Confirmed approaches:**
- Enumerate local branches, remote heads and merged/unmerged state before pruning. This repo
  had only `main`; `git fetch --prune` removed no live branch and archive tags were preserved.
- Use a normal non-force `main:main` push, then compare local `main`, `origin/main` and
  `git ls-remote` hashes independently.
- Sweep current-state docs for `ahead`, `not pushed` and `unpushed`; retain those words only
  where they describe an explicitly historical checkpoint.

**Dead ends / traps:**
- Do not stop immediately after a successful push when the handoff says the work is still
  local. The next agent would infer a divergence that no longer exists.
- Do not interpret archive tags as archaic branches. The user asked to prune branches, not
  destroy recovery tags.

---

## Session 2026-08-13 (web research) — test the premise before optimizing for a provocative angle

**Core lesson:** a provocative article is useful only after its premise survives a primary-source
check. Here, current college data did not support growing promiscuity; the defensible, sharper
story was rougher sexual practices occurring alongside flat or declining hookup activity.

**Confirmed approaches:**
- Use Agent Reach's Exa route to discover current features, then verify the chosen article
  against the underlying campus surveys and a separate multi-college trend study.
- Split discovery into a feature search and an independent counter-angle search. Both searches
  converged on the same correction, which prevented a sensational but false recommendation.
- Prefer a readable reported feature for the user and attach the primary research as the evidence
  check, with explicit limits on generalizing one-campus probability samples to all students.

**Dead ends / traps:**
- The `agent-reach` launcher was not on the task command path. Its isolated Windows executable at
  `C:\Users\haroo\.agent-reach-venv\Scripts\agent-reach.exe` worked for health and update checks.
- Do not equate more visible or rougher sexual practices with more partners or more frequent sex;
  those are different claims and the best current evidence points in different directions.
- Exa occasionally returned HTTP 503 overflow errors on batched fetches. Smaller calls and an
  independent web-source check completed verification without repeated blind retries.

---

## Session 2026-08-13 (article PDF) — wait for delayed access controls before exporting

**Core lesson:** a page that briefly exposes full text during initial rendering is not evidence
that the complete article is available for export. Re-check the settled DOM after membership and
paywall scripts finish before claiming that a PDF is complete.

**Confirmed approaches:**
- Compare the article endpoint and paywall marker after the page settles. The Vox page retained
  its heading and introduction but replaced the remaining article with a membership prompt.
- Check one other available signed-in browser before requesting user action, then stop when the
  same access restriction appears instead of reconstructing the article from cached text.
- Leave the authenticated browser page as a handoff so the user can sign in and resume the exact
  PDF workflow without repeating discovery.

**Dead ends / traps:**
- The direct HTML-to-PDF service rejected initialization with HTTP 403, so it could not provide a
  verified converter path in this session.
- Chrome print preview blocks page control and is not exposed as a normal controllable tab. Do not
  press Enter blindly because the selected destination might be a physical printer.
- A full article snapshot appeared during early load, then disappeared after the paywall check.
  Capturing that transient state would bypass publisher access controls and is not an acceptable
  fallback.

---

## Session 2026-08-13 (Sensex close forecast) — model CAS from the local index, not a generic band

**Core lesson:** a post-CAS closing forecast should separate the continuous-session move from the
auction jump. On the six stored SENSEX sessions from 2026-08-03 through 2026-08-10, the median
13:42-to-15:14 move was -3.15 points while the median 15:14-to-official-close jump was +67.75
points; treating both as one ordinary late-day trend would miss the market-structure break.

**Confirmed approaches:**
- Reconcile the delayed public quote against a second feed, then use the live local warehouse only
  for timestamps it actually contains. Today's local series began at 09:19, so public data remained
  the source for the official open, high, and low while the warehouse supplied the fresher level.
- Compute SENSEX-specific CAS gaps from the stored 15:14 and 15:29 bars. The six auction gaps were
  -37.07, +104.39, +71.71, +171.71, +7.26, and +63.78 points.
- Keep news direction and auction uncertainty separate: current risk-off news supplied a mild
  directional lean, while CAS widened the closing-print error without supplying a direction.

**Dead ends / traps:**
- Do not apply the regulatory +/-3% security band to an index forecast; it is an order-price limit,
  not a likely index-closing interval.
- Do not infer a persistent CAS bias from six sessions. Five positive auction gaps are useful for a
  direct point instinct, but the sample is too short to establish a durable effect.
- Do not call a partially captured intraday warehouse series a complete daily OHLC record. The
  missing 09:15-09:18 bars excluded today's true opening high.

### Closing validation

**Confirmed result:** SENSEX officially closed at 78,079.96 on 2026-08-13. The 78,000 point
forecast missed by 79.96 points (0.10% of the close); the 77,940-78,060 interval missed by 19.96
points above its upper bound. The 15:14-to-official-close CAS jump was +225.12 points, larger than
all six earlier SENSEX auction jumps in the stored post-CAS sample.

**Lesson update:** preserve separate scoring for the point estimate and the interval. A close can
validate the directional/central call while still falsifying an intentionally narrow range. CAS
tail risk needs an explicit quantile or maximum-gap check once more post-CAS sessions accumulate.

---

## Session 2026-08-13 (Indian market analysis skill) — dated baselines are part of the forecast

**Core lesson:** cross-index judgment is only valid when each instrument uses its own immediately
preceding official close and a synchronized observation time. A forward test initially used the
nearest locally stored SENSEX close after missing sessions and falsely attributed relative
performance to CAS; dated NSE/BSE series reversed that conclusion.

**Confirmed approaches:**
- Created the user-level `analyze-indian-market-session` skill with a read-only research workflow,
  a source hierarchy, CAS separation, portfolio and cash-stock lenses, post-close scoring, and an
  append-only learning protocol.
- Added and tested `market_session_math.py`. It reproduced the 78,001.085 SENSEX projection and
  scored the 78,079.96 close as a 79.96-point midpoint error, 19.96-point range miss, and
  +225.12-point CAS jump. It rejects BOM-prefixed invalid JSON, non-finite/zero price inputs,
  inverted ranges, and non-positive historical ranges.
- Forward-tested three distinct requests. SENSEX verification and Reliance portfolio analysis
  passed; NIFTY required one revision, then reconciled the 2026-08-12 official closes and passed.
- Preserve learning without overfitting: record every locked forecast and outcome, but revise the
  reusable skill only when a lesson exposes a structural defect or survives repeated sessions.

**Dead ends / traps:**
- PowerShell JSON pipes can prepend a UTF-8 BOM. Decode with `utf-8-sig` in reusable Windows tools.
- `Last stored close` is not `previous close` when the warehouse skips a trading session. Prove
  the date from an official daily series before calculating performance or divergence.
- Do not silently turn a lone current quote into a projection when no historical late-move or CAS
  inputs exist; absence of an adjustment is absence of evidence, not a zero forecast adjustment.

---

## Session 2026-08-14 (NIFTY 50 close forecast) — lock the dated baseline before CAS modelling

**Locked forecast at 12:40:56 IST:** official close **24,350-24,400**; point call **24,375**.
The forecast is invalid if NIFTY breaks **24,296.80** late in continuous trading and does not
recover that level before CAS. Do not revise this entry after the close; score it separately for
point error, interval hit/miss, and the 15:14-to-official-close CAS gap.

**Core lesson:** vendor metadata can regress to a two-session-old `previousClose` even while the
live price is current. Yahoo's intraday metadata exposed 24,435.90, but its dated 13 August daily
row and Google's displayed arithmetic both proved the immediately preceding official close was
24,395.85. Dated rows and an independent reconciliation remain mandatory.

**Locked evidence and arithmetic:**
- Yahoo showed NIFTY at 24,342.95 at 12:40:56 IST. Google independently showed 24,346.45 at
  12:20:06 IST. The dated previous close was 24,395.85, so the synchronized loss was
  `24,342.95 - 24,395.85 = -52.90` points (-0.217%).
- Official open/high/low were 24,361.90 / 24,365.00 / 24,296.80. The opening gap was
  `24,361.90 - 24,395.85 = -33.95` points. The 68.20-point range placed the locked quote
  `(24,342.95 - 24,296.80) / 68.20 = 67.7%` above the day low.
- The latest ten completed daily ranges averaged 161.00 points and had a 138.65-point median;
  today's 68.20 points used 49.2% of that median, leaving meaningful expansion risk.
- The nine stored post-CAS 12:39-to-15:14 moves had a -13.55-point median. The nine
  15:14-to-15:29 auction gaps had a +43.30-point median, giving
  `24,342.95 - 13.55 + 43.30 = 24,372.70`, rounded to the 24,375 point call.
- A separate central-CAS-quartile calculation produced 24,351.10 to 24,396.05, rounded outward
  to the locked 24,350-24,400 interval. Weak 15-advance/35-decline breadth and losses in Bank
  Nifty, Nifty IT, and Nifty Pharma supported a bearish continuous-session lean; recovery from
  24,296.80 and the recent positive CAS median prevented a lower official-close call.

**Confirmed approaches:**
- Run chart structure and NIFTY-specific late-session/CAS history independently. Their point
  candidates were approximately 24,373 and 24,371 before rounding, materially strengthening the
  24,375 call without pretending the interval is a high-confidence probability band.
- Separate the bearish cash-session evidence from the auction estimate. CAS changed the expected
  official print, but it did not erase the lower-high sequence or weak breadth.
- Use the current warehouse only for the timestamped anchor when its opening bars are missing;
  retain public dated series for official open, high, low, and prior close.

**Dead ends / traps:**
- Do not use Yahoo's undated `meta.previousClose` without matching it to the immediately preceding
  trading date. It was stale by one session in this run.
- Do not interpret nine positive NIFTY auction gaps as a permanent upward law. The sample is short,
  and its +7.50 to +200.75-point range can break a deliberately narrow forecast.
- One accurate SENSEX call and one pre-close NIFTY estimate are not evidence of a tradeable edge.
  Keep broker interaction read-only and do not size leveraged positions from this forecast alone.

---

## Session 2026-08-22 (14-Aug NIFTY outcome and CAS method audit) — a hit is not proof of the mechanism

**Verified outcome:** NIFTY 50 officially closed at **24,366.00** on Friday, 14 August 2026.
The locked 12:40:56 IST forecast of **24,375** missed by **9.00 points**
(`9.00 / 24,366.00 = 0.0369%`), and its **24,350-24,400** range was a hit. The NIFTY
15:14 continuous-session level was **24,354.45**, so the Friday CAS jump was **+11.55** points.
The intraday low touched, but did not break below, the **24,296.80** invalidation level.

**Source reconciliation:** Yahoo's dated daily row and Investing.com's dated historical table both
reported NIFTY O/H/L/C of 24,361.90 / 24,405.20 / 24,296.80 / 24,366.00. The local Upstox
warehouse had 375 NIFTY rows from 09:15 through its 15:29 auction bar and matched the official
close. It likewise recorded SENSEX at **78,009.25** (O/H/L 77,903.43 / 78,048.91 /
77,684.37) with a **+87.34**-point 15:14-to-15:29 auction move. No 14-Aug SENSEX forecast was
locked, so it is reported but deliberately not scored as a prediction.

**What actually made the NIFTY call work:** the forecast expected a -13.55-point continuous
move and a +43.30-point CAS adjustment. The observed values were +11.80 and +11.55 points.
Thus the continuous leg exceeded its estimate by 25.35 points while CAS undershot it by 31.75
points; the two errors largely cancelled. The final midpoint was accurate, but this is not
evidence that the auction estimate itself was accurate.

**Forward-only historical check:** using only prior post-CAS sessions at each 12:40 observation,
the mechanical point rule was `anchor + median(previous late move) + median(previous CAS gap)`.
Across 12 walk-forward sessions from 6 August through 21 August:

- NIFTY: rule MAE **49.05** points, median absolute error **32.95**; a no-change anchor had
  MAE **30.69** and median absolute error **20.25** points.
- SENSEX: rule MAE **103.89** points, median absolute error **64.91**; the no-change anchor had
  MAE **100.88** and median absolute error **89.28** points.

The NIFTY mechanical rule was therefore worse than a no-change baseline in this small sample.
SENSEX has a lower median error but a slightly worse mean error than no-change. Neither result
establishes predictive edge; the earlier NIFTY hit must remain one scored outcome, not validation
of an "instinctive" trading system.

**CAS regime check:** NIFTY's first five CAS gaps had a +54.45-point median and +86.15-point
mean; its latest five had a +17.25-point median, +0.73-point mean, and included -51.95 points.
SENSEX shifted from a first-five +71.71-point median to a latest-five +1.00-point median and
-24.27-point mean. This is observed nonstationarity, not proof of a causal transition.

**Core lesson:** before using a historical CAS uplift in a midpoint, compare an early and recent
window and score it against a no-change baseline. Until at least 20 comparable out-of-sample
sessions show a stable improvement, use CAS to reserve range risk, not to impose a directional
point adjustment unless a live indicative equilibrium price is available.

**Confirmed approaches:**
- Preserve the pre-close NIFTY range exactly as locked, then score its point and interval
  independently with `market_session_math.py`.
- Use the warehouse only to obtain timestamped 12:40, 15:14, and 15:29 values after independently
  reconciling official daily OHLC with public dated sources.
- Test every candidate rule walk-forward with only previously available sessions and a no-change
  benchmark. This exposed the NIFTY rule's weak general performance despite its Friday success.

**Dead ends / traps:**
- Do not credit the entire Friday result to a positive CAS bias: the cash-session and auction
  forecast errors moved in opposite directions and largely offset.
- Do not tune a new lookback window or a new CAS coefficient on these 12 observations. That would
  optimize hindsight noise and make the next live call less trustworthy.

---

## Session 2026-08-22 (17-21 Aug completed-session audit) — CAS direction became mixed

**Confirmed price record:** Yahoo's dated daily series matched the local Upstox warehouse's
375 one-minute rows and 15:29 official-close bar for every NIFTY and SENSEX session below.
All values are price-index points; CAS is official close minus the 15:14 continuous-session close.

| Date | NIFTY close / daily change | NIFTY CAS | SENSEX close / daily change | SENSEX CAS |
| --- | ---: | ---: | ---: | ---: |
| 17 Aug | 24,287.65 / -78.35 (-0.32%) | -51.95 | 77,728.16 / -281.09 (-0.36%) | -116.27 |
| 18 Aug | 24,154.90 / -132.75 (-0.55%) | -10.90 | 77,235.46 / -492.70 (-0.63%) | -77.56 |
| 19 Aug | 24,078.30 / -76.60 (-0.32%) | +29.75 | 76,909.68 / -325.78 (-0.42%) | +1.00 |
| 20 Aug | 24,231.85 / +153.55 (+0.64%) | +19.50 | 77,537.72 / +628.04 (+0.82%) | +49.53 |
| 21 Aug | 24,252.00 / +20.15 (+0.08%) | +17.25 | 77,540.83 / +3.11 (+0.00%) | +21.94 |

**Structure:** NIFTY and SENSEX made lower highs and lower lows through 19 August. The
20-Aug gap-and-rebound and 21-Aug hold were stabilisation, not a confirmed reversal: NIFTY ended
the five sessions down **114.00 points (-0.47%)** from 14 August, while SENSEX ended down
**468.42 points (-0.60%)**. NIFTY closed at its day low on 18 August, while SENSEX closed only
1.10 points above its day low. That is a materially different pattern from a healthy pullback
that consistently closes in the upper half of its daily range.

**Catalyst context:** Reuters attributed the 17-19 August pressure to elevated crude, Middle-East
uncertainty and higher global bond yields. It attributed the 20-Aug rebound to a global recovery
and IT/financial buying, while 21-Aug remained cautious under the same oil and bond-yield risks.
These are contemporaneous reported drivers, not proof of individual-session causation.

**CAS finding:** the two benchmark indices both had negative auction moves on 17-18 August and
small, mixed-positive moves thereafter. This confirms that the original early-August positive
auction cluster did not persist. A CAS move is now treated as index-specific closing-print risk;
without a live indicative equilibrium price it has no assigned directional sign.

**Core lesson:** distinguish a post-CAS "official-close jump" from a directional tradeable trend.
The Monday and Tuesday auction declines would have made a blindly positive CAS adjustment wrong
for both indices. Future forecasts must show (a) a continuous-session estimate, (b) a neutral
CAS reserve, and (c) a separate tail scenario until more out-of-sample sessions establish a
stable regime.

**Dead ends / traps:**
- These five completed sessions had no pre-close forecasts locked by this workflow. They can test
  a rule walk-forward, but they cannot be claimed as five new successful or failed human calls.
- Do not call the 20-21 August bounce a trend reversal merely because it followed seven NIFTY
  declines. It did not recover the 14-August close by week-end and its supporting macro risks
  remained in the contemporaneous reporting.

---

## 2026-08-14 — Completing the audit verification after the agents died

**Core lesson: an audit finding is a hypothesis, and roughly a third of them do not
survive contact with the code.** 31 findings were recovered from a dead workflow's
journal and verified one at a time. The distribution is the lesson: 13 were already
SUPERSEDED by fixes made while the audit was still running, 6 were CONFIRMED and
fixed here, 2 confirmed and deferred, 1 was **not a defect at all**, 1 was confirmed
but **by design**, and 1 was a determination rather than a finding. Acting on the raw
list would have meant "fixing" correct code — the two-SELL-leg OCO — and re-fixing
five things already fixed. Verification is not a formality before the fix; it is the
majority of the work.

**Confirmed approaches:**
- **A ledger file checkpointed after every single verdict.** Two agent fleets had
  already died mid-audit on the spend limit. Writing `VERIFY_LEDGER.json` after each
  item — never batching — meant no verdict was ever re-derived. Recovering the
  original 31 findings from `wf_*/journal.jsonl` also proved that a dead workflow's
  output is not lost, only unread.
- **Drive the code; never grep the source for behaviour.** Source-text assertions
  misfired *four* times in this audit, every time against a *correct* implementation
  (a match in a docstring; a variable-bound `live_trades.aggregate`; a locally-bound
  `["state"]["entry"]`). Each was rewritten to run the real cycle and assert on the
  observed value.
- **When one policy needs two opposite fallback directions, write two functions.**
  The entry margin gate fails CLOSED (refuse to trade on an unreadable probe); the
  OCO pre-check fails OPEN (attempt the backstop anyway, because the position is
  already filled and guarded). Sharing one function with a flag is how a fail-open
  gets copied into an entry gate a year later.
- **Distinguish a notional from a level.** The trailing anchor is re-based through a
  monotonic ratchet because it *is* a live stop. The basket notional is re-based
  directly because it is *not* — a dearer fill honestly means more rupees of risk
  budget under "20% of premium".

**Dead ends / traps:**
- **Two same-direction legs is the correct OCO bracket for a long option.** Both
  exits are sells; one triggers below, one above. Reported as an "undocumented
  configuration"; it is simply the shape. The 2026-08-14 rejection was margin.
- **`catastrophe_stop_pct` is widen-only and never touches the software guard.**
  Reported as a no-op bug. It is the design — the band is a PC-down last resort that
  must sit *outside* the software stop. The real problem is that the UI does not say
  so, and on this account the control is fully inert because a resting NRML sell
  cannot be margined at all.
- **A latent bug still deserves the fix but not the alarm.** `jData` was never
  URL-encoded, but no index-option symbol or `oco:<no>` remark contains an `&`, so
  nothing has ever been truncated. Fixed, and labelled as latent rather than as a
  near-miss.
- **Fixture drift produced two false failures** — an `_Intent` stub missing `prd`,
  and a `created_at` built from the real clock under a patched one. When a brand-new
  test fails, suspect the fixture before the code.

**Still open (not fixed here, and the highest-value remaining work):** findings [17]
and [28] are two halves of one story — an unconfigured deployment silently goes live
on `stop=50% / target=None / trail=None`, the plan is fully computable from the
deployment doc *before* arming, and nothing computes or displays it. The exit fields
that would prevent it are gated to paper mode and only prefill from one preset type.
That is the gap between what the operator authorises and what actually executes.

---

## 2026-08-15 — Takeover integrity: drive ownership and model unknown outcomes

**Core lesson: a test must prove who owns an argument and what an outcome means, not merely
that the right-looking text or HTTP status exists.** The scheduled paper square-off contained
`honour_allow_overnight=True`, so its source-string regression stayed green, but the argument was
inside `latest_tick_map()` and the scheduler raised `TypeError`. Separately, the browser treated
only thrown timeout/5xx errors as transmission-unknown; the executor can resolve HTTP 200 with
`indeterminate:true` after a lost broker ACK. Both defects survived fluent, locally consistent
code because the tests asserted the shape rather than driving the boundary.

**Confirmed approaches:**
- Drive one real scheduler loop cycle with controlled time and collaborators. That failed on the
  exact old `TypeError` and proves the square-off callee receives the flag.
- Represent a multi-instrument wakeup as a timestamp vector. Advancing SENSEX alone while NIFTY
  stays fixed proves the evaluator no longer has an accidental global NIFTY clock.
- Put consequential frontend branching in a plain JavaScript helper and execute it with Node.
  Stand-down rejection, the post-06:00 token cutoff and resolved indeterminate placement now have
  behavior tests without pretending that grepping JSX is a browser test.
- Run an adversarial review after the first green pass. The quick pass approved, but the deeper
  pass found the HTTP-200 lost-ACK gap; a focused re-review approved the terminal-token and shared
  token-state closures only after their regressions passed.

**Dead ends / traps:**
- A stale takeover document is not a work queue. The prompt repeated 13 open optimizer findings,
  but the permanent audit already closed every HIGH/MED row; only disputed LOW #31 remains.
- `disabled={false}` on QuickTrade looked critical in isolation, but the backend refuses placement
  unless the token is connected and the single-shot mode is armed, and the Place control requires
  a successful preview. Severity comes from the whole path, not the nearest JSX prop.
- `PositionMonitor.jsx` being unmounted is an L2 manual-test-panel issue, not proof that deployed
  positions lack exit protection. The live guard and auto-square paths are separate.
- A subagent report is a lead, not verification. One fast APPROVE missed the resolved-response
  duplicate-order path; source review plus red regressions overruled it.

---

## 2026-08-15 — Offline autonomy priority and Monday validation design

**Core lesson: autonomy begins with durable exposure truth, not with more strategy
choices.** The executor durably records a minimal intent before the broker call, but the
cap-counted `live_trades` row is inserted only after broker acceptance and guard setup. A
process or Mongo failure in that interval can leave real exposure recoverable by broker
identity yet absent from the journal used by admission caps. The next substantial slice is
therefore an execution-episode ledger whose nonterminal states reserve exposure and restore
the exact exit plan.

**Confirmed approaches:**
- Trace every money-moving workflow across the external side effect, durable records,
  restart path and downstream cap readers. Reviewing the executor alone would have missed
  that recovery adopts an order but does not materialize its missing exposure projection.
- Separate scheduled observation from operator authority. Monday's Codex jobs only read and
  classify evidence; OAuth, restart, live enablement, arming, Stop/Disable/kill and every
  order action remain operator-owned.
- Give every market target `PASS`, `FAIL`, `NOT_EXERCISED`, `BLOCKED` or `NO_SESSION`.
  A quiet risk supervisor with zero live deployments and a day with no signal are not green
  evidence.
- Build evidence autonomy after execution truth: an append-only Experiment/Cohort Ledger
  with named stages and holdout-consumption tracking, then real-LLM plumbing acceptance,
  then a unified strategy adapter, then one pre-registered strategy hypothesis at a time.

**Dead ends / traps:**
- TODO 7(c) was stale. Paper clock exits already survive stale option ticks through
  `_clock_exit_fill`, with dedicated behavioral regressions; repeating it as open work would
  waste the offline window.
- The old live plan overclaimed exit-fill truth. Normal guard close journals the last broker
  mark unless a confirmed fill is supplied, so realized P&L and charges must remain labelled
  estimated until reconciled to broker `avgprc`.
- One `market_open` boolean cannot govern both the 15:30 spot feed and the 15:40 option exit
  monitor. The current supervisor stops paper monitoring ten minutes early for overnight
  option positions; split the session clocks before calling that boundary autonomous.
- Adding another strategy plugin before the experiment identity/holdout ledger increases
  multiple-testing risk without closing the app's capital or evidence-control gaps.

---

## 2026-08-16 — One-click startup without weakening live boundaries

**Core lesson: removing operator prompts from startup makes the readiness gate and existing
live-state warning more important, not less.** The browser belongs after both backend database
health and a successful frontend HTTP response; a timeout must exit non-zero and leave containers
available for diagnosis. A routine launcher click must also reuse a healthy backend instead of
recreating it and briefly removing its software guard. Startup automation must not silently arm,
disarm or rewrite live state.

**Confirmed approaches:**
- Encode the launcher contract in source-level regression tests: no `set /p`, bounded Docker wait,
  exact readiness ordering, 2xx/3xx frontend acceptance, and browser launch only after full readiness.
- Check whether required environment values are present without copying their values into batch
  variables or output, and warn when `LIVE_AUTOPLACE_ARMED` is already enabled without changing it.
- Keep `--check-only` and `--no-browser` as explicit automation seams, and exercise the real
  `cmd.exe` control flow with stub executables, without starting Docker or broker-capable services.
- Keep `--check-only` from starting Docker Desktop because restart policies can restore containers
  with the daemon. Put intentional backend recreation behind `--rebuild` and warn about live exposure.
- Capture command-line arguments with delayed expansion disabled, then compare them through delayed
  expansion so an option containing CMD metacharacters remains data rather than executable syntax.

**Dead ends / traps:**
- Reusing old help text after changing behavior is misleading: `--check-only` can initialize Docker
  prerequisites even though it never starts or rebuilds containers.
- Treating any frontend response below HTTP 500 as ready can open a broken app. Readiness requires
  an HTTP 2xx or 3xx response plus backend health with database status `ok`.
- Unconditionally running `docker compose up -d --build` is unsafe during live exposure because
  Compose can recreate a healthy backend and interrupt its in-process guard before recovery reattaches.

---

## 2026-08-16 — Docker launch status must come from engine health

**Core lesson: a GUI process-launch return code is not the Docker engine's readiness state.**
`start` can open Docker Desktop while leaving a prior non-zero `ERRORLEVEL` visible to the batch
file. Treating that inherited value as launch failure stopped startup before the bounded engine poll.

**Confirmed approaches:**
- After verifying the executable exists, launch it and let repeated `docker info` checks decide
  success or timeout; retain the final `docker info` fence before Compose work.
- Reproduce Windows launcher defects with temporary stub executables and empty stdin, never with
  ad-hoc OS launch commands or the real broker-capable Docker stack.

**Dead end:**
- An immediate `if errorlevel 1` after `start` produced a false failure and duplicated the stronger
  180-second engine-health check.

---

## 2026-08-16 — Efficiency lesson from the Docker launcher fix

**Core lesson: once the observed symptom maps directly to a five-line control-flow defect, stop
exploring and run the shortest proof loop.** This fix needed one source inspection, one sandboxed
behavior regression, deletion of the stale `ERRORLEVEL` branch, the focused launcher suite, and one
concise review.

**Use next time:**
- Treat the user's exact reproduction as evidence, then confirm it against the adjacent source lines.
- Prefer one behavioral regression that proves red → green; add a source assertion only if it guards
  a batch-language semantic that the behavioral fixture cannot isolate reliably.
- Run the two affected tests first, then the single relevant test file once. Avoid repeated identical
  full runs, repeated status narration, and multiple review rounds for a minimal deletion.
- Never improvise an OS process-launch probe when temporary stub executables already provide a safe
  test seam; the malformed probe added noise and caused an unrelated Windows Network Error dialog.

**Efficient target workflow:** inspect → red regression → minimal patch → focused tests → one review →
commit only if authorized.

---

## 2026-08-16 — Short-DTE option-strategy research checkpoint

**Core lesson:** expiry-derived DTE is the invariant; hard-coded weekdays are not. Under the current
Tuesday NIFTY and Thursday SENSEX expiries, the proposed Monday/Tuesday and Wednesday/Thursday
windows normally mix 1DTE with 0DTE rather than 1DTE with 2DTE.

**Confirmed approaches:**
- Repair and regress live/paper `dte_filter` contract-selection parity before strategy evaluation.
- Keep entries on completed one-minute underlying bars and use quote/tick data for executable-fill
  calibration and protective exits until deterministic sub-minute replay exists.
- Compare one frozen opening-shock hypothesis against existing opening-range and squeeze strategies,
  with costs on, chronological OOS, untouched holdout, and paper-forward evidence.

**Dead ends to avoid:** retail API trading described as HFT; weakening the 14:50/15:00 safety cutoffs
for close-momentum research; reviving rejected premium momentum; or treating LTP candles as
executable bid/ask fills.

**Checkpoint:** Gate 1 research is complete. No strategy implementation, warehouse query,
Optimizer/Backtest run, broker action, or live-setting change has been made for this work.

---

## 2026-08-26 — A green suite can mean "we only ever ran it on a weekend"

**Core lesson:** an environment-dependent test failure is indistinguishable from a regression until
you reproduce it against clean HEAD. Eleven `test_deployment_live_routes.py` tests failed on this
branch. They were not caused by it: `docs/LOCAL_TAKEOVER_2026-08-23.md` recorded them green, but
**2026-08-23 was a Sunday**. The enable route consults the fail-closed `check_live_data_gate`, which
short-circuits to `no_candles_expected` on a weekend or holiday and reads the warehouse on a trading
day. `FakeDB` has no `candles_1m`, so the gate returned `unreadable` at 0.0% coverage and the route
raised `409 incomplete_market_data`. The tests were never weekday-independent — they had simply
never been run on a weekday.

**Confirmed approaches:**
- **Reproduce against clean HEAD before believing a regression.** `git worktree add --detach <short
  path> HEAD` and run the failing file there. Same 11 failures with zero local changes settled it in
  one command, with no risk to the working tree. (On Windows the deep scratchpad path exceeds
  MAX_PATH on `docs/Resources/flattrade-pi-api/...`; use a short temp path.)
- **Stub the seam, then pin what the stub removed.** `_install` now patches `check_live_data_gate`
  deterministically, and a new `TestEnableDataGate` pins that a failing gate still blocks and does
  not flip the deployment to live. Before this, the block path had *no* deliberate coverage: on a
  weekend nothing exercised it, on a weekday it only ever appeared as an unrelated failure.
- **Record a gap instead of quietly closing it.** `NON_ALPHA_PARAM_NAMES` argues generally that
  trade-frequency knobs are exposure rather than alpha, but matches on the NAME — and eleven plugins
  spell the same concept `cooldown_bars` and are still swept. Adding the name would silently change
  the default search space of eleven already-optimized strategies. Registered as finding #32 in
  `docs/BACKTEST_INTEGRITY_AUDIT.md` §5 with the decision criterion written down, not the fix.

**Dead ends to avoid:**
- **An escape hatch makes a pin vacuous.** The first version of the #32 consistency test allowed
  `... or "Closed" in register`. The register already contains "Closed 2026-07-31" headings, so that
  clause matched unconditionally and the test stayed green when the gap was closed in code with the
  register untouched — the exact silent tidy-up it existed to prevent. Mutation caught it; reading it
  did not. **Every doc-pinning assertion must be mutation-checked in both directions.**
- **Patching the origin module does not patch a by-name import.** `deployments` does
  `from app.live_data_gate import check_live_data_gate`, so monkeypatching `app.live_data_gate` never
  reaches the route. A test written that way passes whether or not the seam exists. Assert the seam
  (`dep.check_live_data_gate is not real_gate.check_live_data_gate`) instead.
- Do not "fix" 11 red tests by weakening the gate. The gate is fail-closed on purpose; the tests were
  wrong about the calendar, the gate was not wrong about the data.

**Verification:** host suite **5,126 passed / 0 failed / 4 xfailed** (was 5,107 passed / 11 failed).
8 mutants killed across the new tests; `compileall` clean.

## 2026-10-06 — NIFTY 50 morning forecast checkpoint (outcome pending)

- Decision use: a dated closing forecast, not permission to trade. Critical input: the current
  spot baseline; done-test: two-source reconciliation, one point/range and an invalidation,
  with the eventual official close scored without rewriting this entry.
- Confirmed: Tuesday 6 October is NIFTY weekly expiry, not Wednesday 7 October (NSE current
  contract specifications, updated 11 August 2026; calendar weekday independently calculated).
- Confirmed baseline: Yahoo `^NSEI` at **10:57:10 IST**, **22,657.45**; immediately preceding
  official close on 5 October **22,555.75**; open **22,603.25**, high **22,677.95**, low
  **22,561.60**. Change = **+101.70 points / +0.4509%**; opening gap = **+47.50 points**.
  Google Finance's earlier 10:26:17 quote was 22,651.05, with the same open/low and a lower
  then-observed high. Prior close also reconciled with dated Investing/Reuters reporting.
  Quotes have different timestamps; they were not averaged or described as synchronized.
- Confirmed chart observations (user snapshots, around 10:40, not the latest quote): 1-minute
  close 22,668.80, EMA 22,659.11, RSI 62.82; 5-minute close 22,671.75, EMA 22,627.58,
  RSI 70.66; hourly close 22,676.75, EMA 22,576.55, RSI 54.33. Intraday higher lows and
  recovery above hourly EMA coexist with the broader hourly decline. EMA periods are not
  displayed; neither usable volume nor VWAP values are visible.
- Confirmed arithmetic: current range **116.35 points** versus **208.70 points** median of
  the last ten completed daily ranges (mean 218.395); ratio **55.75%**, not a guarantee of
  further expansion. Current level is **82.38%** of the way from today's low to high.
- Historical cross-check: ten recent sessions with an available 10:50 five-minute candle,
  ending 5 October; dates Sep 18, 22, 23, 24, 25, 28, 29, 30, Oct 1 and 5. Sep 21 was
  excluded because the exact anchor was missing. These are mixed expiry/non-expiry days.
  Anchor-to-official-close moves in points: [37.20, -46.70, 30.05, -173.95, 80.15,
  -47.55, 106.65, -92.90, -135.00, 82.85]. Median **-8.325**, median absolute move
  **81.50**, observed range **-173.95 to +106.65**. Neutral historical estimate from the
  latest quote is **22,649.125**; it does NOT independently confirm the bullish point call.
- Closing-print proxy: official close minus the 15:10 candle close (through about 15:14)
  on those ten sessions had median **+5.40**, median absolute gap **16.875**, minimum
  **-23.65** and maximum **+35.30 points**. This proxy does not isolate the auction's causal
  effect or reproduce each stock's reference VWAP; do not call it a pure CAS jump.
  Applied CAS directional adjustment: **zero**; approximately **35 points** of the working
  half-band are reserved for late closing-print uncertainty, not a calibrated tail bound.
- Confirmed sourced news: Reuters dated 6 October reports firmer Asian markets after US
  gains, softer oil, positive bank business updates and the RBI decision on Wednesday.
  Persistent foreign selling and oil above USD 100/barrel temper the recovery inference.
- Locked judgment: **point 22,700; official-closing working range 22,620–22,780** (width
  160 points), moderate subjective confidence, not a statistical confidence interval.
  Likely: consolidation followed by another upward attempt, because higher lows, bank
  support and improving hourly momentum outweigh the neutral historical median for this
  call. This is a discretionary bullish tilt of 50.875 points over the neutral estimate.
- Flip claim: the reclaimed 22,620 area remains support. A completed **15-minute candle
  below 22,620** invalidates the bullish premise and raises the risk of revisiting 22,560.
  Opposite explanation retained: an overbought 5-minute relief rally inside a downtrend can
  fade. Expiry positioning/OI and auction imbalance were not verified; no pinning claim.
- Verification: skill arithmetic script ran with bundled Python; independent JavaScript
  matched range/change/medians. Default `python`/`py` launchers were unavailable. Broker
  access and all trading state were left untouched. Post-close score remains pending.
- Core lesson: verify expiry before interpreting expiry behavior; multi-timeframe recovery
  can justify a directional judgment without pretending that a neutral historical check agrees.
- Confirmed approaches: reconcile dated prior close and timestamped independent snapshots;
  lock raw inputs before outcome; separate the closing-print proxy from pure CAS causation.
- Dead ends: delayed widgets as synchronized live quotes; absent VWAP/volume as confirmation;
  an automatic positive CAS uplift; narrowing a morning interval to imply unsupported certainty.
- Sources: [Yahoo intraday](https://query1.finance.yahoo.com/v8/finance/chart/%5ENSEI?interval=1m&range=1d&includePrePost=true),
  [Yahoo history](https://query1.finance.yahoo.com/v8/finance/chart/%5ENSEI?interval=5m&range=1mo&includePrePost=true),
  [Google Finance](https://www.google.com/finance/quote/NIFTY_50:INDEXNSE),
  [NSE expiry](https://www.nseindia.com/static/products-services/equity-derivatives-contract-specifications),
  [NSE CAS](https://www.nseindia.com/static/products-services/closing-auction-session),
  [Reuters pre-open](https://www.brecorder.com/news/40442855/indian-shares-poised-to-extend-rebound-ahead-of-rbi-policy-verdict).

## 2026-10-07 — SENSEX morning closing forecast and live-source improvement

- Confirmed: AlphaForge's Chrome dashboard at localhost:3000 displayed Upstox WebSocket
  live ticks updated 10:52 IST: SENSEX 72,863.35, change -204.46 (-0.28%),
  low 72,520.73, high 72,969.57; NIFTY 22,667.75 (-0.48%) and BANKNIFTY
  55,176.15 (+0.09%). The derived previous close 73,067.81 agrees with dated Yahoo,
  Investing.com and the RBI homepage's Oct 6 capital-market table.
- Likely: modest recovery/chop toward a near-flat close, because price recovered from
  the morning low and remains above the 10:15 breakout base while BANKNIFTY is positive.
  Resistance is approximately 72,970–73,070 (day high and previous close).
- Locked discretionary point: **73,000**; working official-closing interval
  **72,450–73,350**. Limited confidence; historically benchmarked, not forward-validated.
  Point is 136.65 points above the 10:52 live snapshot and 67.81 below yesterday's close.
- Historical benchmark retained separately: completed 10:25 five-minute bar available
  at 10:30 = 72,955.609375; latest ten same-time-to-official-close returns give a
  median point of 72,897.606860 and empirical 10th/90th endpoints
  72,455.995034 / 73,310.369387. Endpoints rounded outward; discretionary point tilt
  +102.393140 versus the historical point. The later live tick updates structure judgment,
  not the cutoff of this already-computed historical interval.
- Confirmed: bundled closing_range_audit.py ran on 19 dated sessions with independent
  official-close checks. Nine rolling tests: fixed +/-100-point proxy hit 1/9,
  empirical-return interval hit 5/9, absolute-return rank interval hit 6/9.
  Empirical method point MAE 328.57 points, mean width 693.57, largest miss 169.48;
  its terminal five dates hit only 2/5. Small event-mixed samples are exploratory;
  nominal 80% is not demonstrated coverage and no universal winner is promoted.
- Confirmed: Moneycontrol's Oct 7 liveblog reports a 25-bp repo increase to 5.50%,
  calibrated tightening, and FY27 real-growth forecast raised to 7.1% from 6.7%.
  RBI's dated resolution page was visible but its decision body was not extracted.
  This is an attributed secondary-source report, not independently verified primary text.
- Risk / flip: a completed 15-minute close below 72,780 invalidates the recovery premise;
  a relief rally fading under resistance is the competing explanation. Today's final
  close, options OI and live auction imbalance remain unknown. Do not turn the point
  estimate into a concentrated near-expiry option bet.
- CAS: direct historical official-close residuals already include the closing print.
  No extra uplift/reserve added. A 15:10 candle-to-close difference is a descriptive
  closing-print proxy, not an isolated causal CAS effect.
- Core lesson: use the user's timestamped AlphaForge/Upstox dashboard for live context;
  preserve exact-cutoff historical calibration separately instead of relabelling delayed
  or mismatched-time observations as synchronized live data.
- Confirmed approaches: sparse read-only dashboard inspection; independent dated prior-close
  reconciliation; save inputs, audit and discretionary overlay before the outcome.
- Dead ends: Yahoo's one-month chartPreviousClose is the window-start value, not yesterday;
  its public BSE quote lagged about 15 minutes. Broker MCP was unauthenticated; no login,
  logout or recovery was attempted. Direct Moneycontrol URL reopening failed, but the
  earlier retrieved page reference remained readable. No trading controls/orders changed.
- Checkpoint artifacts: docs/market-research/2026-10-07-sensex-input.json,
  docs/market-research/2026-10-07-sensex-audit.json,
  docs/market-research/2026-10-07-sensex-source-snapshot.json,
  docs/market-research/2026-10-07-sensex-forecast.json. Official post-close scoring pending.
- Sources: [AlphaForge dashboard](http://localhost:3000/),
  [Moneycontrol policy liveblog](https://www.moneycontrol.com/news/business/markets/stock-market-live-updates-nifty50-share-price-sensex-share-price-crude-fii-gift-nifty-rupee-latest-updates-07-10-2026-alpha-liveblog-14046173.html),
  [Yahoo historical candles](https://query1.finance.yahoo.com/v8/finance/chart/%5EBSESN?interval=5m&range=1mo&includePrePost=true),
  [NSE CAS](https://www.nseindia.com/static/products-services/closing-auction-session).

## 2026-10-08 — SENSEX afternoon forecast, 14:22 IST cutoff

- Decision use: a closing-price research judgment, not an instruction to trade. Done-test:
  current quote and independent prior close reconciled; one point/range/invalidation;
  dated inputs, audit and overlay saved before the outcome.
- Confirmed: AlphaForge read-only API latest complete minute was 14:21, available 14:22,
  close 71,419.15; retrieved 14:22:16 IST. Market header at 14:21:26 showed 71,450.88.
  BSE official Oct 7 close 72,638.70 agrees with Moneycontrol and dated market reports.
  Day change from the completed anchor is -1,219.55 points (-1.67893%).
- Confirmed: header open 72,668.00/high 72,693.97 agree with Moneycontrol; the warehouse
  first open 72,479.99/high 72,510.33 omit opening extremes despite 307/307 minute rows.
  Cause unproven. Keep both, use corroborated header extremes; no warehouse repair made.
  Updated low through the anchor 71,418.79; full observed range 1,275.18, versus
  last-ten BSE daily-range median 689.385 (ratio 1.8497).
- Confirmed: Yahoo quote 71,522.57 is timestamped 14:07:09 (delayed), not synchronized
  with AlphaForge. Its chartPreviousClose 73,067.80 is stale; not used. Moneycontrol's
  earlier 13:58 quote 71,574.32 is consistent with an earlier point on the declining path.
- Confirmed: 46 exact-cutoff historical anchors Aug 3–Oct 7 paired with independently
  fetched BSE official closes, no missing anchor dates. Three last-warehouse/official-close
  differences retained (Aug24 +1.02, Sep23 -1.49, Oct5 -70.24); BSE targets used.
- Confirmed: 14:22 closing-range audit, lookback 10, nominal 80%, 36 rolling test dates:
  empirical band hit 22/36; terminal five hit 3/5. Point MAE 160.63 index points /
  21.34 bps; average width 389.37; largest miss outside band 370.44 points.
  This is historical research on potentially backfilled candles, not forward validation
  or an 80% probability for this call. Cutoff updated from provisional 14:18 as fresh
  bars arrived; no parameter tuning or claim that spent historical tests are new holdouts.
- Latest-ten Sep23–Oct7 empirical baseline: point 71,453.055135; endpoints
  71,339.824250 / 71,588.463945. Independently recomputed in JavaScript from dated rows.
- Locked forecast: **point 71,400; working official-close band 71,300–71,600**.
  Endpoints rounded outward; point tilt -53.055135 versus the historical baseline.
  Limited confidence. Likely: weak close near the day's lows because the 13:35 bounce
  to 71,733.52 and 14:15 bounce to 71,589.22 failed, followed by another lower low.
- News check: Moneycontrol's dated Oct 8 coverage reports broad weakness, VIX up 8%,
  Brent around USD104 and weakness in oil-sensitive shares. These are attributed report
  snapshots, not synchronized tick-level causal proof. No inferred dealer gamma or OI.
- CAS: official-close residuals already include auction uncertainty; no additional
  reserve/uplift. Latest-ten 15:14-minute-close to official-close proxy: median +20.755,
  median absolute 40.84, min -139.02, max +123.90 points. Not a pure causal CAS estimate.
- Risk / flip: completed 15-minute close above 71,600 invalidates continued weakness.
  Opposite explanation: an extended selloff can finish with sharp short covering;
  continuation can also breach 71,300. Auction imbalance remains unavailable.
- Yesterday scored without rewriting: Oct7 actual 72,638.70; original point 73,000 was
  361.30 too high, while the 72,450–73,350 band hit. The directional recovery call
  was too optimistic; a 900-point band hit is not a precise point success.
- Core lesson: minute-count completeness does not certify opening OHLC; corroborate
  session extremes separately and keep real-time quotes distinct from matched-cutoff history.
- Confirmed approaches: bounded read-only AlphaForge GETs, independent BSE daily targets,
  exact available minute anchors, deterministic audit and independent arithmetic.
- Dead ends: default sandbox socket access required reviewed read-only escalation;
  unavailable BSE circular HTML was not treated as proof of expiry rules; no trading,
  authentication, service restart, feed control or warehouse mutation occurred.
- Checkpoints: docs/market-research/2026-10-08-sensex-{alphaforge,latest,input,audit,derived,forecast}.json,
  2026-10-08-bse-official-history.csv and 2026-10-08-market-header-1421.json.
- Sources: [AlphaForge](http://localhost:3000/),
  [BSE archive](https://www.bseindia.com/indices/IndexArchiveData.html),
  [Moneycontrol quote](https://www.moneycontrol.com/indian-indices/bse-sensex-4.html),
  [Moneycontrol Oct8 coverage](https://www.moneycontrol.com/news/business/markets/stock-market-live-updates-nifty50-share-price-sensex-share-price-crude-fii-gift-nifty-rupee-latest-updates-08-10-2026-alpha-liveblog-14047145.html),
  [NSE CAS](https://www.nseindia.com/static/products-services/closing-auction-session).

## 2026-10-09 — NIFTY closing forecast and completed AlphaForge skill audit

- Frozen NIFTY forecast at10:32:09 IST: point22500,working official-close band22350-22650. Latest AlphaForge/Upstox header22493.80 at10:31; independently matched exact10:28 completed anchor22496.50. Prior official NSE Oct8 close22231.80. No today's outcome known or used.
- Calibration:47 post-Aug3 sessions paired with NSE daily reports; latest10Sep24-Oct8 for current return distribution. Absolute-return band22355.656967-22637.343033, rounded outward to50points. Historical median22431.736088; frozen point tilt+3.50versus spot benchmark/+68.263912versus median.37 rolling forecasts hit26closes; nominal80% setting is not demonstrated future coverage.
- Likely: recovery day consolidating near22500; remaining-session point bias neutral (+6.20versuslatestlivequote). Higher lows and IT-led rebound support structure; Reuters reports elevated oil and hawkish RBI background as constraints. No index-volume/VWAP or inferred dealer-gamma claims.
- Invalidation: first complete15m candle after issuance closingbelow22440 invalidates hold-near22500thesis. Any replacement must be newly timestamped; original remains scored. CAS already included in official-close residuals, no extra uplift.
- Earlier SENSEX Oct7 outcome: original73000 versus72638.70, error+361.30, band72450-73350hit but direction wrong from72863.35livequote. First15m closebelow72780 occurred13:00 at72722.49. Frozen median point error258.906860; discretionarytiltadded102.393140error.15:15proxy72647.28 -> reported/officialclose gap-8.58. Preserved BSE Oct8-download history confirms Oct7officialclose; latest public BSErequest403was not bypassed.
- AlphaForge skill work completed: read-only app export, separate NIFTY/SENSEX/horizon calibration, basis-point scores, exact intraday target validation, no SENSEX implicit100pointwidth, official-close/calendar gates, no zero-volume VWAP, explicit forecast lifecycle. Scripts18tests passed; independentNode273rawanchor/2493arithmeticchecks; installed5filehasheschecked. Subsequent lifecycle prose reviewed by primary; original scripts unchanged.
- Data red flags: SENSEX Oct5warehouse72312.23 differs from BSE72382.47; other2smalldifferences. Running audit calendar falselyflaggedSep14holidaymissing while sourcecorrected. These findings were recorded; app code, warehouse and trading controls unchanged.
- Core lesson: an interval hit is not a direction or point success; original forecasts and first invalidation must remain visible. Confirmed approaches: exact-cutoff appdata, officialtargetreconciliation, independentarithmetic, versionedjudgment. Dead ends: stalecalendar, treating rowcountsaspriceaccuracy, automaticpositiveCASadjustment, and promoting a model on spent historical dates.
- Checkpoints/evidence: C:/Users/haroo/Documents/Codex/2026-10-06/based-on-the-market-behavior-in/work/forecast_2026-10-09 and work/alphaforge_revision. Reports in outputs/nifty_forecast_2026-10-09.md, sensex_postclose_review_2026-10-07.md, alphaforge_prediction_audit_2026-10-07.md. Today's forecast remains pending. No automation or trades created.


## 2026-10-21 — AlphaForge onboarding: result fidelity and live safety

- Deliverable: a checked architecture and six-issue evidence register for future improvements; checkpoint: `docs/ONBOARDING_REVIEW_2026-10-21.md`. The primary retained live-safety analysis; Sol agents traced backtest/optimizer behavior and Luna mapped architecture. Reports were reviewed before merging their findings.
- Confirmed: checkout `main` at `ff9cbe3`; pre-existing learning-log edits and closing-range research files preserved. No application code, strategy logic, schema, trading state, credentials, service startup/rebuild, commit or push changed.
- Confirmed: Docker engine pipe unavailable; local API health connection refused. Exact saved-record/UI incidents remain unverified. No live reset, kill, deployment, authentication or broker request was attempted.
- Critical source finding: `Stop ALL paper trading` is wired through `stopAllDeployments` to `/deployments/stop-all`, which also flattens/disarms live deployments. Verified button, mounted handler, API mapping and backend branch; never invoked. Paper-page location does not establish paper-only scope.
- Confirmed: current account reset code clears persisted halt/latch and resumes the engine. Existing fake-state tests pass; independent execution of all 8 boolean gate combinations allowed entry only when all stops were clear. Isolated pause/resume kept the deployment in paper mode after demotion.
- Confirmed: current validator accepts positive out-of-search-range values with findings and rejects tested infeasible/type/non-finite values; the acknowledgment chain exists in source. No wizard submission occurred.
- Confirmed: saved-run pane/CSV helpers share envelope/identity logic; focused synthetic tests pass. Requested versus resolved sizing and trimmed wizard input remain reproduction targets. Optimizer seed inclusion does not guarantee a final option-P&L floor: Grid and spot shortlist selection impose limits.
- Confirmed: Confluence's indicator toggle OFF retained its declared EMA search dimensions; ON injected extra indicator periods. Advanced bounds changed the effective helper space. Legacy Explosive Reversal emits absolute point exits; its exact NIFTY/SENSEX performance difference was not replayed and no strategy was tuned.
- Evidence: focused pytest groups returned 23, 48, 81 and 7 passes, respectively; exact commands and scope limitations are in the checkpoint. Additional pure/AST checks did not import the application runtime or contact data services. This is not a full-suite or live-safety certification.
- Core lesson: trace the writer, effective data envelope and action scope behind each screen label before trusting a result or clicking a safety control.
- Confirmed approaches that worked: bounded offline behavioral checks; independent entry-gate truth table; primary review of delegated traces; preserving requested versus resolved execution distinctions; checkpointing unresolved reproduction work.
- Dead ends to avoid: treating historical fixes as current reproduction, assuming the launcher always rebuilds both images, assuming paper controls cannot affect live positions, or blaming a button for weaker optimization before comparing identical effective configs and ranking stages.
- Next-session boundary: follow the owner's next instruction; reproduce first on recorded/isolated inputs. Show a proposed diff and wait for approval before any kill-switch, latch or deploy-validation change. Closing-range forecasting remains out of scope.


## 2026-10-23 — audit fixes, local validation checkpoint

- User authorized fixes with cumulative saves. Active checkpoint: `docs/AUDIT_FIX_CHECKPOINT_2026-10-23.md`; per-agent evidence: `docs/audit-fixes/`. Existing source/data edits preserved. No broker orders, auth, live deployment, service restart or database write.
- Core lesson: an order approval must bind the resolved execution fields and the normalized confirmation, not merely the form inputs. A source fix is not a running fix: the container still needs a separately safe rollout.
- Confirmed approach: isolate broker I/O behind forbidden-call stubs; reproduce unsupported-ticket routing first, then assert rejection before any broker method. Compare actual approved symbol/quantity/price with the fresh executor build.
- Confirmed approach: fetch full saved-run detail, resolve effective (not requested) execution policy, suppress stale async results, and verify against real recorded configurations. Four audit samples now preserve their effective cost/filter/lot/window fields in the new helper.
- Confirmed approach: retain explicit numeric saved STT rates; automatic defaults select the rate using the sale date in IST. Boundary and caller tests passed without rewriting saved results.
- Dead ends avoided: raising manual execution limits to match a misleading preview; replacing one tax constant for mixed-date history; inferring effective optimizer bounds from incomplete frontend metadata; treating interrupted agents or passing checkout tests as proof about the running app.
- Evidence so far: 401 targeted isolated tests passed; production frontend build under CI=true passed. Protected paper-stop proposal has two isolated checks and remains unapplied pending approval; running kill-switch diff saved for review. Final UI and rollout status belongs to the master checkpoint.
- Final local checkpoint: 406 selected pytest cases passed after adding malformed-approval coverage; 3 actual React confirmation cases passed with arming/redemption forbidden. Root accepted the reviewed agent changes, including the conservative O1 revision. HANDOFF, AGENT_TODO and CHANGELOG point to the saved scope and remaining work. No connected-stack rollout, commit or push.
- Review limit retained: preserving a saved run's form/payload is necessary but does not certify historical-vs-forward execution parity. Strategy exit-hint precedence, partial fills, exchange-fee updates and the unreplicated owner incidents remain explicitly open; they are not hidden by passing local tests.

## 2026-10-24 — approved audit rollout and paper-stop reporting review

- Operator approved both shown safety diffs and rebuilding, confirming no broker positions/working orders. Root retained rollout ownership; the independent agent reviewed paper-only isolation. Mode, guard, deployment and order-intent checks were repeated immediately before restart and saved under `docs/audit-fixes/rollout-*.json`.
- Review found a real reporting defect in the first paper-only proposal: the square-off helper returns error summaries, so counting all summaries falsely reports failed closes as completed. Four isolated cases reproduced the error. A supplemental diff was shown, explicitly approved and applied; completed/failed/skipped outcomes are now separate and incomplete closes warn in the UI.
- Confirmed: final selected integration run passed 443 cases. Both Docker images built; backend/frontend restarted with MongoDB untouched. Running backend hashes and served frontend source maps matched the reviewed files. Health and page GETs passed. No paper-stop, order, kill-switch, live-enable or authentication action was invoked as a test.
- Confirmed post-restart: mode LIVE_OFFLINE; no guarded positions, live deployments, open live journal rows or unsubmitted intents. Nine paper deployments remain active and existing order-intent count remains 21. Flattrade session reports expired; no agent renewal attempted. This is app-state evidence, not independent broker-book certification.
- Core lesson: count completed outcomes, not returned rows. A safety action needs truthful partial-failure reporting as well as correctly isolated side effects.
- Confirmed approaches: independent review before rollout, fake-I/O failure/race cases, operator-confirmed flat exposure plus immediate app checks, and source hashes/source maps to prove which code is running. Retain old image IDs for recovery.
- Dead ends avoided: treating a healthy HTTP response as code freshness; treating paper-stop success toasts as proof every close completed; repeating authentication to diagnose an expired daily session. A UI test fixture needed parentheses around an object-return arrow function, and the read-only rules check needed the source-defined route rather than an inferred URL.
- Scope retained: unresolved original reports, partial-fill accounting, broader exchange-fee schedules and live market-session validation remain open. No commit or push was performed.


## 2026-10-24 — evidence surfaces, final build and Chrome review

- Core lesson: submitted instruction, approval, order fill, journal estimate and exit protection are different evidence. Unknown must remain visible; a missing fill ledger cannot be repaired by presenting ordered quantity as filled.
- Confirmed approach: isolate a read-only receipt projection, whitelist public fields, independently derive the partial-fill arithmetic, and reject contradictory/malformed evidence. Forty-five focused Python checks, 25 React checks and nine Node comparison fixtures pass; details are in `docs/PROPOSAL_IMPLEMENTATION_2026-10-24.md`.
- Confirmed approach: inspect the actual broker namespace. Chrome caught a false receipt warning because the journal display symbol is Upstox-formatted; `noren_tsym` is the correct comparison to the stored Noren instruction. Fixed, regression-tested, rebuilt and rechecked before reporting completion.
- Confirmed approach: shared captured-source hashes identify dirty builds better than a Git SHA. Both images and the inspected checkout scope match; runtime mounts/dependencies/continuous checkout freshness remain outside that claim. JSON build metadata is compiled into the JS bundle and is absent as a standalone source-map entry; verify the literal plus source-map code parity.
- Confirmed approach: full saved-run/job reads reveal mismatched data intervals, entry windows, costs and exits. The sampled Confluence comparison demonstrates settings mismatch, not an optimizer regression. Dates alone never prove identical candle data.
- Dead ends: using the display symbol as broker identity; assuming submitted means filled; labeling an in-memory approval queue as durable history; interpreting npm.cmd regex pipes through Windows shell; querying deployment status RUNNING when stored active status is ACTIVE. Use node.exe argument arrays and read the actual stored enums.
- Checkpoints preserved agent work when usage limits interrupted P1/P2. Root reviewed and integrated their files, completed critical P3 and verified final UI/source parity. No live actions, protected-control edits, historical rewrites, schema migrations, commits or pushes. Durable fill/approval/exit reconciliation and original unresolved reports stay open.


## 2026-10-24 — resumed broker snapshot receipt comparison

- Core lesson: use existing timestamped broker reads before adding another poller or persisted schema. Exact order identity plus fresh read evidence can support a comparison, but cannot prove a historical exit or current exposure.
- Confirmed approach: pure receipt helper over the cockpit's existing order book/error/lastSuccess; refuse stale, missing, duplicate, cross-contract and contradictory rows. Missing day-book entries stay unknown. Local UI timer expires evidence without network calls.
- Primary review caught outdated negative test labels (vacuous assertions) and pinned parent updates between local clock ticks: evaluate Date.now() at render time. Final combined checks: 29 React and 17 Node fixtures pass. Backend/protected code remains identical. Both images rebuilt; source parity and Chrome checks recorded in rollout-receipt-book.json.
- Browser check observed a real old-FE/new-BE mismatch that cleared after reload. The broker was connected on this continuation; the inspected historical order was absent from its returned book and correctly labeled not in book. Earlier expired-session observations are historical, not current facts.
- Dead ends: reusing a disappeared browser tab handle after a long interruption; treating a missing historical order as zero fills; treating cached timer time as current when a new parent snapshot arrives; adding fresh polling for data already owned by the provider.
- Durable receipt storage still needs schema approval. Concrete additive proposal saved; no collection/index/data schema was changed.

## 2026-10-25 — Approved durable receipt storage

Core lesson: persistence is evidence of an observation, not proof that trading history is complete. Keep cumulative fills, execution chronology, approval identity and journal P&L as separate claims.

Confirmed approaches: allowlist and revalidate before insert and read; deterministic event IDs exclude capture time so repeated snapshots preserve the first capture; exact order identity and explicit exit tags prevent same-symbol/re-entry guesses. Bound deferred DB capture so a failure cannot wait in the executor's protection path. Fake-store restart, failure, conflicting fill and exact route-hook tests plus AST comparison verify behavior without broker orders. Selected checks: 320 Python, 36 React, 17 Node.

Dead ends: an explicit exit tag alone did not catch a fill quantity larger than the entry; add independent quantity boundaries. Unchecked set membership on a malformed structured status raised TypeError; require strings and drop unknown/raw text. Stale manual-order tests mocked the former route entry point and reached a real DB lookup; update the actual helper mock and install fail-fast DB/default-placement guards. The first broad test run failed; final checks pass. Do not repeat runtime verification against a stopped Docker daemon or call historical image/session evidence current. Do not claim best-effort queued captures survive an abrupt crash before acknowledgment.

Remaining: running collection/index/API/Chrome checks when Docker is available; full exit-fill accounting and original unreproduced incidents. No live orders, authentication or protected-control changes were used for this work.

Final offline artifact check: local frontend production build exited 0; the compiled bundle contains the current source fingerprint (`docs/proposal-progress/durable-local-build-verification.json`). Docker rollout remains pending.

## 2026-10-25 — Durable receipt rollout resumed

Core lesson: distinguish acknowledged storage behavior (isolated tests), deployed schema/API (running checks), and real fill capture (not exercised). An empty evidence ledger is an honest expected result when no qualifying new observations occur; do not manufacture records to make a rollout look verified.

Confirmed approach: renewed operator flat-account confirmation plus fresh app-state checks; build both images with the same source fingerprint; recreate backend/frontend only; compare Mongo container/start identity and actual backend files; verify the unique index, read-only receipt API and the existing user browser tab. Both connection badges remain connected. Receipt historical sample stays unknown rather than inferring zero fills.

Dead end avoided: the former Chrome tab was no longer present. Inventory showed the user now using Edge; use that existing tab and document the actual browser. A large inline PowerShell documentation command was rejected by command policy; separate bounded read checks from file edits, using apply_patch for Markdown, completed the same work. No need to alter authentication, enable execution, place orders or recreate missing historical evidence. Exact rollout evidence: `docs/proposal-progress/durable-rollout-verification.json`.

## 2026-10-25 — Quick Trade audit; conditional extension stopped

Core lesson: a recovered position is not a recovered protection contract. The actual recovery method replaced a locked 105 stop with 50 at premium 100 and removed the 120 target; the original state would exit, the recovered state did not. Preserve fill basis, original exits and ratchet durably before promising unattended recovery.

Confirmed approaches: bounded read-only agents wrote field/broker/failure checkpoints; primary reviewed source and independently ran actual manual executor, router arm closure, guard tick path and exit builder behind MockNoren with task network blocked. Separate simulation, public metadata, source inspection and live acceptance evidence. New characterization tests pass while reproducing existing defects. Report: `docs/quick-trade-audit/REPORT.md`.

Dead ends: blocking sockets before creating the Windows asyncio loop also blocks its internal wakeup socketpair; initialize the loop first, then prohibit task connections. MockNoren emits order events without updating order books; inject the independent book observation explicitly, snapshot submissions before mutable cleanup. A plain React command lacked the documented alias mapping; use the recorded moduleNameMapper. Never claim mocked LIVE_TEST is the application's paper mode: PAPER correctly blocks this executor and no paper Quick Trade adapter exists.

Checkpoint: Part B stopped under the user's explicit Sev-1 clause. No application code or live trading state changed. Audit-only tests/logs added; 320 selected backend checks, 6 React checks, 9 manual characterizations and 4 recovery/outage characterizations passed in their recorded runs. Broker account acceptance and actual crash recovery remain not verified. Do not restart or re-authenticate the running trading system merely to continue this audit.

## 2026-10-26 — Consumer complaint research and drafting (outside product work)

Core lesson: distinguish a company's grievance escalation, NCH pre-litigation grievance registration, and a Consumer Commission case. Copying an authority on email is not evidence that a case was filed.

Confirmed approaches: match identifiers against supplied screenshots; distinguish the user's chronology from screenshot evidence; verify contacts on official company terms, the developer's app listing, and government contact pages. Sources: https://www.meesho.com/legal/terms-conditions ; https://play.google.com/store/apps/details?id=com.meesho.supply ; https://consumerhelpline.gov.in/public/contact ; https://consumeraffairs.gov.in/pages/nch ; https://consumeraffairs.gov.in/pages/consumer-protection-unit .

Workflow/checkpoint prompts: (a) Extract only visible facts and separately attribute the user's account; done when identifiers match. (b) Verify each proposed recipient and escalation route on an official source; done when each has a source. (c) Review the draft for unsupported allegations, invented amounts, and false claims of legal filing; done when each is removed or correctly attributed. Primary review completed; email remains a draft and no complaint was submitted. No personal order identifiers stored here.

Dead ends to avoid: third-party contact directories with misspelled domains, unsupported executive addresses, presenting requested response deadlines as statutory deadlines, and equating closed support tickets with completed service. The Exa connector required an objective argument in addition to the query; the local skill's minimal example omitted it.

## 2026-10-27 — NIFTY morning closing forecast (outcome pending)

Checkpoint: `docs/market-research/2026-10-27-nifty-forecast.md`; raw snapshot, derived rows, reproducible script and dated official NSE files saved alongside it. Read-only broker/browser work; no trades or trading-state changes.

Confirmed baseline: AlphaForge 22,760.50 at observation 10:42:56 IST; Emerge 22,764.30 at 10:42:41 (asynchronous). Exact completed 10:39 minute = 22,761.60 Upstox versus 22,760.50 Flattrade. Previous official NSE close on 26 October 22,753.20; today open/high/low = 22,708.80 / 22,804.50 / 22,653.20. All 16 completed October sessions matched the official calendar and dated closing targets.

Locked judgment around 10:43 IST: point 22,750, official-close band 22,600–22,950. Neutral/slight fade of 10.50 points from decision quote. Model `judgment-v1-20261027`, evidence tier judgment-only with historical cross-check, no nominal coverage or forward-validation claim. Ten-session calibration (12–26 October), exact 10:40 cutoff: return-median benchmark 22,737.684622; empirical endpoints 22,608.804056–22,931.350005; discretionary point tilt +12.315378. Mixed expiry/non-expiry sample; original delivery latency unverified. CAS already included, no extra uplift.

Flip/invalidation: recovered 22,685 support holds. First post-issuance completed 15-minute candle below 22,685 invalidates recovery-holding thesis; above 22,850 invalidates capped-upside premise. Opposing bullish continuation remains plausible. Actual close, point error, band result and first invalidation remain pending. App flagged an unguarded broker position; user alerted, separate broker protection unverified. This risk does not justify altering the forecast or placing an order.

Core lesson: a chart recovery and positive breadth can coexist with an essentially flat closing estimate; do not force directional confidence when ten comparable time-to-close moves split evenly. Confirmed approaches: exact completed-bar anchors; dated official closes and holiday reconciliation; timestamped Reuters news; independent arithmetic review; retain no-change benchmark and score original call. The review's stronger evidence-tier suggestion was rejected because arithmetic checks are not a past-only evaluation.

Dead ends: Python urllib public downloads timed out here; bounded PowerShell Invoke-WebRequest retrieved the same public NSE CSVs. The snapshot exporter requires an existing output directory. Avoid max-pain pinning claims, zero-volume VWAP, double-counted auction uplift, and treating a forecast as protection for a live option position.

## 2026-10-27 — NIFTY option-chain/noon forecast update (outcome pending)

Locked around 12:09 IST: point 22,775, official-close working band 22,675–22,975; latest observation 12:08:48 spot 22,760.85, expected move +14.15 points. Model `judgment-v2-20261027-noon`, judgment-only with historical cross-check; no coverage claim. Raw inputs and review: `docs/market-research/2026-10-27-nifty-noon-forecast.md` and adjacent noon JSON files. Original morning call preserved; no original invalidation in complete 15-minute bars through 12:00. Both outcomes remain pending.

Confirmed: seven-strike partial PCR 1.1639501888, partial max pain 22,750, ATM straddle 98.00. Calls concentrate at 22,800 and puts at 22,700 within the observed band. Completed chart data shows rising pullback lows but capped highs. Exact 12:05-cutoff historical return baseline 22,810.253338 and empirical endpoints 22,699.541805–22,952.873523 from ten sessions dated 12–26 October. Discretionary point tilt -35.253338. CAS already included, no extra uplift. New invalidation: completed 15-minute close below 22,720 or above 22,805 after issuance.

Core lesson: label PCR/max pain by their strike universe and freshness; a dashboard's market-wide-looking label may represent only seven strikes. Confirmed approach: independently recompute intrinsic payouts and PCR; inspect actual per-leg timestamps; verify original forecast invalidation; retain spot-as-close and historical benchmarks. Read-only reviewer approved arithmetic and rejected strong pinning/directional claims; primary incorporated those limits.

Dead ends: Flattrade option-chain metadata returned blank OI/prices; individual quotes corroborated prices but not OI. Enlarging the local universe yielded stale/missing outer strikes, so no full-chain claim. Emerge browser was logged out while API quotes worked; no reauthentication attempted. Optional matplotlib unavailable; no package installation needed for the requested analysis. No broker, subscription or trading-state mutation.


## 2026-11-03 — Chart trading phase 1

Core lesson: a drag is a proposal, not broker acceptance. Keep amendments on the existing durable order, confirm before sending, and reconcile ambiguous results without retransmission.

Confirmed approaches: shared ConditionalEngine/PaperGateway; strict instrument/mode identity; mocked live adapter checks; Chrome on isolated synthetic port 8002. Focused checks: 41 Python and 23 React tests; production build; paper fill/P&L, confirmed stop drag, limit cancellation and blotter agreement. Backend sub-step commit 9894d7d; root PROGRESS.md is the upgrade checkpoint.

Dead ends: a continuously advancing fake clock can make snapshot timestamps slightly later than the cycle timestamp, falsely triggering stale-feed handling. Advance virtual time between cycles. Use bytes when applying a selected git diff hunk on Windows; text-mode stdin changes line endings. Do not copy BUY entry fields into a SELL close confirmation. No real broker actions or production restart.

## 2026-11-04 — Multi-chart transport and maximize

Core lesson: a shared stream needs per-channel recovery, not just failure isolation.
Confirmed approaches: bounded multiplexing preserves extrema and releases leases;
failed channels close then retry with capped backoff and recovery resync. Root's
33 backend checks passed. Chrome verified all 17 layouts and restart persistence;
29 focused React checks covered context, storage, streams and cursor clearing.
Keep only selected-layout tiles mounted: offscreen placeholder unmounting caused
scroll-height jumps. Keep the whole workspace, including order confirmations, in
fullscreen; retain a window-maximize fallback when the browser refuses the API.
Dead ends: relying on EventSource reconnect for one failed producer; leaving
individual-canvas fullscreen able to hide the shared confirmation panel; starting
the fixture while CRA is rebuilding/removing its index.html.

## 2026-11-04 — Watchlist persistence acceptance

Core lesson: an in-memory UI fixture cannot prove persistence across restarts.
Confirmed approach: real watchlist store/router against an explicitly allowlisted
isolated Mongo database, synthetic quote manager, and process stop/start. Chrome
edits retained the same response digest afterward; selected 41 Python/20 React
checks and CI build passed. Revision CAS and server-confirmed UI prevent lost
edits; bounded batch leases preserve execution subscriptions and avoid storing
browsed price tape. Recheck unavailable as well as valid instruments for recovery.
Dead ends: blank-label frontend/backend mismatch; copying all tick maps per row;
relying on transport reconnect while a subset remains unavailable; starting the
fixture before CRA finishes recreating index.html. Keep source checkpoints when
an agent hits its limit, then recover files instead of restarting implementation.

### 2026-11-04 — Integrate the tested commit, not the dirty workspace

Confirmed approach: detached-worktree verification of eda1107 passed 41 backend
and 20 frontend checks plus a CI build before local main was fast-forwarded.
Lesson: verification in the working checkout alone can hide missing committed
dependencies. Preserve unrelated edits and move main only after testing the exact
commit. Avoid blanket staging or deploying unfinished option-chain source.

### 2026-11-05 — Option-chain data meaning and acceptance

Confirmed approach: read-only broker responses plus isolated streamed fixtures
verified schema and UI separately; fresh envelope timestamps never certify absent
fields. Preserve per-field REST/stream provenance and unknown IV/OI semantics.
Lesson: open at ATM once per context; live updates must preserve manual scrolling.
Avoid inferring exchange freshness from REST retrieval time or repeatedly resetting
scroll on every tick. Production execution remained untouched.

### 2026-11-05 — Chart research: separate timing, scoring and execution

Lesson: a candle can have ended on the clock while the cached snapshot still
contains its forming price. Require the request-start watermark and an exact
instrument/target match before scoring a locked forecast. Confirmed approach:
a clean build, a virtual market with isolated Mongo, then a live read-only sample
separated UI behavior from real market-data evidence. A fresh connection
reproduced the original forecast and errors; closing the UI did not prevent
settlement. Dead ends: inferring accuracy from one outcome, treating a healthy
app guard as proof the broker account is flat, or treating integrated source as
a running release. See docs/chart-terminal/analysis-acceptance.md.

### 2026-11-05 — Test chart streams with the live cockpit open

A REST endpoint can be healthy while Chrome starves it of connections. The
live cockpit and chart page together filled the API origin's HTTP/1.1 pool.
Releasing one stream immediately let the same expiry request through. Confirmed
approach: put only the chart SSE endpoints behind the existing frontend nginx,
then test both pages concurrently. Dead end: treating an isolated single-tab
pass or a fast direct API request as proof of production browser behavior.
See docs/chart-terminal/rollout-acceptance.md for the two-tab and restart checks.


## Chart display completion checkpoint - 2026-11-18

- Core lesson: diagnose missing regions by checking both computed prices and rendered geometry. A valid range with equal start/end collapsed to one pixel.
- Confirmed approach: replay identical real candles before/after, verify each symbol/timeframe/theme, then test a changed range response. Preserve confirmed swing prices and use a viewport-wide presentation layer.
- Dead end: exact pixel assertions can drift when repeated canvas reads switch Chrome from GPU to CPU. The control experiment reproduced drift without any theme change. Test-only willReadFrequently made the raster comparison deterministic.
- B1-B5 are deployed and verified in the existing Chrome tab. The user had already started Docker; only frontend was recreated. Order-placement and backtest/optimizer code were excluded.

## Chart frontend rollout lesson - 2026-11-18

- Core lesson: a display-only release can preserve the running exit guard by rebuilding the exact shipped source plus the scoped frontend changes and recreating only frontend with --no-deps.
- Confirmed approach: verify the served bundle fingerprint and compare backend, watchdog and database container IDs AND start times before/after. Keep an explicit rollback image. The badge truthfully reports the resulting FE/BE source mismatch.
- Dead ends to avoid: rebuilding the unrelated dirty checkout, restarting the backend just to clear the build badge, or treating saved fullscreen drawer visibility as a promise that browsers restore native full screen after reload. Re-enter full screen to check that preference.

## Individual chart expansion lesson - 2026-11-19

- Core lesson: a fullscreen target must include all dependent dialogs. Putting only ChartTile in the browser top layer hides its sibling trading confirmation. Keep a viewport-sized tile inside the terminal, below the shared modal.
- Confirmed approach: preserve mounted canvas nodes; check both tile geometry and canvas backing size after ResizeObserver/paint settle; verify Restore and Escape against the original layout/settings, and show a mocked confirmation without submitting it.
- Dead ends: accepting host-element size alone (an immediate screenshot can still show the previous canvas size), assuming automated Chrome granted native fullscreen, and using a stale preserved release context. Verify the latest shipped fingerprint before assembling the frontend-only image.

## Repository publication lesson - 2026-11-19

- Core lesson: committing the whole project includes earlier independent work;
  source publication and running deployment are separate claims.
- Confirmed approach: scan current files and outgoing history for secrets, compare
  candidates against local credential values without printing them, run selected
  offline checks, and publish explicit failures alongside passed checks.
- Dead ends: treating webpack aliases as Jest aliases, assuming backend/app is
  importable without PYTHONPATH, and publishing a stale generated build manifest
  as current provenance. Use an unknown starter and generate real build metadata.
