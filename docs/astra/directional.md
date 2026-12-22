# Offline directional setups

**Confirmed:** [The evaluator](../../backend/app/option_engine/strategies/directional.py) accepts one sealed frame for one index and one strategy. [Synthetic tests](../../tests/test_astra_directional.py) cover both sides of NIFTY and SENSEX. There is no provider, database, order or scheduler dependency in this evaluator. It does not enable the observer.

## Running a fixture

From the integration repository root on this workstation, run the isolated file without starting any services.

```powershell
$env:PYTHONPATH = 'backend'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:MONGO_URL = 'mongodb://127.0.0.1:1'
$env:DB_NAME = 'offline_s5_tests'
& '..\Emergent-AlphaForge\.venv\Scripts\python.exe' -B -m pytest -p no:cacheprovider -q tests/test_astra_directional.py
```

The [scenario builder](../../tests/test_astra_directional.py) supplies complete input examples. Its dates, tokens, chain, OI, volumes and prices are invented for tests. The first-session cycle fixture uses a synthetic previous boundary. Do not use it to infer exchange expiries or performance.

```python
from app.option_engine.strategies.directional import evaluate
from tests.test_astra_directional import NIFTY, scenario

state = {}
for minute, frame in scenario("S1", NIFTY, NIFTY.day, "CE"):
    state = evaluate("S1", NIFTY, minute, NIFTY.day, frame, state)
    print(minute, state["reason"], state.get("candidate"))
```

The fixture's last S1 bar closes at 09:45 IST, S6 at 09:55 and S2 at 11:00. Each eligible side closes at 11,000 paise. Synthetic ATM is 25,000 NIFTY or 82,000 SENSEX. The CE and PE token suffixes are 101 and 102. Use the actual dated listing, tick, size, freeze quantity and a subsequent executable quote in a wider replay.

For integration tests, explicitly enable the intended strategy in the **offline** settings. [Policy](../../backend/app/option_engine/policy.py) defaults to S5 alone. Provide a separately timestamped regime. For S1, use two consecutive expanding paired closes with aligned breadth. For S6, use a permitted divergence without an aligned trend. For S2, provide a regime allowing a squeeze. The parent enforces VIX, adaptive midday, no-entry intervals, capital, cooldown, arbitration, quote screening, fill delay, ticks, time exits and execution. An eligible setup can still be vetoed.

## Frame contract

Call `evaluate(name, session, minute, expiry, frame, previous)`. Use the existing `Session`, ISO dates, IST minutes since midnight, integer Unix milliseconds, and integer paise for **all OHLC, spot, futures and premiums**. Listed strikes and strike steps are in index points. Pass the last independent result for this strategy and index, starting with `{}`. Use completed five-minute boundaries. Repeated, older or intervening calls never re-emit a candidate. A new day needs fresh evidence.

| Field | Required meaning |
|---|---|
| `schema`, `symbol`, `session`, `expiry` | `astra-directional-1m-v1`, exact index, session date and externally pinned front expiry. |
| `end_ms`, `received_ms` | Matching close and sealed receipt. Every used minute must be final within 10 seconds of its own close and available by the frame receipt. The caller must wait for the receipt. |
| `master_ms`, `chain_complete`, `strike_step` | Master known by the open, complete ladder attestation set to true and a positive integer spacing. Both sides required at every strike. |
| `terms` | List of unique option rows with `symbol`, `instrument_key`, `contract_key`, `expiry`, `side`, `strike`, `tick_paise`. Dated key is token followed by a vertical bar and ISO expiry. S1 needs signed `delta_bps`, `delta_ms` within the last minute through close and `delta_received_ms` by the cut. |
| `future` | Same symbol, token, dated key, independent futures expiry and `front=true`. Pin this future for the session. |
| `bars`, `volume_mode` | Map each required series key to its complete one-minute list from 09:15. Use `minute_delta`. The spot key is `session.index_key`. Futures and options use dated keys. |
| Each minute | `key`, `end_ms`, `received_ms`, `final=true`, `open`, `high`, `low`, `close`. Traded series require positive incremental `volume`. No spot volume is used. |
| S1 `prior_close` | Previous official spot close in paise, required before 10:15. |
| S6 `basket` | Exact `symbol`, `session`, `version`, `known_ms` by the open, corporate actions reconciled via `adjusted=true`, five distinct dated cash-series `keys` in the matching venue. Include their synchronized bars. |
| S2 `cycle` | Externally sourced `previous_expiry`, `expiry`, first exchange-session `anchor`, `known_ms` by open, `history` mapping all earlier cycle sessions to exact contract minute lists. Prior sessions must cover every regular options minute. |
| S2 `oi` | `current` and `prior` maps keyed by dated token. Each row has matching `contract_key`, positive `value`, provider `updated_ms` and `received_ms`. Compare close against 15 minutes earlier. Source age at each endpoint must be 0–240 seconds with receipt by that endpoint's cut. |
| Optional `position` | Filled `contract_key`, `entry_paise`, original `stop_paise`, `filled_ms` strictly after the setup receipt, boolean `partial_filled`. Optional `bid_paise` and `bid_ms` from the current cut support a partial hint. |

