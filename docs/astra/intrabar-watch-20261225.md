# ASTRA intrabar marker release · 25 December 2026

## Checkpoint 1 · Scope

The paired charts show an amber WATCH, a rose INVALIDATED and a violet S3 SHADOW. Click a label for the dated contract and reason. The option pane requires the exact expiry, side, strike and instrument token. The index pane can display either side. The S3 shadow filter lives in **Filters and alerts**. Select both timing sources and keep S3 visible. Shadows represent the expiry-only controlled pullback. The legacy S3 lane is separate.

The previews and shadow markers travel in separate arrays. They cannot vote in the master, create a plan, trigger a trade alert, place an order or overwrite a recorded decision. The frozen `market_regime.py` blob is `22c74d150ee40a5a3745bb39f78a895e785188e9`.

## Checkpoint 2 · Rules and delivery

WATCH needs an eligible prior cut and fresh observed trades. The preview tests a price condition only. Other prerequisites remain in the strategy. A candle can close without qualifying.

| Lane | Provisional price test | Decision boundary |
| --- | --- | --- |
| S1 | The pinned straddle leg leads its opposite relative to their sealed VWAPs. The final strike may change. | 5 minutes |
| S2 | A ranked contract reclaims or retests the last eligible VWAP reference. | 5 minutes |
| S3 legacy | The premium clears the prior confirmed pivot after a qualifying structure. | 1 minute |
| S4 | A pinned leg crosses a pivot or the surge level. | 1 minute |
| S5 | An eligible unused pin reaches 150% of its original reference after a sealed reset. | 1 minute |
| S6 | Armed spot moves between the level and target with premium above its sealed VWAP. | 5 minutes |
| S3 pullback study | Only a book-qualified observation appears, with no vote or alert. | 5 minutes on expiry, 11:00–13:30 IST |

ASTRA processes incoming eligible full-feed trades in order. The browser coalesces fast changes, so a brief crossing can appear only as an invalidation. A lost price condition, expired setup or data gap has its own explanation. A pending check cannot keep the previous WATCH alive across a close. The price samples expire after five seconds. Invalidations remain in memory for up to five minutes, or until replaced. After restart the next eligible sealed cut rebuilds levels. No new raw tick archive or persistent WATCH history was added.

SENSEX option prints sometimes led the Upstox envelope. In 4,966 BSE derivatives rows from a 16,000-row full-feed sample, 1,473 led by up to 803 ms. For previews only, permit at most one second of BSE option lead. Use the earlier timestamp for freshness, keep the local observation clock for display and reject future receipts. This is an empirical bound. Confirmation and chart candle rules do not inherit the allowance.

S5 keeps its 10-second seal. The shared observer starts at +10.25 seconds to allow book writes, retries a pending S5 receipt at 200 ms intervals up to the existing +20-second fallback and preserves consensus. Actual delivery includes collection, journal and network time. A commit event wakes the shared HTTP reader even if no earlier signal exists. The browser never accepts a confirmation directly from a tick. The separate S3 study retains its +20-second persistence schedule, with a decision clock and a separate observation timestamp to guard catch-up.

## Checkpoint 3 · Reproduction

Run `python -B tools/astra_watch_replay.py 2026-12-23 2026-12-24` with the backend on PYTHONPATH and the local database environment. Repeat with `--tape tick_archive`. Use retained data only. The two collections can contain the same prints and must not be added together.

| Session | Index | Eligible-window frames | S5 journal steps | WATCH transitions | Price invalidations | Last active WATCH before confirmed close |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| 23 December | NIFTY | 8,925 | 279 | 0 | 0 | No call |
| 23 December | SENSEX | 3,831 | 278 | 5 | 4 | PE, 49.327 s |
| 24 December | NIFTY | 5,002 | 281 | 3 | 2 | PE, 11.794 s |
| 24 December | SENSEX | 4,131 | 281 | 2 | 1 | PE, 4.099 s |

Both reads reproduced 1,119 journal steps and final states. These are replay timings from 21,889 retained frames using the recorded decision clocks. Historical storage can coalesce frames. Three S5 confirmations do not establish future coverage, latency, fills or profitability. The other strategies used synthetic sealed cuts and replayed ticks on both sides of both indices.

The regression run passed 1,721 checks in an isolated container. The one unrelated deployment-payload case selected by the substring `s5` in `form_kwargs5` required Node and passed separately on the host. The final focused rerun passed 276 checks. All 599 frontend tests passed across 56 suites. Browser fixtures covered 12 marker clicks across NIFTY 1m with CE and SENSEX 5m with PE, including a gap that removed a watch. No live-market validation is implied.

## Checkpoint 4 · Installed state

The clean ASTRA worktree contains baseline checkpoint `e543dd7f`, engine checkpoint `7827254f` and paired release `6a00b20a`. The installed app uses that last runtime revision. The original checkout and remote were left alone. Local release evidence is under `%LOCALAPPDATA%/AlphaForge/releases/20261225-astra-watch`. Use the previous `20261225-s3-seal` paired Compose layers for a rollback. The application layers and observer overlay are a set.

- Both app containers were replaced. Build identity and source fingerprints matched, the classifier matched the original, and the observer flags were preserved. The dashboard and journal loaded the same entry bundle. The served chart chunk contained the new markers. Both indices returned enabled HTTP views and empty event streams on the market holiday, including through the frontend proxy.
- Both saved 24 December signal payloads matched. The checksums of the 12 dated strategy, S5, bid and manifest records matched. MongoDB, the paper service and watchdog had the same container identities.
- Review `before.json`, `after.json`, `runtime-check.json`, `regression.log`, `latest.log`, `full-jest.log` and the local synthetic screenshots. Do not count a holiday heartbeat as a live setup.

## Next open session

1. Compare the first eligible close, input seal, S5 commit, both observer timestamps and the visible master decision. Check any extra wait against S5 availability. A missing input, conflict or feed gap remains distinct from a valid no-setup.
2. Observe fresh WATCH and INVALIDATED transitions in both panes. Check the selected contract, pending close, reversal, disconnect and alert suppression. Verify fast publication from a committed signal without forcing a trade. If no pattern forms, record that explicitly.
3. On each index's next actual expiry, compare the S3 pullback marker with the first book-qualified entry in the separate journal. Confirm the observation clock and absence from the live signal set. Retain the existing S4, S5 and S2 review schedule.
