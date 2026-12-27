# ASTRA opening range trials · 28 December 2026

**Keep both in paper observation.** NIFTY range reversal is the stronger candidate. A wider slippage check erased SENSEX’s small December gain. Neither rule had a majority of winning trades in December. Both depended on one strong day apiece.

## What is on the chart

- **NIFTY · Range reversal.** A completed five-minute bar closes below the first 15-minute low and the next closes strictly inside the range for CE. Reverse at the upper edge for PE. A wick alone does not qualify.
- **SENSEX · Range retest.** After a five-minute close above the opening range, the next bar touches the high and closes bullish above it for CE. Reverse at the lower edge for PE. The chosen premium must also finish above its own five-minute open.
- On either index ASTRA observes the first eligible setup per day between 09:35 and 14:30 IST. Both rules need two closes after the opening range, making 09:40 the earliest possible signal. No intra-minute calls were retained. Tick WATCH and the existing ASTRA signals remain independent.
- **Index + Option** and **Classic** display TEST BUY CE or TEST BUY PE on 1m and 5m charts. Only the exact option receives the matching marker. Click it to inspect the range, rationale, entry reference, stop, target, decision time and any recovered warm-up. Use **Test calls** to hide individual rules. Hiding does not change collection. Markers read “past” after 60 seconds. No voting, trading, alerts or automatic orders.
- Live evidence closes ten seconds after the boundary. The observer checks after 10.25 seconds and discards a late evaluation at 20 seconds. Markers attach to the signal candle. A five-minute confirmation displayed on 1m does not imply it was available at the open of that candle. Timing in a browser replay is simulated.

## Cost and concentration checks

All figures below are simulated rupees after modeled fees for one dated lot per independent attempt, with 65 units on NIFTY and 20 on SENSEX. DD measures the largest peak-to-trough fall at closed trades. “Wide” substitutes 0.5% adverse movement per side rounded up to a tick. It is a sensitivity check added after selection. “Delayed” shifts entry one more full minute. The two-tick and wide comparisons keep the original trade set and exit times.

| Index | Period | Wins / priced | Net | Two ticks | Wide | Delayed | Excluding best day | DD | Max losing streak |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| NIFTY | Oct | 5/13 | 6,407.49 | 6,323.05 | 5,313.07 | 5,506.84 | 999.42 | 7,735.50 | 5 |
| NIFTY | Nov | 9/14 | 16,058.73 | 15,967.79 | 14,707.83 | 15,531.40 | 11,089.10 | 6,588.84 | 2 |
| NIFTY | Oct-Nov | 14/27 | 22,466.22 | 22,290.84 | 20,020.90 | 21,038.24 | 17,058.15 | 7,735.50 | 5 |
| NIFTY | Dec | 5/12 | 2,339.05 | 2,261.06 | 1,397.25 | 4,204.77 | −1,840.36 | 9,805.56 | 7 |
| NIFTY | All | 19/39 | 24,805.27 | 24,551.90 | 21,418.15 | 25,243.01 | 19,397.20 | 9,805.56 | 7 |
| SENSEX | Oct | 5/12 | 392.25 | 368.27 | −546.04 | 670.39 | −4,317.76 | 7,995.00 | 5 |
| SENSEX | Nov | 6/10 | 8,697.70 | 8,677.72 | 7,645.55 | 9,611.09 | 3,594.79 | 7,891.97 | 3 |
| SENSEX | Oct-Nov | 11/22 | 9,089.95 | 9,045.99 | 7,099.51 | 10,281.48 | 3,987.04 | 11,662.08 | 6 |
| SENSEX | Dec | 5/12 | 1,035.64 | 1,011.67 | −45.54 | 2,703.35 | −4,783.64 | 4,468.97 | 3 |
| SENSEX | All | 16/34 | 10,125.59 | 10,057.66 | 7,053.97 | 12,984.83 | 4,306.31 | 11,662.08 | 6 |

October 1 through November 30 supplied 39 regular sessions per index. The later sample was December 1–24, 18 sessions per index. The full period covers 57 sessions per index. Of 74 eligible attempts, the October 27 NIFTY open was outside the plan and 73 could be priced. On December 14 the warehouse lacked the NIFTY 25,950 and 25,900 option pairs for December 15 expiry. Three potential boundaries at 09:45, 11:05 and 11:45 lacked price evidence. These are opportunities within one day, not three independent trades. Upstox returned HTTP 401 during recovery. No substitutions or invented Greeks.

December’s two groups of 12 trades include overlapping dates and correlated indices. Summing only to diagnose concentration gives ₹3,374.69. Removing the shared best day of December 4 leaves −₹614.25. This arithmetic does not model portfolio exposure or imply achievable returns.