A stable manifest and matching overlapping prefixes detect rewrites on repeated calls. The frame producer remains responsible for provenance, completeness, provider timestamps, membership, historical eligibility and expiry pinning. A declaration cannot prove these were available live. Rebuilding full prefixes favors inspectability over throughput. The evaluator has no live or streaming adapter.

## Decisions and limitations

- **S1** freezes nearest listed ATM at 09:30, breaking ties lower. A move strictly beyond two steps resets the pin. Require three subsequent closes, two consecutive straddle closes above the sum of the two own session VWAPs, positive two-bar expansion, premium gap at most 7% or 20% on expiry and chosen-leg contribution of at least 65% of absolute two-leg change. This contribution definition and the early 0.75% gap delay are conservative research choices. Future VWAP and the first 15 minutes' high or low must agree. Require opposing leg positions around their own VWAPs. Screen current ATM then one ITM using signed delta magnitude 0.50–0.60. Keep the original pair for the two-close thesis exit even after a new ATM. After a confirmed partial, protect entry plus two ticks and trail under the greater of 5m EMA9 and own VWAP once warm.
- **S6** compares spot and each of five cash members with their own prior six completed bars. Reject double breaks. A high break requires at most two above VWAP and at most one new high. A low break requires at least three above VWAP and at most one new low. Freeze ATM, level, wick and opposite range boundary. Confirm only on the next two closes, maintaining the original breadth test, failed break, option above its own VWAP, futures approaching VWAP and target still ahead. An opposing break, missing frame, changed basket or elapsed window clears the arm. Wick invalidation uses 5 NIFTY points or 15 SENSEX points. The partial hint requires a wholly post-fill futures bar crossing the previous completed VWAP. The opposite boundary is a close-based exit after the partial.
- **S2** tests the future-aligned side after the 5m EMA20 warmup. Compare ATM and adjacent OTM and verify both opposite series. Rank the full same-side chain by OI with dated identity breaking ties. Require a top-three rank, at least a 3% OI fall, a reclaim of both VWAPs or first qualifying bounce, positive body and close in the top 35%. The one-tick bounce tolerance is a research choice. Current volume must reach 1.5 times the **previous** 20 completed five-minute bars. Earliest eligibility is 11:00. Opposite matching-tier OI growth of at least 4% raises conviction from 7,500 to 10,000 basis points. Missing booster evidence leaves reduced conviction. A 5% OI rise exits the thesis. Missing OI after fill flags deterioration. After a partial, trail at breakeven or a confirmed two-left/two-right pivot low minus one tick, whichever is higher.

VWAP uses the cumulative one-minute HLC3 × volume proxy for each individual series. EMA starts at the arithmetic mean of the first complete window. No pre-open bars, spot volume, interpolated OHLC, replacement tokens, retrospective quotes or receipt-age-only OI are used. Nonuniform ladders, sparse volumes and nonstandard historical sessions are deliberately unsupported.

Every transition carries `reason`. Only a fresh setup adds `candidate` with side, dated key, indicative `stop_paise` and `conviction_bps`. The separate result field `structural_stop_paise` is the traded bar's low or own VWAP, whichever is lower, less two ticks, rounded upward and floored at zero. S6 uses zero. At actual fill the parent must recompute the higher of this level and the tick-rounded premium floor of 82% for S1 or 80% for S2/S6. Reject nonpositive risk. Full thesis exits, half-size hints and trail hints use `exit_reason`, `partial_bps` and `trail_paise`. The parent owns monotone stops, executable depth and actual lot rounding. The S1 and S2 half-size thresholds use 1.2R and 1.5R measured from the fill and original stop. A missing observation does not imply a fill, a zero loss or a completed exit.
