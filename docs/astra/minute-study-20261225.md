# ASTRA · 1-minute confirmation and regime review

## Checkpoint 1 · locked comparison before scoring

Current baseline `6a00b20a`. The 15-minute master trend label compares only the first open, the close after ten minutes and the last close. Three aligned prices can coexist with a choppy path. The separate held-break structure and S3 baseline remain fixed for paired comparison.

Test one descriptive alternative, with no search. Keep the same 15 closed minutes. Require the medians of the three consecutive five-minute blocks to move in one direction, the last close to be beyond the middle median in that direction and the signed net move to exceed the root sum of squared one-minute moves. Report path efficiency as the absolute net displacement divided by total absolute movement. No rolling learning from P&L. No missing-minute interpolation.

Use both indices from 25 November 2024 through 24 December 2026. Compare the original trend and the alternative every minute between 09:30 and 14:55 IST. Count trend coverage, one-minute state changes, next five-minute directional hit and signed index change. Repeat on a fixed five-minute grid and split at 1 September 2026. Later history is a stability check, already examined. Separate final-candle diagnostics from first-available observations. No inference of fills, option return or independent samples from overlapping windows.

Keep the new description outside trade selection unless evidence on executable option decisions supports changing priorities. A lower rate of label changes alone cannot justify a trading filter. S1, S2 and S6 can show a one-minute experimental price result against the last qualified five-minute reference. Reuse original candles only and clear stale evidence. Keep the S3 rolling check separate from the original first-per-expiry comparison. No new order path.

## Checkpoint 2 · S3 timing

Rolling all 25 minutes forward on every close produced different setups and more exposure. Do not promote the rolling schedule. Test one final timing question without moving the original five-minute anchor. Freeze the original trend, ATM, pullback edge and opposite close. Require every completed resumption close to hold the level. Compare the chosen leg with its open and volume-weighted typical price through the completed part of that resumption, and the opposite with its fixed prior close. Both legs still need 15 original traded candles through the actual cut. Test only the first eligible decision, verify parity on full blocks, and keep identical pricing and stress assumptions. This additional diagnostic is exploratory.

## Checkpoint 3 · What changed in the paired charts

- Keep instant WATCH and INVALIDATED events on delivered ticks. On the four intervening closes look for an original one-minute premium against an already established S1, S2 or S6 level. Label the result **1m EARLY**. It cannot originate a fresh five-minute setup. S1 checks the other premium, S2 requires the appropriate reclaim or retest and S6 checks the spot range. A subsequent failed close or evidence gap invalidates an early price. A lost tick condition carries a caution. The next aligned evaluation retires the preview.
- Trigger on persistence of the primary minute (collection starts about three seconds after close). Retry at +10.25 seconds with sealed local support for the local variant only. Discard a late evaluation at +20 seconds. These are scheduling boundaries, not measured screen latency. The master operates on closed evidence with its existing +10.25 second check and bounded S5 receipt wait. S1 still needs a fresh execution delta, S2 needs ranked open interest and changes, S6 needs the cash basket and futures. The early projection has no vote, alert, fill or order interface. No new market-data subscription.
- The first qualifying anchored S3 resumption can appear as **S3 1m SHADOW** on the index and exact option during expiry, independently of the existing **S3 SHADOW** comparison. Use up to four interim closes per block between 11:00 and 13:30 IST, evidence through +10 seconds, check after the passive book seal at +11.05 seconds, reject at +20 seconds. Use spare passive slots for the already-known anchored ATM within the existing cap. Do not evict an active study. Missing books on a qualifying pattern consume the early attempt. Store compact checks and at most one setup per index and session in a separate observation document expiring after 55 days. No backfill from corrected data.
- The original strategy classifier stays fixed. A second label, `astra-spot-path-v2`, describes the index path after routing and in early details. It cannot veto or promote a candidate. The point of the change is a steadier chart description. Verify the context separately from strategy eligibility.

## Checkpoint 4 · Historical findings

### S3 expiry timing

218 index-expiry sessions between 28 November 2024 and 24 December 2026. Same one-lot pricing and cost model as the [controlled pullback study](s3-pullback-20261225.md). The following uses revised index candles. It is a diagnostic, with no proof of execution.

