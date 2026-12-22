# Phase H · AlphaForge, Dot and ASTRA

**23 December 2026 · Source integration only.** The combined release line starts at `f5934a7`. Its frontend and backend belong together. The installed application was left running as it was. No live or paper order was submitted, no worker was activated and no credentials or recordings were copied into the release.

## What was combined

| Checkpoint | Change and boundary |
|---|---|
| `55d4af6` | The application backend, market data, research services and the [Signal Lab evidence package](../signal-lab/README.md) coexist with the published engine. The [server](../../backend/server.py) mounts chart, observation and replay routes exactly once. The existing premium feed, intraday warehouse, chart journal, candle integrity worker and order-flow companion retain their roles. |
| `9b4236c` | [ChartTile](../../frontend/src/components/charts/ChartTile.jsx) connects both observation layers to the real replay cursor and date jump. [ChartCanvas](../../frontend/src/components/charts/ChartCanvas.jsx) retains the existing indicators, drawings and research controls. Signal Lab, Cash swing, strategy presets and alternative entry groups are included. |
| `a836d37` | Refreshed regression checks for the existing submission boundaries, order restrictions, parameter visibility, modeled charges, paper stop isolation and retention clock. No changes to the live execution or conditional-order modules. |

The origin-based worktree was compared with the current application files from local main at `b47e0c0` including its outstanding edits. This includes the application changes from the divergent history without publishing the 118 original commits. Unrelated output, screenshots, personal settings and raw operational notes stay local. The original 210 pending files were backed up and checked by digest. The existing local checkout remains divergent.

## Contract and clock decisions

- [Dot's original NIFTY recorder](../signal-lab/s5-capture.md) keeps its source, tests, documentation and `ALPHAFORGE_S5_CAPTURE` hook. The operator reported 281 of 281 slots, 281 of 281 VIX samples, 99.07% valid quotes, five opening spot bars and 14 of 20 opening option bars on 22 December. The 13:14 IST quote gap recovered. This was a later-weekly run. Those prices cannot fill six missing bars or validate the nearest expiry.
- [Current-expiry S5](observation.md) pins the first eligible dated listing. On expiry day it must be that day's contract. Missing, late, zero-volume or wrong-minute observations stay missing. For a frozen list of 20, all 20 traded 09:19 candles must be known by 09:20:10 IST. A quote, closing snapshot from another expiry or later historical repair cannot complete the control.
- Market reads retain the existing Upstox request time and connection metadata. The optional observer yields to higher-priority reads and observes the shared rate-limit window. The original capture flag alone grants no ASTRA read or capture permission. All new ASTRA collection and audit flags remain opt-in.
- [S2](directional.md) passes the selected expiry into the history calendar. [S4](expiry.md) uses the dated expiry close for time remaining. The NIFTY and SENSEX December fixtures independently accept 15:30 IST and reject 15:45 IST. The application calendar remains the source for other dates.
- The chart replay cursor, price scale and journal ID travel together. Historical date jumps cannot expose future receipts. Simulator output remains separate from observed signals, paper records and broker trades. The [replay guide](replay.md) covers usage and data limitations.

## Regression evidence

| Check | Result |
|---|---|
| Full Python test suite in the separate worktree | 7,790 passed, four existing expected IV round-trip failures, 32 warnings, zero skips. Deep-wing premiums have insufficient recoverable information in these four fixtures. |
| Storage and route isolation | Disposable MongoDB 7 on a different loopback port, synthetic warehouse rows, stubbed Windows launcher, external sockets blocked. All 12 database-dependent cases ran. The focused repeat with the database unset skipped those 12 as designed. |
| Frontend | 363 React tests in 45 suites and 64 Node tests passed. CRACO production compilation completed against an invalid test origin, with bundle size, browser data and Node deprecation notices. No installation or service rebuild. |
| End-to-end offline check | Headless Chromium with intercepted requests opened Signal Lab, switched to Cash swing and back, exported and reloaded the ASTRA journal and followed both indices' exact receipt IDs from charts. Adaptive Reversal Zones requested only bounded daily history. Only the simulator received POST requests. |
| Recovery and permissions | [In-process API check](../../tests/test_astra_integration.py) assembled the real route table without startup. Rerunning the same synthetic tape produced identical results. Neither the original recorder flag nor loading the replay enabled current-expiry collection. |

The first broad offline run exposed 22 failing cases. Nineteen reproduced on a clean copy of `f5934a7`, two needed a seeded warehouse, and one matched a timestamp conversion that moved. The ingest check now follows a mock response through the real parser to the versioned write boundary. The two historical sessions use a temporary database. The updated checks retain the existing safeguards and exercise their current call sites. No new expected-failure markers were added.

For repeatable testing use the project environment with `backend` on the Python path and `AF_DISPOSABLE_MONGO_URL` pointing only to a temporary database service. Run `python -m pytest tests`, `node --test tests/js/*.test.mjs` and the frontend CRACO test and build scripts. Test collections can be dropped during cleanup. Do not supply the application database or production credentials.

## Release boundary and next evidence

1. For a later rollout, use a clean checkout of the reviewed origin revision. Keep the original checkout and its local changes intact. Check the combined source fingerprint for both services and retain the previous images and configuration for rollback.
2. Verify **Signal Lab**, **New strategy**, **Bar Replay**, **Adaptive Reversal Zones** and **Signal Journal → ASTRA Replay** together. Confirm the existing order-flow companion stays separate. Review worker ownership and flags before any data collection.
3. The next research gate is an independently authorized current-expiry observation on each index. Verify exact contracts, all opening receipts, rate-limit deferrals, feed gaps, recovery and chart-to-journal IDs. Incomplete evidence remains a no-signal outcome. Offline tests establish no execution price, profitability or live coverage.
4. If a regression appears, keep capture off and retain the journals. Restore the last known matching frontend and backend builds through the normal release process. Reverse source commits in a reviewed follow-up if required. No database reset or branch rewrite is part of rollback.
