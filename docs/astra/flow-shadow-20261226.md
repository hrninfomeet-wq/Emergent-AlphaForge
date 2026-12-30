# ASTRA Flow shadow · 26 December 2026

The shadow observer measures the contract ASTRA actually selected. It cannot issue, suppress or delay a call through a decision dependency. Its outputs are separate from strategy inputs, chart markers, alerts, regime settings and execution. The [evidence review](flow-integration-20261226.md) explains why standalone studies remain manual research tools.

## Frozen definitions for Monday

- The only triggers are ASTRA producer receipts for setup (including the S5 reference), armed, WATCH, EARLY, S3 shadow and strategy signal events. A setup is a coverage test, not a trade. An individual strategy event may be disabled for routing or lose a master decision. Count the master and chart separately. Invalidations and repeated paint samples do not start another study.
- Match the exact instrument token, dated contract, session, index, strike and side to the session master already known at the decision. Check the opposite leg and both lots. No ATM reselection. The cutoff is the original decision millisecond. A later feature computation never extends that cutoff.
- **Premium response.** Require three matching chain snapshots received by decision time, captured 30–90 seconds apart. The last capture must be at most 90 seconds old. Record premium change between the last two snapshots, its basis points and the change implied by the *prior signed delta* times the spot change. This fixes the baseline before the move. Store the difference and whether gain exceeded both the implied change and 1% of prior premium. These are snapshot estimates. They are neither executable quotes nor strict field clocks. No OI vote, strategy rank or independent veto.
- **Order book.** Reuse only the current WebSocket stream. A bounded process-local buffer retains at most 75 seconds and 131,072 compact samples indexed by instrument (previously 16,384 full tick references), without extra broker subscriptions or raw tick archives. Require a continuous 30-second window for the index and both legs on one connection with receipt times through the decision, at least 12 valid frames per series, gaps at most 5 seconds, end age at most 2.5 seconds and final cross-series skew at most 1.5 seconds. Record spread and one-lot bid and ask availability, bid persistence at 0/2/4 seconds against the 20-second prior ask, opposite offer versus prior bid, both 10-second queue imbalances and median weighted depth when five or more depth samples exist. Changes in queue size do not identify aggressive trades.
- **Failure handling.** A separate worker reads persisted producers after a short settlement interval, prioritizes confirmations, and writes once by event ID to `astra_flow_shadow_v1`. Records share the timing ledger's seven-day expiry. A restart can retry recent producers for two minutes. It cannot recover the previous in-memory book. Missing inputs, drops, stale quotes, reconnects, reader failures and missing depth stay visible. No signal path waits for a measurement.

## Live acceptance · Monday 28 December IST

Use the existing single [session heartbeat](../chart-terminal/astra-adaptive.md) and its latency checkpoint. Read `symbols.<index>.flow_shadow` from each saved JSON, independently for NIFTY and SENSEX.

1. Check the installed build, Upstox feed, dated master and candidate counts. Before open, expect PENDING. Confirm both S5 reference legs if eligible. If no candidate exists, report untested.
2. Compare unique producer IDs with matched records, both_observed, missing_depth, missing_ids, unmatched_samples and visible_signals_without_producer. Separate stored records from actual usable measurements. Counts are cumulative. Do not add repeated observations. Review signal contract keys and clocks, each component state, receipt ages, disabled strategies, master choices and both pane timings. A missing producer is a diagnostic gap.
3. At the final check report coverage and gaps by index and event type. Preserve the same evidence across subsequent research. Keep monitoring observation-only. Neither a paper bid nor this measurement proves a fill or incremental edge.

## Offline checkpoints

Archived 24 December quotes were replayed through the new tick buffer for the two original S5 IDs, using dated contract and paired receipt evidence because the session master cache had expired. The live master gate was tested separately in isolated Mongo. This comparison is retrospective. The persisted tape can overwrite ticks sharing the same last-trade timestamp.

| Exact option | Premium change | Prior delta × spot move | Bid held | Quote frames, index / option / opposite |
| --- | ---: | ---: | --- | ---: |
| NIFTY 25,300 PE · 29 Dec | ₹1.80 | ₹1.27 | No | 31 / 50 / 47 |
| SENSEX 82,700 PE · 24 Dec | ₹18.60 | ₹8.50 | No | 31 / 35 / 34 |

These two examples demonstrate disagreement between measures. No performance conclusion follows. Preserve the definitions through Monday before judging whether any measure deserves a prospective trial.