| Schedule | Signals | Priced | NIFTY net | SENSEX net | Combined net | Two-tick stress |
|---|---:|---:|---:|---:|---:|---:|
| Full five-minute resumption | 33 | 32 | ₹2,948.83 | ₹2,868.67 | ₹5,817.50 | ₹5,667.09 |
| Move all windows each minute | 93 | 92 | −₹5,162.40 | ₹3,233.09 | −₹1,929.31 | −₹2,319.15 |
| Fixed setup, check resumption each minute | 49 | 48 | −₹1,594.02 | ₹5,841.03 | ₹4,247.01 | ₹4,025.63 |

The fixed setup matched all 33 original contracts. Eight were unchanged. Of the 25 earlier, nine led by one minute, nine by two, three by three and four by four. The 24 priced earlier matches improved by ₹7,437.31. The 16 additional setups cost ₹9,007.80 in aggregate. ₹5,817.50 + ₹7,437.31 − ₹9,007.80 = ₹4,247.01. Earlier dates lost ₹1,021.18 and the later segment gained ₹5,268.19. Excluding October 2026 produced −₹537.03. Do not select only one index or remove months after seeing these results.

Only 519 of 32,918 scheduled windows had timely original index inputs. The single original-index candidate had neither original premium evidence nor paired books. Earlier detection is plausible. Real-time lead, costs and fills remain unknown. Reject the rolling detector. Keep the fixed early observation separate for prospective comparison.

### Index context

| Inputs | Classifier | Adjacent state changes | Next five-minute direction correct when trending |
|---|---|---:|---:|
| Revised candles | Original | 97,694 / 335,232 (29.14%) | 79,393 / 164,143 (48.37%) |
| Revised candles | Path | 41,114 / 335,232 (12.26%) | 39,152 / 81,777 (47.88%) |
| Original receipts | Original | 1,459 / 5,007 (29.14%) | 1,093 / 2,396 (45.62%) |
| Original receipts | Path | 642 / 5,007 (12.82%) | 608 / 1,217 (49.96%) |

The path rule calls fewer trends. The apparent directional improvement on the small original sample does not hold across the 336,272 revised windows. Both indices had fewer state changes on the five-minute grid as well. Windows overlap and forecast only index direction. These data give no basis to change option trading eligibility.

### Reproduction

Run `tools/astra_path_study.py` with the local warehouse connection and `tools/astra_pullback_cadence.py /history /control/days.json` with the existing expiry inputs mounted read-only. Repeat the latter with `--anchored`. Local aggregate outputs in the release directory are `path-study.ndjson`, `s3-rolling.json` and `s3-anchored.json`. The December 23–24 journal review produced no eligible S1/S2/S6 reference to measure a timing gain. Use original quotes and receipt clocks for the next observation. Count missing inputs separately from a failed strategy.

## Checkpoint 5 · Installed application

Local source checkpoints are `9bce4a1d` (protocol), `149eff2` (paired studies), `10d48a8` (observers) and `f4a5b48` (paired charts). The installed release is `f4a5b482bb813e352e56e4791868b88b147d5ee4` with source SHA-256 `eaf6bcfe64049758ed337ad7af54c65346f5efd21cd255b008521a22a5f7dedd`. The strategy classifier blob is still `22c74d150ee40a5a3745bb39f78a895e785188e9`.

- The backend selection passed 1,802 tests against disposable Mongo. The one Node-dependent test skipped in Docker passed separately on the host. All 607 frontend tests passed across 56 suites.
- The paired release and rollback previews affected only backend and frontend. Installed build identity, served bundle, changed Python files and classifier matched. The companion services and all 12 checked December 24 documents and two signal snapshots matched before and after. The previous local release is `20261225-astra-watch`.
- On the December 25 closure, both index endpoints returned ENABLED with empty markers and OUTSIDE_SESSION context. Both proxied tick streams responded. S3 reported CLOSED on both indices. No live session or executable trade was observed.
- Playwright loaded the installed assets at port 3000 with isolated simulated data. All 16 markers opened the correct inspection across NIFTY CE and SENSEX PE pairs. The markers survived 1m/5m switching. Evidence is under `%LOCALAPPDATA%/AlphaForge/releases/20261225-astra-minute`, including `runtime-check.json`, `after.json`, `final-regression.log`, `full-jest.log` and `output/playwright`. No warehouse rows were copied for the release.
