# ASTRA · S5 recovery, S4 forward checks and S3 decision · 24 December 2026

**Decision.** Use the installed S5 recovery path when the receipts qualify. Keep both the S4 rejection study and the S3 alternatives outside confirmed calls. The next test of recovery under actual market load is 28 December. The two expiry checks are scheduled and have no results yet.

## Checkpoint 1 · S5

The 24 December journals had 95 failed post-opening reads for each index. Both had the same 80 rate-limited minutes. The requests were blocked before dispatch. This does not identify which client first triggered the cooldown. NIFTY had 15 other busy reads. SENSEX had 14 busy reads and one exhausted budget. All 190 had timely spot evidence in the warehouse. The primary batch also requested spot, which explains why the original journal describes many missing inputs as `SPOT_NOT_AVAILABLE`.

The original capture stays sealed with its failure. After 09:20 and before 14:00 IST, ASTRA can check the two fixed options against an independently recorded minute. The passive feed listener starts before the minute boundary. The pair can also travel in the existing shared market request within its size limit. No new login, feed, request slot, trading threshold or opening fallback is involved. The observer still respects app priority and cooldown.

- Both legs must fail in one attempt for the same eligible transient cause. Neither a partial primary nor a different strike is replaceable.
- Require the same dated master, instrument, strike, side, lot, positive traded volume, tick grid and previous completed candle. Both options come from one shared response or one WebSocket minute window. Cross-source contradictions veto the pair.
- Require a finalized, versioned Upstox spot candle and option evidence by close plus 10 seconds. Keep the original failure, recovered source, prices and clocks for replay. An absent or late input remains a gap. A successful recovery can legitimately restore a signal that was previously suppressed by an input gap.
- Check `symbols.<index>.journals.s5_continuity` in `scripts.astra_master_check` on Monday. Reconcile failed reads against recovered and skipped counts. Investigate any missing or conflicting stream minutes separately from budget failures.

**Conditional drill.** Replayed 281 steps for each index. Only 15 NIFTY busy minutes retained a matching archived pair, received 3.148–3.795 seconds after close. The expired daily master was represented in memory by frozen opening terms with a five-paise tick, and cycle receipts by corresponding daily IDs. All 15 passed the recovery and reduction checks. NIFTY 10:29 PE and SENSEX 09:46 PE kept their original signal IDs. No recovered journal was written. The 80 throttled NIFTY minutes and all 95 SENSEX minutes lack sufficient surviving option evidence. Neither this drill nor the feed fixtures establish a live recovery rate.

## Checkpoint 2 · S4 forward validation

The 24 December Upstox contract files and the local dated contract records agreed on the next expiry for each symbol. The live master still has to agree. The dates below are observation days, not a claim about future data coverage.

| Symbol | Expiry | Local Windows task | Output under %LOCALAPPDATA%/AlphaForge |
|---|---|---|---|
| NIFTY | Tue 29 Dec 2026 | AlphaForge ASTRA S4 NIFTY 2026-12-29 | astra-forward-20261229/s4 |
| SENSEX | Thu 31 Dec 2026 | AlphaForge ASTRA S4 SENSEX 2026-12-31 | astra-forward-20261231/s4 |

Both tasks are limited to one date, starting 13:53:20 IST, every minute for 72 minutes. The PC must be awake with the user signed in, Docker and AlphaForge running, and a valid Upstox session before 08:45. Keep Codex available for the separate 08:12, 13:12 and 15:12 checks on both days. The Windows observer runs independently of those reviews. The existing 28 December all-strategy schedule is unchanged.

Read a checkpoint manually inside the running app with the corresponding command.

```powershell
docker exec alphaforge_backend python -B -m scripts.astra_s4_forward --session 2026-12-29 --symbol NIFTY
docker exec alphaforge_backend python -B -m scripts.astra_s4_forward --session 2026-12-31 --symbol SENSEX
```

