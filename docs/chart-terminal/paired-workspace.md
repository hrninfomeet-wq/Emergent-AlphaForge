# Paired Charts · implementation and release checkpoint

**Use the [read-only preview](http://127.0.0.1:3301/charts) to review the redesign. Continue trading in the installed Phase U app on port 3000.** Release candidate `744e301` is staged on `codex/charts-pair`. The live pair of application containers has not been switched.

## Working with the pair

1. Pick **Nifty 50** or **SENSEX**, then **Choose option**. Select a dated CE or PE in the existing **Option chain**. The pair remembers one exact contract per index. It never follows a new ATM strike automatically. The first visit can reuse an exact option already selected in Classic. An expired option requires a new selection.
2. Use the shared time interval, zoom or cursor. The prices and OHLC values belong to each chart. Focus either pane to edit its drawing tools, indicators and research. Select **Data note** for the full source warning. Expand **Markets** for the full market header.
3. Select **Signals** for ASTRA Live and Replay, the existing S5 and premium studies, Order flow, Research, Forecast, Option signals and Chart Signals where supported. ASTRA Live and Replay switches apply to both panes. Pair settings are separate from Classic. **Watchlist** includes symbol and option search. **Classic layout** restores the original layouts and access to other instruments. **Index + option** returns to the pair.
4. **Watch** is a developing S6 setup. **Observed** is an ASTRA signal recorded by the current engine. Neither changes an order or authorizes an entry. No strategy was promoted. A small hollow marker denotes an arm. A long put points down on spot and up on its premium. Click a marker or **Why** for evidence, indicative levels and links. The desktop inspector shares width with the charts. Narrow screens stack the panes.
5. In the release build, **Trade** targets the verified pinned option even while the index has focus. The ticket retains Paper, LIVE, Instant review, confirmations, positions, orders and protective-line changes. Replay and history isolate the chosen pane and pause paired trading. A missing, mismatched or expired contract blocks entry. Switching the instrument or leaving Charts invalidates late Instant previews. The read-only preview disconnects account and trading APIs.

## Checks and evidence

**Confirmed:** The final frontend regression passed **559 of 559 tests in 55 suites**. The strict production build compiled, the Docker builds completed, and the frontend bundle and backend manifest contain the same source identity. See [verified results](paired-checks/verified.json). The release candidate contains no backend source changes.

| Check | Result |
|---|---|
| Desktop at 1440 × 900 | Both plots measured 650 px, or 72.2% of viewport height. **Why** preserved both heights, the expiry and side. No page scroll. |
| Laptop at 1366 × 768 | Both plots measured 543 px. The loaded Watch and Observed fixture measured 542 px, or 70.6%, with **Why** open and closed. |
| Narrow at 390 × 844 | Vertically stacked charts, no horizontal overflow. |
| Linked time | Synthetic zoom changed the sampled time from 09:44 to 09:47 IST in both panes. The archived pair showed distinct OHLC at the same 09:46 IST cursor. |
| Archived decision | On the 23 December SENSEX 82400 PE, expiry 24 December 2026, each marker and **Why** opened the same S5 ID. The Journal links, both original decision candles, prices and as-of cutoff matched. The historical receipt lacks verified live tick evidence, so the edge did not present executable terms. |
| Controls | Verified reload, per-index pins, wrong-index search, wrong expiry, expired pin, interval, Live and Replay switches, manual paper review, replay isolation, restored Classic preferences and fullscreen. |
| Execution boundary | Playwright intercepted all account traffic and mutations. A fixture handled one preview request. No arm, change or cancel was sent. Automated tests covered delayed Instant responses, existing order lines, confirmations and changes. Actual fills and a new genuine O2 confirmation remain unverified. |

[Archived pair](paired-checks/archive.png) · [Archived receipt inspector](paired-checks/archive-inspected.png) · [Synthetic Watch and Observed example](paired-checks/fixture-states.png)

The preview browser probe exercised the real read-only history, option discovery and ASTRA HTTP endpoints. It blocked streaming and account requests, so a reconnecting indicator in a test capture is expected. The preview proxy permits a list of chart reads, rejects other API routes and rejects writes. For a synthetic rehearsal use the [isolated Chrome script](paired-checks/smoke.js) with Playwright CLI against a disposable local frontend on port 3302. The [decision check](paired-checks/markers.js) also needs the archived read endpoints. Its marker coordinates are specific to the captured Chrome viewport. Do not point the fixture scripts at a trading tab.

## Checkpoints

| Commit | Work and review |
|---|---|
| `98cc37c` | Reconciled the installation with Phase U at `21c1682`. Reproduced all 12 Classic terminal tests before integration. |
| `f56ff69` | Bound order eligibility and preview identity to the pinned option. Rejected delayed and mismatched responses. |
| `38b3482` | Reviewed paired-only marker shapes, hit IDs, timing, hidden invalidations, bid age and conflicting observations. |
| `709bc72` | Integrated shared controls, linked time, Classic switching, the edge plan and historical isolation. |
| `4a9c3c3` | Added paired watchlist and search, linked OHLC and verified underlying identity. |
| `122d0ca` | Replaced floating paired evidence and expanded data banners after the archived inspection. |
| `744e301` | Moved evidence to the side. Repeated the full suite, both candidate image builds, browser checks and height tests. |

Review assignments were limited to the renderer, the signal summary and the deployment path. Integration accepted each after testing actual hit targets, independent order checks, the existing Journal route and the matched image manifest. Changes to observation eligibility, alerts, workers and strategy selection remain separate.

## Release and rollback

**Confirmed:** The 24 December O2 monitor checks backend revision prefix `21c16822` and reads port 3000. Its local guide requests reconciliation at or after 15:31 IST. See `%LOCALAPPDATA%/AlphaForge/phase-u/o2-sensex-20261224/watch.py` and `GUIDE.md`. The installed bundle was still `main.f946ded4.js` after testing. The [Phase 2 checkpoint](phase-2.md) records the genuine 24 December S5 check and the conditional 15:40 IST follow-up. Release is pending the final report.

- The two local candidate images are `alphaforge-frontend:pair-744e301-20261224` and `alphaforge-backend:pair-744e301-20261224`. Both were built from the tracked Phase U source scope. The candidate client is `main.ceb2d515.js`. The backend image was inspected without starting its worker.
- The local preview on port 3301 uses a separate same-origin frontend build with a [read-only Nginx configuration](paired-checks/readonly.conf). Ports have separate browser storage. The preview container is temporary. Its files, test captures, build logs and restart script are in `%LOCALAPPDATA%/AlphaForge/previews/charts-pair-20261224`.
- After the O2 report, recheck the installed revision and any newer work. Rebuild against any intervening changes. Use the active Compose project and preserve the existing override order, observation settings, shared session and data mounts. Review the dry run for a matched frontend and backend replacement only. Recheck health, build identity, both chart routes, worker status, alert settings and the first genuine O2 receipt. Never start a second live backend alongside the installed worker.
- For a layout rollback use **Classic layout**. For a release rollback restore both `astra-21c1682-20261223` images with the same Compose settings and verify the original fingerprint and Journal route. Keep both sets of layout preferences. Avoid the previous date-specific rollout script.
