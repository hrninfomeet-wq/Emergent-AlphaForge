# Index option expiry settlement

Applies to AlphaForge's supported index underlyings from 7 December 2026. Times are IST. Source integration and installation are separate steps. This change does not authorize a deployment.

## Exchange facts and pricing

[SEBI §§4.2.4–5, 4.9 and 6](https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792079571420.pdf) apply across recognised exchanges. The [NSE FAQ](https://nsearchives.nseindia.com/web/mediaattachment/2026-11/FAQs_for_CM_and_FO_FOR_CAS_2.0_20261109152618.pdf) describes the revised cash and derivatives sessions. [Upstox Feed V3](https://upstox.com/developer/api-documentation/announcements/cas-expiry-settlement-changes/) introduced the feed fields on 11 December. Missing feed history between these dates cannot establish a tradable signal.

| Regular session | NSE NIFTY and BANKNIFTY | BSE SENSEX |
|---|---|---|
| Settlement segment | NSE_FO | BSE_FO |
| Underlying for final cash exercise | Index based on constituent VWAP over 15:00–15:30 | Same method, BSE observations |
| Expiring index contract | Stops at 15:30 | Stops at 15:30 |
| Later-dated contract | Stops at 15:45 | Stops at 15:45 |
| Evidence for final | Dated NSE derivatives bhavcopy | Dated BSE derivatives bhavcopy |

Use the actual listed expiry, including holiday shifts. The cash auction runs 15:30–15:40. Cash close, a VWAP of index candles, futures, the last option trade and the option close cannot establish the exercise amount. The exchange applies the index methodology to constituent prices. AlphaForge uses the published result. It does not recreate basket weights or impute missing constituent trades.

With final index value S and strike K, a call pays max(S − K, 0) and a put pays max(K − S, 0) per unit. Multiply by quantity for the cash credit. Subtract the entry debit and applicable charges to calculate long P&L. Missing evidence stays unpriced. A verified OTM option pays zero.

## Audit and operating behavior

| Area | Result and implementation |
|---|---|
| Shared feed | `upstox_stream.py` decodes LTPC field 6 and MarketInfo field 4. Separate events carry the provider frame time, local receive time and segment status update time. A CTS-only update cannot refresh a quote, trigger a trade or change the premium tape. |
| Data availability | `settlement.py` uses local receipt for availability. It rejects future, late, wrong-day and out-of-order observations. The 60-second freshness limit is an application policy. A pre-close indication expires at the cutoff. The segment status is supplementary during 15:30–15:45, cannot reopen a contract and cannot confirm the price. |
| Confirmation and recovery | `settlement_store.py` checks the exchange, segment, business and trade date, symbol, IDO instrument type and actual expiry. All matching CE/PE rows must agree on `SttlmPric`. Only a validated public daily file can create a final. The NSE FOSett OPTIDX expiry column is blank even in the example. That file alone cannot establish a listed expiry. |
| Storage and replay | `index_settlements` keeps first receipt. The worker checks recent contract dates, watched expiries and open paper holdings. Missing files retry at 15-minute intervals. Imported finals become visible when received, including on a later day. Baseline and required subscriptions follow the tick persistence setting for indications. Without persistence, prior intraday observations can be unavailable after restart. |
| Chain and charts | Charts → Option chain keeps ATM on spot, shows CTS independently, uses the final for terminal ITM shading and displays per-unit settlement next to LTP. Cockpit and Live Signals share the reference. Charts → Indicators → CTS VWAP is opt-in for supported intraday index tiles. Amber circles show observations and blue squares show finals. `GET /api/settlement/history?symbol=NIFTY&as_of_ms=…` filters receipts before sampling. Replay and historical date jumps cannot see later receipts. |
| Engines and strategy builder | Spot signals and ATM selection retain their inputs. Option execution keeps bid, ask and premium. The builder's authoring rules flag unsupported CTS triggers or automatic exercise instructions. Existing intraday rules, risk windows and early exits remain in force. No new trading strategy is enabled. |
| ASTRA and scalping | ASTRA book simulation and bid tracking reject post-cutoff fills. Scalping checks the actual contract on entry, exit, replay and simulated fills. A missing executable exit remains unresolved. |
| Backtest, optimizer and warehouse | Paired option and premium momentum simulations check decision time. A standing stop can trigger in the last minute, but a decision based on its completed close arrives too late. Unpriced exits stay outside paired metrics. Capture, audit and coverage use contract-aware windows. A regular expiry has 375 tradable one-minute starts, versus 390 for later expiries. |
| Risk, orders and Greeks | The shared feed and risk supervisor continue through the later session. Guard, square-off, reprice, conditional engine and broker send checks respect the contract cutoff. A same-month SENSEX monthly symbol without a day needs a resolved date to trade in the split window. Portfolio Greeks use IST time to cutoff and skip expired index options. Broker MTM, orders and fills stay authoritative. |
| Paper and accounting | New entries freeze terms. Legacy recovery checks the linked signal, identity, direction and any stored expiry. A known expired holding awaits the official record. Missing terms prevent exercise. A conditional OPEN write books one settlement, preserving the last premium. Conditional paper records track residual settled quantity separately from executed exits. Live orders await broker reconciliation. |
| Payoff and costs | The payoff axis represents possible settlement levels. The paper cash path charges entry costs once and models exercise STT at 0.15% of intrinsic value, with no synthetic sell brokerage or exit slippage. Existing gross/net selection is preserved. See [NSE Clearing](https://www.nseclearing.in/clearing-settlement/equity-derivatives/securities-transaction-tax) and [Finance Act 2026, table 4(b)](https://www.incometaxindia.gov.in/documents/d/guest/finance-act-2026-pdf-1#page=78). |

## Dated reconciliation

Verified directly against the linked files. Each row uses the actual lot size on that date. The gross cash credit excludes the purchase debit and fees.

| Exchange file and option | Underlying close | Index settlement | Option LTP | Per unit | Units | Gross credit |
|---|---:|---:|---:|---:|---:|---:|
| [NSE 29 Dec 2026](https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_20261229_F_0000.csv.zip) NIFTY 25,100 CE | 25,274.85 | 25,177.65 | ₹77.50 | ₹77.65 | 65 | ₹5,047.25 |
| [BSE 24 Dec 2026](https://www.bseindia.com/download/BhavCopy/Derivative/BhavCopy_BSE_FO_0_0_0_20261224_F_0000.CSV) SENSEX 82,100 CE | 82,179.20 | 82,141.19 | ₹41.30 | ₹41.19 | 20 | ₹823.80 |
| [NSE 22 Dec 2026](https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_20261222_F_0000.csv.zip) NIFTY 25,450 PE | 25,465.20 | 25,426.75 | ₹23.15 | ₹23.25 | 65 | ₹1,511.25 |

On 29 December the [cash index file](https://nsearchives.nseindia.com/content/indices/ind_close_all_29122026.csv) and [clearing file](https://nsearchives.nseindia.com/archives/nsccl/sett/FOSett_prce_29122026.csv) differ by 97.20 points. The call's `ClsPric` was ₹67.55. Using that column or `LastPric` would give the wrong payout.

From `backend`, these read-only scenarios fetch the official archive. The last two arguments are illustrative entry premium and quantity in units. The tool values the supplied strike without claiming an entry fill, verifying strike availability or writing the database. The normal backtest never converts a missed exit into one of these scenarios.

```powershell
python -m scripts.index_expiry_settlement NIFTY 2026-12-29 CE 25100 70 65
python -m scripts.index_expiry_settlement SENSEX 2026-12-24 CE 82100 40 20
python -m scripts.index_expiry_settlement NIFTY 2026-12-22 PE 25450 25 65
```

## Validation and follow-up

The isolated Windows run on 29 December 2026 passed 8,702 backend tests, 533 React tests and 64 Node tests. Four existing IV round-trip cases remain expected failures in `tests/test_greeks.py`. The production frontend compiled. Playwright verified the optional overlay and the chain labels in a local compiled preview using synthetic data. The exchange rows above were checked separately from that preview.

- Feed review task — Decode both V3 fields, test repeated LTPC and cutoff behavior, and prove that new observations cannot alter the execution tick. Reviewed against binary fixtures and the shared socket tests.
- Research review task — Apply actual expiry windows to ASTRA, premium simulations and warehouse coverage. Reviewed at the last minute, at both cutoffs and on legacy dates.
- Interface review task — Keep spot, CTS, option LTP and terminal payouts legible in chain and replay. Reviewed in React and a compiled browser preview with synthetic data. Corrected a conflicting waiting badge and a clipped final label.
- Integration review — Reconcile dated prices independently, test missing and delayed observations, duplicate imports, legacy contract mismatches and racing closes against disposable MongoDB. Keep the installed app unchanged.
- Pending after approval — Observe both segments on actual expiry sessions. Compare quote clocks, status availability, first file receipt and the final chain value with exchange records. A live provider session and broker fills have not been tested. If neither a linked signal nor a reliable stored expiry exists for an old paper position, the app cannot establish its expiry from a token alone.
