# F · Expiry research for S3 and S4

[Evaluator](../../backend/app/option_engine/strategies/expiry.py) · [Forward model](../../backend/app/option_engine/expiry_greeks.py) · [Synthetic fixtures](../../tests/test_astra_expiry.py)

**Offline only.** These hypotheses use sealed observations. A candidate is a request for the simulation to check the actual dated master, execution book, risk and timing. The evaluator opens no connection, initiates no order and supplies no fees, sizing or fill guarantee. Synthetic examples do not establish data availability or an edge.

## Replay contract

Call `evaluate(name, session, minute, expiry, frame, previous)` once per closed IST minute boundary, starting at 840 (14:00). Use `S3` or `S4`, a `Session`, its pinned front listing date, and an empty dictionary on the first call. Pass the previous JSON result unchanged thereafter. Both studies require a regular session and expiry equal to the session day. A weekday alone cannot establish the expiry.

Every result includes `reason`. Only a fresh trigger includes `candidate` with `side`, `contract_key`, `stop_paise` and neutral `conviction_bps=10000`. Candidate stops are indicative, using the observed ask and rounding up to the contract tick. The caller must recompute the percentage floor at the simulated fill, enforce one accepted S3 attempt per side, handle all execution and apply the tighter portfolio controls. A gap in the paired traded minutes, changed contract identity or missing anchor invalidates continuity. Start a new complete replay to recover. Unknown Greek or bid evidence blocks that evaluation without fabricating a price.

### Input fields

All prices, premiums and strikes are positive integer **paise**, including index values scaled by 100. Quantities are integer units. Times are Unix milliseconds. Every frame and its underlying evidence must have been available by the simulated decision. The evaluator enforces the upper bound of minute end plus ten seconds. If the caller decides earlier it must also check `received_ms <= decision_ms`.

| Field | Required evidence |
| --- | --- |
| `symbol, session, expiry, variant, end_ms, received_ms` | Match the session and minute. Variant is `close` or S3-only `bid`. Keep variants in separate replays. |
| `spot_paise, spot_ms, vix_bps, vix_ms` | Entry observations at most five seconds old. 1550 means VIX 15.50. |
| `opening` | At 14:00 supply the complete range with `start_ms` 09:15, `end_ms` 13:55, `minutes` 280, `complete=true`, `open_paise, high_paise, low_paise, close_paise, received_ms, vix_bps, vix_ms`. Also supply `pre_end_ms` 14:00, `pre_close_paise` and `pre_received_ms`. Each aggregate must be received within ten seconds of its own cutoff. The initial observation stays frozen. |
| `terms, master_ms, universe_complete` | Complete dated front ladder, at most 4,096 terms, known that session by bar end. Each term carries `instrument_key, contract_key, side, strike_paise, tick_paise, lot_size`. Contract key equals the venue token plus `|` and the expiry date. Duplicates and contradictory pins fail. |
| `books[contract_key]` | `bid_paise, ask_paise, bid_qty, ask_qty, quote_ms, received_ms`. Both sides must cover one lot. Require lawful ticks, no crossed prices, at most 3% relative spread and at most one second of age. Include closer OTM candidates on scans. S4 also needs both legs at the nearest listed ATM strike, ties to the lower strike, plus positive `oi` and actual update `oi_ms` on both pinned contracts. |
| `bars[contract_key]` | From 14:01, both pinned legs need positive-volume final candles with `start_ms, end_ms, received_ms, final, open_paise, high_paise, low_paise, close_paise, volume`. Use traded volume for this minute. |
| `expiry_ms` | S4 requires the session's dated options close according to `session_spec`. The pricing clock uses the actual remaining fraction of a 365-day year. |
| `position` | Optional caller evidence with `contract_key, entry_paise, filled_ms` and `peak_paise` for the S3 climax exit. Suppresses further candidates. The caller owns peak tracking, targets, trail, partial fills and square-off. |

The frame producer is responsible for authenticating membership, missing observations, timestamps, volume, finalization and feed completeness. A declaration in a synthetic frame cannot establish those properties for the deployed feed.

## S3 · Two separate reclaim tests

