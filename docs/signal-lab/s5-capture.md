# NIFTY S5 opening-input recorder

**Status:** Off by default in source. Enabled on HaroonPC in a backend-only rollout on 2026-12-21; backend HTTP health and observer startup were verified. Market-hours acceptance remains pending. It records market evidence only. It does not evaluate S5, emit chart signals, simulate fills, call order endpoints, or use the broker execution runtime.

## What it captures

1. On a regular trading session, make a single claim at 09:17 IST. Select the earliest master-listed NIFTY option expiry strictly after today with `weekly=true` and contract records already known. A monthly-tagged series is deliberately not substituted; confirm that policy separately if the monthly expiry is intended to stand in for the weekly. Read one exact-expiry chain and freeze a buffered strip (₹25–125 at discovery, at most 10 exact dated contracts per side, ranked by distance to ₹62.50 with a deterministic tie-break). The buffered strip is a sampling policy, not a signal universe or guarantee of coverage. Record unmatched master legs and those excluded by the cap. There is no strike reselection after discovery.
2. Use one bounded quote lease on the existing Upstox market-data stream. It is not a second WebSocket or a persistent subscription change. If leasing fails, retain opening-bar evidence but label quote coverage accordingly. No write to any existing chain, market, strategy, or trade collection.
3. After the 09:19 minute closes, request the provider’s actual I1 previous OHLC in one batch; retry only missing symbols once within 09:20:10 IST. Require the exact 09:19 timestamp, valid OHLC, positive volume, and on-time local response. Retain the first acceptable receipt for each option. Never use discovery LTP, a different bar, or a later historical backfill instead. The five opening spot minutes are recorded from versioned candles as known to the observer. No 09:20 entry is evaluated.
4. Sample the latest market-data quotes around two seconds after each minute boundary from 09:20 to 14:00. Record separate provider and local receipt clocks, bid/ask and sizes, the exact dated contract, quote rejection reasons, and VIX where available. These are **samples**, not continuous quote evidence or proof of fills. Do not use them to assert that a two-second trigger held. Release the lease at the end or on cancellation.

Records are private to the new `astra_s5_capture` collection, keyed by version, session, and record type. A day claim prevents duplicate observers from opening a second run. Each slot uses a first-write-only receipt; missing or out-of-window slots are not populated retrospectively. A restart after claiming the day can leave it incomplete by design. Keep the claim and missing slots as evidence; do not delete them to make a cohort look complete.

## Before enabling

- Verify the backend image contains the new module. Review the existing feed permissions and subscription budget; quote leasing follows the shared manager’s limits. Set `ALPHAFORGE_S5_CAPTURE=1` in the backend environment only for an authorized rollout. If setting it in the existing backend environment file, keep that file private. Do not enable it on the already-running stack without arranging the separately authorized backend rollout.
- The host, AlphaForge backend, existing Upstox market-data session, and time sync must be ready before 09:17 IST. No token refresh, account sign-in or broker action is performed by the observer. A late start is recorded rather than reconstructed.
- On the first eligible session, inspect the collection by session and version: one claim, one valid universe with matching expiry, both option sides represented, the exact 09:19 OHLC provenance, and spot opening coverage. Confirm the defined windows, quote timestamps, slot coverage and lease cleanup. Verify that no legacy journal gets new records from this module. Repeat prospectively over multiple sessions and an expiry rollover before making any performance claim.

## Offline verification

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -B -m pytest tests/test_s5_capture.py -p no:cacheprovider -q
```

Tests use fake clocks, market adapters, an in-memory store, and a fake lease manager. They exercise the actual session entry point as well as strict timestamp and identity gates. They do not establish provider field behavior, rate-limit margin, or market-hours capture.


## Local rollout checkpoint (2026-12-21)

The backend-only overlay was built from the prior deployed backend image, not the dirty checkout. Only the S5 module and its startup/shutdown hooks were added. Frontend, MongoDB, book-paper, and watchdog container IDs were unchanged. The original image remains available for rollback. The normal backend image tag was not replaced.

The activation is carried in the dedicated Compose override at the rollout output, not in the default Compose file. A future normal recreate can disable the recorder unless the same configuration is explicitly retained or the feature flag is included with the next approved backend build. Coordinate any recreate separately. The first market-open receipt and actual quote capture have not yet been verified.
