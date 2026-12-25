# ASTRA adaptive inputs and next-session validation

**Installed locally on 26 December 2026.** The paired workspace on port 3000 and the API on 8001 run `30c26452`, including the market-input changes from `01f6bcd5`. Follow the [Flow shadow checklist](../astra/flow-shadow-20261226.md) during the same validation. The master produces observations only. There is no new order path. [Prior input audit](astra-master-inputs.md) and [original session evidence](phase-2-close.md) remain historical checkpoints.

## Monday 28 December · Release checks

Keep the existing read-only observation schedule. The weekend probe returned PENDING for both indices, all six strategies selected. Monday's login, dated masters, subscriptions and on-time receipts are still unverified.

1. **Pre-open.** Confirm authorization before 08:45 IST. Review the dated S2 manifests, front futures and S6 constituents. During regular sessions the existing feed supervisor may start the stream and roller from 09:13 if authorized. Manual suppression still applies. On 24 December the observed connection started at 09:15:15.737. Both first minutes were partial. Check the first full 09:15 bar by 09:16:10, then the first five-minute window. A chart recovered later cannot prove on-time data.
2. **During trading.** Check REST and passive WebSocket observations individually. The listener arms before rollover. Only the post-close plan can admit data. The checkpoint's `explicit_flat_future` counts recorded unchanged zero-volume futures bars separately from traded bars. A local decision also requires price continuity with the preceding close, no conflicts and trades in the current five-minute interval. Strict gates remain unchanged. Inspect S5's first reference and any recoveries independently of chart availability.
3. **S2.** If a timely complete primary ranking is absent and the exact listing exceeds the 500-contract full-quote limit, one low-priority [dated option chain](https://upstox.com/developer/api-documentation/get-pc-option-chain/) can provide the entire ranking. Reject a late or incomplete response. No merged snapshots, assumed OI, or extra retries. Check real coverage near 11:00, including the 21-bar volume requirement and fresh OI comparisons.
4. **Expiry.** Read the actual 14:00 decision first. An invalid spot prefix on 24 December blocked both strict SENSEX expiry openings. The local S4 range rule rejected its setup. The next 49 local S4 checks were unarmed, not separate outages. Later independent gaps still count. On a non-expiry, mark these paths ineligible. Preserve the distinct S3 controlled pullback study.

Release proof lives under `%LOCALAPPDATA%/AlphaForge/releases/20261226-astra-inputs`. The new receipt path replayed the dated futures below with simulated clocks in disposable Mongo (`historical.log`). SENSEX blocked 12:15, 12:20, 12:25 and 12:30 IST intervals by start. All 136 complete OHLCV comparisons agreed. The large-chain test used a synthetic 536-leg listing. The historical S5 IDs and hashes of 12 observation, bid and manifest records matched across deployment. No live timing inference. [Flow v2 and Order Flow evaluation](../astra/flow-integration-20261226.md).

## What the 10 of 344 measured

From 09:15 through 14:58 IST on 24 December, the old shared input recorder had 235 of 344 expected minute slots, leaving 109 absent. Only 10 contained a usable SENSEX future. A valid derivative minute had to match the dated contract, have positive traded volume and reach the collector within 10 seconds after the close of the bar. A complete chart later in the day cannot establish those arrival times. The original detailed cache expired. There is no exact attribution of every rejected minute to its cause.

The recheck used the same dated future against [Upstox one-minute and five-minute intraday data](https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data/). Each series had 68 complete five-minute intervals and four remaining minutes. Every full interval reconciled on open, high, low, close and volume. The replay simulated arrival times only. It did not rewrite any recorded decision.

| Front future | One-minute rows with volume | Explicit unchanged zero-volume rows | Intervals with trades in all five minutes | Intervals passing the new futures test |
| --- | ---: | ---: | ---: | ---: |
| SENSEX · BSE_FO 1145756 · 31 Dec | 193 / 344 | 151 | 7 / 68 | 64 / 68 |
| NIFTY · NSE_FO 58875 · 29 Dec | 344 / 344 | 0 | 68 / 68 | 68 / 68 |

The SENSEX intervals starting at 12:15, 12:20, 12:25 and 12:30 had no trades. The next active interval passed again. The denominator of 68 includes times outside some strategy windows. This table measures data quality only.

## What changed

- `6bdf2c1` adds [dated futures checks](../../backend/app/option_engine/future_windows.py). The local observer can use completed I1 WebSocket bars alongside original receipts. At five-minute boundaries a missing primary window can trigger one budgeted request per future for all five one-minute rows. The response must arrive by the five-minute close plus ten seconds. An explicit flat zero-volume row matching the prior close carries no VWAP weight. An absent, changing, conflicting, late or unverified row fails the check. A wholly quiet current interval blocks the futures test. Strict one-minute cutoffs remain unchanged.
- `85f10ae` gives [S2 ranking](../../backend/app/option_engine/snapshot_rank.py) a separate [Upstox full-quote](https://upstox.com/developer/api-documentation/get-full-market-quote/) path when the chain is incomplete. The local study admits one full, timely, exact listing before the decision. The API covers up to 500 contracts per request. No joining fragments across clocks. A missing OI value stays unknown. Explicit zero counts for coverage only.
- `44a627b` adds [master selection](../../backend/app/option_engine/master_router.py). Both expected journals must settle. Contradictory CE and PE observations veto a direction. A missing dependency disqualifies the affected candidate. The router selects at most one eligible signal ID per index and minute. A complete, timely 15-minute spot window can prioritize trend-aligned candidates that already agree. Without that context the existing priority applies. There is no online profit optimization, creation of extra confirmations or modification of strategy thresholds. Watch setups remain separate.
- `78e6468` adds the [read-only checkpoint](../../backend/scripts/astra_master_check.py). The rollout preserved existing settings and enabled `ALPHAFORGE_ASTRA_ADAPTIVE_INPUTS=1`. Backfilled history stays distinguishable from a real-time receipt. No backdated alert.

## Input readiness for Monday 28 December

The listings below come from the 24 December masters. Monday's own pre-open master, timing, continuity and permissions remain mandatory. The [Upstox V3 feed](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/) includes OI and Greeks with a feed time. It does not document an independent update time for each field. Strict OI and delta evidence remains unavailable without an independent producer. The local studies timestamp repeated observations on an uninterrupted connection and enforce freshness. They cannot upgrade a field to strict evidence.

| Strategy | Available route and remaining test |
| --- | --- |
| S1 · Straddle VWAP | Spot, dated future, paired options and fresh observed delta. Check both candidate strikes from 09:30. Reject a missing leg or stale delta. |
| S2 · AVWAP and falling OI | Test the prior cycle, traded volumes, complete ranking and the 15-minute OI comparison. Check inputs from 09:45 and the 21-bar volume test from 11:00. |
| S3 · Expiry structure | On an eligible expiry, verify continuous spot bars, the 13:55 VIX observation, the opening range, and fresh two-sided expiry books and option bars from 14:00. |
| S4 · Theta trap | Verify expiry eligibility first, then the selected pair, ATM quotes, Greek inputs, timely OI and the range veto. A rule rejection is a valid outcome. |
| S5 · Premium breakout | Confirm the 09:19 option references after 09:20, exact closes and subsequent bids. Review shared request usage, cooldowns and gaps. A published observation does not prove a fill. |
| S6 · Heavyweight divergence | Both indices passed a preliminary check of five constituent ISINs, cross-listings and corporate actions. Recheck membership, actions and traded minutes at pre-open and during trading. This fixed daily basket uses constituent lists from the index providers plus Upstox. The strict current weighted basket still requires separate evidence. |

The next listed option expiries were 29 December for NIFTY and 31 December for SENSEX. If Monday's masters confirm these dates, S3 and S4 must report **not eligible**. Only a live expiry can validate their complete trading paths. No strategy was removed solely on a capture failure.

### Checks before the open

1. A real after-close request and the 24 December ranking parser reproduced 370 NIFTY chain legs for 376 terms. A single full quote returned 376 valid OI values including 14 explicit zeros. The SENSEX chain itself matched all 536 listed legs including 295 zeros. This exceeds the single full quote size. See the 26 December dated-chain fallback above. S2 must abstain if it cannot form a valid complete rank. The test used an artificial decision boundary and does not certify Monday's latency.
2. The historical range call omitted the current day. [Historical data](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) supplied 23 December and intraday supplied 24 December. The last session's close and dated listing selected ten NIFTY contracts. Each day contributed 390 minutes per contract. All 7,800 rows passed and all 2,340 overlapping warehouse rows agreed. Prior expiry 22 December was checked against dated contracts and chain history.
3. Staged only the NIFTY S2 section and its digested history in the existing read-only input mount, `/opt/astra-inputs/manifests/NIFTY-2026-12-28{.history,}.json`. The installed reader accepted both sessions and rejected a damaged digest. No future database receipt was inserted. The daily S6 section stays automatic. SENSEX starts its new cycle on Monday under the present listings, with no earlier day to preload. If the terms change, review the dated file before pre-open ends. A rejected file can block automatic acquisition of its section.

## Checkpoints and handoff

- The operator needs a valid Upstox login before daily preparation starts at 08:45 IST. The 24 December login expires at 03:30 IST on 25 December. Keep the PC, Docker, AlphaForge and Codex running. The [exchange calendar](https://archives.nseindia.com/content/circulars/CMTR71775.pdf) lists 25 December as a holiday.
- A device-only heartbeat is scheduled for 16 checks on Monday, from 08:23 to 15:52 IST, at minute 23 and 52 of each hour. The observer itself runs continuously during its session. Each check runs [check-astra.ps1](check-astra.ps1) with `-Session 2026-12-28`. It saves time-stamped JSON in `%LOCALAPPDATA%/AlphaForge/astra-checkpoints/2026-12-28`. The earlier PENDING sample is a dry run. Recheck after 15:45 before the transient support cache expires.
- Compare per-source counts and missing prefixes, field continuity, eligible versus ineligible windows, observed Watch and signal IDs, conflicts, bid evidence and unresolved inputs. Split strict and local results for each index. Report unobserved periods as unknown. Preserve the original 24 December records for comparison.
- The isolated regressions passed 1,317 backend tests, 589 React tests and 65 Node checks. The observation matrix exercises CE, PE and rejection for all six strategies on both indices. Saved events were pending one millisecond before the final observer, resolved to their original S5 IDs on receipt, then expired. The installed browser checks replayed saved data with a controlled chain and intercepted writes. Both charts, Why, filters, layout changes, Trade visibility and alert defaults passed. No trading action was tested or issued.
- Release evidence is under `%LOCALAPPDATA%/AlphaForge/releases/20261224-astra-adaptive`. See `ohlcv-check.json`, `rank-rehearsal.json`, `precheck*.json`, `nifty-prior.json`, `router-check.json`, `before.json`, `after.json`, `adaptive-*.log` and `output/playwright`. Initial preflight gaps are superseded by the ranking rehearsal and validated dated history. The paired rollback images for `744e301` remain available. Both deployment previews covered backend and frontend only. Journal, bid and manifest hashes and companion identities were unchanged across rollout.

**Acceptance remains open.** Require live, timely observations for each eligible strategy. Offline coverage cannot establish executable option prices, net returns or predictive edge.
