# SENSEX closing reconciliation · 24 December 2026 IST

**Completed with limited input coverage.** The O2 and Phase U closing checks finished at 15:31:01 and 15:31:04 respectively on installed build `21c16822`. Both used the actual session and same-day expiry. The upstream feed reported MARKET_CLOSED. The passive local endpoint still responded. Eleven paired monitor checks were saved, the first at 10:02:55. There was no saved opening check and there were long intervals between the first three checks. The observer ran independently.

## What the evidence establishes

Confirmed against the final O2 audit, Phase U session ledger, chart logs, a direct read of the saved bid track and an independent comparison of the snapshot, replay and live view.

| Strategy | Recorded signals | Strict and local observations |
| --- | --- | --- |
| S1 | 0 | At 09:30 both modes lacked preceding futures bars. Each recorded 63 missing-prefix decisions. |
| S2 | 0 | The cycle study was pinned. Both modes lacked the required futures sequence at 11:00 and recorded 57 such decisions. No complete strike ranking or OI comparison was established. |
| S3 | 0 | Strict mode rejected the preceding spot series at 14:00 and logged 59 sequence gaps. No local S3 decision was recorded. |
| S4 | 0 | Strict mode rejected the spot series at 14:00. Local mode vetoed the range. Both recorded 49 sequence gaps. |
| S5 | 1 strict | The 09:20 reference was frozen. Two setups remain separate. One strict 82700 PE receipt survived replay, with no duplicate ID. No local S5 signal. |
| S6 | 0 | The five-member input study was pinned. Both modes lacked the required futures bars at 09:50 and recorded 54 such decisions. |

### Decision and bid evidence

- `s5-current-close-v2:SENSEX:2026-12-24:586:PE:signal` at 09:46:10.012, dated `BSE_FO|824928|2026-12-24`. The original ID, immutable decision checksum, Journal cursor, both 09:46 candles and prices matched. The lifecycle version `051399afa9e370b2277a` matched its chart verification, including the stop touch. No pending IDs, markers or levels.
- The live probe observed progress. The final archived record matched 5,311 samples, zero recorded track gaps, 54 trail changes, no fixed targets and one stop touch. The last trail was ₹408.50. The recorded bid was ₹403.10 when the touch was processed at 11:07:25.906. The observed bid range was ₹218.45 to ₹510.60. These observations do not establish fills, P&L or an executable edge. The browser checked saved versions with streams blocked.
- Separately, the NIFTY S5 observation had 28,304 bid samples and six recorded gaps before deployment. Preserve this history independently of the dated SENSEX study.

### Coverage limits

- Each mode stored 340 unique decision minutes with no missing journal slots. Only 235 of 344 underlying input minutes were present, leaving 109 missing. Just 10 had valid futures bars and seven had full support. Valid cash minutes by member were 234, 217, 210, 225 and 233. The pre-open master was known by 08:45:20.350. Study inputs were pinned separately from strict cycle and basket eligibility.
- Missing IST inputs were 09:47–09:49, 10:13–10:18, 10:39–10:48, 11:09, 11:12–11:18, 11:42–11:48, 12:10–12:18, 12:36–12:48, 13:06–13:18, 13:35–13:48, 14:06–14:18 and 14:36–14:48.
- At 11:21 the monitor showed 269 OI pairs with 382 subscribed. The last local evidence at 14:49 showed OI on 272 and delta on 271 of 382 listed contracts. At 13:55 VIX was present. At 14:00 there were 47 dated two-sided option quotes among 84 requested keys. That cannot establish a valid pair or valid Greeks when preceding data was incomplete.
- Recovered S5 coverage included all 14 frozen contracts, seven per side against ten per side intended. The study recorded 185 complete slots of 280 and 382 valid observations of 572. The 190 failures comprised 160 rate limits, 28 market-busy responses and two budget limits. No missing interval was backfilled for this release.

## Release boundary

The study is reconciled. Input quality remains a research issue. Keep every strategy and eligibility rule unchanged. Investigate the missing futures bars, minute gaps and S5 rate limits before evaluating trading edge. The local release folder holds `final.json`, `study-before.json`, `evidence.py` and dry-run logs. The dated monitor ledgers remain in their original folders. [Phase 2 checkpoints](phase-2.md).
