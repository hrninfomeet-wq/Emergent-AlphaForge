# Flow studies and ASTRA · 26 December 2026

**Keep both independent.** Test whether an existing ASTRA candidate has a firm, tradable bid and whether its option is responding to the underlying. Neither study earns a new strategy slot, confirmation, veto, alert or trade instruction. Leave the six strategies, classifier and S3 shadow unchanged.

## Checkpoint 1 · What the local journals show

Read-only aggregate of the AlphaForge research collections through 24 December 2026. Premium minute records cover 14, 16, 17 and 21–24 December. Book checks cover the same dates except the 14th. These are partial sessions and sampled one-lot paper outcomes. Net uses only closed attempts. Unpriced attempts carry no return.

| Study | Index | Attempts | Missed | Unknown | Closed | Positive | Net after fees |
|---|---|---:|---:|---:|---:|---:|---:|
| Flow v2 | NIFTY | 5 | 2 | 2 | 1 | 0 | −₹838.49 |
| Flow v2 | SENSEX | 3 | 2 | 1 | 0 | — | — |
| Flow v2 strict | NIFTY | 4 | 2 | 2 | 0 | — | — |
| Flow v2 strict | SENSEX | 3 | 2 | 1 | 0 | — | — |
| Order Flow | NIFTY | 20 | 8 | 0 | 12 | 4 | −₹208.48 |
| Order Flow | SENSEX | 20 | 10 | 0 | 10 | 4 | −₹548.59 |

- Group `premium_forward_trades` by `arm` (`flow`, `flow_chop`), symbol and state. All seven strict attempts share a decision time, symbol, token and expiry with ordinary Flow. The lone closed attempt was a NIFTY stop on 24 December. The 14th used `provider-gates-2`, later attempts used `stream-gates-3`. Pooling strict and standard would double-count opportunities.
- Count nested `trade` records in `book_paper_checks` version `book-pressure-1`. Of 42,840 checks, 35,577 reached the daily lock. All 4,278 checks on 21 December returned `spot_gap`. The eight attempts on 16 December lack a frozen `input_window`. Restricting to saved windows gives −₹269.56 over nine NIFTY closes and +₹108.26 over eight SENSEX closes. A single date reverses the SENSEX result.
- Recomputed each closed result as (sell bid − buy ask) × lot − fees and reconciled totals in paise. These records establish neither actual fills nor chart visibility. No new backtest was run.

## Checkpoint 2 · What each tool measures

**Premium Signals · Flow v2.** [Chart adapter](../../backend/app/chart_premium_flow.py) `flow_frame → FlowSource.read → selections → find_plans` evaluates closed one-minute prefixes on both 1m and 5m charts. Index mode ranks each side before loading option outcomes. Exact-option mode evaluates the requested eligible contract, which can differ from the index leader. [ChainBook.ranked](../../backend/app/premium_chain.py) requires three same-expiry snapshots received by the decision, 30–90 seconds apart by capture, latest capture at most 90 seconds old. It uses spot, strike, LTP, OI, IV, gamma, delta, theta, volume and two-sided prices and sizes. Snapshot receipt alone cannot establish when OI or Greeks changed.

The [`evaluate_flow` rules](../../backend/app/premium_flow.py) check a guarded pullback every five minutes from 12:05 through 14:30 IST, or a chain burst with spot displacement, premium strength and volume. Prior range and VIX add context. Strict mode adds `chop_test`. Replay uses reconstructed candles and `premium_chart.walk`. Live chart plans use `premium_flow_receipts`. The separate [forward journal](../../backend/app/premium_forward.py) uses `Forward.decide` and `quote_step` with an entry gate one minute after the decision and sized ask/bid checks. Chart markers and these paper attempts are different observations.

**Order Flow.** [book_paper.observe](../../backend/app/book_paper.py) samples every five seconds. `contract_pair` requires recent `premium_forward_quotes` for both ATM legs and matching dated contract terms. [book_pressure.window](../../backend/app/book_pressure.py) needs 30 seconds of continuous index and option WS frames on one connection. Provider frame time is `received_ts`, local availability is `ingest_ts`. Last-trade `ts` cannot certify the book. `assess` combines 20-second spot movement and volume, 10-second queue imbalance, weighted depth, bid persistence and opposite-leg weakness. `advance` waits two seconds after observation before sampling entry. [pressureView](../../frontend/src/components/charts/OrderFlow.jsx) hides pending and missed attempts, checks health, freshness and identity, and requires an active worker for open markers.

## Checkpoint 3 · Reuse without new upstream requests

1. **First measure liquidity.** For each existing candidate, record spread, one-lot size and bid persistence using already received frames. Test `imbalance`, `depth` and opposite-leg fade only with a complete matching window. Queue changes can reflect cancellations. Never infer aggressive buys. [Expiry quote windows](../../backend/app/option_engine/quote_window.py) collect only the final five seconds per cut. Neither those windows nor OHLC can recreate 30 seconds of depth.
2. **Then measure premium response.** With existing valid chain receipts, compare option gain with signed delta × spot change for the same dated strike. Keep missing data unavailable. [S2](../../backend/app/option_engine/strategies/directional.py) already uses OI rank, OI decline and opposite OI. Avoid a second OI vote, automatic strike changes, inferred covering or another regime filter. Preserve ASTRA field clocks and strict/local separation.
3. **Validate prospectively.** Freeze definitions before comparing identical candidate IDs with and without each diagnostic on later sessions. Count missing evidence, delayed eligible asks, limit misses, unknown exits and after-fee bid outcomes separately by index, expiry distance and strategy. Stress worse spreads and check whether any gain survives removing the best day. Use existing receipts and bounded rolling state, with no new subscriptions or archive. Keep all diagnostics outside the decision path.

Offline check at `f4be7ce7` passed 68 tests across `test_premium_flow.py`, `test_premium_forward.py`, `test_book_pressure_signal.py` and `test_book_pressure_execution.py`. These cover timing, identity, continuity and paper execution mechanics.