1. Check the actual expiry master, spot and full feed. The 14:00–14:15 range needs 15 closed minutes. Only missing spot slots may use a finalized WebSocket version known by the original cutoff. Never fill missing premiums or books this way.
2. Compare `expected`, `observed`, `complete`, reasons and the earliest gap across the 33 cuts from 14:17 to 14:49. Separate no setup, known veto and incomplete evidence. Preserve earlier gaps even if a later rejection qualifies.
3. For the first eligible return into the range, inspect the dated option, premium and decision book. Simulate the next minute's ask at ten seconds, then sampled bids through stop or ten minutes, with one adverse tick each way and dated fees. One missing observation blocks the relevant path. The last possible bid is 15:00:10. The separate candle comparator can require 15:01:10. Only the capture windows extend. Signal windows stay fixed.
4. Reconcile the final checkpoint with a fresh same-day read. Distinguish an actual observed quote from a hypothetical execution. Two expiries can test availability and behavior, but cannot establish profitability. Do not activate live calls on this evidence.

## Checkpoint 3 · S3 alternatives

Used the same 218 dated index-expiries for each test, 109 per index, from 28 November 2024 through 24 December 2026. The split at 1 September 2026 is chronological. Prior work has seen both periods. No parameter search or post-result filter was applied. Do not sum the alternatives.

| Independent candidate | Setups | Wins / priced | Net | Two ticks per side | Through Aug 2026 | Sep–24 Dec 2026 |
|---|---:|---:|---:|---:|---:|---:|
| Morning impulse resumption | 41 | 11 / 40 | −₹17,695.19 | −₹17,855.54 | −₹15,566.86 | −₹2,128.33 |
| Morning impulse reversal | 14 | 4 / 14 | −₹3,534.19 | −₹3,589.16 | −₹3,582.30 | +₹48.11 |
| Midday premium compression | 134 | 50 / 134 | −₹16,390.19 | −₹16,943.35 | −₹24,741.25 | +₹8,351.06 |

The morning rules separate a shallow continuation from a deeper reversal and require traded option strength. They use 09:45–11:00 decisions and a 15-minute cap. The midday rule pins the ATM pair before its 15-minute window, compares synchronized premium sums and requires a spot break and opposing leg weakness between 11:00 and 13:30. It has a ten-minute cap. These are separate research clocks. The existing S3 master clock was preserved.

Assumptions include a listed ladder at open, a five-paise tick and historical bars available at close. Model one dated lot at the next complete minute open, one adverse tick each way and dated fees. One resumption lacked a complete exit path and was excluded. Only one compression setup had both fresh archived decision books, on 22 December for NIFTY. No morning setup had qualifying archived evidence. The later compression sample had 14 winners in 29 priced setups. Removing the best later trade leaves +₹3,812.83 combined but −₹96.87 for SENSEX if its own best is removed. These candle results do not support replacing S3 in live trading.

## Checkpoint 4 · reproducibility and installation

- Research commits `52525f30` and `be22872b`. Run `python -B -m scripts.astra_s3_morning BASE OUTPUT` or `python -B -m scripts.astra_s3_compression BASE OUTPUT` with the backend on PYTHONPATH. BASE is the prior `astra-history-20261224` study with its dated expiry list and existing supplements. Use a fresh output folder. Each script reads the local warehouse and checkpoints every 20 sessions.
- Recovery commit `cad2fd76`, S4 checker `aada1406`, host and retention `2812f1ed`. The paired backend and frontend serve revision `2812f1ed`. Build identities, companion services, both signal IDs and hashes of 12 dated records across four collections matched the release checks. The four original 23–24 December quote-aware replays matched exactly. Final suite on disposable MongoDB passed 1,324 tests with seven warnings. Both date probes returned `WRONG_SESSION_DATE` before expiry. The installed recovery switch was on. No live session has yet used this build.
- Keep `%LOCALAPPDATA%/AlphaForge/releases/20261224-astra-live` for the installed build, host wrapper and before/after checks. The rollback images and manifests remain under the prior `20261224-astra-coverage` release.
- The 21 files under `%LOCALAPPDATA%/AlphaForge/astra-forward-20261224` were registered for 56-day expiry on 18 February 2027. See `s5/drill.json`, both `s3` and `compression` setup ledgers, `recheck.jsonl` and `final-tests.log`. The host automatically registers only the dated S4 task outputs with the same retention policy. The daily 17:45 task skips changed files and never targets the application warehouse or trading journals.