## How the shortlist was locked

The protocol was fixed in commits `0b6ab807` and `6c70b64c`. For each index and rule, compare the plain version against a version requiring the chosen option to rise during the last five minutes. Of versions with at least ten priced attempts and positive net under both cost assumptions, take the highest two-tick result, plain on ties. Commit `64a39336` locked the nine selected combinations before looking at their December results. Require five priced December trades with positive base and two-tick net, plus a positive full-period result without the best day. No swapping a loser for the alternative variant.

The 40 combinations are related tests, including many overlapping trades. December had already been used in other ASTRA research. This split limits some fitting but cannot establish a durable edge. Only future observations can add genuinely new evidence. The full study was repeated after removing rejected implementations. A second calculation from raw inputs independently matched all 74 attempts, including exact expiry, side, clock, lot, charges and modeled exits.

### Screen by rule and index

The two training columns show the number priced followed by two-tick net. December shows count, base net and two-tick net for the locked version only. A dash means the rule did not enter that round. Rejected experiments have no runtime registration or dormant implementation. Existing SMC, ICT, Flow and ASTRA features were preserved.

| Pattern | Index | Plain | Rising | Selected | December | Decision |
|---|---|---:|---:|---|---:|---|
| Opening break | NIFTY | 38 / −72.11 | 38 / −72.11 | — | — | Cost screen |
| Opening break | SENSEX | 38 / −225.71 | 38 / −225.71 | — | — | Cost screen |
| Range retest | NIFTY | 25 / 36,307.42 | 24 / 34,825.81 | Plain | 10 / −5,066.19 / −5,131.13 | Loss |
| Range retest | SENSEX | 23 / 8,196.39 | 22 / 9,045.99 | Rising | 12 / 1,035.64 / 1,011.67 | Paper only |
| Range reversal | NIFTY | 27 / 22,290.84 | 28 / 21,948.57 | Plain | 12 / 2,339.05 / 2,261.06 | Paper only |
| Range reversal | SENSEX | 27 / −1,877.48 | 27 / −1,934.50 | — | — | Cost screen |
| EMA pullback | NIFTY | 34 / 25,384.77 | 34 / 22,255.68 | Plain | 17 / −13,348.50 / −13,458.90 | Loss |
| EMA pullback | SENSEX | 32 / 11,426.93 | 32 / 11,510.67 | Rising | 18 / −1,128.63 / −1,164.59 | Loss |
| Supertrend flip | NIFTY | 24 / 14,482.73 | 24 / 14,482.73 | Plain | 11 / −273.55 / −344.98 | Loss |
| Supertrend flip | SENSEX | 24 / 7,433.09 | 24 / 7,433.09 | Plain | 12 / −7,539.23 / −7,563.20 | Loss |
| RSI reversal | NIFTY | 36 / −18,817.68 | 36 / −18,817.68 | — | — | Cost screen |
| RSI reversal | SENSEX | 31 / −20,725.97 | 31 / −20,355.93 | — | — | Cost screen |
| Sweep reclaim | NIFTY | 37 / −6,583.52 | 13 / −3,864.79 | — | — | Cost screen |
| Sweep reclaim | SENSEX | 36 / −34,191.45 | 13 / −7,766.96 | — | — | Cost screen |
| Displacement gap | NIFTY | 39 / 19,239.66 | 39 / 9,847.75 | Plain | 17 / −15,776.42 / −15,886.84 | Loss |
| Displacement gap | SENSEX | 39 / −3,251.26 | 39 / −12,110.69 | — | — | Cost screen |
| Gap continuation | NIFTY | 12 / 6,030.51 | 12 / 6,030.51 | Plain | 3 / 2,886.42 / 2,866.93 | Too few |
| Gap continuation | SENSEX | 10 / −8,157.52 | 10 / −394.25 | — | — | Cost screen |
| Gap reversal | NIFTY | 1 / 3,134.97 | 1 / 3,134.97 | — | — | Too few |
| Gap reversal | SENSEX | 3 / 8,298.63 | 3 / 8,007.27 | — | — | Too few |

## Reference material and adaptations

Published ideas supplied starting rules. All performance figures above come from the local study, independent of any source’s return claims.

