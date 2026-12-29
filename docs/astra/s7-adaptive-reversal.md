# S7 · Adaptive Reversal

S7 is a SENSEX option-buying study. Its only output is a saved shadow observation and a chart marker. S1–S6 keep their existing settings and arbitration. S7 cannot generate an order, an executable plan, an ASTRA trade notification, a fill or a P&L entry. The separately scheduled December desktop alerts are independent.

## Find the marker

Open Charts and select SENSEX on a one-minute or five-minute chart. Enable ASTRA Live. In ASTRA strategies, leave **S7 · Adaptive Reversal · SENSEX shadow markers only** checked. In Journal → ASTRA → Filters and alerts, select SENSEX, Both sources and the desired direction. S7 is visible by default. The S3 shadow control is independent.

A purple **S7 SHADOW BUY** label identifies the original strike and CE or PE. Select the label for the observed best ask, protective bid level, two target bids, SENSEX invalidation and evidence. On the matching option, the contract token, strike, side and expiry must all match. A five-minute chart displays the one-minute decision in its containing candle. Historical playback only exposes observations known at the cursor. It never regenerates signals using later candles.

## Conditions

1. The observer uses the nearest listed SENSEX expiry from the dated contract master, including pre-expiry sessions. It operates on normal trading days. Sixteen completed one-minute spot candles allow the first decision at 09:31 IST. The last decision window ends at the regular derivatives close, 15:30 IST.
2. For a call, the test bar makes or matches a 15-minute spot low. The following bar holds the low, closes above the test high and above its own open. For a put the logic is reversed. A fresh spot quote must still confirm, with no recorded invalidation in the current decision minute.
3. On each spot turn, inspect all available strikes in the recorded chain. Both exact leg IDs must agree with the dated master for six consecutive snapshots. Over five minutes, OI must fall on the option being considered and rise on the other side at that strike. Cumulative traded volume must increase. A positive spread at most 1% of ask and at least one lot on each side are required. Tighter spreads and greater recent volume determine read order. There is no strike count or fixed premium cutoff.
4. Before the two reversal bars, use ten contiguous minutes with at least six traded minutes including the last one. The option dips below the preceding close. Its bullish confirmation holds that low, closes above the test high, recovers at least the median traded one-minute range and has at least the median traded volume. The drawdown from the preceding ten-minute high is recorded only for context. A shallow and a deep reversal can both qualify.
5. The current bid must still clear the test high and retain the median recovery. Both spot and book must be fresh within five seconds. The order book uses an existing WebSocket frame or a recent local chain capture. The latter records local capture time and cannot establish exchange age. A 12% stop and +20% and +30% targets use the observed ask and round up to the ₹0.05 grid. Exits are bid references. A changed market can invalidate every price.

## Data and checks

The shared ASTRA observer and live view must be active. The worker uses AlphaForge's existing authenticated data reads, with the shared request budget, only for matching options. It does not create subscriptions. Rate limits, missing frames, provider gaps, late data and incomplete candles can leave contracts unverified. Silence cannot establish market coverage. Closely related strikes can fire together.

The worker records distinct observations in `astra_s7_reversals` by session, minute and dated contract. The `worker` document reports its last check. The chart endpoint adds these receipts only to `shadow_events`. Missing or corrupt observations do not create live calls. Inspection never re-runs the strategy.

Use `tests/test_astra_s7.py` with a disposable MongoDB. The isolated tests supply synthetic market data at the provider boundary, exercise the worker and journal, and query the ASGI chart endpoint with and without a historical cutoff. The chart suites cover both sides, cursor timing, contract mismatches, overlapping labels, marker visibility and pinned details. This validates mechanics. Measuring profitability requires forward, out-of-sample bid/ask observations with costs and handling of missing or stale data.
