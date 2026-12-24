# Phase 2 · Paired Charts and ASTRA · 24 December 2026 IST

**Installed on 24 December 2026.** Open [Charts](http://localhost:3000/charts) and refresh any tab that predates the change. [Closing study](phase-2-close.md) · [Workspace guide](paired-workspace.md). Both application containers run `744e301`. Keep the release independent of the ASTRA and S5 development branch.

## Installed release record

- [x] Reconciled the genuine SENSEX session before changing either service. Close report checkpoint `af60c72`. The checklist below is retained as the release procedure. Do not repeat the switch or the dated monitor.
- [x] Confirmed against `final.json`, `installed.json`, the live health route and the asset served to Charts and Journal. The switch completed at 15:43 IST. Both running fingerprints match `main.ceb2d515.js`. MongoDB, the paper worker and conditional watchdog retained their IDs and start times. Configured environments, mounted study files, observation switches and both rollback images were checked. No offline jobs were active. The local ASTRA stream responded after restart.
- [x] Both indices' raw S5 event checksums, replay checksums and ASTRA decisions matched. The SENSEX bid archive, chart version and projected evidence were unchanged. Isolated Chromium checks on port 3000 confirmed both real S5 markers, Why, stale-level suppression, Classic round trip, ASTRA Live and Replay controls, Premium signals, Research, Trade button and Journal alert controls. Alerts were off by default in the clean browser. There were no writes or JavaScript errors. No account or execution tests were performed.
- [x] **NIFTY limitation.** The initial complete bid comparison failed. SENSEX expiry observation had ended but the NIFTY 29 December option was still tracked to 15:45 by `session_spec.py`. The pre-switch observation already had 28,304 samples and six gaps. After restart the observer resumed at 15:43:34.330 and recorded a disconnect at 15:43:53.816. The record closed at 15:45 with 28,335 samples and seven gaps. The final API view exactly matched an independent restore of the saved track. The 31 extra observations and additional gap are retained. Continuity during the switch cannot be certified. For future restarts check the latest cutoff across all tracked contracts even when the headline feed shows MARKET_CLOSED.
- [x] **Broker limitation.** Upstox was authenticated after the switch. The running app logged HTTP 401 invalid or expired session responses from Flattrade. The cause before restart is unknown. There is no broker code delta. No credentials, orders or broker settings were changed. Do not infer execution readiness from Charts or Upstox.
- Evidence stays local in the release folder. Preserve `study-before.json`, `study-after.json` (the initial mismatch), `study-settled.json`, `late-nifty.json`, `review_late_close.py` and `installed-*.result`.

## Pre-release checklist as originally staged

The closing gate was required before promotion. The release and the first consolidation change have separate checkpoints. The release contains only the [reviewed paired workspace](paired-workspace.md) on `744e301`. The [read-only preview](http://127.0.0.1:3301/charts) has independent local preferences.

## 1 · Release readiness

- [x] Confirmed: the two release images match `744e301`. The two rollback images match the installed `21c1682`. Backend application sources are unchanged. Verified against [candidate identities](paired-checks/verified.json), the scoped source snapshot, image IDs, Compose configuration and `preflight.json`.
- [x] Confirmed: both dry runs targeted only `backend` and `frontend`. Running identities and start times were unchanged. The checked settings, observation inputs, companion services and application build matched. No active offline jobs at preflight. Recheck immediately before promotion.
- [x] Confirmed: `frontend-regression.log` records 559 tests passing in 55 suites. `test_release_check.py` passed 10 offline cases. Before 15:31 the final check refused to create `final.json`. Neither the gate tests nor the dry run replace the final evidence.
- [x] Confirmed: at the 10:02:55 O2 and 10:03:00 Phase U checks, the real S5 strict SENSEX 82700 PE expiring 24 December had one original receipt at 09:46:10.012 IST. Its 1,083 bid samples matched persisted evidence. Journal, spot, dated option and the installed lifecycle check matched. The paired preview was exercised separately with that receipt at a fixed historical cutoff, actual history and an intercepted chain response. Clicking either marker or **Why** resolved to `s5-current-close-v2:SENSEX:2026-12-24:586:PE:signal`. The historical projection had one sample. It displayed **Observed**, withheld stale levels and made zero writes. See `paired-markers.result`. The browser check did not verify a live stream or a fill.
- [x] Gaps to carry forward. The first saved session checkpoint was after the opening window. S5 reported RECOVERED with 14 of 14 frozen contracts, 7 CE and 7 PE against the goal of 10 each. S1, S2 and S6 showed missing futures prefixes at that check. Separate the observer's stored data from missed monitor wakes. Check late-day inputs and gaps in the final report. Avoid extrapolating a full-session pass or a strategy edge.

The local release folder is `%LOCALAPPDATA%/AlphaForge/releases/20261224-charts-pair`. All raw study ledgers, test logs, snapshots, scripts and Compose overrides stay outside Git. The local 15:40 follow-up ran after the 15:31 report. The separate SENSEX monitor retains its own instructions. On resume, inspect the current installation and report files first. If already installed, verify it and resume from the remaining checkpoint. Never switch a second time.

## 2 · Reconcile before deploying

- [x] At or after 15:31 IST, read the final report and both guides. Check `phase-lm/monitor-sensex-20261224/{checkpoint.json,checks.jsonl,charts.jsonl}` and `phase-u/o2-sensex-20261224/session/{latest.json,progress.jsonl,levels.jsonl}` under `%LOCALAPPDATA%/AlphaForge`. If a wake was missed and the wrapper's dated window is still open, coordinate with the monitor, run the existing `python -B .\watch.py` once from its Phase U folder and reconcile pending batches per `GUIDE.md`. Do not duplicate a running check. After the window, use only saved session evidence. Never count a rehearsal, a scheduled time or an absence of signals as a live pass.
- [x] Write the closing summary for S1 through S6 by mode. Compare unique receipts, dates, input coverage, gaps, live and stored bid evidence, touches, trails, stops, Journal links, actual candle markers and the last chart versions. Include failures and missing data. A completed report may document sampling gaps. Changed receipts, wrong identities, unresolved technical failures or incomplete reconciliation require investigation before any switch. Do not touch orders, account information, credentials or broker settings.
- [x] From the paired checkout verify no intervening app changes, inspect any newer main revision and confirm that the current app is the expected Phase U pair. Review the dry-run logs and `final.json` from this run. The helper checks consistency and has no deploy action. If a check fails, keep Phase U installed and reconcile the cause. Never use a prior file after a failed run.

```powershell
$release = "$env:LOCALAPPDATA/AlphaForge/releases/20261224-charts-pair"
$prior = "$env:LOCALAPPDATA/AlphaForge/releases/20261223-astra-u"
$original = 'C:/Users/haroo/OneDrive/Documents/New project/Emergent-AlphaForge'
function Get-ChartComposeArguments([string] $Folder) {
  @('compose','-p','emergent-alphaforge','--project-directory',$original,
    '-f',"$Folder/source/docker-compose.yml",'-f',"$Folder/compose.app.yml",
    '-f',"$Folder/compose.observe.yml")
}
$next = Get-ChartComposeArguments $release
$old = Get-ChartComposeArguments $prior
$up = @('up','-d','--no-deps','--no-build','--pull','never','--wait','--wait-timeout','180','backend','frontend')
python -B "$release/release_check.py" final
if ($LASTEXITCODE) { throw 'Reconciliation incomplete. Keep the current pair.' }
docker @next --dry-run @up
if ($LASTEXITCODE) { throw 'Check Compose scope before switching.' }
```

## 3 · Switch and verify

- [x] Record report completion and pre-switch state. Use the existing project, original mount base and both overrides. Never run the prior dated rollout script, a general rebuild or a parallel live backend. Only after checkpoint 2 and a clean scope review, run `docker @next @up`. Check its exit code immediately. If interrupted, inspect the running digests before any retry.
- [x] Run `python -B "$release/release_check.py" installed`. Verify `installed.json`, `main.ceb2d515.js`, the matching build fingerprint, service health, unchanged MongoDB, paper worker and watchdog, unchanged saved receipt hashes, ASTRA workers, local study inputs and alert configuration. Check Journal and both Charts routes. The release keeps Classic, paired preferences, Live, Replay, all research and order controls. Never use a real or simulated order for verification.
- [x] Run the following isolated browser check. It uses a pinned historical cutoff, stubs the chain and intercepts account calls, streams and writes. Require `passed: true`, the ID on each marker and Why, both 09:46 IST bars and empty error/write lists. Confirm the installed controls in a clean browser. If marker coordinates differ, inspect a new capture and retest. Do not treat a browser setup issue as a passing check.

```powershell
$pw = "$env:LOCALAPPDATA/npm-cache/_npx/31e32ef8478fbf80/node_modules/.bin/playwright-cli.cmd"
Push-Location -LiteralPath $release
try {
  & $pw -s=pairverify open about:blank --browser chrome
  & $pw -s=pairverify snapshot | Select-Object -First 3
  & $pw -s=pairverify run-code --filename=installed-today.js | Select-Object -First 3 | Tee-Object -FilePath installed-today.result
  if (((Get-Content installed-today.result)[1] | ConvertFrom-Json).passed -ne $true) { throw 'Review paired markers' }
} finally {
  & $pw -s=pairverify close
  Pop-Location
}
```

**Rollback if the release fails.** Recheck the previous image IDs against `final.json` and the original settings. Review `docker @old --dry-run @up`. Restore both images with `docker @old @up`, check the exit code and run `python -B "$release/release_check.py" restored`. Verify `main.f946ded4.js`, the Phase U build, saved decisions and worker state. Record any remaining issue. A layout preference alone can be restored through **Classic layout**.

## 4 · First ASTRA consolidation change after the release is verified

- [ ] Start a separate branch from the reviewed paired checkout. Reproduce S5 arriving first, ASTRA arriving later, and a hidden ASTRA receipt. In `frontend/src/components/charts/ChartTile.jsx` the independent layer currently filters against visible live IDs only. In `backend/app/option_engine/live_view.py` the adapter preserves S5 IDs and maps the opening reference to a setup. Keep the detailed S5 snapshot available.
- [ ] Implement one paired receipt resolver for the marker, edge summary and Why. Match ID, symbol, session, decision time, dated venue key, side and strike. Prefer a matching ASTRA record. Hidden or conflicting records must never re-enter through the fallback. An unfiltered list can veto duplicates only. Preserve legitimate distinct legs, original event clocks, Watch versus Observed, audit detail and the existing single alert owner. No changes to strategy rules, eligibility, orders or Classic.
- [ ] Test delayed updates, filters, two legs, recycled keys, stale or missing lifecycle, switch between indices and contracts, 1m and 5m, refresh and replay rewind. Run the ASTRA overlay, S5, paired bar, canvas, Journal, trading and order tests, then the full frontend suite and isolated browser markers. Commit and record the results separately. Keep this new change outside the installed release until reviewed.
- [ ] Update the work board, learning log, release notes and verification evidence after each completed checkpoint. Keep the original checkout's unrelated edits intact. Pause only this release follow-up on completion or a terminal blocker.