- The 15-minute range and five-minute confirmation follow [Veloce’s opening-range example](https://velocex.si/blog/opening-range-breakout-backtest/). The failed break and retest rules operationalize [Groww’s price-action discussion](https://groww.in/blog/how-to-benefit-from-price-action-trading-strategies). The option confirmation and exits are local choices.
- The EMA20 bounce uses spot and a subsequent close through the bounce candle. The [Quantsapp pullback study](https://www.quantsapp.com/backtesting/strategies/vwap-ema-crossover-and-vwap-pullback-scalp) also discusses VWAP. No spot index volume was invented. The separate ATR10 × 3 Supertrend flip and RSI14 recovery through 30 or 70 use [Veloce’s indicator examples](https://velocex.si/blog/supertrend-and-rsi-strategy-backtest/). Indicators restart daily.
- One-minute tests used the app’s previous 12-bar extreme with penetration of 0.1 prior ATR and a 0.8 ATR reclaim body, or a three-candle gap with a 1.5 ATR middle body occupying at least half its range. See [TrendSpider’s ICT terminology](https://trendspider.com/blog/ict-basics-a-beginners-guide/). Actual intra-minute order cannot be recovered from OHLC bars.
- The continuation test required a gap of at least 0.3% and an opening-range break in its direction. The reversal test used a 0.3–0.8% gap and a contrary opening candle followed by a range break toward the previous close by noon. Adapted from [Groww’s gap-and-go](https://groww.in/blog/gap-and-go-strategy) and [Research & Invest’s gap fade](https://researchandinvest.com/algo-trading/gap-fade-strategy).

## Replay and forward validation

The study uses stored 1m index and option candles with available dated supplements. Historical close availability is assumed, without proof of contemporaneous receipt. Take nearest-expiry ATM with the lower strike on a tie. Require both contracts and five consecutive traded option minutes. Use a hard stop reference 20% below and target 40% above the decision premium, each rounded up to a tick. Buy at the next full minute open following the decision plus one adverse ₹0.05 tick. Skip if outside the plan. A stop touch takes precedence if both thresholds occur in one candle. Exit at the next open after a touch or the 15:10 open, minus one tick. Apply the app’s dated exchange charges and ₹20 brokerage per order. No quote spread, queue or execution is claimed. Later gaps stay unpriced.

The installed build is `67f06d28`. The paired frontend and backend were checked against the release image IDs and source fingerprint. The prior observation overlay, classifier and 12 saved evidence records matched the preflight. The runtime writes only the dedicated paper journal with 55-day expiry. The five local research outputs were registered for removal on 22 February 2027, 56 days after creation. No raw price archive was added to Git.

For the next session, reconnect Upstox before preparation. Compare the first new event for each symbol against the exact option and both displayed times. Keep missing cuts, no setups, and out-of-plan opens separate. From the receipts worktree after 15:30 IST, run `python -B tools/astra_forward_score.py YYYY-MM-DD`. The offline checker reads the local observation API and exact warehouse path. It never regenerates a signal. Money fields are in paise. An empty response alone does not distinguish feed gaps from a quiet day. No automatic promotion or retuning.

The retained modules can be replayed with `python -B -m scripts.astra_forward_study START END SUPPLEMENT_FOLDER NEW_OUTPUT` from the backend folder with the local Python environment and warehouse running. The report preserves aggregate results for rejected ideas so they can stay out of the app.

## Live checks for 28 December

The existing 16-check heartbeat uses the original single hidden browser. First confirm the active login covers the market session and that its feed produces fresh sealed inputs. A login before the daily expiry can be valid overnight and expired at market open. Check at 08:23 and 08:52 IST.

The helper in `tools/astra_forward_monitor.cjs` checks the two local experiment feeds at five-minute boundaries plus 22 seconds, starting at 09:40. This delay only applies to verification. The regular chart receives calls independently. When a new event appears, the helper requests the two local 1m monitor series. It requires the exact contract, marker candle and original decision clock. It opens an isolated context on the installed chart page, supplies those local snapshots, checks the actual marker on each canvas, hovers for the candle time and OHLC and clicks through to verify the contract, reference, stop, target, reason and timing. No normal trading API, profile, account data or stream subscription is used for these checks. A fresh result proves the installed rendering path in this controlled view. It cannot prove what was visible on an operator's own screen. This companion check does not post timing receipts.

Read `%LOCALAPPDATA%/AlphaForge/astra-checkpoints/2026-12-28/forward.ndjson` alongside the timestamped summaries in `forward/`. From the receipts checkout run `& "../Emergent-AlphaForge/.venv/Scripts/python.exe" -B tools/astra_forward_checkpoint.py 2026-12-28 --save` once per heartbeat. The summary matches server observations to the local chart checks and reports price mismatches separately. Missing journal boundaries, unavailable sealed data, a complete no-setup day and unverified charts are different outcomes. After 15:45 the same command scores original calls through the existing paper checker in paise. No entry qualifies before the planned open. Keep missing paths and actual fills separate. The monitor closes at 15:31 and the existing heartbeat ends with the 15:52 report. No new scheduled job is needed.
