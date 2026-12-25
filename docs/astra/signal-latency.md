# ASTRA signal latency

## Checkpoint 1 · Evidence definition

Capture timing without adding a dependency to a signal, changing the decision clock or delaying the chart for a receipt. Keep the active strategy classifier and trading controls unchanged. On storage failure prefer losing a timing sample over delaying a quote.

1. Separate the last causal input, the decision and the acknowledgement of a new observation. For a closed bar show the intentional wait after the close separately from the display delay. A quote gap or a timer is not a market tick.
2. Match each original event by ID and symbol/session. Independently record the first valid browser receipt and the first draw on the index and exact option. A live API response alone cannot prove either chart was drawn. Distinguish actual badge drawing from a native marker's eligible render frame. Neither measures physical screen scanout.
3. Keep user chart samples separate from an automated monitor that deliberately selects the signalled option on demand. Count newly opened or changed panes separately. Exclude playback, hidden panes, wrong contracts and pre-existing events from warm latency statistics. Losing the connection or an invalid clock is a gap.
4. At each 28 December checkpoint show sample counts, median, p95 and maximum in milliseconds, including missing measurements. Include quiet cuts for both indices. If a strategy has no eligible events its chart timing stays untested. Do not infer a trade, fill or expected return.

## Checkpoint 2 · Recording

Source checkpoints `ac0ab8da` and `f866fbbc`. A process-local recorder sees original observation commits (including quiet minutes), WATCH and invalidation transitions, 1m EARLY and both S3 variants. A separate timestamp records the first live response that projects a master winner. That timestamp depends on a reader and is not the original decision. Reconnects and old journal rows cannot create new producer records. Fresh index and option frames use the same page and event ID. The dashboard and the isolated monitor have different source labels.

The server queues up to 8,192 records without awaiting the database in the producer. The writer batches inserts and uses a seven-day expiry index on `astra_signal_latency_v1`. Timings contain no new price history or order fields. Only a bounded batch for a known event can add browser timings. The browser sends timings in a later task, with no retry against the chart. The queue can drop timings during overload or restarts. Review the storage counter and monitor write errors before interpreting missing measurements.

Use the local charts at `http://localhost:3000/charts`. For personal chart timing the live paired pane must be visible, with ASTRA enabled and an exact contract on the option side. Native marker measurements use the eligible in-viewport chart frame. Badges use the canvas draw. Browser receipt means a parsed, accepted observation. It can precede consensus or a matching candle. A shared index receipt can also precede mounting the option pane. In that case the new pane has a cold frame with no independent receipt row. A missing frame can also mean a filter, absence of a matching candle, supersession or a hidden pane. Never call it a missed trade.

## Checkpoint 3 · Independent session observation

Use the existing Monday 28 December 2026 IST heartbeat. The saved schedule runs at 08:23 and 08:52, then at minutes 23 and 52 of each hour through 15:52. It stops after this session. The first step remains the existing six-strategy check. Run this additional command from the `Emergent-AlphaForge-astra-receipts` checkout even if that step fails.

```powershell
powershell.exe -NoProfile -File tools/astra_latency_checkpoint.ps1 -Session 2026-12-28
```

The first call starts one hidden Chromium process through a local helper. Later calls reuse its session pipe. It closes at 15:31 IST. Before or after the session date use `-DryRun` to check the status reader without writing a checkpoint. The two indices share one visible headless page. Each follows one exact option when a real ASTRA event identifies it. The monitor never starts the normal trading shell, changes a layout, requests a broker subscription or selects an arbitrary strike. The monitor refreshes local bars every two seconds. Forming bars can be partial. A contract switch, insufficient local ticks or another simultaneous contract can leave a pane unmeasured. These timings must stay separate from the user's own screens.

The monitor stores a status sample every minute and on demand in `%LOCALAPPDATA%/AlphaForge/astra-checkpoints/2026-12-28/monitor.ndjson`. The checkpoint command stores aggregate readouts in the sibling `latency` subfolder. Record fresh evidence separately from the empty off-hours dry run. The report uses nearest-rank p95 and one first frame per event per source/pane. It groups warm and cold frames by event kind. Reconcile master winners and strategy candidates independently. A worker start or an HTTP 204 alone is not proof of an eligible live event.

## Checkpoint 4 · Local installation

Installed paired revision `f866fbbc301a518ac6ff9d59cfa93ff2319231dd`, source digest `87d19a519e7ec4deecb28fae0ff99b8d00280adbd0af85d2021a93496de5a023`. The local helper correction is `6bc396e6`. Previous release is `20261225-astra-minute`. Retained release checks are under `%LOCALAPPDATA%/AlphaForge/releases/20261225-astra-latency`.

- `final-regression.log` has 1,830 passing selected backend tests. The Node-dependent deployment schema test passed separately on the host. `full-jest-2.log` has 613 passing frontend tests across 58 suites.
- `overload.log` shows the stalled-writer simulation. 20,000 events filled 8,192 slots, accounting for 11,808 drops. The median producer callback took 0.94 microseconds and p95 took 2.284 microseconds. These are isolated code timings, not live chart latency.
- `after.json` verifies application identities and source bytes. Companion services, the two dated signal responses and 12 dated records matched the previous release. `runtime-check.json` verifies both chart feeds and the localhost timing endpoint. The database had an expiry index and zero samples during the off-session smoke check.
- `playwright.log` records 34 intercepted timings using simulated input and installed assets, including both index/option pairs and native frames. The regular paired-chart fixtures in `nifty-actual.log` and `sensex-actual.log` also captured badge timing for both panes. `monitor-smoke-2.log` records the actual isolated launch and clean exit on a closed day with no faults or writes. No simulated records were sent to the live database.

**Open check.** The market session has not taken place. Report actual signal-to-chart delays only from valid observations in the 28 December evidence.
