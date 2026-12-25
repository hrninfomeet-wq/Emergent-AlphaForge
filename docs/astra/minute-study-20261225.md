# ASTRA · 1-minute confirmation and regime review

## Checkpoint 1 · locked comparison before scoring

Current baseline `6a00b20a`. The 15-minute master trend label compares only the first open, the close after ten minutes and the last close. Three aligned prices can coexist with a choppy path. The separate held-break structure and S3 baseline remain fixed for paired comparison.

Test one descriptive alternative, with no search. Keep the same 15 closed minutes. Require the medians of the three consecutive five-minute blocks to move in one direction, the last close to be beyond the middle median in that direction and the signed net move to exceed the root sum of squared one-minute moves. Report path efficiency as the absolute net displacement divided by total absolute movement. No rolling learning from P&L. No missing-minute interpolation.

Use both indices from 25 November 2024 through 24 December 2026. Compare the original trend and the alternative every minute between 09:30 and 14:55 IST. Count trend coverage, one-minute state changes, next five-minute directional hit and signed index change. Repeat on a fixed five-minute grid and split at 1 September 2026. Later history is a stability check, already examined. Separate final-candle diagnostics from first-available observations. No inference of fills, option return or independent samples from overlapping windows.

Keep the new description outside trade selection unless evidence on executable option decisions supports changing priorities. A lower rate of label changes alone cannot justify a trading filter. S1, S2 and S6 can show a one-minute experimental price result against the last qualified five-minute reference. Reuse original candles only and clear stale evidence. Keep the S3 rolling check separate from the original first-per-expiry comparison. No new order path.

## Checkpoint 2 · S3 timing

Rolling all 25 minutes forward on every close produced different setups and more exposure. Do not promote the rolling schedule. Test one final timing question without moving the original five-minute anchor. Freeze the original trend, ATM, pullback edge and opposite close. Require every completed resumption close to hold the level. Compare the chosen leg with its open and volume-weighted typical price through the completed part of that resumption, and the opposite with its fixed prior close. Both legs still need 15 original traded candles through the actual cut. Test only the first eligible decision, verify parity on full blocks, and keep identical pricing and stress assumptions. This additional diagnostic is exploratory.