- At 13:55 the range divided by the open must be at most 0.9% NIFTY or 1% SENSEX. Require VIX at most 15.5 at the filter, the anchor and the entry cut. Absolute displacement from the open through each filter close must be at most 1.2% for S3 and 1% for S4.
- Pin the nearest OTM call and put in the midpoint band ₹10–20 NIFTY or ₹25–50 SENSEX. Refresh on 14:00, 14:10, 14:20, 14:30 and 14:40. A changed pair starts new histories. New entries end before 15:00.
- Strict pivots compare two completed bars on either side. Record the pivot boundary, the second right-hand bar boundary and its receipt. Require four alternating pivots, high then low then lower high then lower low. Discard ambiguous simultaneous high and low pivots. Use only the structure confirmed before the current bar.
- Both branches require the opposite leg to post a lower low than the prior five bars or a closing decline of at least 15% from three bars earlier.
- **Close** requires a fresh cross above the older high with at least twice the mean volume of the previous 20 completed minutes. The current bar never contributes to its own baseline.
- **Bid** requires a new crossing of the older high plus ₹1.50 NIFTY or ₹3 SENSEX. Supply `tape[contract_key]` with `complete=true, drops=0, connection, through_ms, events`. A maximum of 512 ordered events must cover the measured hold through the current book. Each event is a book plus `connection, sequence, snapshot=false`. Show a below-threshold bid first. Require contiguous source sequence, no changes of connection, strictly increasing provider and receipt times, gaps at most 500 ms and at least two uninterrupted seconds above or at threshold on both clocks. The entire observed suffix follows availability of both closed legs. A dip resets the hold. An ordinary sampled quote archive cannot prove this condition.
- The initial stop uses the higher of the latest swing low minus ₹1 and 65% of entry. The optional EMA5 exit requires a previously recorded post-fill volume climax of at least three times the prior mean and a peak above 2.5 times entry. Monitoring with a supplied position continues after entry cutoff until the caller's 15:18 timer.

## S4 · Discounted forward and uncertainty

Pin the nearest OTM pair once at 14:00 in ₹3–10 NIFTY or ₹8–25 SENSEX. Require the same compression and VIX cap. New entries end before 14:50. Require both OI observations within 240 seconds and at most one second apart. The selected side must have strictly higher OI.

Use the reference annual rate of 6.5% as a fixed research parameter. With discount factor `D=exp(−rT)`, infer `F=K+(C−P)/D` from synchronized same-strike ATM mids. Retain the paired bid/ask forward interval and require both central ATM inversions to agree. Reject expired or near-singular time, prices outside the discounted intrinsic and upper bounds, unbracketed volatility, low vega, convergence failures or nonnegative theta.

The pure solver uses at most 56 bisections on [0.0001, 5], with residual at most one millionth of a tick and final volatility bracket width at most 1e−9. It checks fixed-forward calendar theta per day against a one-second symmetric time difference. Report forward delta separately from spot delta. The larger absolute decay must win by at least 1.20 at mid and when its smallest tested decay is compared with the opposite's largest. Test each book edge at both parity endpoints and their midpoint. This finite sensitivity grid does not guarantee an interval bound. No observed-drift or synthetic Greek fallback is eligible.

Require a fresh close above the last confirmed high or a new rise of at least 30% over the **prior** post-14:00 low with volume at least 2.5 times the previous 20-bar mean. Use a 50% stop floor. The simulation must independently enforce the micro-budget.

## Reproduce offline

From the integration root in PowerShell, use the sibling virtual environment and an unreachable database URL. These tests use only fabricated evidence.

```powershell
$env:PYTHONPATH = "backend"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:MONGO_URL = "mongodb://127.0.0.1:1"
$env:DB_NAME = "offline_s5_tests"
& "../Emergent-AlphaForge/.venv/Scripts/python.exe" -B -m pytest -p no:cacheprovider -q tests/test_astra_expiry.py
```

The callable fixture `expiry_frames(session, name="S3", side="CE", variant="close")` supplies minutes 840 through 861. Use the last frame for the trigger and its dated terms and books for integration. Both directions and indices are covered. The first 20 bars warm the volume average after pinning. No earlier contract history is borrowed.
