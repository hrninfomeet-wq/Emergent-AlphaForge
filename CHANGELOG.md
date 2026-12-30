# Changelog

All notable changes to AlphaForge Trading Lab.

## 2026-12-30 · Charts, S7 and settlement integration

- Combined replay controls, in-dialog index switching, chart settlement overlays and S7 shadow markers. S7 remains observation-only.
- Keep the socket available for late settlement observations while cash candles, recovery and the paper monitor respect their own session. Preserve ASTRA pre-open warm-up.
- Handle concurrent creation of the basket and cycle sections without replacing an existing pre-open record.

## 2026-12-30 · ASTRA S7 Adaptive Reversal

- [S7](docs/astra/s7-adaptive-reversal.md) observes nearest-expiry SENSEX calls and puts on spot reversals. Each contract's recent range and volume set the premium test. There is no fixed drawdown or strike list.
- ASTRA Live shows a purple S7 SHADOW BUY marker on the index and matching option. Click for entry, stop, two targets, invalidation and evidence. S7 stays separate from master calls, alerts and orders.

## Unreleased · 2026-12-29 · Index expiry settlement

- Separate spot, indicative CTS VWAP, terminal index settlement and option LTP in the chain, cockpit and optional chart overlay. Preserve provider and receipt time on the shared Upstox feed.
- Apply the 7 December cutoffs by listed expiry in trading, supervision, ASTRA, scalping, chart orders, backtests and data coverage. Exclude expired index options from live Greek estimates.
- Validate NSE and BSE settlement files and account for surviving long paper options with an explicit cash exercise event. Preserve premium-based entries, broker reconciliation and unpriced exits.
- See [rules, examples and read-only reproduction commands](docs/CTS_SETTLEMENT.md). No deployment is included.

## 2026-12-29 · Chart controls

- Bar replay keeps its buttons in place while the candle time and loading message update below them.
- Choose Nifty 50 or SENSEX beside Expiry in the chart’s Option chain. Browsing leaves the chart unchanged until you select a price or Chart. In Paired, the chosen contract opens alongside its index and the other index keeps its saved option.

## 2026-12-28 · Opening range observations

- Added chart-only NIFTY Range reversal and SENSEX Range retest with separate TEST BUY markers, click-through reasons and premium levels. Per-rule visibility applies in Index + Option and Classic on 1m and 5m charts.
- Added a read-only observation endpoint, a 55-day journal and an offline checker for recorded calls. Existing signal decisions, alerts and order handling are unchanged. [Study results and limits](docs/ASTRA_OPENING_RANGE_2026-12-28.md).

## 2026-12-26 · Paired Research panels

- In **Index + Option**, **Overlays & forecast** and **Option signals** now open inside the visible Research drawer. The option journal filters loaded plans to the selected contract. It cannot fire index alerts or project index levels on option prices. Use **Earlier plans** to retrieve older pages.
- [Historical Flow comparison](docs/astra/flow-retrospective-20261226.md). Keep the additional measures observational. No voting, order or chart-marker rule changed.

## 2026-12-26 · Flow shadow and chart controls

- ASTRA now records premium response, spread, lot availability, bid persistence, opposite-leg weakness, queue imbalance and depth after candidate production. The diagnostics use the original contract and decision clock. They add no strategy vote, order, alert or chart marker. [Validation plan](docs/astra/flow-shadow-20261226.md).
- In Charts, **Signals** keeps strategy selection and ASTRA controls prominent. Open **Research** for independent studies and **Display** for appearance, refresh and history. Signal transparency appears only when text boxes are enabled. Empty research controls stay hidden.

## 2026-12-26 · ASTRA market inputs

- Start the authorized feed and candle recorder before the regular open and listen for completed bars before each minute rolls over. Local futures checks distinguish an unchanged no-trade minute from missing evidence. A fully quiet five-minute interval still blocks confirmation.
- Give S2 a single dated-chain fallback for oversized listings. Keep the full contract set and the existing decision deadline. Report the actual expiry opening veto or missing input separately from later unarmed minutes.
- [Monday checklist](docs/chart-terminal/astra-adaptive.md) and [independent Flow review](docs/astra/flow-integration-20261226.md). No change to strategy voting, regime thresholds or execution.

## 2026-12-26 · Chart controls and ASTRA session selection

- In a live chart use **F** to expand or restore the active chart, **/** for indicators, **?** for search help, and **Esc** to close. Typing a letter or digit starts symbol search. **Shift+F** starts a symbol with F. Select a result to change charts.
- Use **Signals → ASTRA strategies → Apply to session** to choose S1–S6 for both NIFTY and SENSEX. **None → Pause all signals** pauses new ASTRA calls. Choices start at the open or next minute and reset for the following session. Existing calls keep their bid tracking. The separate visibility and alert filters still apply.
- Increased buy arrow size, moved the arrows clear of wicks and reserved their space when drawing preview labels. Dark charts use blue for calls and yellow for puts. White charts use blue and purple.
- Removed the standalone Premium Momentum screen, navigation, tuner and two page-specific endpoints. Shared backtest, optimizer and trading paths remain. Premium Signals Flow v2 and Order Flow remain independent research studies.

## 2026-12-25 · ASTRA signal latency

- Added independent decision, receipt and first-frame timing for the paired index and exact option. Reports separate native-frame estimates, drawn labels, and option warm-up.
- Added a local observation page and [dated checkpoint runner](docs/astra/signal-latency.md). The live session remains pending. No signal rules, execution controls or broker subscriptions changed.

## 2026-12-25 · ASTRA one-minute chart observations

- Added **1m EARLY** for S1, S2 and S6 against established levels on both the index and matching option. The markers have their own visibility setting, caution details and expiry.
- Added **S3 1m SHADOW** for the first eligible fixed-anchor expiry resumption. Keep the five-minute shadow for comparison. The new annotations create no orders, alerts or strategy votes.
- Show 15-minute path persistence as descriptive chart context. Existing regime decisions and strategy settings are unchanged. [Study and local release checks](docs/astra/minute-study-20261225.md).

## 2026-12-25 · ASTRA intrabar markers

- Installed [paired release `6a00b20a`](docs/astra/intrabar-watch-20261225.md) with price-based WATCH, INVALIDATED and separately filtered S3 SHADOW labels. Each marker opens the reason on the index or matching option.
- The shared observer starts after the evidence seal and checks whether S5 still needs time. The chart refreshes on committed observations. The classifier, trading controls and master consensus gates remain unchanged.

## 2026-12-25 · Index candle clocks and S3 shadow

- Installed paired release `6bd5e189`. NIFTY and SENSEX use Upstox price-event time to form candles. S3 defaults to the original eligible index versions in replay.
- Added [expiry-only S3 pullback and compression observations](docs/astra/s3-shadow-20261225.md), passive book snapshots and a separately expiring journal. The classifier and live confirmation rules remain unchanged.

## 2026-12-24 · Paired Charts · S5 data continuity

- Installed `2812f1ed` on both app services. Added recovery from a verified same-minute option pair and timely spot after specified S5 capture failures. Original failures remain visible in the audit.
- Added the [observation-only S4 expiry checker and S3 backtests](docs/astra/continuity-20261224.md). The new candidates do not publish calls or change order handling. Forward research files use the existing 56-day retention task.

## Development · ASTRA and S5 observations

- On codex/astra-paired-receipts only, paired Live controls the visible S5 markers and inspection. Invalid receipt identities are suppressed. The separate S5 journal remains available. [Scope and checks](docs/chart-terminal/phase-2.md).

## 2026-12-24 · Paired Charts · local installation

- Installed the paired index and exact dated option workspace with synchronized charts, compact ASTRA observations, Why and a Classic layout switch. See the [release record](docs/chart-terminal/phase-2.md) for verification and limitations. Strategy eligibility and broker code are unchanged.

## Unreleased · 2026-12-23 · ASTRA Phase U

- Follow confirmed NIFTY and SENSEX option signals on the existing live quote feed. Chart cards show bid counts, extrema, gaps and premium level touches. The original decision and the earlier minute observations remain separate.
- Recover verified signal state after a restart. Local research can warm missing candle history after sign-in or wake, with its true receipt time. Raw bids stay in memory. Recovery history expires with the daily cache.
- [Activation, limits and rollback](docs/astra/phase-u.md). The new switch defaults off. The approved local release enables observation only.

## Unreleased · 2026-12-23 · ASTRA chart cards

- Hover a BUY marker or compact signal on the existing charts for strategy, contract, entry reference, stop, targets and trail. Click to pin the [observation or replay card](docs/astra/phase-t.md) and inspect its evidence.
- Price guides appear only on the matching option. The optional bid sampler starts disabled. The running O2 monitoring setup is unchanged.

## Unreleased · 2026-12-23 · ASTRA P1 and offline research

- Compare decisions from all six strategies by index and source in an optional [observation-only shadow journal](docs/astra/phase-ps.md). Raw signals keep their chart and journal IDs. The comparison is off by default.
- Inspect simulated entries, trails, partials and exits on matching replay charts and in Signal Journal. A stale bid cannot trigger a simulated price stop. A partial exit can require immediate protection on the remaining units.
- Review closed replay performance after costs and compare groups. Save and load local replay profiles through Strategy Library or Signal Journal. No live setting changes or order actions.

## 2026-12-23 · ASTRA Phase O1

- Added [session diagnostics](docs/astra/phase-o1.md) to the live journal for NIFTY and SENSEX. Separate data failures, restrictions, missing setups and distinct signals. Preserve independent S5 receipts and show historical field samples with their original timestamp.
- Invalidate ambiguous OI and delta after reconnects, report pre-open contract-list failures and respect each study's evidence clock. Added the published 2027 weekday holidays with Muhurat hours pending. Observation only.

## 2026-12-23 · ASTRA Phase N

- Added [daily preparation](docs/astra/phase-n.md) for the current NIFTY and SENSEX series. The optional observer checks prior-session S2 history and S6 cash membership while preserving dated operator inputs.
- The ASTRA journal distinguishes preparation, missing evidence, retries and fresh intraday observations. Daily cash observations retain their own label through chart markers and replay. The operator enabled daily preparation locally on 23 December. Execution remains disabled for ASTRA.

## Unreleased · 2026-12-23 · ASTRA Phase I

- Retired the standalone later-weekly recorder. Kept the current-expiry S5 opening checks and exact signal IDs. Shared observation normally follows the selected call and put after opening.
- Added optional NIFTY and SENSEX observations across six strategies, independent afternoon evaluation and per-strategy evidence gates in the journal. All new workers default off.
- Added [post-close maintenance](docs/astra/phase-i.md) for the temporary catalogue and redundant pair payloads. Preserved opening diagnostics, replay evidence, historical research and existing retention policies.

## Unreleased · 2026-12-23 · AlphaForge and ASTRA

- Combined the chart terminal, historical navigation, strategy research, Signal Lab, order flow and alternative entry rules with Dot's indicator and the optional ASTRA replay and S5 observations.
- Preserved the independent original S5 recorder and the current-expiry study. Expiry-day S4 uses the dated contract clock. Warehouse capture preserves request timestamps and yields optional reads to existing consumers.
- [Phase H verification](docs/astra/phase-h.md) covers offline tests, disposable storage and release boundaries. Existing installations have not been rebuilt by this change.

## [Unreleased; frontend deployed 2026-11-19] — chart terminal controls

- Add individual chart expand/restore beside Indicators in normal and maximized
  layouts, preserving mounted charts and shared confirmation dialogs.
- Add RSI crosshair/latest pane values, consecutive watchlist additions, a saved
  maximized watchlist drawer and Default/White chart backgrounds.
- Draw labelled Premium/Discount bands across the viewport using the existing
  confirmed swing range, including its 50% equilibrium line.
- Preserve the shared trading path; frontend-only rollout left execution services
  running. See [progress](PROGRESS.md) for tests, rollout identity and limitations.

## [Unreleased; repository consolidation 2026-11-19]

- Include previously outstanding audit fixes, manual-ticket instruction binding,
  execution receipt capture/display, research comparisons, deployment source
  transfer, dated costs, optimizer controls, tests and supporting records.
- Publication checks found eight selected Python failures; frontend and Node
  checks passed. Publication does not certify live trading. See the
  [publication checkpoint](docs/publication-checkpoint-2026-11-19.md).

## [Unreleased; deployed 2026-11-02] — chart session change

- Replace candle-open return in the chart header with points and percentage
  versus the quote's previous session close, independent of candle timeframe.
- Expose the reference in a tooltip; date old quotes and show unavailable when
  the reference is missing. Focused tests and production image builds pass.
  Deployed after flat-account confirmation; real quote arithmetic and 1m/5m/1d
  Chrome display verified. Mongo unchanged. [Checkpoint](docs/chart-terminal/session-change-checkpoint.md).

## [Unreleased; frontend rebuilt 2026-11-02] — indicator instances and drawing styles

- Add independent EMA/SMA and other indicator instances, with separate parameters,
  colors, widths and oscillator panes. Indicator setup persists in this browser.
- Add arrows, up/down markers, rays, horizontal rays, vertical lines and a
  price/time ruler. Select color, width and solid/dashed/dotted lines for new or
  selected drawings. Existing semantic drawing storage remains compatible.
- 22 Node and 22 React checks, production builds and Chrome reload/style checks
  pass. Only frontend recreated; trading backend/Mongo stayed running. Broker
  tokens expired, live acceptance pending. [Checkpoint](docs/chart-terminal/tools-extension-checkpoint.md).

## [Unreleased; local stack rebuilt 2026-11-01] — private chart terminal

- Added `/charts`: all available supported NSE/BSE indices, equities and current
  F&O instrument search; saved index history plus on-demand Upstox candles,
  timeframe switching, bounded pagination and transient live subscriptions.
- Added volume/VWAP, EMA/SMA, Bollinger Bands, RSI, MACD, Supertrend, ATR and ADX;
  horizontal/trend/Fibonacci drawings with contract-aware local persistence.
  Index volume/VWAP remains unavailable rather than invented.
- Added read-only broker/paper entry, protection and P&L overlays, with explicit
  identity, source and freshness. No chart order controls or new warehouse writes.
- Protected execution subscription ownership and reconciled REST/stream candle
  ordering. Selected tests and production build pass. Real historical API and
  Chrome checks pass after flat-account approval and authenticated empty-book
  checks. Mongo stayed running; both broker sessions survived. Corrected light
  heading contrast and on-chart P&L stacking. Open-market acceptance remains
  pending. [Checkpoint](docs/chart-terminal/implementation-checkpoint.md).

## [Unreleased; source only 2026-10-26] — conditional Quick Trade

- Added paper-default conditional panel with trigger-time master strike resolution, spot/premium/time predicates, fill-based exits, live confirmation and persisted order/alert display.
- Added durable engine/API, paper/Flattrade adapters, partial-fill/reconciliation logic, mode-specific kill integration and exit-only watchdog service definition.
- Python/JSX syntax checks passed. Behavioural tests, paper runs, live broker acceptance and deployment are deferred/unverified. No live order/session change. [Checkpoint](docs/quick-trade-audit/IMPLEMENTATION.md).

## [Unreleased; local stack rebuilt 2026-10-24] — evidence and comparison surfaces

- **Build identity:** frontend/backend captured-source fingerprints and optional
  Git metadata are baked from a shared allowlisted Docker context. The sidebar
  distinguishes match, mismatch and missing/unavailable evidence; host-checkout
  freshness and runtime/dependency identity are explicitly unverified.
- **Saved research comparison:** Backtest Lab reads full saved runs/presets, jobs
  and linked winners; compares effective policies, parameter bounds and inclusion
  evidence; keeps missing data unknown and separates premium-native results.
- **Read-only execution receipts:** Live Broker → Trade book separates stored
  instructions, order-specific fills, journal estimates and guard registration.
  No history, execution, risk-cap or schema changes. Full durable approval/fill/
  exit reconciliation remains open; historical missing fills are not fabricated.
- **Broker snapshot comparison:** receipts reuse the cockpit order book and its read time; exact-order identity, malformed/contradictory data and stale-read checks withhold unreliable fills. Adds no broker polling or persistence. Final resumed checks: 29 React and 17 Node fixtures; rebuilt and Chrome-reviewed.
- **Ticket capabilities:** NIFTY/SENSEX app rules, fallback uncertainty and the
  actual one-lot BUY/MIS/LIMIT manual instruction are visible. CO/BO wording
  describes app restrictions, not an unverified exchange-wide prohibition.
- **Checks:** 45 Python, 25 React and nine Node fixtures pass; final image build,
  source parity and Chrome checks recorded in
  [`docs/PROPOSAL_IMPLEMENTATION_2026-10-24.md`](docs/PROPOSAL_IMPLEMENTATION_2026-10-24.md).
  No broker order or live-control action was used as a test.

## [Unreleased; local stack rebuilt 2026-10-24] — 2026-10-23 audit fixes

- **Manual ticket matches the supervised executor.** Unsupported size/product/type/buffer combinations cannot be approved as a different one-lot BUY/MIS/LIMIT instruction. Confirmation uses normalized settings and the resolved preview; approval binds symbol, quantity, price and other execution fields. Resolution drift or malformed saved approval requires another preview. MARKET is removed from the advertised capability lists.
- **Saved backtest transfer keeps effective execution settings.** The wizard fetches full selected-run detail and carries effective costs, spread, slippage, DTE, sizing, entry window and mixed-unit exits. Late source responses cannot replace a newer selection. This is a source-transfer fix, not proof that historical and forward execution are identical.
- **Automatic option-sale STT follows the sale date.** Defaults use the dated schedule in IST; explicit saved numeric rates remain pinned. Paired/premium backtests, paper costs and live journal costing forward the exit timestamp. No saved records are rewritten; strategy and gross risk-cap logic are unchanged.
- **Optimizer controls describe their actual scope.** OFF retains strategy-declared periods; ON requests catalog expansion with the premium-native exception stated. Advanced overrides are reported conservatively when frontend metadata cannot establish the effective search space.
- **Paper Stop ALL is paper-only.** The paper page uses a dedicated route that pauses paper/signal-only deployments and closes paper trades. A concurrent transition to live is rechecked on the pause write. Failed/skipped closes are separated from completed closes and generate a warning; the existing account-wide stop path retains its scope.
- **Validation and rollout:** operator approved both original safety diffs and the supplemental completion-reporting correction. Final selected isolated pytest run: 443 passed; earlier 3 React confirmation cases passed. Backend/frontend Docker builds and restart completed; running source and served bundle parity checked. MongoDB stayed running; no order, kill-switch or live-enable action was used for validation. Evidence and remaining reproduction gaps: [`docs/AUDIT_FIX_CHECKPOINT_2026-10-23.md`](docs/AUDIT_FIX_CHECKPOINT_2026-10-23.md).

## [Unreleased] — Live-path integrity fixes from the 2026-10-07 scalping feasibility audit

Each finding was verified against the code first, then fixed test-first (one commit per item).

- **Non-200 PlaceOrder is indeterminate, never a clean reject.** `FlattradeClient.place_order` swallowed `_post`'s
  non-200 `RuntimeError` into `OrderResult(ok=False)`. A gateway 5xx can follow an OMS accept, so the entry path
  reported `reject:` (claim released, engine NOT halted → a live, unguarded position) and both exit primitives in
  `auto_square` retried blind with a fresh cid (a second sell next to a landed one → naked short). It now raises,
  and every caller's existing lost-ack handling applies: entry halts `place_ack_lost:<cid>` and leaves the intent
  claimed for remarks adoption; exits resolve `remarks==cid` against the order book before any retry.
- **Non-200 GTT/OCO placement is indeterminate too, resolved against the GTT book.** `_post_alert` (PlaceGTTOrder /
  PlaceOCOOrder / Cancel*) had the same swallow: a non-200 placement reported `ok=False`, so an OCO the broker created
  before the gateway failed rested with no `al_id` anywhere — nothing ever cancelled it, and once its position closed
  its SELL legs could fire against a flat account (naked short). A placement non-200, timeout or garbled 200 now reads
  GetPendingGTTOrder: exactly one row on the same tsym carrying the remarks tag (token-bounded — the broker decorates
  remarks) or, without remarks, the same triggers → its `al_id` is adopted (`ok=True`); zero, several, or an
  unreadable book → `indeterminate=True` (absent is not proof — a timeout can answer before the OMS persists). A
  200 `Not_Ok` stays a known reject with no read. The auto_live arm records an unresolved placement as
  `oco_unresolved_remarks` on the guard entry, and the guard (confirmed-flat finalize + never-filled age-out) cancels
  every alert under that tag with one GetPendingGTTOrder, only for such an entry; reboot reconcile still sweeps a
  tagged OCO once its trade is CLOSED. The manual `POST /live-broker/gtt` returns `indeterminate`. Cancel non-200
  stays fail-safe — `ok=False` (unknown ≠ cancelled), now flagged `indeterminate`, never "resolved" by an absent row.
  Dormant while `LIVE_BROKER_OCO_ENABLED` is off.
- **An unfilled entry now ages out on a flat account.** The guard's never-filled age-out advanced only on a KNOWN
  (non-empty) position book; before the day's first fill PositionBook is `[]` (read as UNKNOWN), so the ~60 s cancel
  never fired and a DAY BUY LMT rested indefinitely. On an empty book the guard now waits a 60 s wall-clock grace,
  then asks the ORDER BOOK (at most every 5 s): dead with zero fill (CANCELED/REJECTED, any spelling) → age out +
  journal `never_filled`; still working → cancel (at most once per minute) but keep guarding until the book confirms
  it dead, so a fill racing the cancel is never unwatched; any fill / unreadable book / order not visible → hold.
- **The known-book never-filled age-out no longer drops on the cancel REQUEST.** Past its 40-miss grace on a
  non-empty position book the guard sent the entry's cancel, cancelled its OCO, journalled `never_filled` and
  de-registered it in the same cycle — a fill that raced the cancel was a live position with no software guard and
  no OCO. It now goes through the same order-book resolver as the flat-account path: cancel and keep guarding (OCO
  resting) until the order book shows it CANCELED/REJECTED with zero fill, then age out exactly once; an order
  already dead is aged out without spending a cancel; any fill / unreadable book / order not visible → hold.
- **Key-wide ORDER-API budget with an exit reserve** (`app/live/order_budget.py`). Flattrade allows 10/s AND 40/min
  order calls per API key; the only local limiter was `RateThrottle` (9/s token bucket, deployed entries only, no
  per-minute window), while cancels/modifies/exits/GTT-OCO from the guard, kill switch and auto-square were never
  counted. `FlattradeClient._post` now counts every order route per account in sliding 1 s / 60 s windows, and
  `_transmit_and_arm` (the entry chokepoint, manual + deployed) refuses an entry — `rate_throttled:order_budget_*`,
  a skip, not a halt, before the claim — once taking it would cut into the 12/min + 4/s exit reserve or the
  4/min + 1/s headroom for unseen MCP traffic (entries get ≤ 24/min, ≤ 5/s). Exits and cancels are never refused
  locally; they count.
- **Freeze quantities updated (NSE/FAOP/76693, 2026-10-01, effective 2026-10-05): NIFTY 1,800 → 3,510 (54 lots),
  BANKNIFTY 600 → 1,440 (48 lots); slicing now emits whole lots from ONE table.** The old NIFTY 1,800 is 27.69 lots
  of 65, and both slicers (the order choke-point and the kill switch's emergency flatten) cut children at exactly
  `freeze_qty` — any NIFTY order or flatten of ≥ 28 lots produced a 1,800-unit child the exchange rejects. The
  kill switch also carried its own hard-coded copy of the table. `slice_to_freeze` now requires `lot_size` and caps
  each child at the largest whole-lot qty ≤ freeze (`cap=False` for a flatten, replacing the kill switch's private
  unbounded fallback); the choke-point's child validation requires whole lots (its docstring had called a 1,800-unit
  NIFTY child valid); the flatten maps tsym prefix → underlying and reads `EXCHANGE_RULES` at call time, prefers the
  position row's own `ls` (a contract listed before a lot revision keeps its old lot), and no longer reads
  NIFTYNXT50 as NIFTY. The frontend ticket's offline fallback mirror is updated to match.
- **2026 holiday calendar re-verified against NSE/FAOP/71777** (2025-12-12, F&O trading holidays 2026): four weekday
  holidays were missing — 2026-09-14 (Ganesh Chaturthi), 2026-10-20 (Dussehra), 2026-11-10 (Diwali-Balipratipada),
  2026-11-24 (Guru Nanak); the last three are NIFTY weekly-expiry Tuesdays. DTE (`app/dte.py` counts trading days —
  Fri 09-11 read as DTE 2 for Tue 09-15) and the live session clock treated those closed days as open. Labels for
  03-26 (was "Eid-ul-Fitr" → Shri Ram Navami) and 06-26 (→ Muharram) corrected.
- **`order_sm.map_status` normalises status spelling drift.** It matched only `REJECTED` / `CANCELED`; the decoded
  OrderBook sample spells a reject `REJECT`, and `CANCELLED` is the double-L drift `kill_switch` already absorbed.
  Either fell through to "unknown → keep current state", so a rejected order never went terminal in `apply_om`
  (live engine + scalping engine). New `order_sm.canonical_status` folds both; the guard's flat-account age-out
  (above) now uses it instead of its own spelling list.

## [Unreleased] — Live guard: the slow cycle no longer starves while a held contract ticks (2026-10-07)

**REAL-MONEY safety fix. Takes effect only after a rebuild** (`docker compose up -d --build`), which the operator
runs with no live position open.

`live_position_guard._wait_for_work` restarted its 1.5 s timeout on every call, and `_run` went back to waiting
after each tick-woken fast pass. So `_cycle()` ran only after 1.5 s with **no** tick on a held contract. `_cycle()`
is the only broker read, and it also does fill detection, the never-filled age-out, re-pricing, EOD and finalize.
Upstox full mode ticks each option about once a second (p50 0.7–1.05 s). While a position was held, the book was
never read. After `BOOK_SNAPSHOT_MAX_AGE_S` (5 s) the fast pass stood down, and the guard was blind with the
position open. An adversarial verifier reproduced it on the real guard: 0 position-book reads in 9 s of 0.5 s or
1.0 s ticks, and a 175 stop with the price at 100 squared only after a 2 s tick gap. The claim in the tick-primary
entry below, that the read "stays on its own 1.5s cadence", was false under a live feed until this fix.

- `_run` now owns the slow-cycle deadline and passes it to `_wait_for_work(deadline)`. A tick wake runs the fast
  pass and never moves the deadline. The deadline is re-armed only after a due cycle, measured from its end. The
  read period is therefore `poll_seconds` + cycle time with or without ticks: never faster (the rate budget is
  shared with the Flattrade MCP), and no tick can push it out. Without a stream the loop is the same
  fixed-interval loop as before.
- The paper `LiveExitMonitor` uses the same wait pattern but runs its full cycle on every wake, so it cannot
  starve. It is unchanged.

Tests (`tests/test_live_guard_tick_primary.py`): the earlier loop tests used a frozen clock, so the cached book
never aged and a guard that made zero broker reads still squared. That is how this shipped green. The new
`TestSlowCycleUnderLiveFeed` drives the real loop at its production constants on a virtual-clock event loop
(15 s in milliseconds, deterministic), with a held contract ticking every 0.5 s or 1.0 s. It asserts position-book
reads at a 1.5 s cadence (no gap over 1.75 s, none under 1.45 s), and a stop breached after 10 s of continuous
ticks squared once, at the breaching tick. 4 cases; all fail on the old loop (0 reads, 0 squares). The tick-storm
test now also requires a minimum read count (`2 <= reads <= 5`); its old `<= 5` bound passed a fully starved
guard. A wall-clock run of the same scenario on a real event loop agreed: read gaps 1.48–1.52 s, square 0–15 ms
after the breach.

## [Unreleased] — Scalper lab: adversarial-review fixes; N1 KILLED at replay (2026-10-07)

An adversarial review (3 lenses) reported 17 findings in `app/scalping`, each with a reproduction; all were
reproduced and fixed test-first (`tests/test_scalping_review_regressions.py`, 16 tests failing before their fix).

- Engine: I11 (an unpriced fill or a COMPLETE without a full parsable fill quantity keeps the trip open and requires a
  reconcile — never valued at Rs 0 or booked unfilled); I12 (an unknown order is declared never-accepted only after two
  consecutive SUCCESSFUL reads without it, >= 2 x ack timeout after sending; a failed read changes nothing; an order
  found by a read is known again; a refused/lost cancel is re-sent with backoff); I13 (exit re-price clock starts at the
  broker's OPEN report, wait grows per rung — fixes a cancel-before-arrival livelock found while verifying, 49/300 fuzz
  seeds stuck before, 0 after); `last_quote` scoped to the trip's contract.
- Simulator realism (results were optimistic): LPP checked against the current quote; first match = first snapshot
  after arrival (ticks fed in ingest order); each snapshot consumed once per order; resting orders fill at their own
  limit; OPEN reported at exchange arrival.
- Paper runner: full day state restored on restart; kill executes its cancels; every iteration guarded and logged
  (`status.last_error`); open position at session rollover journaled.
- Indexes for the status/events routes; boot tape-archive deferred while the market is open and bounded to 31 days.
- **Stage-2 replay re-run with the corrected simulator: N1 base −Rs 605 over 39 trades (−Rs 15.5/trade, median −Rs 36,
  1/4 sessions) → KILLED by its pre-registered gate** (it had shown +Rs 745 under the optimistic simulator).
- `run_replay.py --tape-cache` replays cached tapes without loading Mongo.

## [Unreleased] — Scalper lab: NIFTY / SENSEX sub-minute option buying, paper + replay only (2026-10-07)

Research verdict: **NO-GO for real money** (`docs/scalping/06-go-no-go.md`). Two pre-registered hypothesis
families were killed on a 22-session holdout; the remaining NIFTY spec failed its replay gate; SENSEX expiry day
has never been recorded. What shipped is the apparatus to test such hypotheses honestly, and nothing that can
reach a broker.

- **`backend/app/scalping/`** — `config` (NIFTY_N1, SENSEX_S1E; units + provenance; refuses any mode but
  paper/replay), `costs` (2026 schedule: STT 0.15 % sell from 2026-04-01, NSE 0.03553 %, BSE 0.0325 %),
  `market` (1-s grid, synthetic forward, z-scores), `signals`, `engine` (deterministic order/position state
  machine reusing `live.order_sm.apply_om`; invariants: ack ≠ fill, no unintended short, one working exit,
  cancel-confirm before re-price, exit ladder that never gives up and respects the LPP floor, unknown status →
  reconcile, routine 10-s reconcile, two-read mismatch halt, kill, daily-loss / loss-streak pauses, per-second
  and per-minute order budget with an exit reserve), `sim_broker` (latency, depth walk, partial fills, LPP
  rejects, cancel race, fault injection), `replay`, `recorder`, `paper_runner`, `journal`.
- **Tape preservation (default ON, `SCALP_TAPE_ARCHIVE`)** — copies full-depth NIFTY/SENSEX index and option
  ticks out of the 30-day-TTL `ticks` collection into `tick_archive` at boot and daily at 15:50 IST. 3,201,938
  ticks (6 sessions) were archived by hand on 2026-10-06, the night before the first would have expired.
- **Paper runner (default OFF, `SCALP_PAPER_ENABLED=1`)** — runs the two specs on live Upstox ticks with
  simulated fills; journals `scalp_events`, `scalp_paper_trades`, `scalp_engine_state`.
- **Routes** — `GET /api/scalping/status | /config | /paper/trades?date= | /events?date=`,
  `POST /api/scalping/paper/kill`.
- **Scripts** — `backend/scripts/scalping/run_replay.py` (stage-2 replay); `backend/scripts/scalping/research/`
  (measurements M1–M7). Pre-registrations and results under `docs/scalping/prereg/`, `docs/scalping/results/`.

Tests: `tests/test_scalping_engine.py` (30 invariant scenarios + 12-seed fault fuzz),
`tests/test_scalping_sim_costs_runner.py` (20: costs vs the verified schedule, simulator, replay determinism,
no import path to the broker). Full host suite 6,665 passed, 4 xfailed, 0 failed.

Found, not changed (operator decision or separate task): app-wide statutory constants are stale (STT 0.10 %,
NSE 0.03503 % → ~21.6 % under-charged); the existing live guard's slow cycle starves under continuous ticks
(reproduced); non-200 PlaceOrder treated as a clean reject; no 40/min order budget; NIFTY freeze limit 1,800 →
3,510 from 2026-10-05; three likely-missing 2026 holidays.

## [Unreleased] — Market pulse + Market analysis for SENSEX and BANKNIFTY too (2026-10-06)

The /live-trading cockpit's two market cards were hard-wired to NIFTY, although
`GET /market/analysis(/stream)?instrument=X` already served every index (checked live: spot,
multi-timeframe trend and a 7-strike chain for NIFTY, SENSEX and BANKNIFTY — BANKNIFTY on its
monthly expiry). An **Index** tab row (NIFTY / SENSEX / BANKNIFTY) now drives both cards.

- One stream at a time: the selected index streams; a switch reconnects it. The choice is
  remembered per browser (`localStorage`, every access guarded; unknown values fall back to NIFTY).
- A payload renders only under its own index (`lib/marketAnalysisView.analysisForInstrument`):
  after a switch the stream still holds the previous index's payload until the new one arrives,
  and a SENSEX tab must never show NIFTY's chain. The cards say "No SENSEX analysis yet …"
  meanwhile (the old placeholder read like an unbuilt feature).
- IV rank's `vix_proxy` is India VIX — NIFTY 50 implied vol. On SENSEX / BANKNIFTY the label now
  reads "India VIX proxy (NIFTY 50 IV, not SENSEX)" instead of presenting a borrowed 28% as the
  index's own.
- Net Δ / Θ in the analysis card remain portfolio-wide (every open position), not per index.

Tests: `tests/test_market_analysis_view.py` (17, node-executed + wiring pins); 5/5 mutants killed.
Verified in the browser: each tab switches both cards and the S/R level to that index's scale.

## [Unreleased] — Repo cleanup and a takeover-ready documentation set (2026-09-30 → 10-06)

**Removed 29 obsolete files** after a two-pass audit (six auditors over 469 files, then an independent
dependency + knowledge-loss check per candidate; a file went only if nothing reads it and its unique facts
were folded into a kept doc first): dated takeover/handoff snapshots (TAKEOVER_CHECKLIST, LOCAL_TAKEOVER,
STAGE1 / OPTION_FLOW handoffs), finished plans (CAPABILITY_PHASE_PLAN, repo-audit-2026-08-15, all five
`docs/superpowers/plans/`), ten superseded design specs, LOCAL_SETUP (folded into STARTUP_MANUAL),
optimizer-user-guide, the phase5b runbook (folded into LIVE_VALIDATION_PLAN), two dated notes, the atr
winners JSON, the spent `backend/scripts/repair_option_leg_index.py` and the unimported
`MultiPaneChart.jsx`. Research verdicts are kept. Anything removed is recoverable from git (HANDOFF §5.3).
Three merged agent worktrees and their branches were also removed.

**Documentation rewritten for a new agent:** HANDOFF current-state-first (841 → ~430 lines: read order,
state, traps T1–T16, run/test, conventions, where to go deep); README, agent-takeover-prompt, AGENTS.md,
DEVELOPER_GUIDE, ARCHITECTURE (stale per-deployment ARM removed; the four core flows), API_REFERENCE (routes
diffed against the code), STARTUP / USER manuals, PROJECT_OVERVIEW, STRATEGY_DEPLOYMENTS (unpinned
deployments auto-pause — they were documented as exempt), and AGENT_TODO (stale blocks struck through;
verified open items O1–O10). `LIVE_VALIDATION_PLAN_2026-08.md` §1 is the one market-session checklist.
Each batch was fact-checked against the code, and a fresh agent reading only the docs could take over
(its 19 gaps were fixed). Comment-only repoints in code (AST-identical) plus two stale "manual positions
are EOD-exempt" comments corrected.

**Operator decision recorded (2026-10-06):** never refresh Flattrade OAuth while `LIVE_AUTOPLACE_ARMED` is
on — the procedure is in HANDOFF §4.1 and LIVE_VALIDATION_PLAN U1.

Suite 6,586 passed / 0 failed; frontend CI build compiles; 0 broken relative links in 105 Markdown files.

## [Unreleased] — A restarted position still belongs to its deployment; tightened caps stop an order already in flight (2026-09-29)

Two gaps left open by the Live Deployments uplift, both re-verified against the code
before anything changed. Neither has run in a market session yet.

**G1 — after a restart, a recovered position had no owner.** `rehydrate_from_broker`
re-registered every proven-owned position keyed by its tsym with no `deployment_id`.
Everything that finds a position does so by one of those two fields, so after a restart
with a position open:
- that deployment's **Flatten / Stop found nothing** and listed the contract under
  `unguarded_open_tsyms`;
- the guard's **P&L marks never reached the OPEN journal row** (they are written by the
  entry key as `norenordno`), so the row's `marked_at` went stale;
- the guard's own **confirmed-flat close never journalled** (same key), so after the guard
  squared the position the row stayed OPEN until the next restart.

The recovery now resolves which journal row each position belongs to
(`live/ownership.resolve_rehydrate_attribution`, pure) and the guard re-attaches it keyed
by that row's order number with its `deployment_id`, exactly like the original arm.
Attribution is never a guess: a contract whose OPEN rows span deployments, include a row
with no deployment, or whose held quantity exceeds what the rows ordered
(`attribution_for`; a hand-placed add would otherwise put the whole contract's MTM on this
deployment's day-stop) stays unattributed, as before. Ownership still gates adoption, and
the levels are still the default stop with `source="rehydrated"`. A re-attached entry now
starts `seen_filled` (it was adopted because the book showed it held); otherwise a position
that went flat before the first guard cycle would have aged out as `never_filled` and, with
the real order number as its key, been journalled as a trade that never filled.

Because an attributed entry now carries its deployment and order number, the guard's
premium-momentum close hook reaches it for the first time. Its leg bookkeeping runs (a
one-and-done session is finalized instead of staying open for a same-day re-entry), but a
recovered entry's stop **never arms the lazy reversal leg**: it fired at the DEFAULT
catastrophe level, not the strategy's stop, and a degraded recovery path must not open a
new position.

**G2 — an entry in flight when caps were tightened went out at the old size.** The
transmit fence re-read the deployment but re-checked authorization only; the size and the
governor verdict came from the signal-time doc, and `/live/caps` tightens without leaving
live. The fence now refuses when the fresh `lots` is below the size the order was built
at (`stale_authorization:caps_tightened:lots 3->1`; a raise keeps the smaller built size),
and re-runs `check_live_caps` on the fresh doc, fresh rows and the fence's own clock
(`stale_authorization:caps:<reason>`). That also catches this deployment's own sibling
entry journalled while this one was in flight. A fence that cannot read the database
refuses (`recheck_failed`, now pinned by a test).

The last-refusal chip reads these in words (`entryRefusalText`, moved out of the JSX so
node tests execute it): "not sent — changed in flight: lot size lowered 3 → 1".
Governor refusals persisted since Phase 5 now read as the binding chip does.

Tests: `test_rehydrate_attribution.py` (31, including the full startup recovery against
a projection-honouring fake DB and the deployment's Flatten), 8 fence tests in
`test_auto_live.py`, 1 in `test_live_executor_deployed.py`, 16 view cases. Mutants:
20/20 (G1, incl. the lazy-leg gate) and 9/9 (G2) killed. Two G2 mutants first SURVIVED because the fixture stored a
shallow copy of the deployment, so a mid-flight write also rewrote the "stale" doc.

## [Unreleased] — Misleading status indicators: eight surfaces that said "live" / "none" / "pending" without knowing (2026-09-29)

An adversarial audit found eight indicators that read as calm or current while the
underlying state was not. Each was re-verified against the current code before it was
touched. Every decision now lives in a pure module tested by EXECUTING it (node for the
frontend `lib/*.js`, real code against in-memory collections for the backend); the JSX
only renders what those modules return. No broker call, order path, gate or timer was
added or changed.

**1. Global market header** painted a green "LIVE TICKS · Upstox WebSocket" whenever the
stream *task* existed (`status()["running"]` is `task and not task.done()`), which is also
true through every backoff-and-retry after the socket drops. The manager now records
`connected` (True only while a socket is open) and the status exposes it plus
`last_tick_age_s` (computed server-side, so a skewed PC clock cannot move it); `running`
keeps its meaning — the feed supervisor decides start/stop on it. `lib/marketFeedHealth.js`
turns those facts into one verdict: green only for open socket + a tick within 30 s + header
quotes that really are WS ticks; amber for reconnecting (with the last error), connected
but silent, stale, or a status that does not say `connected`; red only when the header API
itself is down; grey for the REST fallback. Unknown is never green.

**2. Pre-open readiness** (`preopen_readiness`) detected "flattrade_token_expired while live
deployments are armed" at 08:45 and only wrote it to Mongo — no route, no UI (verified: no
`preopen` in any router or in `frontend/src`). New read-only `GET /live-broker/preopen-readiness`
returns the latest stored verdict with `is_today` / `days_ago`; `/live-trading`'s alert rail
shows it only when it holds a blocker or warning. A previous day's verdict is muted, dated
and labelled "NOT today's"; today's blockers the broker chips now disprove (Flattrade
connected / Upstox token good) are dropped; an unknown `is_today` is never treated as today.

**3. Greeks card** said "No open live positions." for an empty guard *registry* and for any
failure (`_GREEKS_EMPTY` zeros), and `Number(null)` rendered a missing figure as ₹0. The route
now prices the positions the **broker** holds, read through the shared marks cache
(`LiveMarksService.book()` — no extra broker call), and returns `book` =
`flat | open | unknown` with the unguarded tsyms. Zeros exist only for a book that was read
and is flat; a stale last-good, an expired session, no client or a failed compute give `None`
figures and the card says "—" and why. Open broker positions the guard is not watching are
called out in danger. Existing route tests keep their assertions (their fixtures now supply
the broker row).

**4. Sidebar footer** was a hard-coded green "local API live". It now follows a 15 s
`GET /api/health` poll (`lib/apiHealth.js`): grey until the first answer, green, amber for one
missed check or an HTTP error (reachable but unhealthy), red with "last OK …" after two
misses. (The backend route already existed; nothing on the client called it.)

**5. Deployment overview "today"** counted every OPEN row of the current-mode collection
whatever day it was entered, and a live deployment demoted to paper by a pause / kill switch
read only `paper_trades`, so its OPEN real-money `live_trades` vanished from the card. The
live path's stale-mark exclusion (`open_unverified`, 597b8b3) already existed and is kept.
OPEN accounting moved out of the Mongo `$group` (it cannot parse mixed-format timestamps)
into `overview_open.py`: `open_trades` stays "open right now", plus `open_carried` /
`open_carried_oldest`; a carried PAPER row is trusted only while the marker still stamps it
(`updated_at`), else it is `open_unverified` and out of MTM; a carried LIVE row with a fresh
guard mark is real and counted. Both books are now read for every deployment and the *other*
book is reported separately as `other_book` (+ `totals.other_book_live_*`) — never added to
the primary figures, so paper and real money are not summed and nothing is double-counted.
The card shows "carried" and "OPEN LIVE trade (real money) under a now-PAPER deployment"
lines.

**6. CONFIRMED signals** ("awaiting manual approval") were verified to have no consumer: the
only sinks run inside the evaluator pass for that bar's fresh results, no route calls the
claim helpers, a refused sink releases its claim but nothing retries, and a signal-only or
`latch_refused` deployment has no sink. Display rule (`lib/signalDisplay.js`): a CONFIRMED
signal whose bar is from an earlier IST day or older than 15 min renders **EXPIRED · not
acted on**; a refused one (`live_trade_error` / `paper_trade_error` / `paper_trade_skip`)
renders **NOT ACTED ON** at once; one a sink *claimed* but recorded no trade on is
**UNVERIFIED** (a crash between the two writes may have left a trade) — never "not acted on".
Server side: `signal_lifecycle.expire_unactioned_signals` moves such signals CONFIRMED ->
AUDITED (`unactioned_bar_passed`). It never touches a bar under 15 min old, a claimed or
trade-linked signal, a blocked or manual one, or one with an unreadable bar time, and its
write is conditional on `state == CONFIRMED` and on the absence of any claim / trade link,
so a racing sink is never overwritten. It runs in the boot reconcile (awaited BEFORE the
evaluator task starts) and in the once-a-day 15:00 sweep — **operator-approved 2026-09-29**
after first being held back on merge. Its first run retires all 1366 historical CONFIRMED
signals (18 paper deployments, bars 2026-06-17 → 09-29); a full backup of the 1366 docs was
taken first. Signals from bars after 14:45 are younger than 15 min at 15:00 and wait for the
next boot or the next day's sweep (their chip already reads EXPIRED).

A three-angle audit of every consumer of signal state / `updated_at`, then an adversarial
review of the change (13 findings, 6 confirmed), shaped how it runs:
- the sweep **keeps each signal's own `updated_at`** (the retirement time is `audited_at`
  and the appended event): `updated_at` is read as the REFUSAL time (Live strip
  `last_entry.at`, the timeline's "Entry refused" row) and as the age for "purge older than
  N days" — one sweep would have moved every refusal to the sweep instant and re-dated
  June's signals to today;
- the Journal's opt-in **retention now deletes BLOCKED signals only** (`POST /signals/purge`
  gained an optional `blocked` criterion): it was built when AUDITED meant "blocked", and
  would otherwise have started deleting clean trade-recommendation history;
- the CSV gains `blocked`, `paper_trade_id` and `trade_status`, so a retired clean row is
  distinguishable from a blocked one and a dangling trade link is visible;
- the chip labels a retired clean signal **EXPIRED** / **NOT ACTED ON** (with the refusal),
  and the 646 signals retired earlier today whose paper trade no longer exists **RETIRED** —
  a bare "AUDITED" read as "blocked";
- the event reason is `unactioned_bar_passed`, not "session ended" (the 15:00 sweep retires
  bars from earlier today while the session is still open).
Refuted on review: a boot race with the evaluator, batch starvation, guard ordering.
21 mutants across these, all killed.
The enriched-signals route also exposes `live_trade_error` / `live_trade_id` /
`paper_trade_claim`, and the ledger's Notes column shows a live refusal.

**Found on merge — every read of a signal's bar was blind.** A signal doc stores its bar as
`candle_ts` (+ `context.candle.ts`); `bar_ts` is the evaluation AUDIT record's name. Measured
2026-09-29: **0 of 4020** signals had `bar_ts`, 4010 had `candle_ts`. So the Signal Journal's
date filter matched **nothing** for any date, its default "newest bar" sort sorted on a
missing field, the overview's **"Signals today" was 0 for every deployment, every day**, and
the new chip and sweep above saw no bar at all (the fixtures had used `bar_ts`). All of them
now read `candle_ts` (`signal_lifecycle.signal_bar_ms`, with `context.candle.ts` and a legacy
`bar_ts` as fallbacks); the enriched row's `bar_ts` is resolved from it. Tests build signals
in the shape sampled from the real database (`tests/test_signal_bar_field.py`); 7/7 mutants
killed.

**Found on merge — the guard read STALLED every evening.** `LivePositionGuard._run` skips
every cycle outside the options session by design, but `guard_health` (Phase 0) called any
30 s without a cycle STALLED, so after 15:40, overnight and at weekends the Software Guard
and the GUARD KPI showed a red fault on a sleeping guard. `status()` now carries
`in_market_hours`; outside it the health is **OFF HOURS** (neutral tone, and the number of
registered positions that resume at the open). A dead task still reads NOT RUNNING, a stall
inside the session still reads STALLED, and an unknown window keeps the old reading. 5/5
mutants killed.

**7. Persisted reasons without a date.** `kill_switch_reason` / `drift_reason` persist on the
deployment and are not cleared by a manual pause or resume (verified), so "auto-paused:
max_consecutive_losses" could be a fortnight old. The three surfaces that print it
(Deployed Strategies card, cockpit summary, paper control strip) and the paused-dot tooltip
now show the recorded date (`kill_switch_paused_at` / `drift_detected_at`, added to the
overview projection) or "date not recorded"; when both reasons are stored the newest wins.
The safety-latch banner already dated a recorded trip time; a latch with none now says "trip
time not recorded — may date from an earlier session" instead of omitting the line.

**8. Live Trade Stats tab** rendered `status: "OPEN"` from the raw journal as a green chip.
The stale-doc root cause is fixed (the reconcile closes them), but a row can still be OPEN
while the guard has stopped marking it. `/live-broker/trade-history` now annotates each OPEN
row (`open_state` verified / unverified from `marked_at`, `mark_age_s`, `carried`) and
`/trade-stats` counts `open_unverified` / `open_carried` per strategy — from the app's own
data, no broker call. Green is reserved for `verified`; a stale or never-marked row is amber
"OPEN · unverified"; a row from an older backend with no field is never green.

**Confirmed, not changed:** "Last evaluated HH:MM with no date" was already fixed in ee631a0
(`lib/lastEvaluated.js`, dated + amber when not today) and is pinned by its own test.

**Found while testing:** two date formatters accepted an impossible date ("2026-13-40" rolled
over to 9 Feb) — fixed to return null. Dropped two long-unused imports in `Layout.jsx`.

**Verification:** 15 new test files plus a reworked Greeks route test, all through executed
code. Mutation check: 160 mutants, each guarded rule broken in turn — the first run killed
150/161 and its 11 survivors were fixed (two redundant guards deleted as dead code, nine
tests strengthened: stale-book passthrough, oldest-carried date, the read-time and
write-time claim guards tested independently, the documented reason literal, and others),
final run **160/160 killed**. Full suite: 6483 passed, 5 skipped, 4 xfailed.
A jsdom + react-dom smoke of the changed components (Greeks card, alert rail, market header,
sidebar footer, Signal Journal, Deployed Strategies, Live Trade Stats, latch banner,
deployment summary / control strip) confirmed the rendered DOM matches each view. ESLint
(react-app config, `--max-warnings 0`) clean on every changed frontend file. Not run against
a real Mongo, Docker or the broker; `tests/test_overview_pipeline_mongo.py` still skips
without Mongo, its expectations are now also enforced by an executed in-memory test.

## [Unreleased] — Signals follow their trades out of ACTIVE; a missed square-off stops booking into the wrong day (2026-09-29)

An adversarial audit of the signal / paper-trade lifecycle confirmed the defects below;
each was re-verified against the current code before it was touched.

**Found: signals never left ACTIVE.** The only ACTIVE -> EXITED writers were the paper
marker's own stop/target close and the manual single-trade close. The shared
`square_off_open_paper_trades` (7 callers: boot reconcile, the 15:00 sweep, basket
controls, manual square-off, Stop, Stop-ALL, retire) and **every** live close
(`close_live_trade` — guard, reconcile, kill switch) never touched the signal, so every
live signal, and every paper signal not closed by the marker, stayed ACTIVE for good.
One helper, `signal_lifecycle.exit_linked_signal`, now moves a linked signal
ACTIVE -> EXITED after each persisted close: idempotent, only an ACTIVE signal moves,
the write is conditional on `state == ACTIVE` so it never clobbers a racing writer, and
it **never raises** into the close path (a failing signal write is logged and the close
stands — pinned by a test that fails the write). The marker's own exit now uses it too,
which also stops a failed signal write from skipping the lazy-leg arm that follows.
`backend/scripts/backfill_signal_exits.py` repairs history (dry run by default,
`--apply` writes; ACTIVE signals whose paper/live trade is CLOSED -> EXITED with reason
`backfill_trade_closed`, `exited_at` = the trade's own close in UTC; idempotent; an OPEN
or unfindable trade leaves the signal alone). Not run against any database.

**Found: a boot-time square booked its P&L into the boot day.** The sweep stamped
`closed_at` = boot time, so a loss on a trade entered days earlier counted as *today's*
realized P&L — enough for the daily-loss kill switch to pause a deployment that never
traded that day — and a days-old `last_mark` was labelled a fresh, non-stale exit. A
trade entered on an earlier IST day is now stamped at its ENTRY day's scheduled
square-off (15:00 IST, in UTC; never before the entry itself) and carries
`exit_price_stale`, `exit_mark_stale` and `exit_mark_age_s` (None when the mark's time is
unknown, never invented). Kept as before: a same-day square; a fresh live tick (a real
fill now); and `allow_overnight` positions closed by hand, which keep `now` but are
still flagged stale.

**Found: a late backend left the day's trade open overnight.** The evaluator loop only
swept inside 15:00-15:30 and the boot sweep is stale-only, so a backend up at 15:45
skipped every cycle. The sweep now sits above the market-hours gate: any cycle on a
trading day at or after 15:00 (holiday-aware) sweeps once per process per day
(idempotent).

**Found: `closed_at` compared as text.** The sweep writes IST `+05:30`, everything else
UTC `+00:00`; `...T15:00:00+05:30` (09:30Z) sorts AFTER `...T10:00:00+00:00`. The kill
switch's trailing-loss run (and the soft daily governor and forward-metrics streaks) fed
on a Mongo string sort, and the overview's "realized today" compared strings to a UTC
day start (it also had no upper bound). New `app/trade_time.py` parses to instants; the
three sorts re-sort by instant and the overview sums closes over a parsed
`[IST day start, end)` window (with a superset string prefilter for the index).

**Frontend:** the deployment card printed "Last evaluated 15:29 IST" with no date, so a
deployment idle for days looked current. `lib/lastEvaluated.js` (node-tested) adds
"Fri 25 Sep" when the last evaluation is not today in IST (amber), independent of the
viewer's timezone. Also dropped a pre-existing unused `useMemo` import in that file.

**Measured, not changed:** the paper basket stop going dark when ONE open leg has no
live tick is the module's documented fail-closed design (a whole-book square on a
partial mark is the alternative risk) and `test_partial_mark_is_stale_no_exit` pins it,
so it is a policy decision, not a bug. Its real cause — a stranded trade that never
closes — is what the two square-off fixes above remove. Not done: expiry-aware close for
`allow_overnight` trades whose contract has expired; the deployments overview still
counts open trades from past days as "today's"; CONFIRMED signals still have no terminal
transition.

**Tests:** 81 new executed tests (`test_signal_exit_lifecycle`,
`test_paper_missed_squareoff`, `test_last_evaluated_view` — the frontend one runs the
module through node). Mutation check: **48/48 killed** (the helper's conditional write,
never-raise and race handling; each back-dating rule; the 15:30 window; the per-day
latch; both timezone sorts; the overview window; the backfill's dry-run / open-trade /
link rules; the date label). Full suite green.

## [Unreleased] — Confirmations that say what will happen, refusals that leave a trace, a session timeline, opt-in alerts (2026-09-29)

Phase 5 of the Live Deployments uplift.

**Found first: three of the four ways `auto_live_trade_for_signal` refuses an entry left
no trace.** Only the stale-premium refusal wrote `signals.live_trade_error`; the
account-caps, deployment-caps (pausing and non-pausing) and no-option-contract refusals
just returned, so a deployment that "never placed" had nothing on screen to explain it.
They now write the same field the same way, best-effort — a failed write cannot change
the refusal or raise (a test forces the write to explode and pins the return value).

**Found on the pane: the three bare `window.confirm`s were the least informative
prompts on the page, and two toasts lied.** Stop's toast said "Stopped" whatever the exit
report held (a position still open on the broker arrived green), and Stop ALL's said "N live
deployment(s) disabled" without reading `live_exit_reports` at all. Disable / Stop / Stop
ALL are now one `ConfirmActionDialog` each: Disable names the deployment and says it does
NOT flatten; Stop lists this deployment's open positions (contract, qty, ≈ value or "value
unknown" — never a made-up 0) and says it demotes to paper AND pauses; Stop ALL keeps the
pinned blast-radius copy and must be typed (`STOP ALL`). Toasts now come from the exit
report: Stop uses `summarizeExitReport`; Stop ALL judges every deployment it touched via
`stopAllLiveVerdict` — a missing report is a problem, not a pass — and names the ones that
did not go clean. Errors go through `getApiErrorMessage` (the raw `detail` can be an object).
**And a latent hazard the new dialog would have exposed:** `ConfirmActionDialog` kept the
typed word after the caller closed it by flipping `open` (not via `onOpenChange`), so a
second opening of Stop ALL would have been pre-armed; it now clears on close (verified by
mutating it in a jsdom render of the real strip).

**`GET /deployments/{id}/timeline?date=` — read-only session timeline.** One ascending
list (`{date, events:[{ts, kind, label, detail, source}], gaps}`) merging the IST day's
signals (blocked + blockers, refusals, intended entries, lifecycle transitions),
live_trades (entry on its created day, exit on its closed day — a null P&L stays "—",
backfilled / exit-day-unknown rows are flagged), live_orders, and the deployment's latest
hold / disable / caps change. It never raises: an unreadable source, a bad date or an
unknown deployment degrades into `gaps`. `gaps` always states what is recorded nowhere —
entries skipped while held / after the cutoff / broker not connected (the evaluator never
calls the live sink then) and halt/latch history (only current state exists; a reset wipes
it) — plus that order outcomes carry no timestamp and point events keep only the latest.
Shown as a collapsible "Today's timeline" in the row detail, fetched only when opened.

**Opt-in alerts, default OFF** (`lib/liveNotify.js`): fill / exit / refusal / blocked /
halt from the diff of two snapshots of the live book. Silent on the first snapshot; a
deployment (or the account state) unknown in either snapshot is never diffed, so a status
fetch that failed for one poll cannot read as "every position just filled". Desktop
notifications ask permission only from their own checkbox click; sound is a WebAudio tone
created lazily; everything also toasts. Alerts fire only while the tab is open — the UI says
so, because a PC that is down alerts nobody.

Measured: **87/87 mutants killed** (auto_live refusal recording, timeline day bounds /
scoping / ordering / never-raises, notify diff and settings, timeline formatting, Stop-ALL
verdict); backend 32 new tests, frontend logic executed through node (47 across three
modules). The JSX itself could not be built in this sandbox; it was compiled with the main
repo's webpack + babel and driven under jsdom (dialogs, typed arming, toasts, timeline
fetch-on-open, permission prompt, the hook) — 51 checks, out of tree.

## [Unreleased] — Controls a trader reaches for: tighten caps, flatten and stay live (2026-09-29)

Phase 4 of the Live Deployments uplift — the only new write paths, landed after the
read-only phases so the operator could see the caps before being able to change them.

**Found first: the risk supervisor's per-deployment loss pause had never worked**
(committed separately, `35a33fe`): `_set_deployment_status(db, dep_id, "PAUSED")`
passed three arguments to a two-argument function, so from 2026-08-06 every breach
raised TypeError into the loop's catch-all. Its only test checked by AST that the
call's name appeared.

**And a prerequisite the plan missed: `/live/pause` could silently revert a caps
change.** It `$set` the whole `risk` subtree it had read, so a tighten landing inside
that window was undone on a deployment that stayed live. Pause/resume now write only
their own leaves (`risk.live.paused` / `paused_at`); the route harness's fake Mongo
gained dotted-path `$set`/`$unset` to model it. The regression test's first version
passed against the bug — its "race" mutated the very object pause had read (a shallow
copy); a real read is a snapshot, and the test now deep-copies.

**`POST /deployments/{id}/live/caps` — tighten only.** Lowers lots / max_lots_per_day /
max_concurrent / daily_loss_cap without leaving live. Any increase — even one field of
a request that lowers others — is refused whole (409 `caps_loosening_refused`, nothing
written): raising a cap keeps the Disable → re-Enable ceremony, the repo's own
restrictive-vs-permissive asymmetry. A missing stored `lots` counts as the 1 lot
`resolve_capped_lots` trades. Validation is `/live/enable`'s own — its cap checks were
extracted into shared helpers both routes call — but broker readiness, the data gate
and forward validation are not required: tightening must work with the broker down.
The write touches only the cap leaves, compare-and-swap on `updated_at` + ACTIVE +
live: a Stop wins, and a concurrent tighten from another tab (to 1 lot) cannot be
loosened back by a stale request (for 2). Advisories say when the new cap is already
reached.

**`POST /deployments/{id}/live/flatten` — exit and stay live.** Squares this
deployment's positions through the same margin-safe path as `/live/stop` and never
touches mode or status (optional `hold` sets the live HOLD *before* squaring, so the
next signal cannot re-enter while the exit works). Honest by construction: outside
market hours it refuses and sends nothing (409 `market_closed` — the plan assumed the
exchange would reject; nothing in the code checked); a contract shared with another
position is skipped (squaring clamps to the ACCOUNT's netqty on that scrip); OPEN
journal rows the guard does not hold — after a restart a rehydrated entry has no owner
— are named `unguarded_open_tsyms`, never squared; `fill_confirmed` is always false.
`/live/stop` is unchanged (the skips are opt-in).

**On the pane:** Flatten (a real dialog naming each contract, quantity and ≈ value;
"hold" pre-ticked), a tighten-caps form in the row detail, re-pin & resume PAPER on
drift-paused rows (it never restores live — drift demotes). Exit reports are
summarized by one tested helper that never says "flattened".

Also: an unreadable trade book no longer ends recovery as `ok` (its prices would be
lost for the day), and a same-day entry the broker rejected closes `never_filled` on
a flat book instead of holding a concurrency slot all session.

Tests: 31 route tests; **12/12 mutants killed** after two survivors exposed two weak
tests (above). CI build clean; full suite 6096 passed.

## [Unreleased] — A server-side trading clock: countdowns that cannot drift (2026-09-29)

Phase 3 of the Live Deployments uplift. The operator learned of the 15:00 entry
cutoff only afterwards, and every clock on the page was the browser's own.

**Measured first — the handoff's premise was wrong twice.** The entry cutoff and the
EOD square are NOT one value: they are two separate 15:00 literals
(`mode.armed_until_today_ist`, `runtime`'s guard `eod_square_ist`) — two of **eight**
15:00 literals in the codebase — equal only by coincidence. And for most deployments
the binding entry time is not 15:00 at all: the default entry window ends **14:50**,
applied by the evaluator before the live gate, so a 15:00 countdown would be ten
minutes wrong.

**`live/session_clock.describe_session`** (pure) derives each boundary from what
ENFORCES it — the cutoff from the gate's own function, the EOD square from the
guard's own configured time (a new read-only `eod_square_ist` property; unknown →
null, never a literal), the trading day from the holiday-aware NSE calendar — and
returns every boundary as an absolute epoch-ms plus `phase` (closed_day / pre_open /
session / after_cutoff / after_eod) and `next_event`. It rides the existing 15 s
arm-state poll (`session`, one clock read shared with the verdict) and has its own
`GET /live-broker/session-clock`. The live-status payload gains each deployment's
`entry_window.effective_end`.

**The browser never consults its own clock.** `lib/sessionClock.js` anchors the
server instant to `performance.now()` (monotonic — immune to a skewed PC clock, NTP
jumps and sleep), re-anchors every poll, and shows "clock stale" rather than
counting on a dead anchor. Pinned by a test that skews `Date.now` by ten minutes.
The execution strip counts down to the next boundary; a row shows "entries until
14:50" when its window closes before the cutoff.

**Two more false statuses, fixed in the views.** The live gate has no calendar of
its own (orders are impossible off-session only because the evaluator does not run
then), so arm-state counted live deployments as "would transmit" on holidays and at
08:00, and the governor view said "can trade now". Both now read the session phase
(`market_closed_today` / `before_market_open`). The cockpit's market pill — which
knew weekdays but not NSE holidays and read MARKET OPEN on them (next: Fri 02 Oct) —
defers to the server's day. The gate itself is deliberately unchanged.

10/10 mutants killed (EOD from a literal, UTC day, holiday-blind next session, phase
order, browser wall clock, stale anchor, …); CI build clean; full suite 6052 passed.

## [Unreleased] — The Live Deployments pane renders the governor, and stops lying (2026-09-29)

Phase 2 of the Live Deployments uplift, plus the UI half of the false-status audit.
Every decision the pane shows now lives in `frontend/src/lib/liveDeploymentView.js`
(no imports, no JSX) and is tested by EXECUTING it through node
(`tests/test_live_deployment_view.py`), never by grepping JSX.

**Each live row** now shows cap headroom straight from the governor — lots today,
positions open, loss today (realized + open; "—" when a mark is stale, never 0;
"no cap" when unset, never an implied limit) — and, when it cannot place an entry,
a **blocked:** chip naming the first refusal in the entry path's order
(authorization → account → deployment). The status dot **pulses only when the
governor says an entry could fire now**; it pulsed on mode alone, straight through
an expired token, the 15:00 cutoff and market holidays. Expanding a row lists the
open positions (entry, last, stop, **distance to stop**, target — last price dimmed
when no live tick backs it), the last intended entry, and two diagnostics: OPEN rows
from an earlier day holding a concurrency slot, and today's closes with no P&L. The
entry-refused chip is date-bounded — a refusal from an earlier session is dimmed
and dated instead of reading as current. Rows sort open → held → idle (the
deployment holding real money could render seventh); not-live rows collapse behind
a count; the header counts **can trade / blocked / held** instead of "N live".

**Day Stop shows the worst deployment, not a pooled sum.** Caps are enforced per
deployment; pooling one at 95% of its cap with one at 0% read ~48% in a calm tone.
Pinned: that pair now reads 95% and danger. It also stopped using realized P&L
alone (the handoff's Correction 1 applied to this card too).

**False-status fixes (UI):**
* the execution strip shows a **Flattrade session expired** alert, and an unusable
  session reads "BLOCKED — no broker", never "dry-run" (a dry-run is a gate choosing
  not to send; here nothing CAN be sent);
* the Guard card and Software Guard pill show the guard's own health (WATCHING /
  IDLE / BLIND / STALLED / NOT RUNNING) instead of a constant "ARMED" /
  "Auto-exit live"; the blind-guard hint — which could never show, and promised
  "the resting OCO is the only backstop" although the OCO has been off since
  09-03 — now shows and says there is no broker-side backstop;
* the kill-switch panel says it **cannot reach the broker** on an expired session
  BEFORE it is fired (it used to learn that only afterwards), and the stale-data
  banner no longer promises "the kill switch still works" unconditionally;
* the Deploy Strategies cards and header show "N (M unverified)" open trades.

Gates: CI build compiled clean (warnings are errors); **12/12 frontend mutants
killed** (incl. pooled day stop, realized-only, unknown-as-zero, missing governor
read as OK). Two of the previous commit's tests were corrected: one used a fixed
timestamp against a route that reads the real clock (it passed only near 05:00Z),
and two let a route read the real database. Full suite 6025 passed.

## [Unreleased] — Status indicators say what is true, not what was configured (2026-09-29)

On 2026-09-26 the operator read Flattrade as "connected" while every broker call
was 401ing on an expired daily token. A false-status audit (DB sweep + code
lifecycle + UI truthfulness, each finding adversarially verified) followed. The
backend half of what it confirmed:

* **The execution strip said "LIVE — entries transmit real orders" /
  "auto-squares: TRANSMIT" on an expired token.** `/live-broker/arm-state` counted a
  STORED token as connected. Connected now means what the entry path itself
  requires — stored AND not expired — and an expired session is named
  (`session_expired`, reason "Flattrade session EXPIRED — log in to trade").
* **Every guard indicator read "ARMED" from a constant.** The guard already
  recorded its own health — `running`, `last_run_at`, and a token-expired
  `last_error` on every cycle it could not read the book — and nothing read it.
  `/live-broker/guard-status` now carries `health`: `watching` / `idle` / `blind`
  (cycling, but no stop or target can fire) / `stalled` / `not_running`.
* **The Deploy Strategies cards summed frozen marks as today's MTM.** A live OPEN
  row's `unrealized_pnl` is the guard's last persisted mark; once the guard stops
  marking it, that number is stale. The same rule as the governor now applies —
  a mark older than 120 s is excluded and counted as `open_unverified` — and a
  close with an unknown exit day is no longer today's realized P&L. On the audit's
  fixture: open MTM −₹1,003 → −₹100 (the one fresh mark), realized −₹9,499 → +₹500.
  Verified by running the REAL route against a REAL Mongo on a throwaway database
  (`tests/test_overview_pipeline_mongo.py`; no other test executes that pipeline).

8/8 mutants killed; full suite 5996 passed.

## [Unreleased] — One honest answer to "why can't this trade right now?" (2026-09-29)

Phase 1 of the Live Deployments uplift. `/deployments/live/status` (batch and
per-id) gains an additive `governor` key: the governor's OWN answer, for display.

**Why server-side, and why not "realized ÷ cap".** The first draft of this work
rendered loss headroom as `today.realized_pnl ÷ daily_loss_cap` in JavaScript. The
governor gates on realized **+ open-unrealized**, so that figure under-reported
consumption exactly when a losing position was open — the moment it matters (an
open −₹3,200 loser read as "₹0 of ₹3,000 used"). Two derivations of one rule is
the defect class of the 09-16 BFO marking bug; there is now one.

**One computation, two callers.** `check_live_caps` / `check_account_caps` were
split, extract-only, into pure steps — `precheck_live_caps` → `measure_exposure` →
`decide_live_caps` / `decide_account_caps` — which the enforcing checks and the new
read-only `describe_live_caps` both run. The only enforcement change is deliberate
and tested: a poisoned `lots` value used to RAISE out of the check (fail-closed but
inexplicable); it now refuses as `lots_unmeasurable`. describe takes no `engine`, so
it can never trip the account latch the enforcing account check trips on a breach.

**What the block says** (per deployment): the caps (null when unset, never 0);
what is consumed against them (lots today, concurrent now, realized, open
unrealized, day P&L, loss headroom — all **null, not 0, when exposure is
unknown**); the deployment, account and authorization verdicts; and `binding` —
the first refusal in the entry path's own order (authorization → account →
deployment). Authorization uses the entry path's own `connected` test — a token
that exists but has EXPIRED is not connected, the state an operator read as
"connected" on 2026-09-26. Two diagnostics feed no decision: OPEN rows from an
earlier day (they hold a concurrency slot outside the loss sum — the stale 09-16
row held one of its deployment's two for eleven days) and today's closes with no
journalled P&L (counted as zero by the loss sum).

**Cost, measured.** The account context (safety config, all `live_trades`, broker
session) is read ONCE per request and each deployment's rows are filtered from it,
so the 10-second batch poll does one `live_trades` read instead of one per
deployment. Batch route over the real 9 deployments before this change: p50
132 ms / max 166 ms. The existing `caps` echo is also sanitized: a NaN cap used to
500 the per-id route and the whole batch (`allow_nan=False`).

Tests: 3 new files; **14/14 mutants killed**, including the one the handoff
required — make describe use realized-only, and a test fails. A timestamp the first
draft added (`as_of`) made the existing batch-vs-per-id identity test fail 5/5 in
isolation; it was removed rather than weakening that test. Full suite 5980 passed.

## [Unreleased] — Reconcile: partial-fill exits, stale OPEN trades, a flat account that never "recovered" (2026-09-29)

Phase 0 of the Live Deployments uplift
(`docs/superpowers/specs/2026-09-26-live-deployments-uplift-handoff.md`). Every
later phase renders numbers built on `realized_pnl`, so this lands first.

**Measured before changing anything** (Mongo, 2026-09-27): 13 `live_trades` rows —
12 CLOSED, **6 with `realized_pnl = null`**, and **1 still OPEN from 2026-09-16**.

**1. A split exit journalled no P&L.** A 5-lot SENSEX 74300 PE (`26091600102830`)
exited as 60 + 40 @ 361.00; the matcher demanded exactly one SELL, found two, and
closed the trade with a null. Because a null counts as 0 in the day-stop sum, the
06:49 `daily_loss` pause of deployment `95667ed5` (cap ₹3000) saw −₹2475 realized
where the truth was −₹1653 — the pause may have been caused by the null. The
matcher now sums the SELLs **proven** to close the entry to exactly its size,
quantity-weighted. "Proven" is stricter than the uncommitted first draft of this
fix, which bounded only by time and quantity: that draft handed one position's
exit to another whenever two overlapped on a strike (two deployments, or an
MCP-placed position). The proof now also requires the account to be FLAT on the
contract when the entry began, and stops at the first BUY from any other order.

**2. The lone-SELL fallback could borrow another trade's exit.** It accepted any
single same-symbol SELL with no evidence the entry traded that day. The broker's
trade book is day-scoped, so a doc left OPEN from an earlier day would have taken
the exit price of an unrelated round trip on the same contract today. It now
requires the entry's own fills in the book.

**3. The vendor's 1980 placeholder parsed as a fill time.** The TradeBook sample
carries `fltm "01-01-1980 00:00:00"`, which sorts before every real fill — an
exit would appear to precede its own entry. Pre-2000 times are now ignored, and
the TIME-first `exch_tm` / `norentm` layouts parse.

**4. A position closed while the PC was down stayed OPEN for eleven days.**
`26091600196209` (SENSEX 17 SEP 74400 PE, 3 lots) was held when the PC went down
at 13:21 IST on 09-16 and squared by the operator the same day. Every restart
since met an expired token (unreadable → UNKNOWN, correctly) or a flat account,
whose empty book was ALSO treated as UNKNOWN — a rule that predates the client
contract (`23a61c1`) under which `[]` means only Noren's "no data". The row held
one of the deployment's `max_concurrent` slots and one of the account's five.
Now: two consecutive confirmed-empty reads (the guard's own `flat_confirm_reads`)
close docs entered on an **earlier IST day**; a same-day doc beside an empty book
is a contradiction and stays OPEN; an unreadable book falls back to calendar proof
(expiry date passed). No price is fabricated for either — the exit fill has left
the day-scoped book — and no resting OCO is ever cancelled on an empty book.

**5. A flat account never finished recovery.** The same empty-book rule reported
`unknown_position_book`, which the runtime reads as INCOMPLETE, so live recovery
re-ran every supervisor tick, all day, on the shared broker rate budget. A
confirmed-flat account now reports `flat_confirmed`, which is complete.

**6. Every contract AlphaForge ever traded stayed "owned" forever.** Found while
auditing for more states of this kind: nothing ever moves an order intent out of
`SUBMITTED` — on 2026-09-29 **all 21 intents, back to June, read SUBMITTED** — and
the guard's ownership boundary treats SUBMITTED as position-bearing. It already
ignored CLOSED *journal* rows for exactly this reason ("the contract may since have
been reused"), but the intent path walked straight past that rule. So a position
the operator bought BY HAND on any contract AlphaForge had once traded would have
been adopted after a restart — invented stop, EOD square: the 2026-08-04 incident
on a new path. An intent now stops conferring ownership when its entry's journal
row is CLOSED (by order number, so a newer AlphaForge entry on the same strike
stays owned), or when its contract provably expired. The runtime now hands the
resolver the CLOSED rows it needs. `live_marks.expired_before` is the one expiry
rule for both this and the reconcile, and it also proves expiry for the day-less
BFO monthly symbol (`SENSEX26JUN76500CE`) at month granularity.

**Also found, not changed (display only):** a live close never moves its signal to
`EXITED`, so old live signals read `ACTIVE` in the Signal Journal; nothing consumes
a signal except by id at creation time, so no decision is affected.

**7. An adversarial review of the above found five more, all fixed here:**

* **A same-strike re-entry was measured from a BLENDED entry price.** The doc's
  `entry_fill_price` is the broker's `daybuyavgprc`, which averages every entry on
  the contract that day: a ₹6,000 second trade journalled as ₹8,500. The proof now
  returns the entry's own fills, and P&L is measured from them (recorded as
  `entry_basis_price`). It also prices what FILLED, not what was ordered.
* **A position carried forward from an earlier day was invisible** to the
  "flat at entry" proof (the trade book is day-scoped), so its exit could be read as
  ours: −₹3,000 booked for a +₹6,000 trade. An untagged exit is now attributed only
  when the position book shows zero `cfbuyqty`/`cfsellqty` on the contract.
* **A confirmed-flat account with a same-day OPEN doc reported recovery COMPLETE.**
  That doc's entry order may still be working; once recovery latched, nothing would
  re-attach the guard when it filled. That combination is now UNKNOWN (incomplete).
* **Phase 2 closed a same-day doc whose entry order was still working** (pre-existing).
  It now stays OPEN unless the order book shows it ended unfilled (→ `never_filled`).
* **A prior-day doc closed today took today's `closed_at`,** so a later backfill would
  have charged its P&L to today's day-stop. Such closes are flagged
  `exit_day_unknown` and excluded from `daily_realized_summary`; the backfill script
  re-dates them from the proven exit fill.

Plus: an OCO leg filled in parts is quantity-weighted; the weighted price is no
longer rounded before multiplying by quantity (drifted from the broker's `rpnl` by up
to qty × 0.005); a fill row's ORDER quantity and the ORDER-ENTRY time are no longer
mistaken for fill quantity/time; MIS and NRML fills on one symbol refuse the proof;
the two confirming reads are 1.5 s apart like the guard's; calendar proof also runs on
a confirmed-flat book; and the orphan-OCO sweep, which looked up open docs by the
Upstox symbol (never equal to the Noren one in hand), now uses `noren_tsym`.

**One formula.** The realized-P&L backfill carried its own copy of
`close_live_trade`'s P&L + costing. Both now call `close_loop.realized_fields`; a
test pins that the two paths journal identical fields for the same fill.

**Backfill.** `backend/scripts/backfill_realized_from_recorded_fills.py` applies
recorded fills to ONE closed trade through the same proof (dry run by default,
never overwrites, stamps provenance). Recorded fills cannot show a carried-forward
position, so it also requires an explicit operator attestation, stamped on the row.

Tests: 9 new/extended files, **50/50 mutants killed** (each guarded rule broken in
a sandbox copy; a test went red every time). The first pass left one survivor —
nothing proved the runtime passes CLOSED rows to the resolver, because the shared
recovery harness's fake collection ignores `$ne` — and gained an end-to-end test.
Four pre-existing fixtures were corrected: they passed only because their rows
lacked a fill time or order number (unorderable), not for the reason their names
claimed. Full suite 5940 passed. One pre-existing fixture was
corrected — its "entry" row had no `norenordno` or fill time, a book that cannot
occur.

## [Unreleased] — SENSEX positions were never tick-marked (2026-09-16)

Reported live, with real money open: a 5-lot SENSEX 17 SEP 74300 PE showed Day
P&L crawling while the index strip on the same page updated instantly, and the
Live Deployments pane showed no live P&L at all.

**Exits were never at risk, and that was established before anything was
changed.** Two different resolvers exist, and only one was broken:

* the **guard** (exit evaluation) uses `premium_tick_key(exch, token)`, which maps
  `BFO -> BSE_FO|<token>` and works correctly for SENSEX;
* the **display** uses `resolve_tick_key`, which resolves by IDENTITY — and the
  identity parser knew only the NFO symbol conventions.

Corroborated from the trade's own record: the last persisted mark was 360.80 at
10:20:27 against an actual fill of 361.00 at 10:20:47 — 20 seconds and ₹0.20
apart. The stop (`stop_pct: 50` on a 352.78 fill, i.e. ~176) was never approached.

**The display bug.** Flattrade's BFO symbols share no format with NFO's:

    NFO   dname "NIFTY 15SEP26 23350 CE"    tsym "NIFTY15SEP26C23350"
    BFO   dname "SENSEX 17 SEP 74300 PE"    tsym "SENSEX2691774300PE"

The BFO dname carries **no year at all**, and the tsym is `<SYM><YY><M><DD>
<STRIKE><CE|PE>` with a single-character month (1-9, then O/N/D). Neither regex
matched, so `parse_position_identity` returned None for every SENSEX position,
`resolve_tick_key` returned None, and `mark_positions` fell through to
`mark_source="broker"` — pricing a real-money position off the 15s REST book while
every NIFTY position marked on the tick.

`_BFO_TSYM_RE` closes it. The dname is deliberately NOT parsed for BFO: without a
year, inferring one risks marking a position against a different expiry's premium,
which is exactly what that function's contract forbids. Token joins were likewise
not an option — `build_contract_index` avoids them on purpose, because exchange
tokens are recycled across expiries.

Verified live on the actual contract, before and after:

    before   tick_key=null              mark_source=broker   marked 0/2
    after    tick_key=BSE_FO|862237     mark_source=tick     marked 2/2

Measured over 30s / 210 snapshots: marks emit p50 150ms / p95 236ms; tick age at
emit p50 428ms / p95 924ms. Against the 15s book it replaced, ~35x at p50.

**The Live Deployments pane now shows live P&L.** It never had the field: `LiveRow`
rendered today's CUMULATIVE realised P&L and an open COUNT, nothing else. It now
consumes the marked book and attributes MTM per deployment **by trading symbol**,
via the open positions the guard records. A position the guard does not own is
deliberately left unattributed rather than folded into someone's total — the alert
rail exists to surface it. A row priced off the broker rather than a tick is
labelled `(broker)` and dimmed.

**Known, NOT fixed — flagged rather than patched.** A trade closed via
`exit_reason="reconciled_closed"` never gets `realized_pnl` written, so
`daily_realized_summary` sums null and the pane shows ₹0 for a trade the broker
booked at ₹822. The reconcile path does not know the exit fill price, and
attributing a contract's day-`rpnl` to one specific trade is ambiguous when
several trades touch the same symbol. That needs a design decision, not a patch.

## [Unreleased] — /paper's Trades panel marks on the tick (2026-09-16)

Reported: P&L%, Net P&L and the P&L curve on `/paper` do not move like a real
terminal. **The backend was not the cause.** `/paper/open-positions/stream` was
already pushing 7.4 events/s with live positions on it, and the paper exit monitor
was already tick-driven (`TICK_FLOOR_SECONDS = 0.2`, wired to the Upstox fan-out).
The blotter simply never received any of it: `PaperTrading` rendered
`<TradeBlotter rows={data.items} …>` with no live marks, so all three columns read
`t.analytics.running_pnl` — a value fixed at poll time.

**And that poll was 30s because it was bundled with the wrong thing.** `fetchRows`
awaited four calls in one `Promise.all`; measured on the live app they were 85ms
(rows), 19ms (account analytics), 12ms (open positions) — and **1554ms** for
`/paper/strategy-stats`, which is per-deployment drift attribution. The whole page
refresh ran at the speed of its slowest member, and drift attribution is
slow-moving data that never belonged on the same clock as money.

Three changes, in order of how much they matter:

**The blotter takes the tick.** Open rows prefer the streamed `unrealized_pnl`;
P&L% derives from the same number so a row can no longer disagree with itself; and
the sparkline gets a live point appended (spark `t` is a ms epoch, so it is on
scale). A CLOSED trade is never re-marked — realized P&L is final. A mark the
backend flags `live_stale` is still shown, because the last known price beats no
price, but dimmed: a number that has stopped moving must not look like one that is
flat. The account hero's "Live MTM" — which was labelled live and was not — is
rebuilt by swapping the poll's `open_pnl` for the streamed one.

**The clocks are split.** Rows + analytics now refresh every 5s as the fallback
floor beneath the tick overlay; drift attribution moved to its own 60s clock. The
path the money numbers wait on went **1554ms -> ~62ms**.

**`/paper/strategy-stats` itself: ~1.55s -> ~0.8s.** Two of the three things tried
were measured and kept; the honest record of all three:

* `_session_counts` pulled every 1m candle ts in range into Python purely to count
  distinct minutes per day — ~29k documents per call, 16 calls per request. It is
  now a server-side `$group`. **Byte-identical output**, verified against the live
  warehouse across 2 instruments x 4 day-ranges x 2 windows: 0 mismatches. Worth
  only 1.2x on its own.
* The same call repeated with only 5 distinct keys out of 16, so it is memoised —
  single-flight, TTL 20s, **scoped to the database object by weak reference**. That
  scoping is not a nicety: without it the full suite reddened
  `test_forward_metrics_hides_strategy_library_until_ten_complete_sessions`, which
  passed in isolation, because a previous case's stand-in DB had cached an answer
  under the same key. These counts gate the forward-validation completeness
  verdict, so a cache that can answer for the wrong dataset is a correctness bug
  wearing a performance hat.
* The per-deployment `find_one` looked like a classic N+1 and **was not the
  problem** — measured 6ms. It is batched anyway, for tidiness. Unbounded
  `asyncio.gather` over the deployments came out at **0.85x — slower than serial**,
  because every unit issues ~6 Mongo reads and a full fan-out just queues them
  behind one connection pool and one mongod. The fan-out is therefore bounded
  (`PAPER_DRIFT_CONCURRENCY`, default 4) so the bound can be re-measured on other
  hardware without a code change.

Also fixed in passing: `livePos` was `liveStream.data || {…}`, a fresh object
literal on every render, so every memo downstream of it recomputed forever. CRA's
lint caught it once the overlay added consumers.

## [Unreleased] — The cache lied when the broker went quiet (2026-09-15, live session)

Found during a live session with an expired Flattrade token. /live-trading showed
an open position with a Day P&L that MOVED, against an account that was flat.

**One defect in `SnapshotCache`'s failure path; three symptoms.** A failed fetch
left `_fetched_at` untouched, so `_is_fresh()` stayed False and every subsequent
`get()` re-attempted the broker, while `_value` kept being served as if current.

1. **Retry storm.** With the SSE stream building payloads continuously, measured
   **286.76 broker calls/min (132 PositionBook in 30s)** against a 12/min
   baseline — a 22x blowout on a rate budget shared with the Flattrade MCP.
   Closing the page dropped it to 0.0/min, which is how causation was pinned.
2. **Phantom position.** The last-good book (measured `broker_age_ms` 4,652,351 —
   77 minutes) was re-marked against ticks 598ms old. A stale number that moves is
   indistinguishable from a live one; a frozen one is not. That is what put a
   squared-off position and a −₹8,743 Day P&L on a real-money screen.
3. **Latency collapse.** Every emit blocked on a failing HTTP round-trip:
   tick-to-DOM 96ms -> 355ms, emit rate 20/s -> 4.5/s.

Which layer was wrong, precisely: **broker fetch was correct** (401 raised
honestly); **the direct routes were correct** (positions / limits / orders /
reconcile all 400); **the cache, the aggregation and the frontend gate were
wrong.** The two panels that looked broken — AVAIL MARGIN and WORKING ORD showing
"..." — were the only honest ones on the page. DAY STOP's "no live deployment" was
also correct, and is our own risk config, not broker state.

Fixes, all in the failure path:
- **Back off.** A failed fetch starts a backoff window defaulting to the refresh
  interval, so a failing source can never cost more rate budget than a healthy one.
- **Refuse rather than lie.** Past `max_stale_s` (60s — four missed refreshes) the
  cache raises `StaleSnapshotError` naming the underlying cause, so the operator
  reads "Session Expired", not a generic staleness message.
- **Never tick-mark a stale book.** When the source is failing, marks fall back to
  the broker's own last numbers and every row reports `mark_source: "broker"`, so
  the number freezes instead of moving convincingly.
- **A cold cache in backoff refuses too.** It previously returned `None`, which
  only failed by accident (`'NoneType' object is not iterable`). A book-shaped
  nothing renders as a FLAT account — the inverse and more dangerous direction.
- **Frontend gate.** `marksUsable` now requires `!broker_stale`; gating on HTTP
  error alone let a 200-with-stale-data through AND kept the honest positions poll
  disabled behind it.

**Guard-layer exposure: disproven.** No exit path consumes the marks cache
(grep-verified: only the two display routes and the WS subscription hint). The
guard reads the broker itself and treats an unreadable book as UNKNOWN, holding —
pinned by the pre-existing `test_read_error_never_drops_or_squares`. The
tick-driven `_fast_premium_pass` is separately bounded by `BOOK_SNAPSHOT_MAX_AGE_S`
and its own test. The inverse (app flat, broker holding) is closed by
`book_is_known` on the guard side and by the cold-cache refusal here.

Measured after: **286.76 -> 57.87 calls/min** with the broker still unreadable and
the page open (the residual is the honest polling path, which 400s on every
endpoint and resolves on re-auth).

**Live-tick latency, measured this session from `localhost:3000` to React commit:**

| Stream | p50 | p95 | notes |
|---|---|---|---|
| `/paper/open-positions` | **21 ms** | **51 ms** | 78 ticks/s live, no broker in path |
| `/market/analysis` | 445 ms | 553 ms | 250ms coalescing floor by design |
| `/live-broker/marks` | — | — | not measurable until Flattrade is re-authed |

The paper number is the honest read on the transport: at 78 ticks/s the queue is
never empty, so there is no coalescing wait to pay.

## [Unreleased] — Terminal-speed: the real-money stop, the entry, and the chain (2026-09-15)

A follow-up sweep after the display work, driven by one question: *where else is
something waiting when it does not have to?* A full inventory of every cadence
constant in the backend found three, and the biggest was embarrassing.

**The paper exit monitor was 7x faster than the real-money one.** The previous
changeset tick-woke `LiveExitMonitor` — which guards PAPER trades. Live exits run
through `live_position_guard`, still a flat `await asyncio.sleep(1.5)`. Worse, its
stop was evaluated against `pos["lp"]` from the REST position book, itself up to
1.5s old by the time it was read. Measured detection latency for a real-money
stop: **mean ~1.5s, worst ~3s**, on a price that had already moved.

The guard is now **tick-primary**: a fresh premium tick decides the stop, and the
broker `lp` is the fallback. Detection drops to **~200ms**. Crucially it costs
**zero extra broker calls** — the `position_book` read stays on its own 1.5s
cadence and a new tick-driven fast pass evaluates stops against the *cached* book
between reads. Naively tick-waking the whole cycle would have been 300
`position_book` calls/min on a key whose rate budget is shared with the MCP.

The safety properties are pinned by test, because this fires real orders:
- No tick source, a stale tick (>2s by our local `ingest_ts`), a non-finite or
  non-positive price, an unknown exchange, or a tick source that raises → the
  broker `lp`, i.e. exactly the behaviour this replaced.
- The fast pass never reads the broker, never advances the flat/miss counters,
  never finalizes, and stands down entirely if the cached book is older than 5s
  (its netqty would no longer be safe to size a square from).
- It cannot double-square: `squaring`, `square_stopped` and `dry_run_exit_logged`
  are all honoured, and it does not run outside market hours.
- The broker→Upstox join is `exch`+`token` (NFO→NSE_FO, BFO→BSE_FO) with no
  guessing — an unknown exchange returns None rather than a key that would mark a
  position against a different contract.

**Entries stopped waiting to be noticed.** Entry evaluation stays on the CLOSED 1m
bar — that is a parity requirement and did not change. But the evaluator was
*polling* `candles_1m` every 2s, so a signal fully determined at bar close waited a
further mean ~1s. The candle roller now signals on flush (`app/bar_events.py`) and
the evaluator waits on that with `EVAL_POLL_SECONDS` as the timeout — so a stopped
or silent roller behaves exactly as before. Same bar, same signal, ~1s sooner.

**The option chain was the stalest thing on screen.** It is built from the live
tick map, then buried under an 8s server cache behind a 10s client poll: up to
**~18s** stale. Profiling the payload showed two populations — the indicator /
trend / IV stages cost ~195ms and cannot change faster than a 1m bar, while the
chain itself costs **8.3ms**. They are now cached separately (8s and 1s
single-flight) and the payload is streamed on `/market/analysis/stream`. Measured
tick-to-DOM for the chain: **p50 504ms**.

**Display latency halved.** The coalescing window was the dominant term (188ms of
a 195ms p50). Measured React commit cost is ~7ms, so 20/s is affordable; the
window is now 50ms.

**Measured, one tab, 40 ticks/s replayed, 300 samples per stream:**

| Surface | before | after (p50 / p95) |
|---|---|---|
| Live position LTP / MTM | 195 / 225 ms | **96 / 111 ms** |
| Paper position P&L | 209 / 225 ms | **120 / 178 ms** |
| Option chain, PCR, max pain, ATM straddle | up to ~18 s | **504 / 715 ms** |
| Real-money stop detection | ~1.5 s mean, ~3 s worst | **~200 ms** |
| Entry, bar close → evaluation | ~1 s mean, ~2 s max | **~0** |

Broker calls held at **35.8/min** (PositionBook 12/min), unchanged. /paper still
costs the Flattrade key zero.

Also fixed: `_deployment_evaluator_loop` now has an explicit pacing seam
(`_evaluator_wait`). The two scheduler tests drove the otherwise-infinite loop by
monkeypatching `asyncio.sleep`, which the bar-signal change silently broke — the
suite hung at 84% rather than failing. A loop that can only be stopped by patching
an implementation detail should say so; it now does.

## [Unreleased] — Tick-fresh money values on /live-trading and /paper (2026-09-14)

The LTP, open P&L and MTM on both trading screens refreshed too slowly to trade
against. **Measured first, and the answer was unambiguous: the frontend poll
interval was ~99% of the latency.** Every hop below it is three to five orders of
magnitude cheaper.

| Hop | p50 | p95 | How measured |
|---|---|---|---|
| Broker -> our socket (Upstox frame clock - last-trade time) | 254 ms | 1717 ms | 277k stored ticks |
| `persist_ticks` blocking the WS recv loop (53 ticks/frame) | 6.4 ms | 10.3 ms | in-container bench, real Mongo |
| Store read `latest_tick_map()` (53 keys) | 0.007 ms | 0.010 ms | 2000 iterations |
| Shape `build_open_positions` (20 open) | 0.025 ms | 0.030 ms | 1000 iterations |
| API `/paper/open-positions` (HTTP e2e) | 16 ms | 67 ms | in-page |
| API `/live-broker/positions` (1 Flattrade REST) | 115 ms | 150 ms | in-page |
| **Poll wait — /paper** | **2002 ms** | 2032 ms | observed request gaps |
| **Poll wait — /live-trading** | **15007 ms** | 15041 ms | observed request gaps |

So nothing on the server needed optimising. What needed removing was the wait.

**Two structural findings shaped the fix.** First, `/live-trading` was not
connected to the tick stream at all: `lp`, `urmtom` and `rpnl` all came from the
Flattrade REST position book at 15s, while the Upstox WS was already streaming
ticks for those same contracts into `_latest_ticks`, unused. Second,
`_auto_follow_option_stream` pinned paper deployments and paper open trades only —
a real-money position's contract was subscribed only if its strike happened to
fall inside the ATM band.

**The fix: push on the tick, keep the broker on its own clock.** Two SSE streams
(`/live-broker/marks/stream`, `/paper/open-positions/stream`) share one tested
coalescer (`app/tick_stream.py`), extracted from the market-header SSE that
already proved the transport works here. The broker book stays the source of
truth for quantity, average price and realized P&L; only LTP and unrealized MTM
are re-marked, and **never by re-deriving Noren's MTM formula** — Noren's base
price varies by position vintage, so `live_marks.py` applies the delta
`urmtom + (lp_tick - lp_broker) * netqty * prcftr * mult`, which is exact whatever
base the broker chose and collapses to the broker's own number when the tick
equals its `lp`. Every row carries `mark_source` ("tick" | "broker") and
`mark_age_ms`, so a broker-stale number is never shown as live.

The broker -> Upstox contract join is by **identity** (underlying, expiry, strike,
side), not exchange token: token 47291 is a Dec-2024 22600 PE, an Aug-2025 25350 PE
*and* the Sep-2026 23350 CE currently held. A token join silently resolves to a
contract that expired years ago and will never tick.

**Broker call volume, measured, not argued.** `FlattradeClient._post` is the single
choke point for every REST call, so it now feeds a meter exposed at
`/live-broker/call-meter`. One tab on /live-trading, 120s, 40 ticks/s replayed:

| | calls/min | PositionBook/min |
|---|---|---|
| Streaming | 35.9 | 12 |
| Polling fallback (same build, EventSource disabled) | 33.9 | 10 |
| Before (15s positions poll; same per-route composition) | ~36 | 12 |

Flat. The 15s `/live-broker/positions` poll is *disabled* whenever the marks path
has data, and the marks book is served from one 15s cache shared by every stream
and tab — so the position read no longer scales with tab count (two tabs measured
22.6 PositionBook/min against 24 before). /paper costs the Flattrade key **zero**
calls: paper marks come entirely from the Upstox WS.

**Result — tick to DOM commit, 40 ticks/s replayed, 300 samples each:**

| Page | before p50 | before p95 | after p50 | after p95 |
|---|---|---|---|---|
| /live-trading | ~7.8 s | ~14.5 s | **195 ms** | **225 ms** |
| /paper | ~1.3 s | ~2.2 s | **209 ms** | **225 ms** |

**Layer 2 — exit monitoring.** `LiveExitMonitor` slept a flat 1.5s between cycles,
so a breached stop waited on average 750ms (p95 ~1425ms) of pure dead time. A cycle
costs a measured 3ms idle / 13ms at 20 open trades (p95 25ms), so the interval was
almost entirely sleep. It now wakes on a tick **for a contract it actually holds**
(the other ~50 subscribed instruments cost nothing), floored at 200ms so a 40/s feed
cannot busy-loop a 13ms cycle. The 1.5s interval remains as a floor, so a dead feed
still cycles exactly as before. It also cycles once on start rather than sleeping
first — a restart used to leave open positions unwatched for 1.5s.

**Layer 3 — entry evaluation is untouched.** Entries stay gated on the closed 1m
bar in `runtime.py`; tick-driven entries would repaint signals and break backtest
parity.

Supporting changes:
- `ingest_ts` — the pipeline had **no local receive timestamp**. `ts` and
  `received_ts` are both broker-side clocks sitting a measured p50 254ms apart, so
  neither could time our own pipeline. Staleness gates now key off `ingest_ts`, and
  the stream stamps the waking tick's onto each payload, which is what makes
  tick-to-pixel measurable in production with real ticks.
- The SSE heartbeat is a real `heartbeat` **event**, not an SSE `: comment` —
  EventSource discards comments without firing any listener, so a client had no way
  to distinguish a live-but-quiet stream from a silently dead one. `useTickStream`
  watchdogs on it and falls back to polling.
- `_auto_follow_option_stream` now also pins live broker positions' contracts, read
  from the marks cache so it costs no extra broker call.
- `app/tick_replay.py` + `POST /_diag/tick-replay` — the measurement harness.
  Disabled unless `ALPHAFORGE_TICK_REPLAY=1`, injects only into the reserved
  `HARNESS|` key namespace that nothing in this system references, and never
  persists.

## [Unreleased] — The OCO is off; the product copy now says so (2026-09-09)

A worktree audit surfaced a class of defect the two preceding entries created and
did not close: **changeset A disabled the resting broker OCO and left A's own
operator-facing copy asserting it.**

The worst instance was the consent screen itself. `DeployToLivePanel` told the
operator "Deployed entries go live as NRML with a resting OCO backstop" at the exact
moment they authorize real money — and, below it, presented a *PC-down OCO backstop*
form asking them to set catastrophe stop/target percentages for a net that
`LIVE_BROKER_OCO_ENABLED=0` means will never be placed. Both now state the truth: the
software exit guard is the only protection, it runs only while the app runs, and
**there is no PC-down net**. The band inputs persist but are labelled inactive.

Two more surfaces said the same false thing in the other direction. The alert rail
and the blotter chip both read "the resting broker OCO **failed to place**" — but
nothing failed, because nothing was attempted; with the flag off this banner is the
steady state on every live position, not an exception. The rail also advised
"re-place the OCO", which no component can do. Reworded to name the actual cause.

**A real correctness bug in A's own band clamp.** `auto_square._marketable_prc` and
`kill_switch._leg_price` clamped an exit into the exchange band without checking
which side of the market the bound sat on. `ref` can fall back to `position["lp"]`
from an older vintage than the quote the band came from, so a floor at or above the
mark would lift a SELL exit ABOVE the market — where it RESTS UNFILLED instead of
crossing. That is the dangerous direction: `_square_position_impl` reports
`squared: True` on an *accepted* limit, so a position that never flattened would be
reported flat. An out-of-band reject is loud; a resting exit is silent. Both now
clamp only toward the market and fall back to the computed cross otherwise.

**`/live/resume` is compare-and-swap guarded.** It blind-wrote the entire `risk`
subtree, so a Stop landing between its read and its write would have been reverted
and the real-order path resurrected on a deployment the operator had just stopped.
`pause` stays deliberately unconditional — the restrictive direction must always
land — matching the rule `runtime.py::_set_deployment_status` already states.

**Documentation caught up with both changesets.** `LIVE_BROKER_OCO_ENABLED` existed
nowhere an operator would look; `backend/.env.example` still called
`LIVE_AUTOPLACE_ARMED` "the single master switch". The readback checklist's §E told
the reader to type `ENABLE` (removed 2026-09-08) and made "a two-leg resting OCO
appears at Flattrade" a *stop condition*, which now trips on every correct run — and
it never contained the `GetPendingGTTOrder` pairing readback the code cites it for.
That procedure now exists as **§E1**. `DEVELOPER_GUIDE`, `ARCHITECTURE` and
`STRATEGY_DEPLOYMENTS` each carried a PC-down-net claim that is no longer true, and
the deployment lifecycle is documented with the live hold. Dated audit records were
left alone — they correctly describe their moment.

Also: the dead `onArmedSummaryChange` plumbing is gone (its only consumer,
`LiveBanner`, is imported by nothing; `ExecutionStateStrip` renders the dry-run
verdict instead); the held dot uses a real amber, since `bg-warning` resolves to a
rose indistinguishable from `bg-danger` at 8px and `bg-amber` had no utility at all;
`tests/frontend/liveStopState.test.mjs` — 113 assertions committed in `ed737d1` and
executed by nothing since — now runs from a pytest wrapper; the two node-test
locations are consolidated under `tests/frontend/`; and five unanchored `.gitignore`
patterns are anchored (`*credentials*` would have swallowed a future
`backend/app/credentials_store.py` at any depth).

## [Unreleased] — Live controls: a hold that doesn't cost you your live authorization (2026-09-08)

Three operator-requested changes to `/live-trading`. The Market Pulse rework asked for
alongside them is specified but NOT built — see
`docs/superpowers/specs/2026-09-08-live-controls-and-market-pulse-design.md` §4.

**The typed `ENABLE` gate is gone.** Step 2 of Enable Live Execution keeps its review
content (caps, exits in force, arm advisories) and is now gated by a single consent
checkbox. That checkbox is the reason this was safe to do: it previously rendered
**only when forward validation FAILED**, so removing the typed gate on its own would
have let a *passing* deployment go live on a bare button click. It now renders on both
evidence paths, with wording that follows the evidence. The backend contract is
unchanged — `accept_unvalidated_live` stays conjoined with `unvalidated`, so a
validated enable still never claims an evidence override.

**A live deployment can now be held without being demoted.** Pause and Stop both route
through `_set_deployment_status`, which demotes `mode: live -> paper` on any transition
out of ACTIVE (the v0.56.0 invariant). That is correct — it stops resume / re-pin /
un-retire from silently re-authorizing real money — but it meant there was no way to
say "stop entering, keep everything else" without paying the full caps + consent
ceremony to undo it.

`POST /deployments/{id}/live/pause` and `/live/resume` flip `risk.live.paused`, which
`is_deployment_live_allowed` checks. That gates **new entries only**: `mode` and
`status` are untouched, so the invariant is never engaged and Resume re-authorizes
nothing that was ever lost. Critically, **a held deployment keeps managing its open
book** — the software guard, the resting OCO and the exit monitor all run off the
position registry, not this predicate. Paused is not flat, and the row says so. The
flag is cleared by both `/live/enable` and `/live/disable`, so a stale hold can never
be inherited by a fresh enable and silently place nothing.

**The Live Deployments pane moved out of the ⚙ drawer onto the page.** "What is trading
right now, and can I stop it?" is the opposite of set-and-forget; it took two clicks and
a scroll to answer. Now full-width above the core, with Pause/Resume beside
Disable/Stop, a `held` chip, and a collapsed summary that counts held deployments *out*
of the live figure — that number answers "how many can place an order right now?".
Mounted on the page only: a second copy in the drawer would give one deployment two
independently clickable Stop surfaces.

The consent gate is pinned by AST assertions (`tests/test_live_enable_consent_ui.py`
driving `tests/jsx_probe/consent_probe.cjs`) rather than a source grep — "is the
checkbox rendered unconditionally?" is a structural question a grep cannot answer
honestly, and all three regressions were mutation-checked.

## [Unreleased] — The broker OCO never rested; it fired at entry and the exchange rejected it (2026-09-03)

**The reported symptom was a price; the defect is a timing.** Two live BFO entries
(`SENSEX2690376800PE`, filled 144.55 and 146.72) each had a SELL leg rejected one second later:

    SELL ORDER PRICE [49.70000000] IS BEYOND LPP LIMIT: [87.65000000]
    SELL ORDER PRICE [50.35000000] IS BEYOND LPP LIMIT: [89.15000000]

Both are `LMT_BOS_O` — the broker's OCO engine, not `square_position`. A resting GTT/OCO never
reaches the order book; it lives in `GetPendingGTTOrder` until its trigger fires. These reached
it at the fill timestamp, carrying the broker's own note: `Ltp 144.85 is above 50.75`. The STOP
leg fired on an LTP-**above** condition that was already true at placement. `gtt.py` documents
the `oivariable` x/y -> leg pairing as UNCONFIRMED and asks for confirm-by-readback; this is that
readback, and it says leg1/`x` is the ABOVE slot — stop and target are swapped.

**The price was never checkable.** `compute_catastrophe_band` puts the stop at 35% of entry
premium by design (50% guard stop + `MIN_GAP_PP` 15 = 65% below), which reproduces both rejected
prices byte-for-byte. But the exchange's real LPP band is not knowable from any call this app
makes: GetQuotes returns only the far wider STATIC circuit (`lc` 0.05 / `uc` 2015.75 on that
contract), while the LPP ships as `le`/`ue` on the market-depth WebSocket, which is not
subscribed. A REST-side price pre-check would not have caught this and was not kept.

**Two consequences, both bad.** The PC-down catastrophe net never existed — `oco_verify` had
already found a MARGIN route to the same false `al_id` claim; this is a second, independent one.
And the LPP reject is the only thing that prevented harm: a SELL limit at 49.70 into a 144.85
market is MARKETABLE, so an accepted leg would have flattened the position one second after entry.

**Changed.** The broker OCO is now opt-in via `LIVE_BROKER_OCO_ENABLED` (default OFF), gated
before any broker round-trip so a disabled OCO spends no rate budget. `oco_al_id` stays None,
`auto_live` journals `oco_error="no_broker_backstop"`, and the Live cockpit alert rail says so —
the operator is told there is no broker net instead of being shown an id for one that never
rested. The in-process software guard is unchanged and remains the real protection; on
2026-09-03 it squared both lots at 09:39. Re-enable only after a live `GetPendingGTTOrder`
readback confirms the pairing (`docs/live-readback-checklist.md` §E).

**Also, defence-in-depth on the exit paths.** `auto_square._marketable_prc` now clamps the
square-off limit inside the exchange band it already fetches in Step 3.6 — the software square is
the path that actually flattens positions, and a rejected exit leaves one OPEN. And
`kill_switch._leg_price` clamped to `lc`/`uc` but then tick-rounded the clamped price *outward*,
walking it back out of band whenever the bound was not itself a tick multiple; it now rounds the
floor up and the ceiling down. These clamp the static circuit, not the LPP — they are not the fix
for the above.

## [Unreleased] — SENSEX VWAP Mean Reversion, shipped as capability after its edge gate failed (2026-09-02)

**The premise was measured before any code was written, and it is false.** 441 SENSEX sessions
(2024-11-25 .. 2026-09-02), forward 45-bar excursion, CAS-frozen bars excluded, every rule scored
against the SAME-DTE baseline — does it beat doing nothing on that day type? Fading VWAP loses at
every threshold from 1.5 to 3.0 ATR, on both sides, and RSI confirmation makes it WORSE (0.898
against a 0.951 unconditional baseline). The only positive cells are DTE0/DTE1 puts (+0.319 /
+0.229) and their entire lift is first-half: -0.040 and -0.063 in the second. SENSEX fell 4.7%
across the window, which manufactures the put-favourable base rate those cells were reading.

**The best conditioned variant dissolved when the split got finer.** Stretch >2 ATR above VWAP
plus ATM call aggression (`ce_volume_z - pe_volume_z` > 2) -> CE cleared a two-way half-split,
then failed a four-way one: Q1 +0.139, Q2 -0.124, Q3 -0.419, Q4 **+1.594**. One quarter carries
it. The signal fires on 64 of 441 sessions, 51 of them DTE0. Its mirror is -0.213 while the two
triggers fire near-symmetrically (7,694 vs 7,592 bars) at near-identical z-score means
(+0.254 / +0.250) — so the asymmetry is noise, not market structure. No VWAP-anchored variant
survived. The plugin ships anyway, by operator decision, on the `premium_momentum` precedent:
capability, not edge, with the numbers in its own docstring so no later session can confuse them.

**What it fixes regardless of whether the edge exists.** The parent bounds exits in absolute
points (`spot_target_pts` 5-80, `spot_stop_pts` 3-60) while SENSEX runs ~3.28x NIFTY's point
scale at near-identical RELATIVE volatility, so NIFTY's working geometry is outside the box, not
merely unfound (the `fde863a` failure). Exits here are ATR multiples converted per bar, floored
above 0.5 ATR because a sub-ATR stop sits inside one bar's noise. Direction (`fade_mode`) and
stretch basis (`use_sigma_basis`) are BOOL rather than str, because `_build_param_space` drops
string params entirely — a str mode knob would have been a dead knob of the `vix_boost_threshold`
class, present in the UI and invisible to the optimizer. A missing `regime` column now emits a
NAMED blocker; the parent turns every signal into an unnamed one on any path that has not
enriched it, which is indistinguishable from the filter working.

**Unoptimized baseline, 2025-09-01 .. 2026-09-01, ATM, 1 lot, costs on:** fade 883 trades / 31.3%
win / **-Rs 79,099** net (Rs 12,728 charges, PF 0.815); continuation 2,429 trades / 30.1% win /
**-Rs 202,182** net (Rs 33,156 charges, PF 0.848). Continuation fires 2.8x the trades and loses
2.6x as much — the `NON_ALPHA_PARAM_NAMES` principle ("more trades is the wrong direction in this
app regardless of signal quality") demonstrated end to end.

**Registers updated, not bypassed.** Two guard tests failed on the new plugin and both were
answered rather than silenced: `sensex_vwap_mean_reversion` added to `INTENTIONAL_DATA_DECLARERS`,
and finding #32's `cooldown_bars` count moved eleven -> twelve in `docs/BACKTEST_INTEGRITY_AUDIT.md`,
`optimizer.py` and its pinning test. DTE stays in `option_backtest.dte_filter` and deliberately
never reaches `evaluate()`: SENSEX DTE buckets are close to a weekday relabel and the mapping
CHANGED mid-window (DTE2 was Friday in the first half, Tuesday in the second; DTE3 Thursday then
Monday), so per-DTE tuning on ~46 sessions per half fits a weekday and deploys onto a different one.

## [Unreleased] — option flow reaches `evaluate()` (2026-08-28)

**`options_1m` has carried per-bar `volume` and `oi` for the whole history and no strategy
could read either.** `build_eval_ctx` hands `evaluate()` a spot frame and nothing else, so the
one genuinely untried information channel in this warehouse was unreachable: all 18 registered
strategies are underlying-led and all 25 indicators read spot OHLCV. Eleven columns now reach a
strategy through the existing `required_data` seam — `ce_volume`, `pe_volume`, `ce_oi`, `pe_oi`,
within-session `ce_oi_delta` / `pe_oi_delta`, causal same-minute z-scores of those four flows,
and `atm_volume_median_20d` for a liquidity floor. `flow_imbalance` is deliberately not a column:
the strategy composes it, because a derived value frozen into a column freezes today's definition
into records that cannot be re-derived.

**The 20-session baseline is computed in the data layer, and that is the whole design.**
`deployment_evaluator` clamps the live window to `LIVE_LOOKBACK_MAX = 1000` bars — under three
sessions. A `session_precompute` deriving a 20-session distribution would see full history in a
backtest and under three sessions live, computing a *different number* in each path while both
looked healthy; that is the `live-window-anchors-session-indicators` failure, where a session-VWAP
anchor error of 2.12 ATR silently inverted nine shipped strategies, and it is invisible to a
backtest by construction. The fetch therefore chooses its own query window, reaching 20 sessions
before the frame's first bar regardless of frame length. Verified on the real warehouse, both
indices: a 1,000-bar live-sized frame and a 15,000-bar backtest frame produce **identical values
for all eleven columns** on every overlapping bar.

**Bars are joined by identity — `underlying` + `expiry_date` + `strike` + `side` + `ts` — never by
token.** `option_contracts` stores a three-part `instrument_key` for expired contracts while
`options_1m` stores a two-part one, and `contract_key` is on only ~10% of bars, so a token query
returns zero rows and looks exactly like an empty warehouse. One `$or` clause per session pins that
session's exact contract, keeping the query on the compound index instead of scanning a strike
range that would pull most of the collection for a long backtest.

**Missing degrades, never misleads.** Staleness is zero — exact-minute match — because volume and
OI-delta are flows and carrying a previous minute forward would invent trading that did not happen.
A flat baseline (`std == 0`) yields NaN, not 0: a degenerate distribution cannot say whether a bar
is typical. A baseline shortfall and any session with no option bars at all are both named on the
coverage record and in the log rather than being averaged into a percentage. An unresolvable or
ambiguous frame instrument raises instead of returning an all-NaN column, which would be
indistinguishable from an empty warehouse.

No new declaration surface: `DataColumn` gained `source_kind`, defaulting to the existing
`candles_1m` behaviour so `vix` is byte-identical, and the AI capability, compiler and grounding
layers keep validating `required_data` against `DATA_COLUMN_REGISTRY` unchanged.

**Measured before building, not assumed.** §7.1 made the work conditional on `oi` being
non-trivially populated. Sampled 20,000 real bars per index: `oi > 0` on 99.58% (NIFTY), 99.86%
(SENSEX), 99.56% (BANKNIFTY); `volume > 0` on 98.26–99.96%.

**Three findings the real warehouse produced** (deliverable §15.4): 2026-08-27 has 375 spot bars and
zero option bars at any strike — an ingestion gap, now named rather than averaged away; **60.8% of
SENSEX same-minute 20-session OI-delta baselines are literally flat**, so `flow_imbalance` is
unavailable on roughly 61% of SENSEX bars and must be treated as a no-trade condition; and the
volume z-scores are one-sided — no volume z in the sample ever reached −1.5, against ~8.5% above
+1.5 — so a symmetric threshold on them will not behave symmetrically.

Suite 5,332 passed / 0 failed (from 5,287), 45 new tests. Mutation sweep over every shipped guard:
**34 mutants, 34 killed**. The first sweeps had 14 survivors — tests that were true but not
discriminating — and fixing them found two guards no test could ever pin (a redundant early return,
and an unreachable `except` that would have turned a schema bug into silent NaN) plus one real
defect: the fetch carried its own copy of the ATM-anchor rule, so the contract it QUERIED could
drift from the one the builder MATCHED — zero rows, wearing the face of an empty warehouse.

**This unblocks Candidate A; it does not screen it.** Four campaigns have failed and the
unconditioned ATM baseline is NO_EDGE on both indices. Screen against the pre-registered kill
thresholds in §4.1 before any plugin is written.

## [Unreleased] — live-window integrity, fail-closed drift gate, ATR Sigma Router (2026-08-20)

**A live-only defect class that no backtest could ever see.** Session-anchored values
(`vwap`, the opening range, the prior-session gap, pivot levels) are computed over ONLY the
rows handed to `precompute_all_indicators`. The backtest hands it the whole frame, so they
anchor at 09:15; the live evaluator hands it the last N bars, so they anchor at the WINDOW
start. An NSE session is 375 one-minute bars, so at the 200-bar default the window stopped
reaching 09:15 after 12:34. Measured at the 14:49 entry cutoff: VWAP off by +17.02 pts =
**2.12 ATR** on real NIFTY data — larger than a default 1-ATR entry band, which silently
FLIPS a momentum/fade signal. **Nine shipped strategies were affected**, including the
permanent built-in `confluence_scalper`. All now declare `live_lookback_bars = 400` (335 are
needed to reach 09:15 from the 14:50 cutoff; 400 also retains the prior session).
Pinned project-wide by `tests/test_live_window_vwap_anchor.py`, which fails if ANY registered
strategy reads a session anchor through a window under 335 bars, plus a meta-test so the
guard cannot pass vacuously.

**`detect_drift` failed OPEN.** It returned `False` — the ALLOW answer — whenever either hash
was missing, and called that "conservative". A deployment carrying no `strategy_source_sha`
therefore read as verified forever while having no source-drift protection at all. Six such
rows existed in the production database, one pinned to the literal string
`FAKE_PINNED_FROM_TEST`; any of them could have passed the resume/live gate against entirely
unverified strategy code. `detect_drift` now returns `False` ONLY when both hashes are present
and equal. Guarded by an EXHAUSTIVE property test (any `False` must imply both sides present
and equal) so no future "conservative default" can reopen it, plus two end-to-end regressions
driving the real resume route. The dev-era residue rows were removed after confirming zero
dependent signals/trades.

**New research plugin `atr_sigma_router`** — a deliberately small SEARCH SPACE, not an edge
claim: momentum / fade / volatility-expansion behind one INT parameter so the Optimizer
explores all three. Every threshold is a ratio (ATR, or bps of spot) so one parameter set
means the same thing on NIFTY (~24,500) and SENSEX (~80,000). **It has no demonstrated edge**
— four optimizer runs all failed their holdout (best in-sample +Rs 655,931 -> -Rs 518,145
out-of-sample), and at defaults nothing clears |t| > 2. Full record in
`docs/atr-sigma-router-optimizer-results-2026-08-16.md`.

**`docs/OPTION_BUYING_MICROSTRUCTURE_2026-08.md`** — a measured register answering "is there
anything to find?" before the next option-buying campaign. Headline: the ATM buyer's MFE/MAE
is **0.90-0.95 — a negative payoff BEFORE costs**. Five hypotheses tested and killed; 0DTE is
the WORST day to buy (net -4.43%/5min vs -1.48% at 1DTE), not the best; `candles_1m.volume` is
identically 0 for all four instruments so no relative-volume filter is possible; and the
expiry weekday ROTATED TWICE inside the warehouse, so a weekday-derived DTE rule reproduces
the real expiry on only 233/424 NIFTY sessions.

**The evaluator's call site is closed too.** `deployment_evaluator.py` pre-filtered with
`if pinned_sha:`, so the fail-closed `detect_drift` never ran for exactly the deployment that
had never been verified. The pre-filter is gone; the check runs on every evaluation, and the
three failing states are journalled under distinct reasons (`strategy_source_never_pinned`,
`strategy_source_unreadable`, `strategy_source_drift`) because "never verified" and "the file
changed under a running deployment" need different operator responses. Two more fixtures were
omitting the pin real creation always sets and had encoded the bypass; both now pin like
reality.

**Also:** corrected the `OptimizerStartReq.option_config` contract comment, which claimed to
mirror `OptionBacktestReq` while omitting `enabled` — the one field that gates the whole
overlay, and which defaults to `False`, so replaying a stored optimizer config verbatim runs
with option pairing silently OFF and reports `paired: 0`.

Verification: **4,973 passed, 4 xfailed**; the 5 `test_bootstrap_contract.py` failures are a
pre-existing launcher working-directory issue. Both images rebuilt; `/api/health` returned
`{"db":"ok"}`, frontend HTTP 200, 17 strategies registered with zero load failures.

## [Unreleased] — DTE opening-shock research plugin (2026-08-16)

- Added `dte_opening_shock_breakout`, an explicitly unvalidated NIFTY/SENSEX
  one-minute research plugin. It freezes the 09:15–09:44 range, derives direction
  from the 09:44 close versus the prior-session close, emits only the first
  same-direction break, and anchors its spot stop at the broken range boundary.
- The final signal bar is 14:48: a 14:49-labelled bar is known only at the hard
  14:50 entry cutoff. Research runs use a 15:00 forced exit; the plugin owns the
  earlier entry gate. Its live history requirement is 400 bars so the prior close
  and opening range remain available through the entry window.
- Closed a backtest-to-deployment defect: paper/live ordinary deployments now
  enforce `option_policy.dte_filter`, restrict selection to the nearest metadata
  expiry, and never fall through to a farther expiry for a convenient strike.
  Premium-native evaluation applies the same filter before it can create or mutate
  a session lock. DTE is computed from the signal candle's IST session date and the
  trading calendar, not process time or weekday assumptions.
- Added the frozen strategy contract, required Backtest/Optimizer settings,
  one-minute-versus-live-quote boundary and promotion gates in
  `docs/DTE_OPENING_SHOCK_STRATEGY.md`.

Development evidence only: the protected 2026 holdout was not queried. On the
2025-01-06..2025-01-31 training slice, both indices had 20/20 complete sessions
(7,500/7,500 spot candles). ITM1 DTE1/2 pairing was 6/6 for each index with costs
and a 1% premium-spread sensitivity: NIFTY net -Rs 1,788.21; SENSEX net
Rs 1,943.14. The read-only in-memory Optimizer rerank reproduced NIFTY exactly.
This proves plumbing, not profitability; live promotion remains blocked.

Verification: plugin/strategy contract set **25 passed**; deployment/DTE/premium
container set **68 passed** in a disposable network-disabled container; adjacent
deployment/optimizer/option-cost set **84 passed**. Python compileall passed. No
broker action, holdout query, live-setting change, running-backend rebuild, commit
or push occurred.

## [Unreleased] — takeover integrity regressions (2026-08-15)

- **Scheduled paper EOD square-off executes again.** `honour_allow_overnight=True` was
  accidentally parenthesized into `latest_tick_map()` instead of
  `square_off_open_paper_trades()`, raising `TypeError` inside the scheduler and skipping the
  15:00 paper exit. A one-cycle behavioral scheduler regression failed before the call-site fix;
  the old source-string assertion had proved only that the text existed, not which call owned it.
- **Evaluator wakeups are instrument-aware.** The runtime now watches the latest closed bar for
  NIFTY, BANKNIFTY and SENSEX independently. A fresh SENSEX/BANKNIFTY bar can wake deployment
  evaluation even when NIFTY stalls; per-deployment timestamps continue to suppress duplicates.
- **Unknown broker outcomes cannot be retried as clean failures.** A lost ACK may be returned as
  a resolved HTTP-200 `{placed:false, indeterminate:true}` response. The approval store now makes
  that token terminal `indeterminate`, clears it and returns `retryable:false`; the order ticket
  renders a blocking UNKNOWN state and deliberately leaves execution mode unchanged until the
  operator reconciles the broker book. This closes a duplicate-order path.
- **Manual stand-down and token state are honest.** Failed `LIVE_OFFLINE` writes surface loudly
  and refresh status. A shared broker-state helper treats either `expired` or
  `regenerate_after_6am` as expired across the command chip, OAuth banner and recovery banner.

Verification: focused safety set **121 passed**; full host suite **4,896 passed / 4 xfailed /
0 failed** in 41.89 seconds; Python compileall and optimized frontend build passed; scoped
adversarial re-review approved the lost-ACK and token-state closures. Backend/frontend Docker
images rebuilt; `/api/health` returned `{"db":"ok"}` and the frontend returned HTTP 200. No
broker order, broker login/logout, deployment-live mutation or push occurred. Market-session
validation remains open.

## [Unreleased] — NSE/BSE closing-auction session split (2026-08-10)

**SEBI's Closing Auction Session took effect 2026-08-03 across NSE, BSE and MSEI,
and it changed the shape of the trading day for the first time in the app's history.**
Cash/index continuous trading now ends **15:15** with an auction to 15:35; equity
derivatives trade on to **15:40**. Spot and options no longer share a day length
(375 vs 385 one-minute bars).

The consequential part is not the extra ten minutes — it is that **the index freezes
during the auction**. Every NIFTY 50 / SENSEX constituent is F&O-eligible, so nothing
trades and the published index stops moving. Measured on NIFTY 2026-08-03: 14
consecutive zero-range bars at 24573.35, then 24774.30 — a **+200.95 point (+0.82%)
one-bar gap**. Fed to a stateful indicator that is actively harmful: ATR and Bollinger
width decay toward zero across the flat bars, then every breakout gate fires on a
synthetic gap.

- **New `backend/app/session_spec.py`** — the single date- and segment-aware source of
  session bounds, keyed on `CAS_EFFECTIVE_DATE = 2026-08-03`. Everything before that
  date resolves to the legacy shape, so ~2 years of stored history and every backtest
  built on it are untouched (pinned by `test_pre_cas_day_is_untouched`).
- **Auction bars are excluded from indicator input** via a new `in_cas_window` column,
  applied at the single `_reset_on_gap` choke point so all ~25 indicators inherit it.
  State indicators (ema/rsi/atr/macd) hold their last real value across the window;
  event markers (`fvg`, swing points, `nr7`) read empty rather than being forward-filled,
  which would otherwise have manufactured ~15 fresh signals per day. The bars stay in
  the candle series — the 15:29 bar carries the official close, so dropping it would
  make every daily close in the warehouse wrong.
- **Live guards watch to 15:40.** `live_position_guard`, `live_sl_monitor` and
  `live_exit_monitor` bounded market hours at 15:30, which would have left an open
  option position unguarded for the last ten minutes of its own tradeable session.
  Entry gating is unchanged — entries were already blocked from 14:50, before the
  auction starts, so no new entry gate was needed.
- **Option coverage is date-aware.** A complete post-CAS contract-day is 385 bars; the
  audit compared against a flat 375, so a day missing the entire 15:30–15:40 tape would
  have reported 100% coverage. `_weekday_counts` also stops expecting 375 bars on
  market holidays, which it previously did.
- **UI**: `market_status` gains `cas` and `derivatives_only` phases plus
  `derivatives_close_ist`/`cas_start_ist`; the cockpit pill and Live Signals chip render
  them. `lib/time.js` end-of-day bound moves 15:30 → 15:40 so range queries stop
  truncating the last ten minutes of every option series.
- **Measured against the live warehouse (2026-08-10)**: Upstox serves the full extended
  session — **385 bars/contract, last bar 15:39, every contract complete** on every
  post-CAS day for NIFTY, BANKNIFTY and SENSEX. No vendor escalation needed. (Flattrade's
  *historical* API does compress the window into its 15:29 bar; that artifact is
  Flattrade-only and does not affect our data.) New
  `backend/scripts/audit_cas_session_coverage.py` reports this on demand.
- **The damage, quantified on the real 2026-08-03 NIFTY frame**: unsuppressed ATR decays
  to **35%** of its true value across the flat bars (9.689 → 3.439), then spikes to
  **181%** on the auction-close bar (17.547) — a **5.1× swing in one minute**, entirely
  artifact. Our stored 15:29 bar carries a true range of 200.95. With suppression ATR
  correctly holds at 9.689 throughout.
- **★ The artifact bleeds into the next morning, which is the real reason this matters.**
  `gap_before_mask` deliberately does not flag cross-date boundaries (whole-frame EWM is
  designed to carry across them), so the poisoned state propagates into the next session.
  Measured over four consecutive post-CAS days, unsuppressed ATR is off by **+57% to
  −39% at 09:15** and **+34% to −15% at 09:25 — the exact minute the signal window
  opens** — converging only around 10:30. The sign flips day to day depending on whether
  the decayed flat-bar state or the jump-bar spike dominates. The exposure was never the
  untradeable auction window; it was **the first ~75 minutes of every trading day from
  2026-08-03 onward**. Pinned by `test_artifact_does_not_bleed_into_the_next_session`.
- **Unrelated gap found while measuring, since resolved**: BANKNIFTY had no data at all
  for 2026-08-03 (0 spot bars, 0 option contracts) while the other instruments had a full
  session — a failed ingest, not a CAS effect. Operator re-synced 2026-08-10; it now
  reads 375 spot bars / 14 frozen and 20 option contracts at 385.
- **Off-session rows no longer reach analysis, and are gone from storage.**
  `load_candles_df` applied no session filter while the chart's `_regular_session_rows`
  did, so stale-feed artifacts were invisible on the chart but fed to
  `precompute_all_indicators` as market minutes — **143 spot rows and 16 option rows**,
  including bars stamped 23:47 (2026-05-29) and 00:09 (2026-06-01). New
  `session_spec.session_rows_mask` is the single owner of "is this bar in a session";
  `load_candles_df` applies it, with `include_off_session=True` for repair tooling.
  Filtering at read rather than ingest keeps the raw vendor record intact.
  Two rules had to stay date/segment-aware rather than flat: **15:30 is an artifact on
  2025-11-03 but a legitimate option bar from 2026-08-03**, and **short sessions are
  exempt from the time-bounds rule** because Muhurat bounds are unmodeled and the
  exchange has scheduled it both in the afternoon and in the evening.
  `backend/scripts/purge_off_session_candles.py` (dry-run default, JSON backup,
  `--restore`) removed all 159 rows across 28 instrument-days and **recomputed the
  integrity hash for each** — without that the audit would have reported `hash_mismatch`
  on exactly the days it cleaned. After: every affected day reads 375 bars ending 15:29,
  post-CAS option days still hold 385 ending 15:39, and surplus / hash_mismatch /
  unexpected_session are all **0** across NIFTY, BANKNIFTY, SENSEX and INDIAVIX.
  A day storing more bars than the session can hold now reports **`surplus`** rather than
  `ok`, so new artifacts cannot rot silently.
- **Spot audit is calendar-aware too.** `warehouse.summarize_audit_days` used a flat
  `expected_per_day=375` while `get_coverage` already resolved per-day counts, so the
  2025-10-21 Muhurat session reported **incomplete at 60/375** when 60 is correct. It now
  resolves each date through `session_spec` (pass an int to pin; `segment=OPTIONS` audits
  option days at 385). `expected_candles` becomes the true sum rather than
  `len(dates) × 375` — 158,625 → **158,310** on the full NIFTY history; `expected_per_day`
  reports `None` when a window mixes session lengths instead of asserting one; holidays
  inside a window report `not_a_session` rather than counting as a shortfall; and data
  stored on a closed day reports `unexpected_session`. NIFTY incomplete days **5 → 4**.
- **Verified end-to-end against the live warehouse**: `/api/options/coverage` reports
  375/contract for 2026-07-30..31 and **385/contract from 2026-08-03**, 100% complete
  across NIFTY/BANKNIFTY/SENSEX; `/api/warehouse/audit/NIFTY` reports 423 days,
  **0 missing, 0 hash mismatches**; `market_status` serves the new `cas_start_ist` /
  `derivatives_close_ist` fields.

Suite: **4445 passed, 4 xfailed**.

## [Unreleased] — Stage 1 integrity + promotion freedom (2026-08-01)

### Stage 1 integrity

**Outcome: all eight confirmed MED optimizer rows and the Stage-1 truth/workflow gaps
are closed without restoring research qualification as a deployment veto.**

- MED #14/#23 were stale rows already subsumed by HIGH #18/#28. The six surviving
  defects were fixed independently: option re-rank and WFO final analysis honor
  stop/pause; early-stop evidence separates actual trials from its ceiling; robustness
  excludes no-op/duplicate perturbations and handles negative objectives symmetrically;
  drawdown objectives are normalized by total absolute trade P&L in the same unit.
- Serial, ordinary fork-worker, WFO fork-worker, compact-window and resume metrics now
  carry the same unitless drawdown basis. The first full-suite run exposed the missing
  worker denominator; the serial/parallel parity gate now pins it.
- Dashboard summary uses an inclusion projection that omits root/nested trade/equity and
  portfolio-curve arrays. Runtime payload fell from 62,924 bytes / 3,087 ms to
  **1,857 bytes / 348 ms**. Latest Backtest KPIs use the shared dispatch-aware selector,
  so premium-native results show rupee values and ordinary results remain in points.
- Stale phase/roadmap/yfinance copy is removed. Execution navigation uses **Deploy
  Strategies** and **Live Broker**. Startup warns safely for absent/malformed `FERNET_KEY`
  without logging the secret, and live guidance names both static-IP environment keys.
- Backtest Lab adds advisory spot-data **Check → Ingest missing → automatic recheck**.
  Check is read-only; Ingest delegates to the production audit/fill/re-audit helper;
  deterministic runs remain operator-promotable and are not gated on a preflight click.
  Async no-candle failures now persist the same audit details as the sync route.
- **Verification:** pre-fix regressions failed for every surviving MED and the absent spot
  workflow; host **4,354 passed / 4 xfailed / 0 failed**; selected backend-container
  behavioral set **142 passed / 9 repository-layout source tests deselected / 0 failed**;
  compileall, host/Docker frontend builds, rebuilt service health, runtime summary/spot
  checks and canonical-`localhost` browser interaction pass. A cosmetic favicon 404 remains
  outside Stage 1. No Flattrade call, order mutation or live-mode change occurred;
  publication followed only after explicit user approval on 2026-08-01.
- Added a consolidated next-agent checkpoint at
  `docs/STAGE1_INTEGRITY_SESSION_HANDOFF_2026-08-01.md`: current runtime/safety state,
  eight-finding closure map, implementation files, verification ledger, residual risks,
  ordered roadmap and exact takeover commands. Normal entry points now link to it, and a
  stale claim that optimizer analysis ignored pause/cancel was removed.

### Promotion freedom with finite-config safety

**Outcome: the four verified HIGH optimizer defects are closed, and research
qualification is advisory rather than a deployment veto.**

- Grid, sequential Optuna, parallel Optuna and resume share one finite-result
  promotion path. A finite candidate snapshot can be promoted before the job ends,
  including a legitimate zero-parameter strategy. A completed finite candidate is
  retained even when trade-count,
  direction or survival research screens fail; its qualification flags travel to
  the preset/deployment quality warning and require acknowledgment. NaN/infinity
  anywhere in its params or metrics, and errored trials, remain ineligible and cannot
  enter rankings or saved results.
- A zero-survivor option sweep retains the highest-ranked finite finalist and
  `done_no_survivor` can be saved as a preset. Honest WFO also calculates the unseen
  window for finite guardrail-failing params and retains them for optional promotion,
  while keeping qualified-only robustness statistics separate.
- A technically executable Strategy Library snapshot, preset or backtest config may
  be promoted to paper, and later to live by the user's separate live-enable act.
  Failed/running backtest status is now an explicit acknowledgment warning instead
  of a hard veto. Registered strategy, 1-minute capability, schema/range validation,
  retirement, source drift, deterministic finite signals, and every live
  operational/risk preflight remain enforced. The same competency check is repeated
  when a paused deployment resumes and immediately before live enablement.
- Non-finite numeric values are rejected at optimizer, strategy-param and deployment
  execution boundaries, including trailing/breakeven, daily caps, friction, capital
  and premium-trigger configuration. AI-authored Python strategies additionally reject
  random/time-dependent APIs and must reproduce the same canonical smoke pass twice.
- Optimizer-injected indicator parameters now come from one backend catalog shared by
  optimization and deployment validation, so a valid optimized preset is not vetoed
  later merely because its indicator keys were absent from the strategy's base schema.
- The deployment wizard preserves nullable strategy defaults instead of coercing them
  to zero/empty values, exact-fetches older deep-linked backtests beyond the first list
  page, and recovers in place when the backend requires warning acknowledgment. Source
  and mode labels now distinguish Strategy Library, paper, signal-only, and live
  real-money deployments without implying that research evidence grants authority.
- A truncated survival sweep now distinguishes `evaluated`, total `finalists`, and
  `not_evaluated`; failure reasons are counted only for finalists that actually ran.
  Budget/cancel/pause stop causes reach the UI, which explicitly discloses incomplete
  coverage rather than labelling the untouched tail as failed.
- An optimizer that falls back to sequential evaluation because another job owns the
  fork pool no longer tears down that other job's pool in its `finally` block.
- Parallel trial promotion now captures the winning params and metrics from the same
  completed result tuple. This preserves pinned dimensions and prevents the previous
  winner's metrics from being attached to new best params.
- **Verification:** policy regressions were observed failing on the former hard gates
  before the fixes; the final focused promotion/deployment/evaluator set is **264
  passed**. Backend compileall, the optimized frontend build, and rebuilt Docker
  services pass; the full host suite is **4,326 passed / 4 xfailed / 0 failed**, and
  the selected in-container route/Motor regression set is **212 passed / 4 deselected
  / 0 failed** (the deselections are repository-layout source-contract tests already
  green on the host). Backend health reports `db: ok`; frontend returns 200. A hard-
  refreshed browser smoke verified all three promotion sources, 10 compatible Strategy
  Library entries, nullable direct-strategy inputs, an older optimizer snapshot, and
  zero console errors/warnings.

## [Unreleased] — the live path learns what it holds (2026-07-29 → 2026-08-11)

**Outcome: the app can now see what it is holding. Twelve changes to the real-money path;
EIGHT have never run in a market session — see `docs/LIVE_VALIDATION_PLAN_2026-08.md`.**

- **Your daily loss limit can finally see an open position.** It was evaluated only when a
  new signal arrived, and could only ever see CLOSED trades — so a position running against
  you all afternoon tripped nothing at all. The guard now records the broker's own P&L
  every cycle, and a background check re-evaluates the limits every 10 seconds. A mark that
  stops updating reads as UNKNOWN rather than as zero.
- **P&L is measured from the price you actually paid.** The app stored the pre-trade
  reference premium, not the fill. On the one real trade taken so far that was 33.35 versus
  a 33.20 fill — and no P&L was ever computed for it at all. Statutory charges (STT, GST,
  stamp, exchange) are now recorded on every close.
- **The software guard only touches positions AlphaForge opened.** It previously adopted
  every position in your broker account — including ones you placed by hand on the mobile
  app — gave them an invented 50% stop, and folded them into the basket controls.
- **Orphans clean themselves up at boot.** A missed 15:00 square-off left paper trades open
  forever, consuming position slots and capital; an interrupted sync left the warehouse
  buttons permanently disabled. Both now self-heal. Measured on the real database: 9 stuck
  runs and 19 stranded trades cleared.
- **A session missed while the PC was off is no longer invisible.** The planners appended
  forward from the last stored day and repaired only SHORT days, so a wholly-missed session
  fell into a blind spot between the two.
- **The app tells you before the bell whether the day can trade.** A new 08:45 check reports
  a blocked feed, an expired token, or a broker that is down while a strategy is live. On
  2026-08-04 the candle roller started 71 minutes after the open and nothing said so.
- **Paper stops rehearsing a different accounting basis.** The cost toggle changed what the
  exchange was reported to take; the deployment's own cost schedule was being discarded for
  module defaults; and `allow_overnight` — a preference about end-of-day — was exempting
  positions from the basket **stop-loss**, Stop-ALL, and strategy deletion.
- **A promoted deployment stops reading as dead.** Going live made it vanish from every
  screen that reports performance, showing 0 trades under its own LIVE badge.
- **Verification:** 4,573 passed, 4 xfailed, 0 failed. Two of the fixes above were bugs
  introduced during this work and caught by adversarial audit — both had passed the full
  suite. Nothing here has been validated against a real fill.

## [0.58.0] — the numbers you see are finally the numbers that happened (2026-07-31)

**Outcome: a whole class of reporting defects is closed, and one critical bug means
every paired-option backtest saved before 2026-07-30 was wrong and must be re-run.**
Full technical register: [`docs/BACKTEST_INTEGRITY_AUDIT.md`](docs/BACKTEST_INTEGRITY_AUDIT.md).

- **⚠ Re-run any saved backtest you rely on.** Options candles are grouped by contract.
  A newer field (`contract_key`) is present on only ~2% of stored candles, and the
  missing ones were silently collapsed into a single bogus group — so most option
  legs could not be matched to their signal. One Confluence config paired **10 of 253**
  signals before the fix and **253 of 253** after: net ₹13,007 → ₹2,90,443. Any paired
  backtest saved before 2026-07-30 understated its trade count, and therefore every
  number derived from it. Premium-native runs were never affected.
- **Premium strategies now show their trades and their KPIs.** These strategies keep
  their real result in a different place than ordinary ones, and the results page was
  reading the empty one — hence blank Trades / Win rate / Profit factor / Net P&L next
  to a large "Highest account value". The KPI grid, Trades pane, Run Journal and trust
  scorecard all read the right envelope now, labelled in ₹ rather than points.
- **The optimizer stopped tuning your position size.** It had invented a 0–100 range for
  `lots` and maximised it, which is why a run set up with 5 lots reported 100. Sizing and
  risk knobs are pinned to what you entered; parameter ranges are never invented — they
  come from the strategy itself or are pinned explicitly.
- **Costs are no longer understated.** The bid/ask spread is now reported as its own
  line (`total_spread_cost_value`) and included in the total; a run with costs disabled
  says so. Measured understatement on a real run: 3.7×.
- **Walk-forward reports the size of the decay, not just pass/fail.** A boolean cut at
  10 points was hiding 9.4- and 9.7-point decays on strategies that then failed out of
  sample. Premium runs now get a real walk-forward over their option trades instead of
  an automatic pass, and an unmeasurable split says `measured: false` rather than
  claiming success.
- **The optimizer reports the configuration it actually chose.** One entry window is now
  used across trial scoring, re-ranking, the saved run and the applied preset; the best
  result is re-persisted at finish; and `best_value_metric` records which objective
  produced the number. A single failing parameter combination no longer destroys an
  otherwise-complete search, and an out-of-range value no longer makes the job-history
  page fail to load.
- **Coverage preflight tells the truth.** It certified 100% coverage on a run that paired
  4%, because it queried the database directly instead of using the same lookup the
  backtest uses. It now runs through the real one.
- **Saved runs got 97.8% smaller** (155.3 MB → 3.5 MB) by not sending every trade and
  candle to the results list; Monte Carlo now samples across the whole run instead of
  its first 1,000 trades and discloses when it truncates; failed runs can no longer be
  deployed; and a "Max capital deployed" card plus a real Context Edge breakdown replace
  what used to read UNKNOWN.
- **Live entry parity:** premium backtests stop taking entries after 14:50, matching the
  live cutoff, so a backtest cannot count trades live would refuse.
- **Verification:** 4,271 passed, 4 xfailed, 0 failed. A new `tests/test_no_undefined_names.py`
  runs pyflakes across the backend — three `NameError`s reached users this cycle because
  the older tests asserted that a name *appeared* in a file, which cannot tell a use from
  a definition.

## [0.57.5] — plain-English strategies reach the optimizer (2026-07-29)

- **Phase 1 of the strategy builder is complete.** A strategy described in words can now
  become a premium-native plugin end to end: both generators know the mechanism, the
  wizard carries and displays the generated config instead of discarding it at install,
  paper trading honours its exit time, and the backtest replays its sizing.
- **The authoring loop answers back.** When the model needs a decision it opens the
  answer box (previously only at one of the two points it could happen); an invalid
  strategy id is offered as a valid suggestion rather than the regex that rejected it;
  the capability verdict stopped reporting the lazy leg as unavailable when it ships;
  and unparseable model output gets one bounded repair attempt before failing.
- **Spec mode moved to `gemini-3.6-flash`** and no longer caps newer models' output.

## [0.57.4] — one account, one set of limits (2026-07-27)

**Outcome: the last of the pre-real-money blockers is closed. All four are done.**

- **Your account-wide safety limits now actually stop trades.** Each deployment
  policed only its own trades, so "max 5 open positions" and the daily loss limit
  meant *per strategy*, not per account: five strategies could each open five
  positions, and losses in one were invisible to the others. Entries are now
  checked against the WHOLE account first — every open position and every rupee
  won or lost today, across every deployment.
- **A daily-loss breach now stops the desk, not just one strategy.** Hitting the
  account loss limit trips the safety latch and halts the engine, so no other
  deployment can keep trading into the same bad day. Clearing it takes an
  explicit reset, as before.
- **A corrupt trade record can no longer halt your whole account.** Unreadable
  P&L in a single journal row is treated as "I don't know the number" — the
  entry is refused, but the desk keeps running. Only a real, measured breach
  stops trading.
- **Verification:** 3,639 backend tests passed, 4 expected failures, 0 unexpected
  failures — including tests that drive the real entry path with the account at
  its limit. Not yet validated in live market hours.

## [0.57.3] — a concurrent Stop now beats a late Enable (2026-07-25)

**Outcome: the second of the three pre-real-money blockers is closed.**

- **Stopping a deployment while it is being enabled now wins.** Enabling live
  execution runs a preflight (broker readiness, engine check, evidence compute)
  before it writes. A Stop, Disable, pause or archive that landed during that
  window used to be silently overwritten by the late write, re-authorizing real
  money on a deployment you had just stopped. Enabling now refuses with a clear
  409 if the deployment changed underneath it, naming its current state.
- **Safety actions no longer revert unrelated changes.** Pause/stop/archive
  previously wrote the entire deployment document back from a stale read, which
  could undo a concurrent update. They now write only the fields they own — and
  remain unconditional, so a safety action always lands.
- **Verification:** 3,628 backend tests passed, 4 expected failures, 0
  unexpected failures, including a test proving a mid-preflight Stop is no
  longer overwritten. Not yet validated in live market hours.

## [0.57.2] — transmit fence: Stop now reliably fences an in-flight order (2026-07-25)

**Outcome: the first of the three pre-real-money blockers is closed.**

- **Stopping a deployment now stops orders that are already in flight.** The
  executor authorised an entry once, then made several broker round-trips
  (margin checks, engine check) before transmitting — a window of seconds in
  which a Stop, Disable, pause or daily-loss halt would report success while the
  order still went to the broker. Authorization is now re-checked against
  freshly-read state immediately before the send, with no further waiting in
  between, and the order is refused if anything changed.
- The re-check reads the deployment again and re-decides against the current
  clock, and treats a *paused* deployment as unauthorised (pausing previously
  left the live flag untouched). If the deployment cannot be re-read, the order
  is refused rather than sent.
- **Verification:** 3,623 backend tests passed, 4 expected failures, 0
  unexpected failures, including a test proving nothing reaches the broker when
  authorization goes stale mid-flight. Not yet validated in live market hours.

## [0.57.1] — Live Cockpit page audit: functionality & UX fixes (2026-07-25)

**Outcome: the reported drawer bug is fixed, a lost safety surface is restored,
and the page's dead/misleading states now tell the truth.**

- **Configure drawer is usable again.** Its sections were being squashed and
  silently clipping their own content (measured: 231px shown of 653px) while the
  panel itself could never scroll — which is why deployments and settings could
  neither be reached nor edited. Sections now keep their height and the drawer
  body scrolls.
- **Restored the execution-state verdict.** The cockpit rewrite had dropped it,
  so the page no longer showed whether a signal would transmit a REAL order, the
  exit-gap warning, or the Stand-down control. All three are back, directly under
  the command bar.
- **Removed a duplicated market ticker** (the app shell already renders one), which
  had been pushing the trading panels below the fold and opening a second data
  connection with a second Start/Stop stream toggle.
- **Dialogs can no longer be clipped.** Tall dialogs — including the real-money
  "Enable Live Execution" form — are now scrollable on short screens instead of
  losing their confirm button off-screen.
- **Honest states instead of dead ones:** Funds, Holdings and the Order book now
  say the broker session is not active rather than spinning "Loading…" forever;
  the Day Stop tile shows the real daily-loss cap and how much is used; the
  reconciliation badge no longer shows a green "Reconciled ✓" while that check is
  failing; and the post-login banner clears itself instead of claiming success
  hours later.
- **Safer controls:** Disconnect now asks for confirmation and names the open
  positions it would strand; the command bar's Kill control reads "Kill switch ↓"
  so it can't be mistaken for a fire button; the Guard tile now fails safe
  (matching the guard panel) instead of reporting "DRY-RUN" on a partial read.
- **Accessibility & theme:** the closed drawer is no longer keyboard-reachable,
  gained proper dialog semantics and focus handling, broker status no longer
  relies on colour alone, only one broker popover can be open at a time, and the
  command bar uses theme tokens so it stays readable in the light theme.
- A real-money fill now refreshes positions/orders/P&L immediately rather than
  showing pre-trade values until the next poll.
- **Verification:** 3,610 backend tests passed, 4 expected failures, 0 unexpected
  failures; frontend build compiles; every fix confirmed in the browser against
  the running app.

## [0.57.0] — Live Cockpit: market-analysis engine (2026-07-22)

**Outcome: the cockpit's market-intelligence panels are live — regime, trend,
support/resistance and option analytics, all computed deterministically and
reported honestly.**

- **Market Pulse** now shows the market's **structure/regime** (Bearish → Strong
  on a 5-segment meter) with a confidence bar and a plain-English rationale, the
  **trend on four timeframes** (intraday, daily, weekly, monthly), and a
  **support/resistance range bar** showing where spot sits between the nearest
  levels, with the day pivot.
- **Market Analysis** shows put/call ratio, max pain, IV rank, the ATM straddle
  with its implied move, net delta/theta, and the ATM option chain.
- **New read-only endpoints:** `GET /market/analysis` (server-cached ~8s) and
  `GET /live-broker/holdings`, which fills the account panel's Holdings tab. No
  broker-mutating endpoints were added.
- **Honest by construction.** Every figure is computed from data the app already
  has, and anything that cannot be computed is reported as "—" with a plain
  explanation rather than a guess: the put/call ratio and max pain are withheld
  when the feed carries no open interest, and IV rank states when it is derived
  from India VIX instead of the option chain's own IV history.
- **Verification:** 3,610 backend tests passed, 4 expected failures, 0 unexpected
  failures; frontend build compiles; the endpoint and both panels were verified
  against live market data in Chrome.

## [0.57.0-phase1] — Live Cockpit redesign, Phase 1 shell (2026-07-22)

**Outcome: the Live Trading page is re-organised from a long vertical scroll into
a trader cockpit — market context, risk, positions and quick actions all in view,
with set-and-forget config tucked into a drawer.**

- **Always-on cockpit.** A persistent command bar (a live MARKET OPEN/CLOSED
  pill, the full market ticker, and a compact Upstox/Flattrade connection module),
  an always-on core (live-risk KPIs, open positions, kill switch, software guard,
  one-click quick-trade, and a deployments summary), a slide-out **Configure**
  drawer holding deployment control, the GTT/OCO backstop, and basket overall
  controls, and a professional tabbed **account panel** (Funds & Margin,
  Holdings, Order book, Trade book).
- **Broker connection module.** Upstox (data) and Flattrade (execution) chips
  show connection state and offer Reconnect / Disconnect / Login through the
  existing OAuth endpoints — never the shared MCP.
- **Reuse, not rewrite.** Every panel is an existing component, re-organised; the
  previous LiveDashboard was retired and its helpers moved verbatim to a shared
  module. The real-money consent flow and all safety banners (degraded, unguarded,
  no-broker-backstop, the stale-data stamp) are preserved.
- Market Pulse (regime + multi-timeframe trend + support/resistance) and Market
  Analysis (PCR, max-pain, IV rank, straddle, greeks + option chain) show
  "coming online" placeholders — they light up in Phase 2 when the read-only
  `/market/analysis` engine lands. No broker-mutating endpoints; no backend
  change in this phase.
- **Verification:** host build compiles; 3,564 backend tests passed, 4 xfailed,
  0 failed (incl. 7 new cockpit contract tests); cockpit verified end-to-end in
  Chrome (drawer, tabs, broker popover, no console errors).

## [0.56.5] — deployment-source validation parity + AI-install rollback (2026-07-21)

**Outcome: a preset/backtest can no longer become a dead ACTIVE deployment, and
a failed AI strategy install can no longer corrupt the plugin registry.**

- **Preset/backtest validation parity (release-audit H5).** Deploying from a
  saved preset or backtest result now runs the SAME validation as a direct
  strategy deploy — the referenced strategy must exist in the registry, support
  1m and the chosen instrument, and carry only known, in-range params.
  Previously these sources were deployed straight from the database with no
  validation, so a preset referencing a deleted/renamed strategy, an
  unsupported timeframe, or unknown/invalid params produced an ACTIVE deployment
  that could never emit a valid signal. The validation is now a single shared
  chokepoint used by every source type (and carries the nullable-param
  tolerance from 0.56.4).
- **AI-install plugin-file rollback.** Installing an AI-authored strategy (spec
  or full-Python) that compiles but fails to load no longer leaves a broken
  `.py` on disk — which would have broken every subsequent registry reload and
  the next app boot — and a failed `overwrite` re-install now restores the
  previously-working strategy instead of destroying it. Both install paths share
  one write-with-rollback helper.
- The New Strategy / AI authoring wizard was audited end to end and found
  robust (persistent error panels, provider-status gating with a clear
  "configure a key" hint, capability explainer, next-step panel); no changes
  were required there.
- **Verification:** 3,557 backend tests passed, 4 expected failures, 0
  unexpected failures.

## [0.56.4] — paper-mode lazy-leg arming + direct-deploy nullable params (2026-07-21)

**Outcome: the Phase-5B lazy contingency can now be forward-tested by paper
trading (it was backtest + live only), and premium-momentum deploys directly.**

- **Paper-mode lazy-leg arming.** The opposite-side "lazy" reversal leg that
  arms when a primary leg stops out was shipped in backtest and live but not in
  paper — arming rode the live guard-close hook that paper trades never reach.
  The pickup, entry, latch and exits were already mode-agnostic, so only arming
  was missing. A shared pure predicate (`lazy_arm_side`) now gates arming for
  both rails (each classifies its own stop reasons), and a paper exit-marker
  hook arms the opposite leg on a primary paper stop-out. A stopped CALL arms
  the lazy PUT and vice versa; one shot per primary side; respects the entry
  cutoff; never fires on target/time-stop/EOD closes. 16 new tests.
- **Direct deploy of nullable-param strategies (release-audit H4).** The general
  strategy-deploy validator rejected any float/str param whose value was `None`
  as "must be numeric". premium-momentum's many legitimately-nullable params
  (default `None` = "not configured") made it undeployable through the standard
  path despite showing as compatible. `None` is now accepted for a param whose
  schema default is `None`; required params and non-`None` values are still
  fully validated. 3 new tests.
- **Verification:** 3,549 backend tests passed, 4 expected failures, 0
  unexpected failures. NB: the premium-momentum edge hunt previously
  CLOSED/FAILED — this is a pure-capability completion, not an edge claim.

## [0.56.3] — live-safety quick wins from the release-audit triage (2026-07-21)

**Outcome: four verified capital-safety gaps closed; the remaining audit
blockers are triaged, planned, and tracked in `docs/AGENT_TODO.md`.**

The 2026-07-20 external release audit's findings were adversarially re-verified
against the actual code (evidence table in `learning_log.md`); the confirmed
quick wins landed:

- **Fail-closed account ceiling (H3):** when the live safety configuration
  cannot be read — or holds an invalid `max_lots_per_order` — the live-deploy
  context now disables live for that cadence (deployments fall through to
  paper) instead of trading on a guessed 20-lot default.
- **Poisoned-cap guard (H2):** the live caps governor refuses a non-finite
  `daily_loss_cap` (`invalid_daily_loss_cap`, pause). A NaN cap would otherwise
  silently disable the daily-loss breaker, because every NaN comparison is
  False. Route-level finiteness validation already existed; this closes the
  crafted/migrated-document path.
- **Breach demotes to paper (C4):** a daily-loss breach now sets
  `mode: "paper"` in the same write that pauses the deployment, so a later
  plain Resume can no longer re-authorize real money. Going live again after a
  breach requires a fresh explicit `/live/enable` with typed consent.
- **Loopback-only ports (C1-lite):** `docker-compose.yml` now binds MongoDB,
  the backend API, and the frontend to `127.0.0.1` — the credential-less Mongo
  and the unauthenticated API are no longer reachable from the LAN. Full API
  authentication + Mongo credentials are deliberately deferred to the VPS
  migration. Run `docker compose up -d` to apply the new bindings.
- **Live activation dialog repaired (C5):** the daily-loss-cap input used
  `min=1 step=100`, so the default ₹4,000 (and virtually every round amount a
  user types) failed HTML5 step validation — silently blocking the form submit,
  so "Continue" never opened the typed-`ENABLE` consent step even though the
  button looked enabled. Fixed with `step="any"` on the loss and both
  catastrophe %-fields, and collapsed the two stacked Radix dialogs into a
  single stepped dialog. Browser-verified end to end (caps → Continue →
  typed-`ENABLE` → Back preserves values); the `ENABLE`-typed consent gate is
  intact. The external audit had guessed a dialog-state race; the real cause was
  native input validation.
- Deferred (required before the first real-money session, tracked in
  `docs/AGENT_TODO.md`): pre-transmit stop fence (C2), compare-and-swap
  mode/status transitions (H1), account-global caps (C3).
- **Verification:** 3,530 backend tests passed, 4 expected failures, 0
  unexpected failures; 74 frontend-source contract tests passed; live activation
  dialog verified in Chrome without enabling any deployment or sending any order.

## [0.56.2] — deployment freedom with explicit real-money consent (2026-07-21)

**Outcome: strategy selection is no longer vetoed by research evidence, while
capital and broker safety remain hard boundaries.**

- The deployment wizard can now create an immutable deployment directly from any
  loaded, non-retired Strategy Library entry compatible with the current 1-minute
  evaluator, or from a saved preset. Instrument, full strategy parameter schema,
  option selection, execution, paper-capital, friction, exits, and risk settings
  are user-selectable and frozen with the strategy version and source SHA.
- Every compatible deployment can start immediately in signal-only or paper mode
  and appears on Live Trading. Direct creation in live mode remains impossible, so
  a crafted create request cannot skip the real-money confirmation path.
- Forward validation now determines the **forward-validated label and recommended
  promotion path**, not absolute strategy eligibility. A failed, incomplete, or
  unavailable record shows its failed checks and requires both a dedicated
  unvalidated-real-money checkbox and typed `ENABLE`. The backend independently
  requires strict `accept_unvalidated_live=true` and persists the full evidence
  snapshot, failed checks, user, and timestamp in `risk.live.evidence_consent`.
- The override cannot bypass an invalid broker session, engine/kill-switch halt,
  retired or drifted code, incompatible timeframe, required positive daily loss
  cap, account lot/open-position ceilings, exchange/order constraints,
  idempotency, fresh-option-price checks, margin, or OCO/guard protection.
  Account ceilings are snapshotted at activation and re-applied by the executor.
- The old forced initial-live contract (exactly one lot, one lot/day, one open
  position, and daily loss ≤₹4,000) was removed. Those values remain the strongly
  recommended first-live drill, but the user may choose any positive deployment
  caps within the separately configured account-level ceilings.
- Documentation now distinguishes evidence status, operator authority, technical
  compatibility, and capital safety instead of calling research-only results an
  absolute live prohibition.
- **Verification:** 3,524 backend tests passed, 4 expected failures, 0 unexpected
  failures; the optimized frontend production build completed without compile or
  ESLint warnings.

## [0.56.1] — research integrity, forward promotion, and confirm-flat Stop (2026-07-20)

**Outcome: the app is safer and more honest, but no strategy is currently ready for
automated live promotion.** This release implements the user's ₹2,00,000 capital and
evidence contract instead of treating an optimizer winner or legacy paper profit as
permission to trade.

- **Broker-accepted exit is no longer reported as flat.** Deployment Stop, Stop-all,
  generic Stop, and kill-triggered paths keep the live registry entry and resting OCO
  after an exit submission. The guard owns finalization after consecutive authenticated
  broker-flat reads; only then are OCO and close-loop records finalized. Stop responses
  now separate submitted, already-flat, cancel-confirmed, pending-confirmation, deferred,
  and failed symbols. Deprecated `squared_*` response aliases remain empty on submission.
- **Immutable option history identity.** `contract_key` combines the canonical routing
  token with expiry. New candle/contract ingestion stamps retrieval run, first/last
  retrieval, source endpoint and dated master evidence. Pairing groups by immutable
  identity and exposes a plain-token alias only when unambiguous. A partial shadow index
  supports new rows; the 7.2M-row legacy collection still requires the controlled rebuild
  in `docs/option-data-provenance.md`.
- **Historical option evidence is gated research.** Re-rank and WFO option-OOS outputs
  carry `data_integrity`; the optimizer labels legacy results research-only and saves a
  Research Preset rather than implying deployment evidence.
- **Forward evidence uses the trading session as the unit.** The pre-registered policy
  requires 60 complete sessions + 120 trades, one lot, fixed ₹2L capital, a frozen hash,
  no EOD violations, ≥95% execution-surface coverage, positive lower 95% block-bootstrap
  daily expectancy, ≥4/6 profitable 10-session blocks, monthly and whole-record DD ≤25%,
  and a one-sided 95% upper bound on ₹1L impairment over 252 sessions below 30%.
  New deployments persist a broader `forward_config_hash`; promotion recomputes it and
  rejects a cohort if strategy source, parameters, option selection, filters, sizing,
  friction, or paper exit/risk controls changed. The capital check requires the exact
  fixed account-wide ₹2L gate, not a deployment-only or differently sized budget.
  Promotion-day completeness is ≥357/375 bars across 09:15-15:30 IST; the older
  10:00-15:00 70% threshold remains only for preliminary Strategy Library visibility.
  Unpriced/no-contract entry attempts are included as option-surface coverage misses.
- **Automated live-enable now fails closed** unless the forward policy passes. The first
  live cohort is capped to one lot, one lot/day, one concurrent trade, and ≤₹4,000 daily
  loss. Warning acknowledgment cannot override this gate; paper deployments remain free
  to collect evidence and the manual ticket remains the staged operational readback.
- **Forward market capture upgraded.** Upstox Full is now the default stream mode and
  normalized/persisted ticks retain five depth levels, best bid/ask and quantities,
  OI, IV, Greeks, volume, total buy/sell quantity, exchange/receive timestamps and mode.
  Paper round trips persist bounded entry/exit surfaces and compute after-charge
  top-of-book `execution_realized_pnl` when one-lot depth is sufficient.
- **Optimizer decision value clarified.** Default run type is walk-forward, minimum
  trial trades is 30, analysis timeout is unlimited, and an **Apply ₹2L evidence
  profile** button selects deterministic one-worker, six-window, one-lot, costs-on
  settings. Single-run survival is explicitly an IID stress screen; exit-control and
  indicator searches remain optional exploration layers.
- **Paper account gate enabled in the running DB** at fixed ₹2,00,000 for new entries.
  Existing ten-lot/open legacy trades were preserved and remain ineligible; no trade was
  closed, paused, or sent to a broker.
- **Durable-host boundary documented.** The approved forward-capture topology is a
  reserved-IPv4 Linux VPS with the app private behind SSH/WireGuard. The local Windows
  Compose manifest must not be exposed publicly; the current app has no suitable
  application-wide public authentication boundary.
- **Verification:** 3,516 backend tests passed, 4 expected failures, 0 unexpected
  failures; the optimized frontend production build completed successfully.

Decision guides: `docs/forward-validation-policy.md`,
`docs/optimizer-decision-guide.md`, `docs/option-data-provenance.md`, and the rebuilt
`docs/live-readback-checklist.md`. VPS deployment boundaries are in
`docs/durable-static-ip-deployment.md`.

## [0.56.0] — deploy-to-live replaces the ARM ceremony; the guard always transmits (2026-07-19)

**Deploying a strategy in live mode IS the authorization.** By explicit user decision the
per-deployment ARM ceremony and the `LIVE_GUARD_ARMED` env gate are gone: a live deployment
takes entries and exits on its own strategy logic (stop / target / trailing), with the
resting broker OCO as the PC-down backstop. `LIVE_AUTOPLACE_ARMED` survives as the single
set-once master switch for automated entries.

**This could not be implemented as a deletion.** A five-way analysis pass (274 sites, 69
hazards) found that `mode == "live"` **did not exist** — `ALLOWED_MODES` was
`{signal_only, paper}` and `build_deployment_doc` raised on anything else, so the arm record
*was* the live marker. Removing it would have left no live path at all. Four silent
regressions a naive removal would have shipped, all closed here:

1. **The caps would have vanished.** The arm route was the sole writer of
   `risk.live.{lots, max_lots_per_day, max_concurrent, daily_loss_cap, catastrophe_*}`.
   Without it `resolve_capped_lots` silently sizes every order to **1 lot**, the OCO
   catastrophe band silently falls back to defaults, and `_live_caps_configured`
   fast-paths to **ALLOW-ALL** — unbounded live trading. `/live/enable` now inherits that
   write and *requires* caps ≥ 1, and the governor **fails closed** for live mode
   (`live_caps_missing`).
2. **Stop-ALL would have stopped flattening.** Four Mongo selectors filtered
   `{"risk.live.armed": True}`; once nothing writes that field they match zero documents,
   silently. Repointed to `{"mode": "live"}`: stop-all's flatten loop, the kill switch's
   third leg, the arm-state count, and the strategy retire/delete blast-radius gate (which
   would otherwise have reported a live-trading strategy as safe to delete).
3. **Stop / kill would have become one-bar pauses.** `/live/stop` flattened then only
   disarmed, so the next confirmed signal re-entered. Stop, stop-all, kill and the
   daily-loss breaker now write `status="PAUSED"` — `evaluate_all` only iterates ACTIVE,
   so that is the authoritative halt.
4. **No late-session entry cutoff.** `armed_until` was the only thing stopping a 15:20
   signal opening a real position minutes before the EOD square. Replaced with an explicit
   clock-derived **15:00 IST** cutoff inside `is_deployment_live_allowed`.

Preserved deliberately: all **seven** preflight guards (exists / ACTIVE / not-retired /
not-drift-paused / broker-connected / engine-`can_trade` / literal-`True` confirm) moved
into `/live/enable` — the auto-live path re-checks none of them; the kill switch's
independent latch + engine halt (verified first-hand: both gate at the executor chokepoint
and never touched the arm record); `risk.live` as a pure config sub-doc. A deployment can
never be *created* live (`CREATABLE_MODES`), so the preflight cannot be skipped.

Guard: the square **and** the Layer-2 widening re-price were un-gated *together* — leaving
the escalation gated would strand a resting unfilled exit forever. The `dry_run` branch in
the guard is **retained, not deleted**: production can no longer produce that result, but an
injected `square_fn` can, and without the branch such a result falls through to the
retry/escalation path and burns the square-retry budget. The old "dangerous gate split"
(audit L20 — real entries with dry-run exits) is now structurally impossible.

UI: `/live/enable` + `/live/disable`; the strip partitions on `mode === "live"` (both the
live row and the master Stop-ALL button were gated on the armed partition and would have
gone permanently empty/disabled); the `armed_until` countdown is gone. Two fail-**dangerous**
defaults fixed — `GuardPanel` and `ExecutionStateStrip` rendered "dry-run" when the field
was absent, i.e. they claimed positions were unprotected while the guard was really
auto-exiting. The on-screen "Set `LIVE_GUARD_ARMED=1`" instruction was deleted rather than
left to send an operator chasing a variable that no longer exists.

Migration: fail-closed by construction — a legacy doc carrying `armed: True` without
`mode == "live"` returns `not_live_mode` and cannot trade. Verified against the live DB:
0 armed deployments, 0 `live_trades` ever, nothing to migrate.

Tests **3486 → 3489 passed, 0 failed**, and coverage went *up*: the four gate-split tests
are replaced by one invariant that loops every input combination and asserts the split
cannot occur at all (re-adding an exit-side gate now fails the suite), plus new tests for
the caps-below-one rejection and the governor's fail-closed path. Also fixed a fake DB in
the kill-switch tests that **hardcoded the old selector instead of applying the query** — it
would have kept passing against a selector matching nothing in production, the same failure
mode as the Upstox/Noren fake that hid a real bug in 0.55.0.

**Adversarial review closure (`d1dfae2`).** A five-lens review of the change confirmed 12 real
findings — a whole class the paper-era code hid: making `mode == "live"` durable and
session-independent meant every path that *pauses* or *resumes* a deployment had to become
live-aware, and none were. Fixed: (1) the **re-authorization** hole — Stop→Resume and
drift→Re-pin round-tripped a deployment back into real-money trading with no ceremony; now
every transition out of ACTIVE demotes `mode` to paper (centralized in `_set_deployment_status`
+ the two evaluator auto-pause sites), so only `/live/enable` can ever produce live; (2) generic
Stop and strategy Retire now **flatten real positions**, not just paper, on a live deployment;
(3) `/live/status` derives `armed` from `mode` instead of the dead `armed`/`armed_until` fields
that reported a live deployment as `armed:false`; (4) the arm-state count filters `status=="ACTIVE"`
so a paused live deployment can't drive the banner to LIVE; (5) **`daily_loss_cap` is now mandatory
to go live** — removing the per-session `armed_until` expiry turned "one session of unbounded loss"
into indefinite, and the deployment kill switches are paper-only, so the day-stop is the one loss
halt a live deployment has; (6) the inert `LIVE_GUARD_ARMED` was dropped from `.env.example`.
Verified live against the running app: enable rejects a missing day-stop, and Stop→Resume returns
paper, not live. One finding surfaced but **not** fixed here — `_square_live_positions_for_deployment`
finalizes on place-ACCEPT not fill; it is pre-existing behavior shared by `/live/stop` + kill (chip
`task_410e5605`) and deserves a focused confirm-flat pass, not bundling into this change. Suite
**3492 passed, 0 failed**.

**Not yet market-validated.** `docs/phase5b-market-validation-runbook.md` now leads with this
model change and adds a section for validating the new control surface.

## [0.55.2] — Flattrade MCP session sharing (single-key coexistence, 2026-07-19)

**The official Flattrade Trading MCP server now runs alongside AlphaForge on one API
key.** Flattrade's API V2 retail-algo policy (enforced 2026-01-12) allows exactly ONE
API key per account for non-registered algos — a second key requires the paid
registered-algo tier (₹5,000+GST per exchange, only relevant above 10 orders/sec, which
AlphaForge is nowhere near and must never be pushed onto). That single key holds one
registered redirect URI, which AlphaForge owns, so **the MCP binary can never complete
its own OAuth**; and Flattrade is last-login-wins, so a second login would silently kill
AlphaForge's live session. Resolution: AlphaForge stays the **sole OAuth owner** and
hands its token to the MCP (stored-token reuse is explicitly sanctioned by the PiConnect
docs, endpoints/02).

- **New `backend/app/live/mcp_session_sync.py`** — writes the MCP's
  `~/.flattrade/session.json` after each daily token exchange. Atomic temp+replace;
  skips when the token is unchanged; **no-op unless `FLATTRADE_MCP_SESSION_DIR` is
  set** (opt-in); **never raises** (a sync failure must never break the login flow).
  The binary's session schema is not public, so the payload is a **superset** of every
  field alias found in its string table (`jKey`/`jkey`/`token`/`susertoken`,
  `uid`/`actid`/`user_id`/`client_id`, RFC3339 `saved_at`) — Go's `json.Unmarshal`
  ignores unknown fields. `FLATTRADE_MCP_SESSION_TEMPLATE` is a schema escape hatch for
  future binary versions. **The API secret is never written to the file.**
- **Callback hook** (`routers/live_broker.py::flattrade_auth_callback`) — syncs right
  after `save_token()`, before the redirect; wrapped so failures only log.
- **`backend/scripts/resync_mcp_session.py`** — host-side manual/recovery sync from
  Mongo; `--clean` deletes the session file first (the documented recovery for the MCP's
  known stale-session lockout, flattrademcp issue #1).
- **`docker-compose.yml`** — bind-mounts the host `.flattrade` dir to `/host-flattrade`
  and sets `FLATTRADE_MCP_SESSION_DIR` (machine-specific by design; this compose file is
  already single-machine).
- **Tests** `tests/test_mcp_session_sync.py` (6): alias superset + no-secret pin,
  template override, write→skip-same→rewrite + no temp-file residue, env-unset/empty-jKey
  no-ops, never-raises, and a source pin that the callback syncs *after* `save_token`.

**Live-validated 2026-07-19**: the callback wrote `session.json` at the login instant
(mtime == Mongo `issued_at`, token byte-identical); the binary accepted the superset
schema first try (`check_login` → authenticated); MCP `get_limits` and AlphaForge
`/api/live-broker/limits` both returned `stat: Ok` on the same token seconds apart, with
`/api/flattrade/status` still `connected: true`. Verified capability surface: **44 tools**
(README claimed ~13) including order/position update streams, per-order margin probe,
OCO/GTT lifecycle, alerts and `search_scrip`.

**Operating rules** (see `docs/flattrade-mcp-integration.md`): **Never call the MCP's login/logout tools. It will invalidate the Alphaforge valid tokens** the assistant can place/modify/cancel orders through it;
**MCP-placed positions are invisible to AlphaForge's guard/OCO/kill-switch** (explicit,
user-accepted trade-off); the PiConnect rate budget (40 req/s, 200/min; orders 10/s,
40/min) is shared per key, so keep MCP queries sparse while deployments are armed.

## [0.55.1] — Fix: option legs rendered on the wrong Trades-pane rows under a DTE filter (2026-07-18)

**Backtest Lab / run journal display-correctness fix.** When a paired-option
backtest ran with a DTE filter (e.g. `[0,1,2]`), `_run_paired_option_backtest`
rebuilt `spot_trades` to the filtered subset and the sim enumerated THAT list —
so every leg's `index_trade_id` was a filtered-list position, while the saved
doc's `trades` (and the Trades pane, which joins by index) hold the FULL list.
Result: every leg after the first dropped trade rendered on the wrong spot row
(user repro: trade #4, CE @ 26108, showed another trade's `NIFTY 25850 PE` leg —
that leg actually belongs to trade #9, PE @ 25843.2, for which 25850 IS the
correct ATM). Contract selection itself was always correct (side + ATM strike
verified against the DB); aggregate option metrics/P&L were unaffected — only
the per-row attribution was wrong, and only when a DTE filter was active.

- `runtime.py`: the DTE filter now records each kept trade's original position
  and remaps every leg's `index_trade_id` back to the full-list position after
  the sim. DTE-dropped trades correctly show no leg.
- New regression test `tests/test_paired_option_index_remap.py` (fails pre-fix).
- `backend/scripts/repair_option_leg_index.py`: one-off reversible repair for
  already-saved journal docs (joins legs to spot trades on
  `signal_entry_ts`+`direction`; original ids kept in `index_remap_backup`).
  Applied 2026-07-18: 20 affected docs repaired (every DTE-filtered run in the
  store, `created_at` spanning 2026-06-12 → 2026-07-15), 162 clean docs untouched.

## [0.55.0] — Phase 5B: live/paper multi-leg premium-momentum execution (capability build, 2026-07-17)

**The full EXP2 contingency shape now executes live and paper** — both-legs
mode (CE+PE as independent primaries), one-shot lazy reversal legs armed off
the guard's confirmed-flat STOP-class exits, per-deployment `exit_time`
squares, the realized-only session day-stop, and the VIX session gate — all
riding the standard deployment/arm/guard rails with **no new arming gate**
(standing rule). Built by user decision as a **pure capability** despite the
failed edge gate: an informational `premium_edge_verdict` arm advisory
travels with every multi-leg deployment (first-ever consumer of the
arm-advisories surface), so the 0.54.2 verdict is visible at arm time.

Cluster A (`b1b6f3c` + review closures `7af1af6`): per-leg lock-store
primitives (new additive functions; the 8 Track-B functions source-pinned
untouched), plugin schema extension (zero migration via the merged_params
allow-list), both-mode session engine (per-leg terminal checks; the
first_to_trigger branch byte-identical), evaluator/auto_live per-leg
plumbing (per-leg latch/unlatch/entry-adoption in both-mode ONLY; Track B
signal docs stay exact — an existing equality pin is the guarantee), the
realized-only day-stop gate (atomic fire-once + one-time LIVE square via
the existing deployment-stop path; paper block-only), and VIX resolution
only when gated. Review found + fixed: lexicographic HH:MM compares were
FAIL-OPEN for unpadded valid times (a cutoff that never fires — also latent
in 5A.2's backtest overlays; new normalize-or-die helper at every gate) and
the interim window where both-mode-live had entries but no exit/recovery
halves (guarded until B6/B7 landed).

Cluster B (`326bf6b`, `51fe155`, `d110a1e`, `19a1f52`): B5 guard
`square_at_ist` (normalized, clamped strictly before the 15:00 EOD which
always wins; reason `exit_time` is deliberately NOT lazy-arming
STOP-class), B6 per-leg close finalize + opposite-side lazy arming
(engine-verified side mapping; whole-doc done only when both primaries
exited and nothing pending — a never-triggered sibling keeps monitoring;
also fixed: an armed-but-not-yet-locked lazy leg counted as "not in play"
and would have been finalized away in the same call that armed it), B7
per-leg recovery rehydration (closes the review-flagged blind spot where
both-mode entries — which never write the legacy entered field — were
invisible to the old rehydrate query: an open position would have
restarted with NO stop monitor) + interim guard removed, B8 advisory/UI
(informational-only evidence grep-pinned; new strip refusal labels; leg
chips honestly deferred with the exact threading a richer surface needs).

Cluster B review closure (`fa1432c`): the Fable review of the inline B5–B7
confirmed 2 production defects, both fixed. (1) HIGH: recovery matched the
lock's persisted UPSTOX trading_symbol against the NOREN-keyed broker
position book — different symbol spaces, so a real restart would read every
open leg as "gone" and falsely finalize the session with money open (latent
in legacy Track-B recovery too). Fix: startup recovery builds a
norenordno→Noren-tsym join from the broker's own order book and every leg's
symbol resolves exclusively through it; an unresolvable ordno is SKIPPED to
the generic rehydrate and NEVER marked exited. (2) lce_tsym/lpe_tsym were
never persisted (contracts carry trading_symbol), so lazy rehydrate was
dead code its test propped up by fabricating the field — the join removes
the dependency entirely. All recovery fakes now model the two symbol spaces
with deliberately different strings. Accepted-with-evidence, not fixed:
mixed legacy+per-leg lock docs (needs a mid-session leg_mode flip; no API
path) and the exit_time firing branch's direct test (verified by static
trace; registration/clamp side is tested).

Orchestration note (token-limit reality): A1–A3 and B8 were built by Sonnet
subagents with Fable/Sonnet adversarial review; A4 and B5–B7 — the most
safety-critical seams — were implemented by the orchestrator inline after
repeated subagent session-limit deaths, then adversarially reviewed
independently (Cluster A's review of the inline A4 found 2 real bugs, both
fixed; Cluster B's review of the inline B5–B7 found the 2 confirmed defects
closed in `fa1432c` — both hidden by self-consistent test fakes, which is
exactly why the independent review pass exists). Full host suite:
**3478 passed, 0 failed** (baseline 3404 pre-5B).

**Honest caveats**: bar-cadence parity divergences are documented in the
plan's parity table (same-bar double-cross → second leg next bar; lazy
arming latency; live exit_time clamped below 15:00 — EXP2's 15:13 is
backtest-only; paper day-stop is block-only). None of this has seen a real
market-hours session. The edge verdict stands: this family failed its
pre-registered gate — the capability exists so a future config that EARNS
its way through the tuner can deploy without new engineering.

## [0.54.2] — Phase 5A.2 overlays + sweep perf + the edge-hunt verdict: GATE FAILED (2026-07-15)

Three pieces, ending in the campaign this arc was building toward:

1. **Session overlays (backtest-only)**: `session_max_loss_rupees` /
   `session_max_profit_rupees` (realized-P&L day-stop: one-pass post-process,
   breach on cost-adjusted net, entries after breach blocked, open legs
   force-closed at the breach bar, explicitly NOT mark-to-market) and
   `vix_min`/`vix_max` (session-level India VIX gate; sim stays pure via a
   `vix_by_session` map; missing VIX with a configured gate skips with its own
   counter, never a silent pass). Six new TUNABLE_KEYS. Built by the tiered
   workflow (Sonnet implement, Fable honesty review — zero confirmed findings,
   Sonnet parity review); two review coverage notes closed with real fixtures
   including a discriminating costs-ON test proving the breach scan reads NET
   rupees. 20 overlay tests; suite 3404 passed, 0 failed.
2. **Sweep performance** (`5783dbb`): the campaign's first 60-config 13-month
   tune call timed out at 30 minutes — every per-(session×side×config) lookup
   re-filtered the FULL multi-month candle frame. `split_candles_by_key`
   partitions once per sweep; byte-identical (pinned by the existing parity
   suite). Measured: 12-config 13-month tune = 16.6s.
3. **THE EDGE-HUNT VERDICT — GATE FAILED** (full report:
   `docs/PREMIUM_MOMENTUM_EDGE_VERDICT_2026-07.md`): ~600 configs across
   structure/time/overlays/lazy on a pre-registered three-way chronological
   split (train 2024-11→2025-08, validation 2025-09→12, holdout 2026-H1
   touched once by 3 finalists). The validation-best config (+₹103.5k on the
   friendly slice) lost **−₹153.8k on the untouched holdout at 1%/side** —
   worse than the untuned both-legs baseline (−₹135.3k). Train was already
   negative for every top config; overlays never bound; lazy legs failed to
   out-rank no-lazy even on validation. Robust three-period NO. **Phase 5B
   (live multi-leg execution) is NOT justified on current evidence**; the
   kill-criterion for reviving it is pre-registered in the verdict doc.

## [0.54.1] — Backtest Lab surfacing for premium-native runs (user-reported, 2026-07-15)

User ran `premium_momentum` through the Backtest Lab (run "premium_momentum ·
NIFTY · 2026-07-14 21:27:18") and the page looked dead: empty trade list, and
the option-data preflight claimed 0% coverage. Diagnosis from the stored run
doc: **the backend had worked perfectly** — 127 PAIRED trades with real P&L
sat in `option_backtest.trades` — but every main-view pane (performance,
chart, trade list) reads SPOT trades, which are structurally empty for this
strategy (its `evaluate()` is a stub by design), and the only renderer of the
option-native result (`OptionBacktestCard`) lived inside the collapsed
Advanced-analytics section. Three fixes:

1. **BacktestLab.jsx**: for runs with `option_backtest.dispatch ==
   "premium_trigger_config"`, the Option Execution card + an explainer banner
   ("entries/exits are evaluated on option premium — the spot panes above are
   empty by design") are hoisted into the main results flow, visible without
   expanding anything.
2. **Preflight honesty** (`runtime._option_preflight_report`): a premium-native
   branch reports per-SESSION locked-strike coverage by running the option-
   native sim's own coverage gate (verified live: the user's exact window now
   reports 128/128 sessions = 100%, was a misleading 0% derived from zero spot
   trades). Toast wording says "sessions", not "signals", for these runs.
3. **Form lots/costs now reach the dispatch** (`runtime.
   _run_paired_option_backtest`): the plugin schema exposes neither `lots` nor
   `cost_config`, so the option form is the user's only way to set them — the
   user asked for 10 lots and silently got 1. Both now thread through
   (raw-params value wins, else the form's). Also fixed en route: the dispatch
   now applies the plugin's schema defaults via `merged_params` — a raw API
   request with empty params previously failed config validation and fell
   through to the always-empty generic path instead of using defaults.
   Verified live: form lots=10 → quantity 650, net P&L exactly 10× the 1-lot
   run. The form's *moneyness* remains deliberately ignored (the strategy
   param governs the strike lock) — stated in the banner.

3384 host tests pass (3 new pins). Also repaired a detached-HEAD git state
(the 5A.2 plan-doc commit had landed off-branch; main fast-forwarded, nothing
lost).

## [0.54.0] — Phase 5A: full contingency ("lazy legs") in the backtest engine + the EXP2 edge verdict (2026-07-14)

The AlgoTest "NF CE PE EXP2" contingency shape is now fully expressible and
backtestable through the bespoke `/premium-momentum` page and its
backtest/tune routes (plan: `docs/superpowers/plans/2026-07-14-premium-momentum-
phase5a-backtest-contingency.md`). **Backtest-only by mechanism**: the plugin
`parameter_schema` and `PremiumTriggerConfig` were deliberately NOT extended,
and `merged_params` is a strict allow-list — a live deployment structurally
cannot carry the new params. Live/general-Optimizer support is Phase 5B, gated
on the edge verdict below.

**New capability** (all params default OFF ⇒ byte-identical pre-5A engine,
pinned by a parity test):

- `leg_mode="both"` — CE and PE primaries fully independent (either, both, or
  neither may enter), vs. the shipped first-to-trigger exclusivity.
- `lazy_enabled` — the reversal leg: when a PRIMARY exits on STOP (never
  TARGET/EOD), lock a FRESH opposite-side strike from spot at the stop-out
  bar, snapshot that strike's premium at that bar (bar-close granularity —
  the blueprint's "exact millisecond" remains out of reach, stated plainly),
  and walk it with its own momentum/stop/target/trail params starting
  strictly AFTER the snapshot bar. One shot per side per session; a lazy
  leg's own STOP arms nothing (structural).
- `entry_cutoff` / `exit_time` (IST HH:MM) — no primary entries, lazy
  armings, or lazy entries at/after the cutoff; hard exit at the exit_time
  bar close.
- `trail_x_pct`/`trail_y_pct` (+ lazy variants) — the stepped ratchet in
  %-of-entry mode (EXP2's "5%/5%" semantics; the existing trail was
  points-only, so even the primary legs couldn't run EXP2 faithfully before).
- Coverage counters (`lazy_armed`/`lazy_entered`/`lazy_blocked_cutoff`/
  `lazy_excluded_no_data`), per-trade `leg`/`lazy_parent_side`/
  `lazy_activated_ts`, `summary.by_leg` (primary vs lazy net split), UI for
  all of it, 7 new TUNABLE_KEYS for the honest tuner.

**Build quality**: TDD (23 new host tests incl. an 11-item contingency matrix
+ 3 behavioral preload tests); two-stage adversarial review. The Fable
look-ahead review verified the engine clean on five lenses (lazy-leg
look-ahead, cutoff/exit-time edges, pct-trail arithmetic, mis-fill risk,
one-shot/independence — including 9 hand-built probes beyond the test suite)
and CONFIRMED one real bug (C1): `_load_window` widened moneyness but not
SIDES when lazy was enabled, so a CE-only lazy run would preload zero PE
candles and silently count 100% of reversals as `lazy_excluded_no_data`.
Fixed via a pure `preload_scope` helper (both sides + full warehouse
moneyness band when lazy is on) with real behavioral tests replacing the
string-pin the review flagged as weaker-than-it-looks. Full host suite:
3381 passed, 0 failed.

**THE EDGE VERDICT (the Phase-5B gate — real 2026-01-01→07-10 NIFTY warehouse
data, 128 sessions, costs ON at 1% spread/side, 2 lots):**

| Config | Trades | Net ₹ |
|---|---|---|
| A — today's single-leg first-to-trigger (15%/20%/5-5) | 127 | **−140,158** |
| B — both legs, same params | 183 | **−60,586** |
| C — EXP2 verbatim (B + lazy 10%/10%/5-5 + cutoff 14:40 + exit 15:13) | 276 | **−69,500** |

- **The lazy-leg contingency FAILS the gate**: C is *worse* than B net-net.
  The lazy legs are gross-POSITIVE on marks (+100.6 pts ≈ +₹15k — the
  reversal idea has a trace of signal) but net-NEGATIVE (−₹12.5k) after
  realistic friction: 100 extra round trips at ~2% cost each eat the edge.
  Measurement is trustworthy: only 8/157 activations (5%) were excluded for
  warehouse band limits.
- **Real structural finding**: both-legs mode is dramatically better than
  first-to-trigger at these params (gross −39.9 pts vs −780.7 pts; net
  −₹60.6k vs −₹140.2k). First-to-trigger's "first cross wins" often picks
  the whipsaw side and forfeits the real move. Still net-negative — this is
  "less bad", not an edge.
- Context: the EXP2 PDF's +₹2.79L (2024, ZERO slippage) does not survive
  2026-H1 with honest friction — consistent with the strategy spec's own
  §9 red flags (favorable-year sample, zero-slippage assumption).

**Decision per the parent spec's hard gate**: Phase 5B (live execution for
multi-leg/lazy) is NOT justified at EXP2 default parameters. The full tuning
surface (7 new TUNABLE_KEYS through the honest costs-mandatory
train/OOS tuner) is the sanctioned way to hunt for a parameter set where the
contingency genuinely pays its friction before any live build.

## [0.53.2] — Phase 4 complete: Stage-1 Optimizer search now scores premium_momentum (2026-07-14)

Closes the gap 0.53.1 found and documented: the full multi-trial Optimizer search
(Bayesian/Grid, sweeping parameter combinations) could reach real Stage-2 re-rank
scoring but never got there, because Stage 1's per-trial objective scorer
(`optimizer.py::evaluate`) still called `strategy.evaluate()` — a deliberate stub
for `premium_momentum` — so every trial had `trade_count=0` and
`_objective_value`'s unconditional zero-trade guard disqualified all of them
before Stage 2 was ever reached.

**Three separable bugs, all fixed:**

1. **`premium_momentum`'s `parameter_schema` had no `min`/`max` on its numeric
   fields.** `optimizer.py::_suggest` silently defaulted missing bounds to
   `(0.0, 1.0)`, so a "15%" momentum trigger was being sampled as `0.37`. Fixed:
   `momentum_pct` → 5–50, `stop_pct` → 10–40; `momentum_pts`/`target_pct` marked
   `"fixed": None` (excluded from the search — they're mutually exclusive with
   the pct variants or off-by-default per the shipped blueprint; the dedicated
   `/premium-momentum` tuner remains the place to sweep them). This same missing-
   bounds bug is *also* what crashed the Grid method outright
   (`_grid_combinations` assumed every float field had `min`/`max`) — one schema
   fix closed both the crash and the degenerate-sampling bug.
2. **Stage 1 never dispatched through the option-native sim.** New
   `optimizer.py::_evaluate_premium_trigger` (host-safe, TDD, 10 new tests in
   `tests/test_premium_trigger_optimizer_evaluate.py`) maps
   `dispatch_full_backtest`'s real result onto every field `_objective_value` can
   read (`trade_count`, `ce_count`/`pe_count`, `sharpe`, `profit_factor`,
   `total_pnl_pts`, `win_rate`, `max_dd_pts`) for all 7 objective types — verified
   field-by-field against the actual spot-metrics source (`backtest.py`,
   `option_backtest.py`) so units genuinely match (win_rate 0–100 in both, not a
   silent scale mismatch). `max_dd_pts` is an honestly-commented rupee-value
   proxy (no true "points" concept exists for a premium-native strategy) — not
   presented as equivalent. Contracts/option candles load ONCE before the trial
   loop (same window for every trial), not per-trial. The opt-in parallel
   Optuna path (`opt_workers>1`) bypasses this closure entirely via subprocess
   workers still running the stub — pinned to `opt_workers=1` for this strategy
   until that path gets its own fix (sequential is the documented default
   anyway).
3. **A subtler bug caught by adversarial review, not by testing**: the Stage-1
   preload read a `param_overrides` `"fixed"` value for `reference_time`/
   `moneyness` to decide which option-candle window to load — but
   `_build_param_space` skips string-typed params (and therefore their
   overrides) *before* any trial ever sees them, so every trial's real
   `merged_params` silently fell back to the schema default regardless of what
   the preload loaded. A user setting `param_overrides={"moneyness":
   {"fixed":"atm"}}` would have had the preload quietly loading ATM strikes
   while every trial actually simulated ITM1 — sessions would "pair" only by
   coincidental strike overlap, silently biasing every trial's score with no
   warning. Fixed: the preload now derives its window from
   `strategy.merged_params({})` (the actual schema defaults every trial uses),
   matching what `_option_rerank_premium_trigger` (0.53.1) already does
   correctly. This class of bug — a string-param override that's silently never
   applied — is pre-existing for every strategy, not new; only the option-window
   preload made it possible to observe a *consequence*.

**Verified live against real local warehouse data** (not synthetic fixtures):
a real 15-trial Bayesian job now returns a genuine, non-disqualified best score
(`0.0457`, 5 real trades, 60% win rate, net P&L +₹5,404.70); Grid method
likewise (`0.0488`). A different strategy's optimizer job
(`confluence_scalper`) run immediately after, to confirm zero regression:
completes identically to before (`0.9157`, no error). Full host suite: 3358
passed, 4 xfailed, 0 failed.

**Phase 4 is now functionally complete**: `premium_momentum` runs through the
standard Backtest Lab (single-run) and the full multi-trial Optimizer search
(both Bayesian and Grid) exactly like any other strategy, with the same
regression-safety guarantee (every other strategy's code path untouched,
confirmed by a live side-by-side job and the unchanged full test suite).
Remaining, deliberately out of scope: a declarative config-block *builder UI*
(today's plugin-param form works fine as-is) and the `opt_workers>1` parallel
path.

## [0.53.1] — Phase 4 engine dispatch: Optimizer/Backtest Lab wiring (2026-07-14)

Completes the "engine dispatch" half of Phase 4 that the 0.53.0 Emergent session
explicitly deferred. Independently verified 0.53.0's own claims first (see
"Verification" below), then closed the actual user-facing bug.

**The bug**: running the shipped `premium_momentum` plugin through the general
Backtest Lab or Optimizer page produced "Option re-rank produced no paired
results." Root cause: `premium_momentum`'s `evaluate()` is a deliberate stub
(the real trigger logic lives only in `deployment_evaluator.py`'s dedicated
branch) — the generic pages call that stub, get zero spot signals, and have
nothing to pair.

**The fix** — `backend/app/premium_trigger_dispatch.py::dispatch_full_backtest`:
for `strategy_id == "premium_momentum"`, runs the option-native sim directly and
reshapes its trades into `option_backtest.py`'s canonical PAIRED-trade contract
(one rename/synthesize table, documented in the module), then reuses the
existing pure aggregators (`_compute_metrics`, `build_option_equity_curve`,
`build_context_breakdown`, `portfolio.build_rupee_equity_curve`) so the result
is shape-indistinguishable from what any other strategy produces. Returns
`None` immediately for every other strategy — the entire regression-safety
mechanism. Wired into 3 chokepoints:

- `runtime.py::_run_paired_option_backtest` — the single function
  `optimizer.py::_save_best_as_backtest` and **both** `research.py` Backtest
  Lab routes (`backtest_run`, `run_backtest_job`) call. One edit, three sites
  fixed.
- `optimizer.py::_option_rerank` — the Optimizer's Stage-2 re-rank (the exact
  function whose degenerate all-zero output produced the user-visible message).
- `optimizer.py::_survival_eval_oos` — the walk-forward OOS survival check.

**Verified live against real local warehouse data** (not synthetic fixtures):
`/api/backtest/run` for `premium_momentum` (2026-06-01→06-05, NIFTY, itm1,
15%/20%) now returns 5 real paired trades, net P&L −₹12,575.55 — byte-identical
to what the bespoke `/premium-momentum/backtest` and config-driven
`/premium-trigger/backtest` routes already produced for the same window
(three independent code paths, one number).

**A real bug found and fixed during live verification**: the adapter initially
passed pandas-derived `entry_ts`/`exit_ts`/`strike` through as `numpy.int64`/
`float64`. JSON serialization tolerates this silently, but Mongo's BSON encoder
does not — `/api/backtest/run` 500'd on `bson.errors.InvalidDocument` at the
`backtest_runs.insert_one` step, *after* the backtest itself computed
correctly. Fixed by casting to native Python types at the adapter boundary;
regression-pinned in `tests/test_premium_trigger_optimizer_dispatch.py`.

**Independently verified 0.53.0's own claims** rather than trusting them:
capability classifier re-tested with adversarial cases beyond its own test
suite (co-occurring ICT + option-premium concepts, bare-alias collisions) —
confirmed correct, no bugs found. The `/api/premium-trigger/backtest` route's
byte-identical-parity claim re-verified end-to-end against real local data
(not just the unit test) — confirmed. `docs/LOCAL_SETUP.md` had 4 real
inaccuracies fixed here: `/api/ai/providers` → `/api/strategies/author/providers`
(wrong route, 4 occurrences across 2 docs), "6 built-in strategies" → 12
(stale count), a reference to the already-deleted `start.bat` wrapper, and a
missing note that the host pytest quickstart needs the repo's `.venv`
(pymongo/motor aren't on a bare system Python — this silently collects 0 useful
tests otherwise). `backend/backend_test.py` (Emergent's own ad hoc integration
script, hardcoded to its cloud sandbox URL, broken by a real `source`/
`source_text` field-name bug) removed — its meaningful coverage (config
validation) is already in `tests/test_premium_trigger_dispatch_parity.py`; its
route-shape claim was hand-verified via curl above. A stray repo-root
`.gitconfig` from the automation's own commits also removed (inert, but not
something that belongs in version control).

**Deliberately NOT fixed here — a separate, real gap found during
verification**: the *full multi-trial* Optimizer search (Bayesian/Grid,
sweeping `n_trials` param combos) still cannot produce a result for
`premium_momentum`. Its Stage-1 per-trial objective scorer
(`optimizer.py::_objective_value`) unconditionally disqualifies any trial with
`trade_count == 0` — and Stage 1 scores every trial via the same stub
`evaluate()`, so every premium_momentum trial is disqualified before Stage 2
(now fixed) ever runs. `min_trades=0` does NOT bypass this — the `tc == 0`
check is unconditional, separate from the `min_trades` threshold. Confirmed
live: a 10-trial Bayesian job completes ("done") but every trial scores the
disqualification sentinel and `best_option_pnl_value` is `None`. A grid-method
job crashes outright (`_grid_combinations` assumes every `parameter_schema`
field has numeric min/max bounds; `premium_momentum`'s `reference_time`/
`moneyness`/`side` are strings). Fixing this needs Stage 1 to also dispatch
through the option-native sim per trial — a real architecture/performance
decision (previously cheap-spot-only Stage 1 would become option-native-sim
Stage 1 for this strategy family), not a small patch. Until it lands: **use
Backtest Lab's single-run** (`/api/backtest/run`, fully working, verified
above) to test one parameter set at a time; the dedicated `/premium-momentum`
page's own honest tuner (Track A) remains the right tool for a real parameter
search over this strategy family.

## [0.53.0] — Phase 4 groundwork: AI feasibility accepts premium-native rules + Gemini token-cutoff fix (2026-07-13, Emergent handoff session)

**The Strategy Library AI wizard no longer blanket-rejects the AlgoTest
"Configurable Contingency Breakout" blueprint.** The user-facing symptom was
that every rule of a premium-native blueprint (option-premium momentum trigger,
locked strike, stepped premium trail, session gates, position size) came back
`Can't map this to anything derivable from 1m OHLCV — R9 REJECT`, even though
the shipped `premium_momentum` code family already implements exactly those
rules and the deployment layer already handles the session gates + position
sizing. Root cause was `backend/app/ai/capability.py`'s R1-R9 model having zero
vocabulary for premium-native rules — Phase 4 (per the
`2026-07-13-premium-momentum-phase4-5-full-contingency-design.md` spec) had
never happened.

**What landed this session** (host-safe / pure, TDD; motor/route work
deliberately deferred to a follow-up session because it needs the container
+ a live warehouse fixture):

1. **New `PREMIUM_TRIGGER_CONCEPTS` classifier branch** (`app/ai/capability.py`) —
   fires BEFORE R5 so `option_premium_trigger` never collides with the existing
   ICT `premium_discount` mapping. Verdict: `BUILDABLE_NOW` with a mapped
   `feature="premium_trigger_config"` pointing at the shipped code
   (`app/premium_momentum*.py`, `app/live/live_sl_monitor.py` stepped_xy).
   Backed by 14 new host-safe tests in `tests/test_capability_premium_trigger.py`.
2. **New `SESSION_GATE_CONCEPTS` classifier branch** — entry/exit time windows,
   EOD square-off, re-entry cutoff, day caps, global TP/SL, AND position size
   all map to `feature="deployment_layer"` with a message pointing users at the
   *existing* mechanism (`app/live_deploy_governor.py`,
   `app/deployment_kill_switch.py`, `app/live/auto_square.py`) instead of
   pretending they belong in a strategy's `evaluate()`.
3. **Honest scoping for `PHASE5_FUTURE_CONCEPTS`** (`lazy_leg_contingency` +
   aliases) — verdict is `BUILDABLE_WITH_FEATURE` + `live_feasible=False` with
   an explicit "Phase 5 future work, design committed but not shipped" message,
   pointing at `docs/superpowers/specs/2026-07-13-...phase4-5*.md`. NOT an
   `INFEASIBLE` (that would mis-frame it as impossible) and NOT a false BUILD
   (that would promise behavior the code can't back).
4. **`capability_summary()` advertises the premium-trigger tier** so the LLM
   authoring prompt teaches the model the correct concept names AND the
   Strategy Library UI can render a discoverable "Premium-trigger strategies"
   section. Shipped features vs. Phase-5 future work explicitly separated.
5. **LLM prompt updated** (`app/ai/authoring_agent.py::_ruleset_system_prompt`)
   — the new concept vocabulary is enumerated for the model, WITH an explicit
   disambiguation warning about the `premium_discount` (ICT zone) vs.
   `option_premium_trigger` (option-price rule) token collision that would
   otherwise silently mis-route.
6. **Gemini truncation fix** (`app/ai/_gemini.py`, `app/ai/_anthropic.py`,
   `app/ai/llm_client.py`, `app/ai/py_author.py`): user was hitting
   `"AI (gemini-2.5-pro) response was cut off at the 8000-token limit"` on
   every AI Generate / Check Feasibility because `py_author.py` hard-capped at
   8000 and `_gemini.DEFAULT_MAX_TOKENS` was 8192 — gemini-2.5-pro's thinking
   tokens draw from the same budget and consumed most of it. Bumped
   `_gemini.DEFAULT_MAX_TOKENS` 8192 → 32768, `_anthropic.DEFAULT_MAX_TOKENS`
   8192 → 16384, `llm_client.complete_structured` wrapper default to match
   the highest per-backend default, and removed `py_author.py`'s explicit
   `max_tokens=8000` cap (it now inherits the wrapper default). google-genai
   /Anthropic bill on emitted tokens, not the ceiling, so this doesn't spike
   cost for small outputs. New host-safe test file:
   `tests/test_gemini_token_budget.py` (8 tests) pins the invariants.
7. **`docs/LOCAL_SETUP.md`** rewritten with a proper "sync from GitHub and
   run" TL;DR, an AI wizard setup section (Phase 4 sanity check), and
   troubleshooting entries for AI-provider config + the historic token-cutoff.
8. **`backend/.env.example`** expanded to a full template — AI keys grouped
   with links to obtain them, live-trading flags called out as OFFLINE-FIRST
   with explicit `LIVE_AUTOPLACE_ARMED=0` / `LIVE_GUARD_ARMED=0` defaults.

**End-to-end proof (with a live Gemini API call using the user's key):**

Before Phase 4: 13/13 blueprint rules → `INFEASIBLE` → aggregate `REJECT`.

After Phase 4: 13/13 rules mapped honestly:
- 11 `BUILDABLE_NOW` (7 → `premium_trigger_config`, 4 → `deployment_layer`)
- 2 `BUILDABLE_WITH_FEATURE` (`lazy_leg_contingency`, Phase-5 future work,
  honestly-scoped as backtest-only until shipped)
- Aggregate: **`ADVISE` — "Buildable with caveats — backtest-only feature(s):
  lazy_leg_contingency."** ✅ matches the spec's "ACCEPT or honestly-scoped
  partial mapping, not a blanket reject" end state.

**Test count**: 3,304 host-safe tests pass (up from ~3,290 pre-session).
1 pre-existing test (`test_premium_momentum_route::test_route_runs_a_real_
warehouse_backtest`) still fails on the host because it needs a seeded Mongo
warehouse — verified unrelated to this session's changes by re-running on the
baseline commit before staging any edits.

**Deferred to a follow-up session** (do NOT treat these as done):

- **Phase 4 engine dispatch**: `backtest.run_backtest` / the general
  Optimizer + Backtest Lab pages still can't dispatch a premium-trigger
  deployment through the same sim + honest tuner used by the bespoke
  `/premium-momentum` page — running the shipped `premium_momentum` plugin
  through the general Optimizer still produces "Option re-rank produced no
  paired results" (the second bug §1.2 in the Phase 4-5 spec, still open).
  The declarative config block + the capability classifier speak the same
  vocabulary now, but the *runtime* still branches on `strategy_id ==
  "premium_momentum"`. Config-block-based dispatch is the next task.
- **Phase 5 lazy-leg contingency** (two-leg state machine, session overlays)
  — full spec in `docs/superpowers/specs/2026-07-13-...phase4-5*.md`.
- **Broader AlgoTest-style multi-leg / greeks-based strategy builder** — user
  request; requires Phase 4 engine dispatch to land first (so the same
  declarative config can express both single- and multi-leg shapes).
- **Optimizer / Backtest / Live / Paper page UX review** — user flagged low
  confidence in what these pages do. Deferred; will need a working-session
  walkthrough to know what to change.

Non-negotiables preserved: no new arming gate, offline-first defaults intact,
`app/live/executor.py` still the sole entry chokepoint (this session touched
zero live-execution modules), byte-identical backward compatibility for the
existing single-leg `premium_momentum` deployment (nothing in
`premium_momentum*.py` or `deployment_evaluator.py` was touched).

## [0.52.0] — Premium-momentum strategy: live & paper execution (Track B) (2026-07-12)

**New deployable strategy family**: `premium_momentum` rides the standard deployment/arm/guard
rails with a dedicated evaluator branch instead of the generic `strategy.evaluate()` — the first
strategy in the app driven by a **time-locked strike + premium-native trigger** rather than a spot
indicator. At a configurable reference time the evaluator locks the CE/PE strike from spot,
captures each side's real premium from fresh WS ticks (persisted in a new `premium_locks`
collection, unique per `(deployment_id, session_date)`), and the first side whose premium rises
past the momentum threshold journals a signal through the normal audit pipeline. Exits ride a new
`stepped_xy` guard trail mode (AlgoTest-style discrete X-Y ratchet) alongside the existing
stop/target machinery. **No new arming gate**: the strategy is live-armable through the exact same
chain as every other deployment (per-deployment ARM + `LIVE_AUTOPLACE_ARMED`/`LIVE_GUARD_ARMED` +
caps) — a deliberate design choice, not an oversight. Locked strikes are pinned into every option
subscription-stream rebuild (auto-follow + manual restart), and recovery re-hydrates entered
positions from the persisted lock state with a watched-set guard against double-registering a
position across a restart. 250 tests (201 container + 49 host). Branch
`feat/premium-momentum-track-b`, 9-task TDD plan, merged to local main only (not pushed). **Not yet
validated in real market hours** — needs a live weekday session.

## [0.51.0] — Premium-momentum strategy: backtest, cost model & honest tuner (Track A) (2026-07-10)

**New option-native backtest engine** (`premium_momentum.py` + `premium_momentum_backtest.py`):
simulates a time-locked-strike, premium-momentum-triggered strategy with gap-honest intrabar
stop/target fills and a stepped X-Y trailing ratchet, built as a self-contained sim (not the
two-stage spot-then-option engine) to avoid re-resolving a drifting strike. A red-team pass found
and fixed a HIGH-severity look-ahead bug (the trailing high-water mark was updated before the same
bar's low was tested against it) plus a session-scoping bug that silently excluded 92/127 real
sessions (dated-vs-plain instrument-key mismatch, the same root-cause class as the warehouse's
expired-contract key split). **Cost model**: `apply_costs_to_trade` reuses the existing
`option_costs` rupee model verbatim. **Honest tuner** (`premium_momentum_tuner.py`): costs are
mandatory to tune (raises if disabled), selection happens on a chronological TRAIN split only,
results always report OOS, and an overfit flag fires when train-best diverges from OOS — validated
on its first real run (best-by-train +408 pts → −418 pts OOS, correctly flagged as overfit).
**Honest finding**: the AlgoTest blueprint's default parameters have **no edge** on 2026-H1 NIFTY
(18 of 19 sensitivity-sweep cells negative after costs) — the capability was built anyway, per an
explicit decision to separate "can the app run this kind of strategy" from "does this specific
config make money." New `/premium-momentum` research page (setup form, coverage-first results, Tune
panel).

## [0.50.3] — Live-safety: close two pre-existing double-sell windows (2026-07-11/12)

Two races the audit's adversarial review had flagged but left open: (1) **lost-ack blind retry** —
a `place_order` call that raised (network/timeout) but may have actually landed at the broker was
previously retried blind; all three exit executors (`auto_square`, `reprice_exit_leg`,
`panic_squareoff_verified`) now resolve `remarks==client_order_id` against the order book first,
adopting a landed order instead of re-posting, and fail closed (no retry) if the book can't be
read. (2) **panic cancel-confirm barrier** — the kill-switch's flatten pass now confirms every
targeted cancel is terminal (one re-fetch) and re-sizes/skips legs against the fresh position book
before placing, instead of racing a possibly-still-working cancel.

## [0.50.2] — Live-safety: reconcile audit backlog onto the Layer-1/2 guard (2026-07-11)

The four live-safety audit items (#1 broker-truth, #3 kill-switch stop-all, #5 recovery-that-reruns,
#6 guard fail-open) were written against an older guard design; a parallel session had since landed
a confirmed-flat finalize + widening re-price guard (Layer 1/2) on main, so a mechanical
cherry-pick would have regressed it. This branch reconciles all four onto the current guard, then
fixes every CONFIRMED finding from a fresh 3-lens adversarial review: the recovery latch now only
records success on a truly *complete* run (client present, no step raised, book readable) —
previously an incomplete recovery could latch green over an unguarded position; kill-switch claims
gained per-claim TTLs and a post-cancel re-confirm; the EOD square now bypasses a `square_stopped`
guard entry (a no-OCO manual position must still get its 15:00 backstop).

## [0.50.1] — Live-safety audit backlog: items #5–#10 (2026-07-08/09)

Closes out the remaining half of the July audit backlog (see `docs/audit-report-2026-07.md`): **#5
recovery that re-runs** (boot-time recovery was token-gated and boot-only — never ran if OAuth
completed after boot; now re-triggered on the OAuth callback and retried by the supervisor loop,
with a per-token latch); **#6 guard fail-open + gate-split** (a guard that exhausted its retry
budget now re-registers the position instead of silently dropping it; arm-state exposes an
`exit_gap` warning when auto-place is armed but the guard isn't); **#7 optimizer survival-gate
honesty** (the gate can no longer run gross of option costs; a phantom ₹200k capital default is now
a real UI input; the reported "OOS" no longer double-counts in-sample folds); **#8 optimizer
robustness trio** (a cross-job trial-cache poisoning bug in the parallel-worker fallback could leak
another job's cached Series into a new run's results — fixed with a per-call fresh cache); **#9
deployment parity** (the optimizer's trade window now matches what a live deployment can actually
take, instead of rewarding entries in the last 10 minutes before the deployment block); **#10
authored→deployed pipeline** (a `max_tokens` default was silently re-introducing the Gemini
truncation bug the authoring-UX fix had already solved once). Also fixed in this window: the
strategy-pipeline endpoint's paper-deployment count used an uppercase `"PAPER"` match against the
lowercase-stored `mode` field, undercounting every paper deployment on the Strategy Library pipeline
view.

## [0.50.0] — Trading correctness: paper capital gate, verified kill switch, historical range ingestion, deletable strategies (2026-07-07)

Four money-handling correctness/safety features (branch `feat/trading-correctness`,
one commit each; full host suite 3,032 passed).

- **Honest paper capital constraint** (`app/paper_capital.py`): a paper deployment now
  behaves like a demat account of configurable size. Entry-time gate in
  `auto_paper_trade_for_signal` (post-premium-resolution): a trade's premium outlay must
  fit available capital or the signal is **skipped and journaled** (`paper_trade_skip`
  on the signal, visible in the Signals Ledger with the full arithmetic). Per-deployment
  `risk.capital {amount, basis}` from the deploy wizard/caps editor is the primary gate
  (the scope `required_capital` is measured at, so the invariant is provable), plus an
  opt-in account-wide ceiling on `paper_account` (sum of open premium across ALL
  deployments). Basis `fixed` = never compounds, losses debit
  (`amount + min(0, realized in current IST day/week/month/year, total)` — provably
  bounds required_capital in every analytics bucket); `cumulative` = amount + total
  realized P&L. Missing config = legacy unconstrained; both layers default off. The
  wizard's paper step also gains an explicit lots-per-signal override (wires to the
  existing `lots_override`).
- **Kill-switch hardening** (`panic_squareoff_verified` + `KillSwitchPanel`): flattening
  is exchange-aware marketable LIMIT only (per-leg exch/prd/tick from the position row;
  LMT is the only price type this account/API has), priced through the fresh GetQuotes
  touch clamped inside the uc/lc circuit band, freeze-qty sliced; unfilled exits
  re-price through a bounded widening band (1→2→4%) via cancel+re-place (never
  ModifyOrder), re-reading fillshares after each cancel so a race fill can't over-sell;
  broker REJECTs end the leg immediately and surface the reason. Per-leg outcome report
  (placed/FILLED/UNFILLED-WORKING/REJECTED + reason) + final position-book re-check
  (`all_flat`/`residual`) reach the UI; the button now lives in an always-visible panel
  whenever open positions/working orders exist (typed-KILL confirm), not only inside a
  test session. `TERMINAL` gains the broker's "REJECT"/"CANCELLED" spellings.
- **Historical range ingestion** (Data Warehouse page): `/data-hygiene/catch-up` gains
  `from_date`/`to_date`/`confirm` — range mode plans first, ALWAYS (server-side 400
  without `confirm=true` after a dry run), then runs a sequential upsert-only chain:
  spot → expired-contract backfill (with a 35-day expiry lookahead past `to_date` —
  each day's band needs its NEXT expiry) → band-exact option fill over the range.
  Explicit ranges reach back to the verified-calendar floor 2024-01-22 with honest
  warnings (pre-baseline broker depth, expired-options API dependence). New panel:
  dry-run-gated Ingest + "Verify range" that diffs per-day counts/integrity hashes
  against the plan-time snapshot. **Live-verified end-to-end**: 2024-11-25/26 NIFTY
  ingested (750 spot + 10,500 option candles, 0 failures) with five 2026-06 control-day
  hashes byte-identical — the warehouse now starts 2024-11-25.
- **Deletable strategies**: the 11 non-confluence built-ins moved to
  `app/strategies/plugins/` as pure renames (origin flips to `custom` → retire AND
  delete); `confluence_scalper` stays the one permanent built-in (delete still 403s).
  Byte-identity proven by running the real backtest path for all 12 strategies over
  3,413 real candles before/after the move (identical trades/schemas/meta; source-sha
  pinning unaffected). The origin flip's safety gap is closed:
  `GET /strategies/{id}/references` reports the orphan blast radius (presets, backtest
  runs, optimizer jobs — no re-link path exists) and `DELETE /strategies/{id}` refuses
  with those counts until called with `?confirm=true`; the Strategy Library confirm
  dialog itemizes them.

## [0.49.3] — Intra-session gap indicator warm-up reset (2026-07-05)

**Silent correctness fix.** `warehouse.load_candles_df` returns raw rows with no
reindex to a complete minute grid, and `run_backtest` iterates positionally, so a
mid-session warehouse hole (a partial-day gap, or a half-day/closure boundary that
leaves a session partially present) made the post-gap bar positionally adjacent to
the pre-gap bar. The whole-frame rolling/EWM indicators (ATR/EMA/RSI/ADX/MACD/chop/
atr_avg/fvg/swing/velocity/variance_ratio/squeeze/supertrend/candle-geometry) then
computed **across the time discontinuity** with no NaN and no warning — contaminating
signals on bars adjacent to a gap. Whole missing *days* were already caught by the
day-level audit; intra-session partial gaps were not.

Fix: a per-bar `gap_before` flag (a >1-minute jump **within** the same IST session;
overnight/cross-date boundaries are intentionally not flagged, preserving the
existing overnight-carry contract) drives a `_reset_on_gap` wrapper that recomputes
each whole-frame indicator per gap-bounded segment, so post-gap bars re-warm from
NaN instead of smearing. A no-gap fast-path makes gap-free windows **byte-identical**
to the prior computation (proven by the indicator-equivalence + new parity tests),
and the fix is mirrored in `indicator_groups.py` so the optimizer/WFO memoized path
stays equivalent. Per-session indicators (VWAP/CPR/NR7/ORB/ToD) and per-row `regime`
are unchanged. `run_backtest` is untouched — post-gap NaN warm-up is the same
condition strategies already tolerate at frame start, so no trade fires on smeared
indicators. Paper/live enrichment inherits the fix: after a real-time data hiccup,
signals self-suppress until re-warmed. (`indicators.py`, `indicator_groups.py`,
`tests/test_gap_reset.py`.) Ref: `OPTIMIZER_VERDICT_2026-07.md` edge case #2 (that
research doc lives on `feat/exit-tiers-and-audit`; flip its edge-case-#2 row to FIXED
when that branch is integrated). Spec + plan under `docs/superpowers/`.

## [0.49.2] — STT rate updated to the current 0.1% (2026-07-04)

`option_costs.DEFAULT_STT_SELL_RATE` 0.0625% → **0.1%** (Finance Act 2024, effective
2024-10-01) — matches `live_friction_profile.STT_OPTIONS_SELL`. Affects every NEW
cost-enabled backtest and all paper-close charge calculations. Saved presets/runs that
serialized a full `cost_config` keep their stored rate for reproducibility; only configs
without an explicit `stt_sell_rate` pick up the new default. Exchange-txn rate (0.035%)
already matched the current NSE schedule and is unchanged.

## [0.49.1] — Required capital, drawer chart, charges everywhere, live trade history (2026-07-04)

Follow-ups from the 0.49.0 review, all four user-requested.

- **Required Capital** (per-deployment drawer): the minimum demat balance the account needed at the
  period's start to fund every trade in it — concurrent premium plus losses already banked (a loss
  taken before the next entry raises it above peak deployed). Sits beside Max Deployed.
- **Drawer chart**: two-axis line chart per deployment — Cumulative P&L (left) and Account value
  (right; starting capital, editable on the account card, + the deployment's own P&L) versus each
  trade chronologically; Daily/Weekly/Monthly/Yearly tabs, click a period row to chart it.
- **Charges everywhere**: paper closes now ALWAYS compute statutory charges (zero-brokerage
  Flattrade schedule: STT, exchange txn, GST, SEBI, stamp) — `realized_pnl` semantics unchanged
  (gross when friction off), new `net_realized_pnl` stored per trade. Paper blotter gains a
  Charges column with full breakdown tooltip + detail-drawer rows; per-strategy tables total them;
  the Backtest trades list gains a sortable Charges ₹ column. (STT default stays at the
  pre-Oct-2024 0.0625% — bumping to the current 0.1% would shift cost-model backtests; separate decision.)
- **Live trade history**: `GET /api/live-broker/trade-history` (paginated close-loop journal) + a
  Trade History table on the Live page stats card — entry/exit stamps, contract, lots, prices,
  realized P&L, exit reason; missing values render as "—", never fabricated. Manual broker-side
  trades stay in the Flattrade tradebook (not journaled by the app).
- Host suite **2942 passed** (2 pins updated to the new charges contract, +6 new tests).

## [0.49.0] — Backtest UX + optimizer honesty fix + Paper↔Live parity + live trade stats (2026-07-04)

Four user-requested slices across Backtest, Optimizer, Paper, and Live pages.

- **Backtest UX.** `NumberSliderInput` params are finally typeable (clamp moved from
  per-keystroke to commit on blur/Enter — fixes Backtest params, Optimizer trial budget,
  PreTradeChecklist); "Pair signals with option candles" defaults **ON**; new sortable
  **Opt P&L%** column ((Opt Exit − Opt Entry)/Opt Entry) beside Opt Exit; preflight button
  row no longer clips in the 320px aside.
- **Preflight ingest converges now.** The "Ingest missing & recheck" chain (a) syncs option-contract
  metadata first when contracts are missing — current + expired-in-window backfill — so
  `missing_contract` gaps actually fill; (b) ingests the configured moneyness band (OTM2/3, ITM2
  setups previously fetched contracts the backtest never used); (c) the panel polls the run and
  **auto re-checks** coverage on completion; (d) chain errors surface in the panel.
- **Optimizer honesty fix (behavior change, deliberate).** "Optimize indicator periods" had been a
  silent no-op since birth: `merged_params()` dropped the injected catalog params (rsi_length,
  macd_*, adx_length, …) in every path — including the optimizer's own trials — so displayed
  "optimized" periods were never applied. `merged_params` now accepts the shared indicator keys
  (single source: `indicator_groups.SHARED_INDICATOR_PARAM_KEYS`, drift-guarded against
  optimizer.py's literal). Re-running an old indicator-optimized preset now yields HONEST numbers.
  The Backtest form shows a read-only "Carried from preset: …" line for non-schema params.
- **Paper page.** Blotter "Strategy / Contract" split into two columns (18-col layout); Open P&L
  KPI moved left of Live MTM; **per-deployment drill-down**: Daily/Weekly/Monthly/Yearly stats
  (trades, net/min/max P&L, min/max deployment-isolated capital, max drawdown, peak deployed
  capital via sweep-line) — `deployment_period_stats` + `GET /api/paper/deployment-stats`.
- **Paper↔Live parity.** Overall controls (basket SL / target / trailing) now run for PAPER via a
  new `paper` scope on the same store + the pure live evaluator, evaluated from the
  LiveExitMonitor cycle (supervisor-reconciled; fail-closed on stale marks). Per-deployment caps
  editor (Live-deploy parity): lots/signal override (beats the pinned sizing replay),
  max concurrent, daily loss cap / max trades-day — `PUT /api/deployments/{id}/paper-caps`,
  enforced at entry in `paper_auto`. OCO backstop stays live-only (real resting broker orders).
- **Live page.** New **Live Trade Statistics** card: period P&L, win rate, profit factor and
  per-strategy breakdown over the journaled `live_trades` close-loop history
  (`GET /api/live-broker/trade-stats`, reusing the paper aggregators).
- Tests: +25 (pandas-drift fix, seam regression, period-stats math, parity enforcement, wiring
  pins) — host suite **2936 passed / 0 failed**.

## [0.48.3] — Deep cleanup: dead code, unused deps, disk bloat (2026-07-03)

Project-wide audit (multi-agent sweep, every deletion adversarially verified against dynamic
imports / test string-pins / Docker / docs) followed by removal. **No behavior changed** — the app
serves the same pages, routes, and features from slimmer sources and images.

- **Disk: ~1.44 GB → ~0.52 GB.** Deleted regenerable artifacts: host `frontend/node_modules`
  (~980 MB — Docker builds install their own; run `yarn install` in `frontend/` only if you want a
  host dev server), stale `frontend/build`, all `__pycache__`/`.pytest_cache` (~14 MB), an orphaned
  `.claude/worktrees` husk. The remaining ~514 MB is `.venv`, which the host test suite needs.
- **Dead code removed** (verified unreferenced twice, independently): 34 of 46 never-imported shadcn
  `components/ui/*` files (+ `hooks/use-toast.js`, `charts/MiniChart.jsx`), and
  `backend/app/models.py` (superseded by `app/schemas.py`). Kept deliberately: `MultiPaneChart.jsx`
  (earmarked for a deferred slice), `exit_controls_level.py` (parity-test pinned),
  `live/live_friction_profile.py` (awaiting live-readback work).
- **Dependencies slimmed, none upgraded.** Backend: 14 never-imported pins dropped (the unused auth
  stack `pyjwt`/`python-jose`/`passlib`/`bcrypt`/`email-validator`, Emergent leftovers
  `boto3`/`requests-oauthlib`/`jq`/`typer`, plus `python-multipart` and the lint set
  `black`/`isort`/`flake8`/`mypy`); `scikit-learn` was flagged too but **kept** — adversarial
  verification found optuna's param-importance imports it lazily at `optimizer.py:346`. Frontend:
  38 packages dropped (18 unused `@radix-ui/*`, the react-hook-form/zod chain, `framer-motion`,
  `cra-template`, the config-less ESLint-9 flat set, and `@emergentbase/visual-edits` — an external
  tarball fetched from `assets.emergent.sh` on every image build); `dotenv` is now declared
  (craco requires it; it previously resolved only via hoisting).
- **Emergent-platform leftovers removed:** root `.gitconfig` (inert agent identity), `.emergent/`,
  empty `test_reports/`, stock CRA `frontend/README.md`.
- **Fixed:** the two `test_structural_features.py` failures on the host (pandas 2 vs 3
  None-vs-NaN drift in object columns) — suite now fully green in both environments; stale doc
  pointers (`plan.md`, `start.bat`, ltm recall file) repointed to the canonical read order.
- **Untouched by design:** all warehouse/paper/live data (Mongo volume `mongo_data`),
  `Strategy_note_self/`, `docs/Resources/flattrade-pi-api/` (+ source PDF), `memory/`,
  the unmerged `feat/adaptive-strategies` XRS branch, and both stashes. `.kiro/` + `ltm/`
  (Kiro-IDE-era memory tooling, idle since 2026-06-12) left in place pending a user decision.

## [0.48.2] — Documentation refresh + repo tidy-up (2026-07-01)

Consolidated and refreshed the documentation so a new engineer/agent can onboard from a single guide,
and removed historical cruft. **No application code changed.**

- **Docs refreshed** (each drafted grounded in current code, then fact-checked against source):
  `README.md`, `docs/HANDOFF.md` (now a concise START-HERE with a where-to-go-deep index),
  `docs/ARCHITECTURE.md` (added the live-execution L0–L3 gate chain + the data-warehouse completeness
  model), `docs/API_REFERENCE.md` (all ~171 routes incl. the live-deploy set), and
  `docs/STRATEGY_DEPLOYMENTS.md` (dropped the retired approval-flow framing; documents armed
  auto-place + OCO/GTT backstop + `live_position_guard`).
- **New:** `docs/DEVELOPER_GUIDE.md` — the single consolidated onboarding guide: run/build/test
  workflow (the four-tier test pyramid), the **live-trading safety model**, the data-warehouse model,
  India trading rules, the research→deploy flow, and gotchas/known-issues.
- **Removed** (all for already-merged features; preserved in git history): the 65 one-off design
  specs + implementation plans under `docs/superpowers/`, the one-off `docs/experiments/` audit, and
  the stale unreferenced `design_guidelines.md`. Also cleared ~27 MB of untracked local build
  artifacts (the Flattrade `_build/` PDF-extraction dir, `__pycache__/`, `.pytest_cache/`).

## [0.48.1] — Backtest: stop silently dropping newest option candles at the load cap (2026-06-30)

Fixes a **silent data-loss** bug in the paired-option backtest. `options_1m` candles were loaded
oldest-first under a 1,000,000-row cap, so a long multi-strike range dropped the **newest** candles
and the most-recent trades paired 0% with no warning. The cap is raised to 4,000,000
(`OPTION_CANDLE_LOAD_CAP`, matching `optimizer`/`wfo`), a cap-hit now logs a warning and surfaces
`candles_capped` in the backtest response, and the Backtest Lab **Option Execution** card banners it
so the result is never silently incomplete. (Merged from `fix/option-candle-load-cap`, originally
authored 2026-06-16 off an older `main`.)

## [0.48.x] — Strategy → Deploy to Live: armed auto-place within caps (2026-06-25, BUILD COMPLETE; live readback pending)

Lets a **deployed backtest strategy** route its **continuous live signals** through the existing
Live order choke-point + software guard to place **real Flattrade orders** under hard per-deployment
+ account caps — instead of only auto-paper-trading. Built brainstorm → spec → plan → subagent-driven
TDD (per-task spec+quality review + a final holistic review). **2370 host tests pass; FE build clean.**
On branch `feat/strategy-deploy-to-live` (NOT merged/pushed). Spec/plan in
`docs/superpowers/{specs,plans}/2026-06-25-strategy-deploy-to-live*.md`; agent memory
`strategy-deploy-to-live-2026`.

- **User-authorized rule change:** the prior "user does every Place click" rule is replaced (the
  user's explicit decision) by **per-deployment ARM** — the human arms a deployment with caps and the
  backend then auto-places within that envelope. The assistant still never personally transmits.
- **Authorization** (`mode.is_deployment_live_allowed` + `deployment.risk.live`): per-deployment arm
  (armed / armed_until / lots / max_lots_per_day / max_concurrent / daily_loss_cap), **daily
  auto-disarm** at 15:00 IST / token expiry. Routes `POST /deployments/{id}/live/{arm|disarm|stop}`
  (typed-confirm arm; stop flattens this deployment's live positions + disarms), `GET …/live/status`,
  and `/deployments/stop-all` extended to disarm+flatten live. Account ceiling `max_lots_per_order`
  (default 20) added to the safety-config.
- **Entry** (`executor.place_deployed_order`, a sibling of `place_live_test_order` sharing the single
  `client.place_order` via the extracted `_transmit_and_arm`): gate chain = long-only (BUY) →
  per-deployment arm → fresh dry-run (`lots=capped`, `fat_finger_cap=account ceiling`) → full-size
  margin → all-verdicts → `qty==capped×lot` ceiling re-check → `can_trade` → RateThrottle (real
  transmits only) → **offline-first transmit boundary** (dry-run-logs unless `LIVE_AUTOPLACE_ARMED=1`)
  → arm-or-abort. Per-deployment lots are the USER's value (not strategy sizing), clamped to the
  ceiling.
- **Continuous routing** (`auto_live.py` + the `evaluate_active_deployments` tee): an armed deployment
  routes its CONFIRMED signal to `auto_live_trade_for_signal` (a clone of `paper_auto`) and
  **suppresses paper** (replace; the SAME atomic `paper_trade_claim` → one trade per signal). Entry
  uses a **FRESH** option-premium tick only (refuses a stale candle; never spot). `live_deploy_governor`
  enforces max_concurrent / max_lots_per_day / daily_loss_cap (a loss breach pauses ONLY that
  deployment). New `live_trades` collection.
- **Full exit parity** (`live_position_guard` extended): the guard now also reads the live spot tick
  and enforces **spot-mirror + time-stop** exits (matching the paper marker) plus a **15:00 IST EOD
  square** for deployed (MIS) positions, on top of premium SL/TP/trailing. Manual LIVE_TEST positions
  are untouched (keep their 10-min cap). **A deployed position is never unprotected:** a 50% premium
  catastrophe stop is always seeded when the strategy configures no premium stop, and guard
  registration is mandatory (failure → executor abort-protect: square + halt).
- **Frontend** (`components/live/DeployToLivePanel.jsx` + `LiveDeploymentStrip.jsx` + `LiveBanner`):
  caps form clamped to the account ceiling → danger typed-confirm ("type ARM") → arm; a Live
  Deployments strip (armed_until countdown, today's orders/lots/₹, open positions, Disarm/Stop, master
  Stop-all-live); banner shows the armed count + a DRY-RUN warning when `LIVE_AUTOPLACE_ARMED` is unset.
- **Two independent offline-first env kills:** `LIVE_AUTOPLACE_ARMED` (entries) + `LIVE_GUARD_ARMED`
  (automatic squares). With both unset nothing transmits. Manual square / kill / live-stop are
  user-initiated exits and transmit directly (like the manual ticket).
- **Pending (plan Task 16, user-gated):** Docker dry-run verification + a **user-supervised 1-lot live
  readback**. Known low-severity follow-ups: no explicit short-strategy arm guard (moot — signals are
  single-leg CE/PE BUY only); `disarmed_reason` not proactively written for eod/token-expiry (the
  predicate fails closed).

## [0.47.x] — Live Trading (Flattrade) real execution + GTT/OCO backstop (2026-06-22 → 06-25)

A new **Live Trading page** that places *real* orders via **Flattrade** (Noren/PiConnect OMS;
Upstox stays data-only), built safest-first with adversarial audits. `main == origin/main`
(pushed); this work plus the Paper-page redesign and Strategy-Library/AI-authoring are unified
on one `origin/main`. Full state + file map: `docs/HANDOFF.md` §2 (2026-06-25 block) and agent
memory `live-execution-build-2026`.

- **Execution path** (`backend/app/live/`): thin async `FlattradeClient` (form-encoded
  `jData=…&jKey=…`, IPv4-forced for the static-IP whitelist), `order_builder` exchange-aware
  choke-point (tick-rounded, freeze-qty split, LMT/SL-LMT only), and the L1–L3 gate chain
  (`mode` single-shot LIVE_TEST, `margin` fail-closed, `safety`/`idempotency`, `auto_square`
  ≤600s cap, `executor` 7-gate arm-or-abort, `reconcile`, `kill_switch`). Frontend
  `frontend/src/components/live/*` + `pages/LiveTrading.jsx` (`/live-trading`). **Hard invariants
  in code:** entry only in LIVE_TEST single-shot, ≤1 lot (3 layers), long-only default,
  arm-or-abort (no orphan), exit-parity reuses `execution_policy`. **The assistant never
  transmits or squares a real order — the user does the Place click.**
- **Live-validated** (SENSEX CE/PE 1-lot, squared clean). Fixes from live tests: **tick-rounding**
  (Decimal-round every prc/trgprc to the scrip `ti`) and a **phantom-timer** (broker returns an
  order# then async-REJECTS → `/test-session` reads the order book and resolves rejected entries).
- **Software exit guard** (`live_position_guard.py`, started in `server.py` lifespan) **replaces
  resting SL-LMT backstops** — a resting SL on a short option margin-rejects (~₹1.8L naked-short
  SPAN an option-buyer lacks, *proven live*). The guard reads the **broker position book ~1.5s**,
  evaluates stop/target/trailing + overall-basket (`overall_controls.py`) in software, and squares
  via cancel-all-then-close. Offline-first: dry-run unless **`LIVE_GUARD_ARMED=1`** (armed);
  configurable guard stop (default 50%). Execution-mode switch + approval queue retired for
  one-click direct place.
- **GTT/OCO backstop (`gtt.py` + `FlattradeClient.{place,cancel}_gtt/oco`, `gtt_book`)** — the NRML
  "PC-died" net (resting GTT/OCO blocks no margin → immune to the naked-short trap). Schema = the
  vision-verified PiConnect catalog (`docs/Resources/flattrade-pi-api/`, 58 endpoints +
  `catalog.json`, decoded from the 93-page PDF with a reusable geometric extractor). **Real-money
  `ai_t` values CONFIRMED by reading the user's own placed orders back from the live broker:**
  single GTT below-trigger = **`LTP_B_O`** in the **flat** request form (catalog #16; the wrapped
  `oivariable`/`place_order_params` shape is only what `GetPendingGTTOrder` *returns*); OCO =
  **`LMT_BOS_O`** with `oivariable` `x↔leg1`/`y↔leg2` (positional) and direction inferred from
  trigger-vs-LTP (catalog #21 + fired-leg `remarks` "Ltp X is below/above Y"). Routes: GET
  `/live-broker/gtt` lists the resting book (single GTTs *and* OCOs), POST builds + transmits on
  explicit `transmit=true`, DELETE cancels via `?kind=`. `GttBook` panel surfaces the recorded
  `ai_t` for read-back confirmation. Only `LTP_A_O` (single above-only target) stays inferred.
- **Other:** configurable basket overall SL/target/trailing/re-entry (`overall_controls.py` +
  `overall_settings_store.py`, per-deployment + broker-level scopes); `PayoffChart` option payoff;
  hero metric strip + reconcile panel; `BacktestRunJournal` gains sortable columns.

## [0.46.x — WIP] — Scenario-adaptive framework groundwork (2026-06-18)

On branch `feat/scenario-adaptive-framework` (off the unmerged stack; spec + proof-first
plan committed first). Groundwork for routing option-buying strategies on a market
**scenario** (opening-range regime). Committed so far:

- **Causal `orb_width` indicator group** (commits 2422609, ebcc04b): a keyed
  group (`("or_minutes",)`) producing `orb_width_pct_partial` (known only from the
  `or_minutes` cutoff bar onward — no look-ahead) and `orb_width_pct_prior` (the prior
  completed session's settled width, shifted across sessions; the **first** session of a
  window is NaN — guards the `order[-1]` negative-index leak). Golden byte-parity with the
  monolithic reference held across the param sweep.
- **Pure market-scenario classifier** (`feat(scenario)` ddcb16e): `app/scenario_classifier.py`.
- **Optimizer cache-key fix** (`fix(optimizer)` 1c7af80): `or_minutes` added to
  `INDICATOR_PARAM_KEYS`. Without it, two trials that differ **only** in `or_minutes` collide
  on one `enriched_cache` key (`_indicator_key`) and the second silently reuses a frame whose
  `orb_width` columns reflect the wrong `or_minutes` — the "optimizes against frozen
  indicators" bug class. Hardened beyond the one param with an **import-time guard**: every
  memoized `indicator_groups.GROUPS` param must appear in `INDICATOR_PARAM_KEYS` or import
  raises, so future keyed groups can't silently drift. `or_minutes` is deliberately **not** in
  `INDICATOR_PARAM_CATALOG` (not auto-swept unless that product decision is made). Regression
  test: `test_optimizer_indicator_keys.py::test_or_minutes_registered_in_keys_tuple`
  (text-scan, so host tests never import `optuna`).

### Problem found & fixed this session — pandas 3.0 µs-resolution epoch trap

The project `.venv` is now on **pandas 3.0.3 / numpy 2.4.6**, where
`pd.date_range(freq="1min")` builds a **microsecond**-resolution index (`datetime64[us]`).
`tests/_adaptive_testutil.py:make_ohlc` computed `ts = idx.asi8 // 1_000_000` assuming
nanoseconds, so on a `us` index it produced epoch-**seconds** (`1736135100`) instead of ms
(`1736135100000`). Downstream `pd.to_datetime(ts, unit="ms")` mapped every bar to ~1970 and
collapsed all three fixture sessions into one — failing the two `orb_width` causality tests
with `assert 1 >= 3` ("fixture must have >=3 sessions"). **Fix** (commit `3f0ff71`): pin the
resolution first — `ts = idx.as_unit("ms").asi8` — correct whether pandas builds the index at
ns (≤2.x) or us (≥3.0). Verified:
`pytest tests/test_optimizer_indicator_keys.py tests/test_indicator_equivalence.py -q` →
**9 passed**; all 8 fixture-using test files → **35 passed**. Production
`app/yfinance_source.py` audited and **safe** (it pins `astype("datetime64[ns, UTC]")` before
`// 10**6`). Gotcha recorded in agent memory `pandas3-resolution-epoch-trap`.

> Branch has since advanced past this groundwork (per-scenario `exit_plan` dispatcher, Signal/
> Trade scenario plumbing, scenario-classifier coverage); those land in a later CHANGELOG entry.

- **Paper-deployment sizing replay** (`feat/paper-sizing-replay`): paper deployments now
  replay the source run's sizing policy instead of a fixed `default_lots`: the run's
  `sizing_config` + `lots` are pinned (immutable) on `deployment.risk.sizing` at create, and
  `build_auto_trade` recomputes lots per signal via `size_position()` (premium-at-risk →
  lots scale with capital/risk%/the option stop; `lot_size` from the live contract so
  SENSEX/BANKNIFTY adapt). Legacy deployments and pre-capture presets fall back to
  `default_lots`, shown explicitly in the deploy wizard's read-only sizing summary.

## [0.45.x] — Trustworthy validation loop (Piece 3) (2026-06-17)

724 host tests pass (was 708; +16). On branch `feat/integrated-validation-loop` (merged
local-only into `feat/backtest-exit-controls`). Makes the existing `deployment_quality`
trust verdict **correct** and **omnipresent** — fragile / account-ruining configs are now
flagged at every surface (backtest results, optimizer promotion, deploy), **advisory and
never blocking**. Built spec → plan → TDD, hardened by **three adversarial multi-agent
audit passes** (44 findings incl. 6 blockers — e.g. Fix-A would 400→spot-only on overlay
survivors; the deploy gate read the wrong number; `_save_best_as_backtest` had a 2nd
caller in `wfo.py`). Origin: a survival-gated hunt kept producing *fragile* survivors
(OOS-positive but full-window option-₹ negative), and the manual cross-check that caught
them was not in the pipeline.

- **Fix-A (optimizer):** `_save_best_as_backtest` now replays the **promoted** config
  (params + chosen exit-controls) through `_run_paired_option_backtest(validate=False,
  auto_fetch=False)` and stores the full-window option result on the saved best run; finalize
  attaches `best_quality` + `best_option_pnl_value`. `validate=False` is load-bearing — the
  grid-derived `spot_exit`+`exit_controls` overlay would otherwise 400 and silently fall
  back to spot-only. Conditional doc key ⇒ spot mode byte-identical.
- **Fix-B (`app/deployment_quality.py`):** three self-contained option-₹ checks read from
  `source_doc.option_backtest` — `option_full_window_negative` (with a "fragile: OOS-positive
  but full-window-negative" escalation), `ruin_floor_breach` (equity ≤ floor / negative /
  DD≥100%), `coverage_attrition` (over the cap-excluded addressable denominator). A dedup
  suppresses the legacy evidence-driven `option_oos_negative` when a self-contained result is
  present; 2 new tunable thresholds (`ruin_floor`, `min_coverage_ratio`). 12 TDD tests.
- **Fix-C:** `GET /backtest/runs/{id}` attaches `quality` (compute-on-read; retroactive); a
  reusable `TrustScorecard` (green/amber) renders on the backtest results page + the optimizer
  promotion panel.
- **Fix-D (`deployments._gather_deployment_evidence`):** the deploy gate now reads the
  **promoted survivor's** full-window net (`job.best_option_pnl_value`, + a projection fix) —
  not `rerank.ranked[0]` (the base-config, non-survivor candidate).
- **Runtime:** added `validate: bool = True` to `_run_paired_option_backtest` (default keeps
  existing callers identical; the optimizer passes `False` for trusted internal replays).
- **Finding (recorded in memory `option-buying-edge-hunt-2026`):** across confluence_scalper /
  SEB / ORF × ATM/ITM × multiple 2025-26 NIFTY windows, the survival-gated optimizer produced
  **no deployable survivor** — every candidate was fragile (OOS+ / full-window−). ITM made SEB
  *worse*, proving the bottleneck is **directional signal quality**, not theta/moneyness/sizing.
  The gate correctly refused to promote a money-loser. No strategy was deployed.

## [0.44.x] — Backtest-page Exit/Risk panel (UI exposure of Piece 2) (2026-06-16)

On branch `feat/backtest-exit-controls`. Exposes the Piece-2 exit/risk overlay (premium
trailing-stop, breakeven, per-day loss/target/max-trades caps) as an **optional, off-by-default**
panel in the Backtest Lab, so a strategy can be backtested with controlled exits and the effect
seen trade-by-trade — threaded through all six config/save/prefill paths (defaults, panel,
`buildPayload`, `buildExecutionFromConfig`/`FromRun`, apply-preset + clone-run prefills). Off ⇒
byte-identical (gated emission; never an empty `{}`). Hardened by a 14-finding spec audit. Two
integration fixes shipped with it: **(a)** `PerformanceOverview` read exit-control attribution
from the spot metrics (`result.metrics`) instead of the option metrics
(`result.option_backtest.metrics`) — the block had been silently dead since Piece-2 Task 12;
**(b)** the async `POST /backtest/start` path now validates the overlay at submit (clean 400)
instead of failing the run in the worker (`.model_dump()` the pydantic sub-models; gate on
`option_backtest.enabled`).

## [0.43.x] — Adaptive regime strategies (SEB / ARS / ORF / GAP / XRS) (2026-06-16)

On branch `feat/adaptive-strategies`. Five regime-adaptive intraday option-**buying** strategies
for **NIFTY + SENSEX** on a "measured-edge" framework (Movement × Direction × Speed; edge-decay
exits; ATR/σ/percentile-relative thresholds for SENSEX-portability): **SEB** (squeeze→expansion),
**ARS** (variance-ratio soft-blend regime switch, flagship), **ORF** (opening-range fade/break),
**GAP** (gap-fade), **XRS** (NIFTY↔SENSEX cross-index lead/lag). Shipped MODULAR: drop-in single
`.py` files in `builtin/` (auto-discovered, plugins-compatible) over a shared causal-indicator
toolkit — new pure indicators (velocity/accel, variance_ratio, Bollinger/Keltner/squeeze,
supertrend, price-based VWAP σ-bands, NR7) + `cpr.py` (CPR + day-type) + `vol_seasonality.py`
(causal intraday time-gate) wired into `precompute_all_indicators`; `AdaptiveStrategyBase`
(time-gate + mode-aware speed-confirm + ATR exits). XRS uses an "extra columns only"
`attach_companion_rs` so `run_backtest` stays untouched. Built spec → 4-plan decomposition →
subagent-driven TDD; docker-smoked on real NIFTY+SENSEX frames (scale-free confirmed). All 5 live
in `/api/strategies`. (Plan 4 — edge-gate WF ₹-expectancy + edge-proportional sizing — deferred.)

## [0.42.x] — Exit/Risk Controls (Piece 2) — Commit 1: enforce + evaluate (2026-06-16)

654 host tests pass (was 612; +42). On branch `feat/exit-risk-controls` (stacked on
`feat/live-tick-paper-realism`). Premium-axis trailing-stop + breakeven + soft per-day
loss/target/max-trades caps as ONE execution overlay — enforced in the backtest sim,
scored by the survival gate, and enforced live. **Off by default ⇒ byte-identical.**
Built spec → plan → TDD task-by-task, each with per-task spec + code-quality subagent
review. Hardened by a 40-finding spec audit + a 25-finding plan audit (caught the
max_trades off-by-one, the sim↔live count convention, the real `runtime.py`/`wfo.py`
sim call sites, the overlay-conduit-into-survival gap).

- **New pure `app/exit_controls.py`** (host-testable, no motor/optuna):
  `effective_premium_stop` (ratcheted long-option stop = max(base, breakeven, trailing);
  pct/pts units), `daily_governor_decision` (sticky cumulative-realized extremum +
  already-admitted entry count), `validate_exit_risk_config` (per-path costs +
  option-exec + range guards), `stop_fill_price` (gap-open-clamp), exit/skip reason
  constants.
- **Sim** (`option_backtest.simulate_paired_option_trades`, one additive default-None
  `exit_controls`/`daily_caps` kwarg pair): trail/breakeven in `_walk_option_exit` —
  **look-ahead safe** (running-max advanced AFTER each bar's exit check, so the peak
  bar can't self-stop) + gap-fill at the bar open; **entry-session daily governor** in
  the pairing loop (`SKIPPED_DAILY_CAP` non-PAIRED status, `skipped_by_cap` coverage);
  control-attribution metrics.
- **Survival/optimizer**: cap-skips excluded from the `MIN_COVERAGE` denominator (a
  deliberate halt can't trip `low_coverage`); the overlay is forwarded into BOTH
  finalist sims (`_survival_eval_oos` + `_option_rerank`) so survival scores the
  overlay-applied ₹ curve; `wfo` + `preset_execution` carry it; the saved best
  persists it.
- **Live**: per-tick trail/breakeven ratchet in `mark_open_deployment_trades` (raise
  `risk.stop_price` from the PRIOR running-max → decider parity with the sim → single
  status-conditional write); soft entry-session daily governor
  (`deployment_kill_switch.check_soft_daily_governor` — counts OPEN+CLOSED entries
  today, sticky closed_at-order realized extremum, auto-resets next session, blocks
  entries only, distinct from the existing hard kill-switches).
- **Config + validation**: `ExitControlsReq`/`DailyCapsReq` + reason/metric constants
  in `schemas.py` (contract-pinned); 400s on the backtest (`runtime.py`), optimizer
  (`optimize_start`), and deployment-create paths with per-path cost flags; `SKIPPED`
  rows segregated out of the public `trades` response into `skipped_trades`. UI:
  deploy-wizard Exit/Risk panel (writes `risk.exit_controls`/`daily_caps`; ₹ caps
  gated behind costs) + backtest attribution display (`PerformanceOverview`).
- **Parity** claimed at the DECIDER level (shared pure functions return identical
  results for identical inputs); bar-vs-tick fill differences are documented not
  eliminated (pre-existing for the fixed stop, amplified by trailing; the open-clamp
  keeps the sim no rosier than live).
- Spec [docs/superpowers/specs/2026-06-15-exit-risk-controls-design.md], plan
  [docs/superpowers/plans/2026-06-15-exit-risk-controls.md].
- **Deferred to Commit 2:** the bounded finalist-grid SEARCH over exit configs
  (`search_exit_controls` flag, schema already present); the "₹-impact vs the same
  finalist without the overlay" attribution estimate.
- **Pending the user:** running-stack verification (docker rebuild; force a live
  trail-stop + a daily-loss halt; confirm auto-resume next session).

### Commit 2: auto-search (2026-06-16)

657 host tests pass. On branch `feat/exit-risk-controls`. When `search_exit_controls`
is on (plus Survivability ON + option re-rank), the optimizer sweeps a BOUNDED,
deterministic grid of exit configs per SURVIVING finalist and keeps the
best-surviving one (`chosen_exit_controls`) — the survival gate is the overfit
guard; the search runs only on survivors so it can never promote a disqualified
candidate.

- **New pure `exit_control_grid`** in `app/exit_controls.py` (host-testable, no
  motor/optuna): fixed-order Cartesian product of trail-distance × breakeven-trigger
  candidates, capped at `max_grid=12` via a deterministic uniform stride — no RNG;
  spec via `option_config.exit_control_search`. Default grid: `trail_distance
  [0.20, 0.35]`, `breakeven_trigger [0.0, 0.30]` (fractions of premium, unit=pct).
- **Optimizer wiring** (`optimizer.py`): `search_exit_controls` flag threads through
  the option re-rank path; per-finalist grid sweep on survivors only; result carries
  `chosen_exit_controls`. **Dormant by default** (verified by `py_compile` + the
  running stack).
- **Optimizer UI** (`Optimizer.jsx`): exit-control search toggle (gated on
  Survivability + option re-rank) + optional custom grid-bounds inputs (fractions)
  + per-finalist "auto-tuned exit" display; hint/placeholder text corrected to show
  the real fraction defaults (0.20, 0.35 / 0.0, 0.30) not the previous wrong
  whole-percentage claims.
- **Pending the user:** run an optimization with Survivability + `search_exit_controls`
  on; confirm survivors carry an auto-tuned `chosen_exit_controls` config.

## [0.41.x] — Live tick-driven paper-trading realism (2026-06-15)

612 backend tests pass (+ a live-engine suite). On branch `feat/live-tick-paper-realism`.
Brainstormed + researched (how Streak/retail platforms work) → spec → plan → built TDD
task-by-task with per-task spec + code-quality review. Goal: make deployed-strategy
paper trading reflect *live* execution so the Signal Journal + Paper page are
trustworthy forward-test evidence (before any future broker API). **No broker orders.**

Decision (researched): entries stay **candle-close** (matching the 1-minute backtest, no
repainting — retail platforms signal on OHLC close, not LTP); ticks drive **fills and
exits**, not entry evaluation.

- **`LiveExitMonitor` (new)** — a ~1.5s loop that marks every OPEN paper trade to the
  live premium and auto-closes on stop/target/spot-mirror/time-stop, replacing the old
  once-per-minute mark. A stop breached at 10:32:15 now closes at ~10:32:16 at the real
  premium instead of ~10:33:10 at a drifted price. `/api/live-exit-monitor/status`.
- **Entries ~2–3s after close** — the evaluator now fires on each *new closed* 1-min bar
  (poll-for-new-bar) instead of a fixed `minute+10s`; the roller flushes the bar ~1s
  after close, so signals are prompt and never evaluated on the forming bucket. The
  15:00 IST square-off was moved to run every cycle (time-based safety).
- **Union subscription** — the option-stream auto-follow now subscribes
  `{ATM band} ∪ {every open-trade contract}`, so a position whose strike drifts out of
  the band stays markable (its stop can't blow past un-monitored).
- **Tick-level time-stop + exit-friction parity** — `time_stop_minutes` is enforced at
  the live premium (and `risk_hints` is now threaded onto the trade so it actually fires
  live); every close routes through `close_trade → close_economics`, so exit
  slippage/spread/charges match the backtest on all paths.
- **Live Paper page** — `GET /paper/open-positions` computes unrealized P&L from the
  latest tick at request time; the page polls it every ~2s (live per-trade P&L, premium,
  distance-to-stop/target, stale flag, Open MTM) while the full journal/stats stay at 30s.
- **Verified in the running stack:** exit monitor cycling ~1.5s; **25 trades closed
  today (15 target_hit / 10 stop_hit), all `exit_price_source=live_tick`**; the
  open-positions feed serves live P&L. (Also fixed earlier on this branch's base: the
  `option_no_data` false-block and the optimizer resume 404 — unrelated pre-existing bugs.)
- **Deferred:** tick-native intra-bar entries (a different product needing a tick
  backtest); a forward-vs-backtest parity scorecard; broker-API live execution.

## [0.40.x] — Survivable optimization (capital-aware, risk-constrained) (2026-06-15)

600 backend tests pass (was 575; +25). Piece 1 of the Optimizer↔Backtest track,
adversarially designed (a self-review + an 8-agent audit that caught 4 blockers),
then built TDD task-by-task with per-task spec + code-quality review. On a feature
branch (`feat/survivable-optimization`); **default-off → byte-identical to today**.

The optimizer maximized a **spot-index-points** objective, but ruin happens on the
**₹-capital option-equity curve** — so a strategy could win the metric and still
bankrupt the account (the user's −₹49k run). Survival mode fixes that.

- **New `app/survival.py`** (pure, host-tested): `calmar` (floored denominator),
  `monte_carlo_risk_of_ruin` (seeded **per-day** bootstrap — preserves loss-streak
  clustering — with a fail-closed upper-CI), and `survival_verdict` — the gate that
  runs guards then, in priority order, an **absolute ₹ equity floor (primary)**, a
  **magnitude drawdown-% cap**, and **risk-of-ruin**. (The DD compare is on
  `abs(max_dd_pct)`: a naive `dd <= cap` passes every blown account, since the value
  is negative; a NaN dd is also rejected.)
- **Per-fold OOS evaluation**: the gate runs on each walk-forward **out-of-sample**
  slice (not the in-sample window the search already mined — the key anti-overfit
  fix), with RoR on the stitched OOS series. Survivors must also be **profitable**
  (`total_return_pct > 0`) to be promoted.
- **Wired into the optimizer's option re-rank** (`_survival_eval_oos`, reusing the
  single option-candle load): each top-K finalist is gated; **profitable survivors**
  are ranked by a **configurable objective (Calmar default / Total ₹)** — both now
  fenced by the survival constraints. **Zero survivors → `done_no_survivor`** +
  `survival_summary{reason_counts, suggestions}`; it never promotes a disqualified
  candidate. The same DTE filter as the re-rank is applied so survival evaluates the
  exact contract set the finalist was ranked on.
- **Validation (`/optimize/start`, 400s)**: survival mode requires `option_rerank` +
  option execution + `costs_enabled` (else RoR/Calmar run on gross P&L) + sane
  `ruin_floor`/caps. New `SurvivalConfigReq` schema.
- **Optimizer UI**: a Survivability setup panel (toggle + floor/DD%/RoR + objective,
  shown only in option_rerank mode), per-finalist **Survived/Disqualified** badges, a
  **return-vs-drawdown scatter** (inline SVG), and an honest **no-survivor** banner.
- **Verified end-to-end** in the running stack: the validation 400s fire; a real
  survival optimization ran (validation gate → option re-rank → survival stage →
  `done_no_survivor`); the absolute floor correctly disqualified 4 finalists whose
  **OOS** equity went to −₹336k…−₹811k though they looked fine in-sample — the
  overfit-exposure working as designed. (Frontend pending the user's visual check.)
- **Deferred**: Approach B (capital-aware *trials*) if survivor density proves thin;
  pieces 2 (exit/risk controls) + 3 (integrated loop) as their own specs. See
  `docs/superpowers/specs/2026-06-14-survivable-optimization-design.md` (in git history).

## [0.39.x] — Backtests run as a background job (async, non-blocking) (2026-06-14)

575 backend tests pass (was 571; +4 incl. the job-contract test). Phase 1 of the
"run backtests efficiently like the Optimizer" track — the **core of the #3 future
target** is now done; pause/resume + multi-core remain explicitly deferred.

- **`POST /backtest/start` (fire-and-poll)** — the synchronous `POST /backtest/run`
  ran `run_backtest` + `walk_forward` **inline on the event loop**, freezing every
  other request for the whole run (and a 60s client abort + retry could double-run).
  `/backtest/start` now inserts the run doc up front with `status:"running"` (so a
  crash/failure leaves a visible record), launches `run_backtest_job` via
  `asyncio.create_task`, and returns `{run_id, status}` instantly. The worker runs
  indicators + `run_backtest` + optional `walk_forward` inside **one
  `asyncio.to_thread` hop** (off the loop), then `$set`s the full result +
  `status:"done"`; on error it `$set`s `status:"failed"` + `error`. Legacy
  `POST /backtest/run` is kept unchanged for scripts/curl.
- **Frontend polls instead of holding a request open** — `BacktestLab.runBacktest`
  calls `api.startBacktest` then polls the existing `GET /backtest/runs/{id}` every
  2s until terminal (done/failed); the eased bar stays as a "working" indicator. This
  removes the **`timeout of 60000ms exceeded` / duplicate-on-retry** class entirely.
  Preset re-run and `?run=` replicate flow through the same path. Verified in the
  running stack: a browser run hits `/backtest/start` → 2 polls → result (`1841
  trades`), no legacy call, **no console errors**; API lifecycle confirmed end-to-end
  (instant `queued` → `running` → `done`, full metrics + walk-forward).
- **Deferred by design** (HANDOFF §14): real per-step progress + cancel (Phase 2);
  `JobsProvider` + restart-reconcile of orphaned `running` docs (Phase 3); true
  multi-core via `ProcessPoolExecutor` (Phase 4). Pause/resume + fold-level
  crash-resume were assessed and **dropped** — a single backtest is one monolithic
  loop, not discrete optimizer trials, so they don't transfer.

## [0.38.x] — Saved Presets page, auto run-names, save-as-preset, long request timeouts (2026-06-14)

571 backend tests pass. A batch of UX + workflow improvements (all frontend except
the preset source tag + the timeout review). See HANDOFF §14 for the open #3 target.

- **Saved Presets page** (`/presets`, below Optimizer): every preset grouped into
  *From Optimizer* / *From Backtest Lab*, with rich cards (strategy · instrument,
  optimizer provenance, an option-execution summary or amber "spot-only", a green
  "Deployed" badge cross-referenced from live deployments, expandable params), header
  stats, search + filters (source / instrument / deployable / deployed) + sort, and
  per-preset Deploy / Open-in-Lab / Rename / Duplicate / Delete. **Advanced extras:**
  a per-preset **validation badge** from `/deployments/readiness` (honest-WFO + option-
  rupee OOS → Validated / Partly / Weak / Unvalidated), **multi-select + bulk delete**,
  and **compare two** (params side-by-side, diffs highlighted, + execution). Source is
  inferred + now explicitly tagged (`config.source` on both save paths).
- **`Save as preset` on a loaded backtest result** — saves the run's exact params +
  option execution (from the run doc), and loading a run now also restores its matching
  **pretrade profile** so `?run=` → Run replicates exactly (verified: every metric
  identical incl. option net ₹312,841.78).
- **Auto run-names** in Backtest Lab + Optimizer setup: a descriptive + timestamp
  default (`strategy · instrument [· objective] · YYYY-MM-DD HH:MM:SS`), edit-aware,
  regenerated after each run — so a forgotten default never saves duplicates.
- **Long request timeouts (#1)**: heavy synchronous endpoints (backtest run, warehouse
  sync, data-hygiene scans, audits) get a **per-request 10-min** timeout (`LONG_TIMEOUT_MS`,
  build-time `REACT_APP_API_TIMEOUT_LONG`); the global stays 60s. Fixes
  `"timeout of 60000ms exceeded"` on large-date-range backtests — which was the **axios
  client** timeout, not a backend one (the backend has no request timeout and still
  saves the run after a client abort). **#3 future target** (HANDOFF §14): convert
  `/backtest/run` to the optimizer's fire-and-poll job pattern.

## [0.37.x] — Live-realism & gate-rigor hardening (6 slices) (2026-06-13)

566 backend tests pass (was 533; +33). A multi-agent review of the whole app
(features, code quality, day-trader fit) found the engine is honest about WHEN to
exit and WHETHER data exists, but not yet about AT WHAT NET PRICE the live path
fills, nor about out-of-sample edge at the deploy gate. Six slices, each its own
commit, each with the user-choice principle (tune a parameter / override / analyze
the output) rather than silent behavior changes:

- **Live-friction parity** (`4bc7df3`): the live paper path booked GROSS fills
  while the backtest is net-of-friction, so forward P&L overstated the backtest.
  New `app/live_friction.py` is the single source of the entry/exit fill math
  (`fill_premium`); `option_backtest` now calls it too (sim↔live can't diverge on
  fill price). `paper_trading.close_trade` applies exit slippage + round-trip
  charges and records gross + net + friction_cost when the trade carries a
  friction block; `paper_auto.build_auto_trade` slips the ENTRY before levels are
  set. Per-deployment, tunable: `DeploymentCreateReq.friction` → `risk.friction`;
  deploy wizard control (default ON, prefilled from the preset's backtest cost
  policy). Absent the block → unchanged gross behavior.
- **Deploy-gate rigor** (`754ebb2`): the gate read only in-sample spot stability.
  `deployment_quality` now also consumes out-of-sample evidence via
  `_gather_deployment_evidence` (shared with `/readiness`): a **selection-bias /
  deflated-Sharpe** check (Bailey & López de Prado expected-max over n_trials;
  Acklam inverse-normal, no scipy) and an **option-rupee-OOS** check (negative /
  missing). Acknowledgeable (never-blocking) warnings; every threshold tunable via
  `QualityThresholds` (+ `/deployments/quality` query params). `evidence=None`
  reproduces the historical gate exactly.
- **Live cockpit** (`24347db`): `nse_calendar.market_status` (holiday-aware
  open/closed); `/deployments/overview` returns it + per-deployment
  `last_evaluated_ts`. Live Signals header shows a market badge + ticking IST
  clock; cards show last-evaluated. The Optimizer's running job now persists
  across navigation (re-attaches on mount, mirroring `JobsProvider`).
- **Live exit edges** (`e914de4`): square-off is holiday-aware (`is_trading_day`,
  was weekday-only → fired on holidays); the entry-price fallback no longer books
  a silent fake-zero (flagged `exit_price_source=entry_fallback`/stale); a 120s
  staleness bound stops the marker/square-off booking a minutes-old tick as a fill
  (`exit_price_source` / `exit_price_stale` stamped + flow to the journal).
- **Manual mark/close safety** (`6d4b8d3`): `/paper/trades/{id}/mark` & `/close`
  gained an OPEN-status guard + conditional `replace_one({id, status:OPEN})` (no
  longer clobbers an auto-close) and a `premium_sanity_error` check that flags a
  fat-fingered spot level (overridable via `override_sanity`; UI prompts + 409
  refresh).
- **Chart + re-rank fidelity** (`50a0062`): the backtest chart no longer draws
  fictitious spot SL/target lines on option-level-exit runs (shows real premium
  Entry/Tgt/SL/Exit in the focus strip instead); the option re-rank gained an
  opt-in `rerank_diversity` shortlist (pure `app/rerank_select.py`) so an
  option-best-but-spot-mediocre config can surface (default off = unchanged).

One review claim was REFUTED on verification and NOT acted on: the warehouse
heatmap already renders band-truth coverage (the old density-heuristic endpoint
is dead code with zero frontend call sites) — no change made.

Follow-ups completed in the same session: the **paper journal** now surfaces the
slice-1/4 data — "P&L ₹ (net)" with a gross/friction sub-line + a stale-fill
"est" badge from `exit_price_source`/`exit_price_stale`. **Verified in the running
stack** (`docker compose up -d --build` + browser smoke): all six changes render
with no console errors — cockpit market badge/clock/last-evaluated, the deploy
wizard's friction control (default ON, prefilled) + selection-bias readiness line
+ gate ack warnings, the journal net column, the chart's premium focus strip on an
option_levels run (`premium exit · Entry ₹ · Tgt ₹`), and the Optimizer's
diversity-shortlist toggle. API spot-checks confirm `market_status`,
`last_evaluated_ts`, `n_trials`, and `deflated_sharpe`/`option_oos_net`.

## [0.36.x] — Backtest chart: full-screen (maximize) button (2026-06-13)

533 backend tests pass. A maximize button (top-right of the chart header, Maximize2/Minimize2 icon) toggles the price chart to full screen via the browser **Fullscreen API**; Esc exits. The chart container resizes (`window.innerHeight − 180`) and lightweight-charts' autoSize redraws to fill.

- **Bug fixed in the same change**: the component had `const window = useMemo(...)` (the trade time-window) which **shadowed the global `window`** — so the full-screen handler's `window.addEventListener` / `window.innerHeight` hit that object and threw `addEventListener is not a function`, blanking the page. Renamed the local to `tradeWindow`. (Chose the Fullscreen API over a `fixed inset-0` React overlay specifically to avoid restructuring the live chart's DOM subtree.)

## [0.35.x] — Backtest chart: trade-number labels on markers (2026-06-13)

533 backend tests pass. Small follow-up to the backtest price chart.

- Entry/exit markers now carry the **trade number** (e.g. `#3 CE` on the entry arrow, `#3` on the exit dot) so a marker maps directly to the dropdown / trade-list row.
- **Density-gated**: the `#N` text shows only when legible — when a trade is focused or ≤50 markers are in view; at the dense full-overview (hundreds of trades) markers fall back to plain ▲/▼ CE/PE arrows + ● dots so labels don't become an unreadable wall. (Deliberately did NOT put verbose per-marker labels like "Entry @… / 26000 PE 30 DEC 25" on the chart — that detail lives in the focus strip + dropdown; on-marker it would bury the price action.)

## [0.34.x] — Backtest price chart: trades on chart, timeframes, go-to (2026-06-13)

533 backend tests pass. Replaces the basic candle pane with a professional, dedicated `BacktestChart` and moves it out of Advanced analytics to sit directly below the Trade-quality view.

- **Instrument-titled chart** (NIFTY 50 / BANKNIFTY / SENSEX) with **timeframe buttons 1m/5m/15m/1h/1d** (server-resampled OHLC, scoped to the backtest window; 1m lazily windows to keep long runs light).
- **Trades drawn on the chart**: ▲/▼ entry markers (CE/PE) and ● exit markers; selecting a trade draws **Entry / Target / Stop / Exit** price lines (SL/target reconstructed in index points from the run's `spot_target_pts` / `spot_stop_pts`).
- **Trade navigator** (dropdown + prev/next) jumps to any trade's 1m candles and shows an entry/exit/target/stop/P&L detail strip — the fast way to inspect a row from the trade list on the chart.
- **Go-to date/time locator** (TradingView-style) centers any IST minute; crosshair **OHLC legend** and IST axis.
- The superseded `MultiPaneChart` was removed from the results (account value + drawdown already live in the Performance section).
- Fix: `DualAxisChart` recreated its chart every render (volatile effect deps) which raced lightweight-charts' autoSize observer ("Object is disposed"); deps now key off stable data refs.

## [0.33.x] — Backtest charts split + named axes + account-value range (2026-06-13)

532 backend tests pass. Acts on the user's review of 0.32.x.

- **Two separate charts** (the dual-pane chart was split): `DualAxisChart` rendered twice — **"Cumulative P&L vs trade value"** (left: Cumulative P&L, right: Trade value) and **"Account value & drawdown"** (left: Account value, right: Drawdown). `EquityUnderlyingChart` removed.
- **Named vertical axis titles** (text-up orientation, `writing-mode: vertical-rl` + 180° rotate) on the left and right of each chart, so each axis says what it plots.
- **Lowest / highest account-value cards** in the trade-quality block (min/max of the capital-growth curve). On the live run these read **₹−49,130 (lowest) / ₹1,109,497 (highest)** — surfacing that the account briefly went negative before recovering, a risk the +₹582,939 headline hides.

## [0.32.x] — Backtest results: chart corrected to per-trade buy value + monthly P&L + trade columns (2026-06-13)

530 backend tests pass (4 new/updated pins). Follow-up to 0.31.x acting on the user's review of the first cut. Frontend-only, still all client-side.

- **Chart corrected to the user's definition.** The right-axis line is now the **per-trade net buy value** (entry premium × qty + round-trip charges — capital deployed per trade), not the index spot level. Top pane: **Cumulative P&L (left)** + **Trade buy value (right)**; bottom pane: **Account value (capital growth)** + **drawdown**, clubbed as requested. (`tradeBuyValue`/`tradeSellValue` in `backtestMetrics.js`; chart rebuilt in `EquityUnderlyingChart`.)
- **Monthly P&L calendar** (`MonthlyPnlCalendar`): year × month grid of net P&L (₹ when option execution ran, else points), green/red shaded, with per-year totals — the consistency-at-a-glance view.
- **Trades table** gains three columns (option runs): **Lots (Qty)** e.g. `10 (750)`, **Buy ₹**, **Sell ₹**, where Sell − Buy = the trade's net P&L (charges loaded on the buy, consistent with the chart).
- **"recovered" clarified**: the longest-drawdown stat now reads "recovered to new high" / "not yet recovered" with an explanatory tooltip ("the longest stretch the account stayed below a previous peak before …"). The live run honestly shows 49 days, *not yet recovered* — i.e. it never made a new high after its deepest stretch by the test end.

## [0.31.x] — Backtest results: decision-first Performance overview (2026-06-13)

526 backend tests pass (4 new contract pins). A redesign of the backtest results to match popular options-backtesting platforms (algotest/quantman) on *presentation* while keeping our deeper research rigor. Frontend-only — all of it is derived client-side from data the run already returns; no engine/endpoint change.

- **`PerformanceOverview`** at the top of results (`components/backtest/`): a **rupee-first hero** (Net ₹, Return on capital %, Ending equity from the configured capital, Max DD ₹/%, **Profit ÷ max DD**, annualized Sharpe) when a starting capital is set, else a points hero.
- **Account value & underlying chart** (`EquityUnderlyingChart`, lightweight-charts): the requested algotest-style view — account value (₹, capital-growth curve, e.g. ₹200,000 → ₹782,939) on the right axis with the **underlying (NIFTY) value as context** on the left axis, plus a dedicated **drawdown** pane below. The underlying is context only — explicitly **not** a buy-and-hold benchmark (declined by the user).
- **Trade-quality block** (`lib/backtestMetrics.js`, pure): avg win / avg loss, payoff ratio, expectancy ₹/trade, largest win/loss, max win/loss streak, longest-drawdown duration + recovered flag, trading days, avg trades/day.
- **Honesty guard**: CAGR/Calmar are suppressed under a ~1-year window (annualizing a few months produced absurd 1900% vanity numbers); the span-independent **Profit ÷ max DD** is the headline reward/risk ratio instead (the live run honestly reads 1.12× — barely above its worst drawdown).
- **Declutter**: the deep research cards (data-trust, option pairing, context breakdown, MAE/MFE, Monte Carlo, walk-forward, signal funnel, old multi-pane chart) move into a collapsible **Advanced analytics** section so the decision view stays scannable.

## [0.30.x] — Warehouse review follow-ups: partial-day repair, VIX in sync, planner relabel (2026-06-13)

522 backend tests pass (9 new). Fixes from the Data Warehouse Q&A review. **Investigation correction first:** the "broker-empty" strikes flagged in the review (NIFTY 25000 PE, SENSEX 81000/82000/83000, etc.) were re-verified against Upstox's own expired-contract master — each maps to exactly one authoritative token that returns zero candles, with **no duplicate/alternative** anywhere in the 61,700-contract store. They are genuinely unavailable at Upstox (late-listed strikes Upstox never archived), so the W1 broker-empty ledger was correct; the earlier "wrong-key, re-fetchable" hypothesis was withdrawn (a neighbor-token probe had returned an adjacent strike's data). No contract-key "fix" was applied because there was nothing to fix.

- **F2 — under-captured spot day repair (the real Q4 amber cause).** A trading day captured only partially (PC off mid-session → only the live roller's morning stored, e.g. 2026-06-12 at 255/375) sat at the last-stored-date high-water mark, so incremental catch-up declared "up to date" and never re-pulled the full session. `compute_catch_up_plan` now also detects closed trading days whose stored bar count is materially below the **calendar-expected** session length (`incomplete_spot_days`; Muhurat/short sessions and weekend stray ticks are never flagged), pulls the catch-up window back to repair them (bounded by `SPOT_REPAIR_LOOKBACK_DAYS=21` to avoid churn on genuine broker-short days), and the chain re-fetches the full session + re-bands the widened day. Verified live: 2026-06-12 went 255→375 for all three indices and its option band filled (NIFTY 20 / BANKNIFTY 30 / SENSEX 28 pairs), heatmap now green, overall **verified**.
- **F3 — India VIX folded into sync.** VIX previously refreshed only on startup/connect/run-now. It now also runs on the **daily 18:00 loop** (`daily_autoupdate_loop` gained a `pre_run_fn` side-task = `_topup_vix`) and on **"Sync now"** (`/warehouse/sync` tops up VIX on every real sync and reports it). UI caption notes the auto-refresh.
- **F5 — manual Option Planner relabeled** (`OptionPlannerPanel`): an amber note makes explicit it is moneyness-relative selection with "any candle = covered", **not** the daily ATM-band completeness that Sync/auto-update maintain — use it only for research pulls the band doesn't cover.

## [0.29.x] — Data Warehouse Overhaul: honest status, one-button sync, band-truth heatmap (2026-06-13)

513 backend tests pass. Full implementation of the four approved workstreams from the Data Warehouse page review (commits `51a7fd2`, `d15ec40`, + this one):

- **W1 — the perpetual "warning" is fixed, honestly.** The nightly catch-up's option stage was still the close-sampled moneyness preview (pre-band philosophy); it is now `build_band_fetch_plan` over the FULL rolling window, so automation self-heals wick-edge gaps and stops re-fetching stored candles (observed: 24,330 fetched / 0 added in one boot run). New **broker-empty ledger** (`option_known_empty`): pairs a clean fetch proves the broker has no candles for are recorded once, excluded from missing counts/actions, and reported as `broker_empty_pairs` — verified live: NIFTY/BANKNIFTY/SENSEX **100% band / verified / 0 actions** with 102 pairs ledgered. A **grace rule** protects the latest closed session (Upstox publishes F&O history with a lag — a same-night sync saw Friday's whole band empty and would have mis-ledgered it; those 76 pairs were purged and stay actionable until published). `POST /api/warehouse/sync` = catch-up + band sweep for spot-current instruments.
- **W2 — status-first page.** The hygiene plan persists (`data_hygiene_latest`, `GET /api/data-hygiene/latest`) and renders ON LOAD: per-index band chips + broker-empty footnote + checked-at + action count — no forced 5–15s check. "Update to latest" → **"Sync now"**; stale fixed-scope caption replaced by the live rolling window; collapsible "How this page works"; IST date defaults; VIX baseline served by the backend.
- **W3 — heatmaps tell the truth.** The option heatmap's old metric (`candles / 375×stored contracts`) was self-referential — green days could miss entire wick strikes. Cells are now per-day **band coverage** (`per_day` from `band_completeness`, served from the persisted plan; the heavy `/options/coverage` load is gone from the page). Both heatmaps get 8-weeks/3-months/All range selectors instead of ~270 unbounded columns.
- **W4 — structure.** Option planner + expired-contract backfill demoted into a collapsed **Advanced tools** section (banner: routine maintenance is automatic); destructive clears moved into a **danger zone** requiring typed instrument-name confirmation; runs table gets human source labels + a status filter; `DataWarehouse.jsx` split 1,909 → 526 lines + 8 panel components under `components/warehouse/`; contract tests read `tests/contract_corpus.warehouse_page_text()`.

## [0.28.x] — Quality Hardening, Slice C: server.py split into routers/schemas/runtime (2026-06-13)

503 backend tests pass. The 4,271-line `backend/server.py` monolith is now a 203-line app factory; every route, model, and helper moved **byte-for-byte** (no frontend changes):

- **`app/schemas.py`** — all 24 Pydantic request models. **`app/runtime.py`** — shared singletons (`upstox_stream_manager`, `live_candle_roller`), constants, and the 43 route helpers. **`app/routers/{research,warehouse,journals,deployments,broker}.py`** — 103 routes (22/38/9/16/16); each router file declares its own `api = APIRouter()` so decorators and bodies needed zero edits. `server.py` keeps the app factory, root/health, startup/shutdown + scheduler wiring, and mounts the group routers. Import DAG: server → routers → runtime → app business modules (no cycles, nothing imports server).
- **Zero-behavior-change proof, not eyeballs**: the OpenAPI schema dumped from the running container before vs after the split is **byte-identical** (sorted-JSON compare); the route table is set-identical (107 routes); a first-match probe replayed 111 (URL, method) pairs through both apps' compiled route regexes in original vs new registration order — same winning route every time (no literal-vs-`{param}` shadowing introduced). Full suite + rebuilt container + 18-endpoint curl smoke + browser sweep of all 7 pages (no console errors).
- **Contract tests** updated in the same commit: new `tests/contract_corpus.py` (`backend_api_text()` = server.py + schemas + runtime + routers concatenated); the 17 test files that string-asserted on server.py text now assert on the corpus, and the bootstrap `py_compile` check covers all 9 split files. Tests still never import server.py.
- The quality-hardening spec (Slices A/B/C) is now **fully delivered**, closing out the 2026-06-12 architecture review.

## [0.27.x] — Execution Policy: One Source of Exit Truth + Sim↔Live Parity Tests (2026-06-13)

503 backend tests pass (11 new parity invariants). The last big item from the accepted architecture review.

- **`app/execution_policy.py` (new)** — THE place exit semantics live: `resolve_premium_levels` (pts-over-pct, target above / stop below, configurable floor — sim 0.0, live ₹0.05), `tick_exit_reason` (a live tick is a degenerate bar routed through the backtest's own `intrabar_exit`), `spot_mirror_levels` (byte-for-byte the spot engine's CE/PE formulas), `spot_mirror_exit_reason`.
- **Delegations (behavior-preserving)**: `option_backtest._resolve_option_levels`, `paper_auto.compute_auto_risk_levels` / `compute_spot_exit_levels` / `spot_exit_reason`, and `paper_trading.risk_exit_reason` now all resolve through the shared policy.
- **Real parity bug fixed by the extraction**: both live tick deciders (`risk_exit_reason`, `spot_exit_reason`) checked the TARGET first while the entire sim stack is pessimistic STOP-FIRST — in degenerate configurations (stop ≥ target) live would book the lucky fill the backtest refuses. Live now routes through `intrabar_exit`, so sim and live cannot drift; `tests/test_execution_policy.py` replays identical inputs through both paths (levels, tick-vs-bar decisions, both directions, floors/rounding documented) and pins stop-first forever.
- Kiro quality-hardening **Slice C (server.py split) is now UNLOCKED** — prompt added to `.kiro/specs/quality-hardening/spec.md`.

## [0.26.x] — Quality Hardening, Slice B: Research analytics the data already supports (2026-06-12)

492 backend tests pass (5 new contract pins); frontend builds clean (no new eslint warnings). Frontend-only, client-side math, no backend changes — five separately-committed, separately browser-verified analytics surfaces over data the existing endpoints already return. Each commit rebuilt the frontend container and was confirmed served on `http://localhost:3000`.

- **MAE / MFE distribution card** (`BacktestLab.jsx`, `mae-mfe-card`): two histograms (MFE favorable, MAE adverse) with medians + max and a one-line hint that median MAE is the level below which a tighter stop would have cut winners. Uses the paired option-leg excursions (`option_mfe_pts`/`option_mae_pts`, premium points) when option execution ran, else the spot-leg `mfe_pts`/`mae_pts`.
- **Monte Carlo card** (`BacktestLab.jsx`, `monte-carlo-card`): bootstrap-resamples the run's per-trade P&L (draw N trades with replacement, 1,000 runs, input capped at 1,000 trades) and reports P5/P50/P95 max drawdown, P5/P50/P95 ending P&L, and **P(net<0)**. Bootstrap-with-replacement is deliberate — a plain order shuffle leaves the sum invariant, so ending P&L (and thus P(net<0)) would be degenerate. `option_pnl_value` (net ₹) when paired, else `pnl_pts`.
- **Run comparison view** (`RunComparison.jsx` + `BacktestRunJournal.jsx`, `run-comparison-panel`): select exactly two saved runs → parameters diff (differing keys highlighted), headline metric table, and overlaid equity curves normalized to trade index so different-length runs line up. Fetches both runs in full via the existing `GET /api/backtest/runs/{id}`.
- **Volatility audit panel** (`DataWarehouse.jsx`, `volatility-audit-panel`): read-only panel in Verify & Audit calling the existing `POST /api/volatility/audit` for an instrument + IST date range + spike threshold — total bars, spike-bar count, spike share %, max ratio, and a top-10 spike-bars table. Verified end-to-end against the live endpoint (NIFTY May–Jun 2026: 10,179 bars, 104 spikes, 1.02%). New `api.volatilityAudit`.
- **risk_hints in the Signals Ledger detail row** (`SignalJournal.jsx`, `ledger-risk-hints`): renders the captured `risk_hints` (spot target/stop pts, premium target/stop %, time stop minutes) next to the entry triggers; only non-null hints are shown.
- Contract tests: new `tests/test_quality_hardening_slice_b.py` pins all five surfaces (string-asserts on frontend source + the volatility route in server.py; no server import, no motor).

## [0.25.x] — Fix: hygiene option fetch under-requested the completeness band (2026-06-12)

487 backend tests pass (2 new). Bug found while verifying Slice A in the browser: after running "Fill gaps", the Data Hygiene panel stayed **degraded** (~91–93% band coverage) and re-running did nothing — the fetch jobs reported `status: ok` but added **0 candles**.

- **Root cause (contradicts the 0.23.x "honest residual" claim)**: the band-completeness check demands every strike in `round(day_low)−1 … round(day_high)+1` (the day's intraday extremes + 1 pad), but the hygiene fetch re-derived a SEPARATE per-day ATM ± moneyness (`atm+otm1+itm1`) selection via `_build_option_warehouse_preview`. The two disagree at the edges, so intraday-wick / band-edge strikes were judged "missing" forever yet **never requested**. Verified against the broker: NIFTY 25200 CE on 2025-09-15 (day high 25138.45 → rounds to 25150 → +1 pad demands 25200) had **375 candles available at Upstox** but was never fetched. The ~7–9% residual was NOT broker-unavailability — it was fetchable data the fetch path skipped.
- **Fix**: the hygiene option fetch is now driven by the SAME completeness band it is judged against. New `data_hygiene.build_band_fetch_plan` recomputes `completeness.missing_band_pairs` and resolves each missing `(day, expiry, side, strike)` to its stored contract, building a fetch plan that requests EXACTLY the missing pairs (pure, tested grouping helper `fetch_items_from_missing_pairs`; unresolved strikes are surfaced, not dropped). `_hygiene_submit_option_candles` uses it instead of the moneyness preview; the run doc now records `missing_pairs` + `unresolved_contracts`.
- **Verified end-to-end on the live warehouse**: one hygiene run added NIFTY +68,368 / BANKNIFTY +98,946 / SENSEX +114,726 candles (the old path added 0). Band coverage **92.9% → 99.24% (NIFTY), 91.43% → 98.86% (BANKNIFTY), 91.46% → 99.04% (SENSEX)**. The small remaining residual (22/41/39 pairs) equals the `empty` fetch tasks — strikes the broker genuinely has no data for, now honestly shown as amber "warning" instead of red "degraded".

## [0.24.x] — Quality Hardening, Slice A: Warehouse Truth in the UI + Retention (2026-06-12)

485 backend tests pass (3 new contract pins); frontend builds clean (no new eslint warnings). Frontend-only — surfaces the daily ATM-band completeness truth from 0.23.x and closes the remaining UI review items. All four Slice-A items verified against the live stack (plan/auto-update/stream/token endpoint shapes confirmed field-by-field).

- **DataHygienePanel band-coverage fields** (`frontend/src/components/DataHygienePanel.jsx`): the per-instrument option block now reads the band diff instead of the retired per-expiry heuristic — daily ATM-band **coverage %** with status color, **missing strike-day count**, a compact **missing-by-month** line, and an **expandable missing-sample** list (`date · expiry · strike · side`, capped 50 by the backend). The existing check/fill flow is untouched.
- **Dashboard warehouse-health banner** (`frontend/src/components/WarehouseHealthBanner.jsx`, mounted on `Dashboard.jsx`): one "can I trust today's data?" strip — last auto-update result + time, per-index band coverage, live-stream running/stale (tick freshness within 3m), and the OAuth token countdown. Green only when everything is verified/running, amber otherwise. The band-coverage plan costs ~5s, so it is **lazy behind a Check button** (never run on mount) and cached for the browser session.
- **Auto-update history** (`DataHygienePanel`): a collapsible list of the last ~10 runs from `GET /api/warehouse/auto-update/status` `history[]` (status · trigger · jobs submitted · finished-at · error).
- **Opt-in retention** (`frontend/src/pages/SignalJournal.jsx`): a "auto-purge AUDITED older than N days" input in the cleanup bar, persisted in `localStorage`. Applied client-side on page load via `POST /api/signals/purge` `{older_than_days, states: ["AUDITED"]}` at most once per IST day (timestamp guard). Empty = off (default off); confirm-free because the user opted in by setting N.
- Contract tests pinned in the same commit: band fields + history (`test_option_coverage.py`), the warehouse-health banner (`test_bootstrap_contract.py`), and the retention surface (`test_signal_paper_lifecycle.py`).

## [0.23.x] — Warehouse Truth: Daily ATM-Band Completeness + Rolling 9-Month Scope (2026-06-12)

484 backend tests pass (26 new). Root-cause fix from the architecture/data audit (user-confirmed): the warehouse reported "verified" while backtests hit `MISSING_ENTRY_CANDLE` — hygiene judged option coverage per-day/per-expiry ("any candle that day") while spot sweeps several strikes intraday, so strikes that were ATM for part of a session were never fetched and never flagged. Verified on real data: NIFTY 2026-05-20 (spot 23397→23691) was missing 23550CE entirely while hygiene said verified, 0 actions.

- **`app/completeness.py` (new)** — the ONE definition of option completeness: a day is complete when every strike the day's spot low–high touched (nearest-step rounding identical to the fetch path, ±1 pad) has candles for both legs at the day's resolved expiry. Pure + unit-tested, including the real May-2026 case.
- **Hygiene rewired to the band diff** (`data_hygiene.py`): one candles_1m aggregation now feeds both spot coverage and per-day low/high; one options_1m aggregation yields exact stored (day, expiry, side, strike) pairs; the plan reports `planned_pairs` / `missing_pairs` / band `coverage_pct` / `missing_by_month` + a bounded sample, and emits the option action whenever ANY pair is missing. The submit path was already exact (planner preview at sample=1 → per-date fetch tasks) — it just never fired because the old heuristic said "verified". Plan runtime ~4.8s for 3 indices over 9 months.
- **First honest audit of the real warehouse**: 83.5–84.4% band coverage, 1,701 missing strike-days across NIFTY/BANKNIFTY/SENSEX over the rolling window — backfill submitted via the normal hygiene execute (3 background jobs).
- **Rolling 9-month scope** (user decision): default audit/fetch window is now `today − 9 months` (floored at the 2024-11-27 baseline; older data kept, no longer audited by default). `DEFAULT_MONEYNESS` for hygiene is now `atm+otm1+itm1` so fetches cover the band's ±1 pad.
- **No-fallback strike selection pinned by regression test**: the audit confirmed `select_contract_for_signal` exact-matches the target strike or returns None (no silent far-strike substitution is possible); a test now guards that property forever. (The reported "trade #109 paired 400 pts away" was a journal-reading mix-up — verified: 0 of 124 trades paired beyond ±100 pts.)
- Quick wins from the review: re-rank/WFO option-candle loads log a warning when the 4M-row cap is hit (was a silent truncation risk); optimizer enriched-frame cache cap lowered 64→16 (memory headroom on long indicator-period searches); preset rename now also updates referencing deployments' `source_id` (readiness/quality lookups no longer orphan).
- **Root cause #2, found while verifying the backfill** (`upstox_client.py`): contracts synced while ACTIVE keep `source="current_option_contract"` forever, and endpoint routing keyed off that provenance flag — so after expiry the normal V3 endpoint was still called and Upstox rejected with `UDAPI100011`, silently leaving every once-synced-live weekly (Feb–Jun 2026) unfillable. `_is_expired_instrument_key` now routes by the contract's actual `expiry_date` (< today IST), and `_expired_endpoint_key` synthesizes the `SEGMENT|TOKEN|DD-MM-YYYY` key the expired endpoint requires when only a 2-part key is stored (persisted candles keep the original key). 7 routing tests (motor stubbed — the module transitively imports db).
- **429 backoff** in `_authenticated_get`: three patient retries (2s/5s/10s) before failing — parallel backfill jobs after startup catch-up could burst past the broker's rate budget and turn whole contract-days into recorded failures.
- **Root cause #3 — duplicate contract identity / split candle keys**: the expired-contract backfill stores dated 3-part instrument keys (`NSE_FO|72171|26-05-2026`) while the current-contract sync stores the plain 2-part key for the SAME contract (702 duplicated NIFTY identities). Candles fragmented across both forms, so every exact-key consumer (backtest pairing, preview per-date counts, re-rank/WFO loads) could miss data that existed. Fix: `instruments.canonical_instrument_key` (2-part broker form) is now THE candle key — canonicalized at persist (`persist_option_candles_bulk`), in pairing's candle grouping + lookup (`option_backtest`), in re-rank/WFO candle queries (both forms during transition), in the backtest-run loader and option preflight, and in the preview counters. One-time migration: **6,937 dated keys → canonical, 6.15M docs renamed, 115,333 double-stored minutes deduplicated.** Regression tests: dated-contract↔canonical-candle bridging + split-key merge in `test_option_backtest.py`.
- **Acceptance verified end-to-end**: `Optimized · confluence 10` re-run after the fixes — **124/124 trades paired, 0 missing** (was 121/124 before, and would have been 16/124 with the key split left unfixed — caught by re-running the acceptance test mid-change). Band coverage after backfills: ~91–93% per index; the residual is genuinely unavailable at the broker (band-edge strikes that never traded), now honestly visible instead of hidden behind "verified".

## [0.22.x] — Auto-subscribe ATM±3 option universe in market hours (2026-06-12)

458 backend tests pass (1 new). Follow-up to Slice 5 item 4:

- The market-hours evaluator loop now keeps a baseline ATM±3 option universe subscribed on the read-only Upstox stream automatically (calls `_auto_follow_option_stream(min_radius=3)` each minute while connected). The live option-chain snapshot on `/live` — and paper-trade marks — now always have fresh premiums during market hours with **no manual stream restart and no active deployment required**.
- `_auto_follow_option_stream` gained a `min_radius` floor and is now **idempotent**: it skips the disruptive WS restart when the current subscription already covers the desired keys, and re-centers automatically only when the ATM band drifts out of coverage.

## [0.21.x] — Forward Surfaces Overhaul, Slice 5: Polish (2026-06-12)

457 backend tests pass (4 new); frontend builds clean (no new eslint warnings). Four small, separately-committed items closing out the forward-surfaces spec:

- **P&L calendar heat-grid** on the Paper Trading page (`paper-pnl-calendar`): a GitHub-style per-day realized-₹ grid (weekday rows × week columns, cells colored green/red by realized P&L, intensity by magnitude), computed client-side from the closed trades already fetched for the summary strip; honors the active filter, capped to the most recent 16 weeks, collapsible.
- **Data-realism preflight line** in deploy wizard step 1 (`preflight-summary`): fetches `GET /api/deployments/preflight` for the chosen preset's instrument and shows spot coverage, upcoming option expiries, active-vs-expired contracts, Upstox token state, and structural breaks with verified/warning/degraded dots. Informational; never blocks. Restores the surface dropped in the Slice-2 rebuild.
- **Drift re-pin**: new route `POST /api/deployments/{id}/repin-source` (recompute the plugin's source SHA, update `strategy_source_sha`, clear all `drift_*` fields, append a `repin_history` audit entry, resume only if it was auto-paused for `strategy_source_drift`) backed by pure helper `build_repin_update` (4 unit tests). UI: a "Re-pin & resume" button on the deployment card's pause banner (drift-paused only) + `api.repinDeploymentSource`.
- **ATM±3 option-chain snapshot** on the Deployments page (`option-chain-panel`): scaffolds the nearest-expiry ATM-centered strike band from the existing option-universe route and fills CE/PE LTPs from the read-only WS stream (`/upstox/stream/ticks/latest`); CE LTP | strike | PE LTP per deployed instrument with the ATM row highlighted, spot + expiry header, 30s auto-refresh, collapsible. No new backend route.

## [0.20.x] — Forward Surfaces Overhaul, Slice 4: Paper Trading Journal (2026-06-12)

453 backend tests pass; frontend builds clean (no new eslint warnings).

- **`/paper` rebuilt as the Paper Trading Journal** (`frontend/src/pages/PaperTrading.jsx`), a strategy-named trading journal on the upgraded `GET /api/paper/trades`. Columns: deployment / strategy, contract (`trading_symbol`), CE/PE, lots × lot size, entry time + price, exit time + price, exit reason, holding time, P&L in ₹ and as % of entry premium, status. Entries/exits are option premium (₹), never spot.
- **Day-wise grouping** with per-day subtotal rows (realized + open MTM), and a **summary strip** (today realized, open MTM, open count, win rate, profit factor) above a small cumulative-realized **equity sparkline** — computed client-side over the filtered set (capped at 500 trades).
- **Server-side filter / sort / paginate / CSV**: deployment (preselected from `?deployment=`), instrument, status, IST date range; clickable sort on whitelisted columns (entry time, entry price, P&L, exit time); skip/limit pagination with total; CSV honoring filters; 30s auto-refresh.
- **One-click close flows** replace the old type-a-price requirement: "Close @ market" uses the trade's `last_price` (prompts for a premium only when `last_price` is null), a confirmed "Close all open" closes every open trade at its last mark (skipping unmarked ones), and a small manual-premium field remains as an off-hours fallback.
- **Purge toolkit** (via `POST /api/paper/trades/purge`, all confirmed) for CLOSED trades only — row-select, older-than-N-days, per-deployment. OPEN trades are never deletable.
- Contract test `test_frontend_exposes_live_and_paper_operational_views` pins the rebuilt page's testids (old `paper-trading-journal`/`paper-trade-table`/`mark-paper-trade`/`close-paper-trade`/`risk-badge` preserved).

## [0.19.x] — Save Backtest Setup as Preset + Preset Rename (2026-06-12)

453 backend tests pass; frontend builds clean (no new eslint warnings).

- **Save setup as preset (Backtest Lab):** a new "Save setup as preset" button (`backtest-save-preset`) writes the current setup — strategy + modified params + the full Option Execution / exit policy — as a named preset. The `execution` block (moneyness, DTE, exit_mode, premium target/stop %/pts, lots, costs) is built to match `execution_from_option_config`, so the preset re-applies in the Lab and **prefills the deploy wizard, deploying as-is**. (Previously presets could only be created by the Optimizer's "Apply as preset".) Overwrite is confirmed.
- **Rename preset:** new backend route `POST /api/presets/{name}/rename?new_name=` (preserves config + execution; 404 if missing, 409 on name collision, 400 on empty) + `api.renamePreset`. A rename (pencil) button (`preset-rename-*`) was added to the Optimizer's Saved Presets panel next to deploy/delete.

## [0.18.x] — Forward Surfaces Overhaul, Slice 3: Signals Ledger (2026-06-12)

453 backend tests pass. Frontend builds clean (no new eslint warnings).

- **`/journal` rebuilt as the Signals Ledger** (`frontend/src/pages/SignalJournal.jsx`), the trade-recommendation record built on `GET /api/signals/enriched`. One row per deployment signal joined with its paper trade: IST time, deployment, strategy, instrument, CE/PE, contract (strike+side) + expiry, spot at entry, entry premium, expandable entry-trigger `reasons`, exit time/premium/reason, P&L in ₹ and premium points, score, state, blockers and `paper_trade_error`.
- **Server-side filter / sort / paginate / CSV**: deployment (preselected from `?deployment=` URL param, the command-center deep-link), instrument, state, clean/blocked, IST date range; clickable sort on the whitelisted columns (time, instrument, score, state); skip/limit pagination with total; CSV export honoring the current filters (`format=csv`); 45s auto-refresh.
- **Deletion toolkit** (via `POST /api/signals/purge`, all confirmed): row-checkbox "Delete selected", "Delete older than N days", and per-deployment purge. Paper trades are never touched by this route; OPEN trades are unaffected.
- Contract tests updated in the same commit: `test_signal_paper_lifecycle.py::test_frontend_exposes_live_and_paper_operational_views` now pins the ledger page's testids; `test_option_coverage.py::test_backtest_run_journal_moved_to_backtest_lab` updated for the rebuilt page (still asserts it is not the backtest-run table).

## [0.17.x] — Forward Surfaces Overhaul, Slices 1–2 (2026-06-12)

453 backend tests pass. Slices 3–5 (Signals ledger, Paper journal, polish) are spec'd for the next agent in `.kiro/specs/forward-surfaces-overhaul/`.

- **Independent deployments** (user decision): removed the highest-score-wins concurrency rule — every ACTIVE deployment journals and trades its own signals, enabling honest multi-strategy A/B. Exposure control = per-deployment `max_open_paper_trades`.
- **Approval flow fully retired**: deleted `POST /signals` (manual research), `/signals/{id}/transition`, `/approve`, `/skip`, `/mark-blocked`, `/signals/{id}/paper` and their request models + api.js methods. Modes are now `signal_only` | `paper` (legacy `shadow`/`recommendation` map to signal_only on create; old stored docs render as signal-only). `manual_approval_required` is stamped False on new deployments.
- **Signals ledger API** (`GET /api/signals/enriched`): signal⟷trade join — entry premium, exit premium/reason, P&L ₹ + premium points, trigger `reasons`, blockers, `paper_trade_error` — with server-side filters (deployment/strategy/instrument/state/clean/date-range), whitelisted sort, pagination, CSV export.
- **Paper trades API upgraded**: same filter/sort/pagination/CSV treatment + `deployment_name` on every row; `events` excluded from lists.
- **Deletion toolkit**: `POST /api/signals/purge` and `POST /api/paper/trades/purge` (ids / per-deployment / older-than-X; OPEN trades never deletable), and `POST /api/deployments/{id}/archive?purge=1` (undeploy + purge journals, keeping OPEN trades for the marker/square-off).
- **Deployments overview API** (`GET /api/deployments/overview`): per-deployment today (clean/blocked signals, open trades, open MTM, realized) + lifetime (closed trades, realized ₹, win rate) + account totals in one call.
- **Option stream auto-follow**: on deployment create/resume, the live option subscription re-derives its strike radius from ACTIVE paper deployments' moneyness policies (`radius_for_deployments`, +1 drift headroom, clamp 1–5) and restarts the read-only stream — best-effort, never blocks the deployment.
- **`/live` rebuilt as the Deployments command center**: per-strategy cards (mode chip, status + auto-pause reason, today's signals/open MTM/realized, lifetime ₹ and win rate, links to its signals/trades) with Pause/Resume/Evaluate and **Undeploy** (archive ± purge); header totals (today MTM, open trades, signals today) with 30s auto-refresh; a 3-step deploy wizard (preset + readiness/quality evidence → execution prefilled from the preset's policy → kill switches & ack). Pending Approval panel and the manual research-signal console are gone.
- Contract tests rewritten to pin the new surface and assert retired routes stay gone; +3 universe-radius tests. Verified against the live market session (overview/enriched/CSV endpoints + the new page and wizard in Chrome).

## [0.16.x] — Pipeline Alignment: Preset Execution Policy, Readiness, Option-Aware WFO (2026-06-12)

449 backend tests pass. Implements the accepted alignment recommendations (1, 2, 4, 5); recommendation 3 (retiring the legacy spot evaluation) deferred by user decision.

- **Presets carry their execution policy** (`app/preset_execution.py`): apply-as-preset now stores `config.execution` (moneyness, DTE filter, exit mode, premium levels, lots, costs) derived from the job's `option_config`, plus `source_job_kind`. Backtest Lab re-applies the policy on preset load (option pairing auto-enabled under the same terms); the deployment form prefills option policy + auto-paper premium fallbacks from it (pts/pct mapped, guarded so the 15s refresh never clobbers manual edits). Old presets keep working (no execution block → unchanged behavior).
- **Deployment readiness** (`GET /api/deployments/readiness?source_type=&source_id=`): informational evidence card in the deployment form next to the quality gate — latest completed honest-WFO for the strategy (efficiency, OOS-positive windows, params-match, option-OOS ₹ when present) and latest option-rupee evidence (exact-params re-rank job preferred, else option-paired backtest run). Missing evidence shows as the next step to run, making the canonical pipeline (WFO → option rupee → deploy) visible at the decision point.
- **Deploy deep-link**: each preset row in the Optimizer gets a Deploy button → `/live?preset=NAME` preselects it as the deployment source.
- **Option-aware walk-forward (WFO v2)** (`WfoStartReq.option_aware` + `option_config`; default ON in the UI form): after stitching, the OOS trades are paired ONCE with real option candles (same engine + windowed data loading as the re-rank) and the results panel shows an "Option OOS (₹)" block — net rupee, win rate, charges, pairing %, per-window rupee chips, and rupee consistency. Pairing failures or data gaps degrade to an honest error/low-coverage note; the spot stitch is never affected. Window re-optimization itself stays on spot (per-window option evaluation remains future work).
- **Optimizer DTE filter is a multi-select** (ALL / 0–6 chips, was a single-token dropdown capped at DTE3); legacy saved setups and job clones coerce automatically. The option sub-panel is shared by re-rank and WFO rupee check (top-K hidden for WFO).
- New tests: 4 WFO option-OOS pure helpers (window bucketing, summary shaping) + 5 preset-execution derivation; 449 total.

## [0.15.x] — Backtest Lab / Optimizer Alignment Fixes (2026-06-12)

440 backend tests pass. Course-alignment pass over the research surfaces (user review of 2026-06-12).

- **Multi-select DTE filter** (Backtest Lab): the DTE dropdown is now a chip multi-select (ALL / 0–6), e.g. tick 0+1+2 for the 0–2 DTE buying window. Backend `normalize_dte_filter` accepts a single token or a list everywhere it's used (backtest run, option preflight, optimizer re-rank); old saved runs with `"dte2"`-style tokens still clone correctly.
- **ATM default moneyness** (Backtest Lab UI + `OptionBacktestReq`): was OTM1, which contradicted the warehouse's auto-maintained ATM-only scope, the Optimizer default, and the deployment default.
- **Premium exits now replicable live**: deployments accept `auto_paper_target_pts`/`auto_paper_stop_pts` (₹ of premium) alongside the existing `_pct` fallbacks — points take precedence over percent, the same rule as the backtest's `option_levels` mode. The Live Signals form gets a ₹-points/percent unit toggle; `compute_auto_risk_levels` resolves hint-pct → dep-pts → dep-pct per leg (stop still floors at ₹0.05).
- **Optimizer re-rank premium exits in points**: the option sub-panel gains the same Points/Percent toggle as the Backtest Lab (the backend already accepted `option_target_pts`/`option_stop_pts`; the UI never sent them).
- **"Walk-forward" naming split**: the Backtest Lab toggle/panel is now "Walk-forward split check (same params, IS vs OOS)" with a tooltip pointing to the Optimizer's honest re-optimizing WFO — two different things no longer share one name.
- **Lots input clarity**: the Option Execution "Lots" input is disabled (with a note) while Capital & position sizing is on, since the sizing panel controls the lot count in that case — previously it was silently ignored.
- **Sizing estimate visibility**: premium-at-risk sizing without a premium stop (e.g. spot-mirror exit mode) shows an amber note that per-trade rupee risk uses the Assumed stop % (an estimate, not an exact bound).
- **Live-parity note** in the premium SL/target panel: backtest exit settings do not travel with presets; the deployment fallback fields are the live equivalent.
- **Unit audit (no fixes needed)**: verified pnl pts→₹ via quantity (lots × contract lot_size), slippage points + half-spread per side, sizing ₹ vs ₹ budget, `net_pnl_inr` = cost-adjusted points × lot size, WFO efficiency = pts/day ÷ pts/day, marker routes premium levels to the option tick and spot-mirror levels to the index tick, paper P&L = (price − entry) × quantity. No unit mismatches found.
- 8 new tests (3 multi-DTE, 5 premium-pts fallback).

## [0.14.x] — Auto Paper Trading on Signals + Low-Sample Forward Metrics (2026-06-11)

432 backend tests pass.

- **Auto paper trading** (`backend/app/paper_auto.py`): paper-mode deployments with `risk.auto_paper` (new `DeploymentCreateReq` fields, default ON for new deployments) open a paper trade for every clean CONFIRMED signal automatically — no manual approval — so signal outcomes are auditable. Hook runs in `evaluate_active_deployments` AFTER the concurrency rule.
- **Entry price = real option premium**: live WS tick → `options_1m` candle ≤5 min old → refuse and journal `paper_trade_error` on the signal. Fixes a pre-existing bug where approval-created trades opened at the SPOT index level while marks/square-off use option premium, corrupting P&L. The manual approve route now uses the same resolution and never duplicates a trade that auto_paper already created.
- **Strategy-defined exits**: the evaluator captures each signal's `risk_hints` (target_pct/stop_pct/spot pts/time stop); auto trades compute stop/target from those hints first, deployment-level `auto_paper_target_pct`/`auto_paper_stop_pct` second (LONG-premium semantics, stop floored at ₹0.05).
- **Per-minute live marker** (`mark_open_deployment_trades`): every minute during market hours, OPEN paper trades are marked to the latest option tick and auto-closed on stop/target (existing `mark_trade_to_market` machinery); the linked signal transitions to EXITED. Without this, stop/target levels only ever fired on manual marks. Tickless trades are left untouched (no stale-price closes).
- **Spot-mirror exits** (post-review fix): the builtin strategies define exits as SPOT INDEX POINTS, not premium-% — exactly what the backtest's `spot_exit` mode simulates. Auto trades now carry `spot_exit` levels (direction-aware: CE target above entry spot, PE below) and the marker closes the option at its current premium when the UNDERLYING hits the level (`spot_target_hit`/`spot_stop_hit`). Without this, trades from every current strategy would have had no intraday exit at all.
- **Race hardening** (post-review fixes): an atomic claim on the signal (`claim_signal_for_paper_trade`) guarantees the evaluator hook and the manual approve route can never both open a trade for one signal; the approve route resolves premium and claims BEFORE any state transition (premium unavailable → 409 and the signal stays CONFIRMED/re-approvable instead of dangling ACTIVE); the marker's writes are conditional on `status=OPEN` so a concurrent manual close is never clobbered; the legacy `risk.stop_price`/`target_price` fallback in the approve route was removed (spot-level units vs premium entry → instant bogus stop_hit).
- Kill switches govern auto trades unchanged (paper mode only; `max_open_paper_trades` blocks the signal so no trade opens).
- **Low-sample forward metrics**: Strategy Library now requests `include_ineligible=1` and shows deployments with <10 complete sessions under an amber "low sample" badge (with n/10 sessions + trade count) instead of hiding them — per user decision, since the PC rarely runs full market sessions.
- UI: auto-paper controls in the Live Signals deployment form (paper mode only: toggle + fallback target/stop % of premium).
- 32 new tests (28 unit in `tests/test_paper_auto.py` + 4 evaluator integration).

## [0.13.x] — Honest Walk-Forward Optimization (2026-06-10)

400 backend tests pass. The single optimizer's result is in-sample by definition; this release adds the honest mode.

- **Walk-forward optimization** (`backend/app/wfo.py`, `POST /api/optimize/wfo`): chronological train/test windows in TRADING days present in the data (rolling or anchored, holiday-aware by construction); per-window Optuna TPE re-optimization on the train slice only; each window's best evaluated on its UNSEEN test slice; all OOS trades stitched into one out-of-sample equity curve — the number to believe.
- Analyses: **walk-forward efficiency** (OOS pnl/day ÷ IS pnl/day; ≥0.7 strong, <0.4 likely overfit), **OOS consistency** (share of OOS-positive windows), **param stability** (rel_spread of each chosen param across windows — wandering params are fitted to noise).
- Final deployable params come from the most recent train window and are saved as `best_params` plus a full `best_backtest_run_id`, so Save-as-Preset / View-Best-in-Lab / deployment flows work unchanged.
- Leak-safety: indicators are computed once on the full frame and sliced per window — verified causal (trailing windows only) in `app/indicators.py`, which also gives test windows realistic warmup history like live evaluation.
- Jobs persist in `optimization_jobs` with `kind="wfo"`: cancel at trial boundaries, pause/resume at window granularity, startup orphan-marking covered.
- UI: "Run type" selector (Single | Walk-forward) in the Optimizer page, window config block, WFO results panel (stitched-OOS headline + equity sparkline, color-coded WF efficiency, per-window table, param-stability bars), WFO tag in Job History.
- 22 unit tests (`tests/test_wfo.py`). Live smoke on real NIFTY data correctly exposed an overfit quick-run: WF efficiency −1.06, 0/3 windows OOS-positive.
- WFO v1 evaluates on spot; for option realism run the final preset through option re-rank or an option backtest afterwards.

## [0.12.x] — Optimizer Overhaul + Options-Buying Upgrades (2026-06-09)

378 backend tests pass. Local stack healthy. Backend changes require a container rebuild.

### Auto-Optimizer
- **Two-stage option re-rank** (`evaluation_mode: "spot" | "option_rerank"`, `rerank_top_k`, `option_config`): Stage 1 fast spot search; Stage 2 re-ranks the top-K candidates by REAL paired-option net rupee P&L. Option contracts + candles loaded once and simulated in-memory (`_option_rerank`); `simulate_paired_option_trades` now pre-groups candles by `instrument_key`. The legacy spot-only path is untouched for A/B. Live A/B showed spot-profitable params can be net-rupee LOSERS on options.
- **Pause / Resume / crash-resume**: `POST /api/optimize/jobs/{id}/pause` + `/resume`. Compact trial log + best-so-far flushed to the job doc; resume rehydrates and re-seeds the Optuna study (`_flush_trial_log`, `_rebuild_study`, `resume_optimization`). Startup reconcile now marks orphaned jobs `interrupted` (resumable), not failed. New statuses: `paused`, `interrupted`.
- **Optional guard rails** (single UI toggle, default ON): `min_trades` significance floor (default 10) + optional CE/PE `min_direction_share`. OFF = pure objective maximization (one-sided allowed).
- **Indicator-period search** (`optimize_indicator_periods`): RSI/MACD/ATR/EMA/ADX/CHOP/swing become tunable; enriched frames cached per indicator-period combo (fixes indicators being frozen at defaults).
- **net_pnl_inr** objective (net points × latest contract lot size).
- Trial budget raised to 5000 in the UI; heavy work moved to `asyncio.to_thread` so the API stays responsive; cancel skips heavy analysis for a fast Stop.
- UI: pre-trade profile selector (previously a dead backend↔frontend link), clone-config-to-setup from Job History, preset **delete** button, save-as-preset for paused/interrupted/failed, "no usable result" hint, setup config persisted to `localStorage`, removed the dead Mode selector.
- Spec authored at `.kiro/specs/optimizer-enhancements/` (requirements → design → tasks).

### Backtest engine / data
- Backtest hot loop converted from per-row `df.iloc[i]` to pre-materialized dict records → ~8.8x faster row access (behavior identical; all strategies verified dict-safe).
- `indicators.detect_fvg` vectorized (was a GIL-holding O(n) Python loop that could stall the event loop on full-history runs).
- **Pre-run option preflight** (`POST /api/backtest/option-preflight?ingest_missing=`): would-pair coverage report + optional background ingest of missing option data; "Option Data Preflight" panel in Backtest Lab.
- Option pairing correctness: windowed contract query (`length=None` + expiry window) fixed near-zero pairing; expiry-mode selector; hardened against silent oldest-contract fallback. BANKNIFTY option-data gaps filled; coverage spans 2024-11-27 → present for all three indices.

### Trading logic (shared decision engine — backtest = paper = live)
- `dte.py` DTE filter; `option_costs.py` rupee cost model (brokerage + statutory + %-of-premium spread); `portfolio.py` premium-at-risk sizing + rupee equity; `market_context.py`/`vix.py`/`context_signals.py` regime/time/DTE/VIX tagging + S/R/round-level/divergence signals; `exit_engine.py` shared `intrabar_exit` for spot and option engines; `strategies/builtin/explosive_reversal.py` score-based detector. India VIX ingested as `INDIAVIX` from 2025-12-29.

## [0.11.x] — Per-Deployment Kill Switches + Forward Metrics + Live Option Universe (2026-06-01)

- Per-deployment kill switches (`max_consecutive_losses` → PAUSE, `daily_loss_cutoff_pct` → PAUSE, `max_open_paper_trades` → BLOCK) in `backend/app/deployment_kill_switch.py`, wired into the evaluator (paper deployments only).
- Forward metrics aggregation (`backend/app/forward_metrics.py`): session-gated (≥70% of 10:00-15:00 IST) deployment metrics; Strategy Library shows them after ≥10 complete sessions. Routes `GET /api/deployments/metrics`, `/deployments/{id}/metrics`.
- Live ATM option universe preview/restart for the read-only Upstox stream (`live_option_universe.py`, `GET /api/upstox/stream/options/universe`, `POST /api/upstox/stream/options/restart`).
- Warehouse chart trust UI (explicit OHLC overlay, IST axis, session markers, local chart theme).

## [0.10.x] — Data Warehouse Hardening (2026-05-31)

A focused pass to make the warehouse fast, trustworthy, self-maintaining, and inspectable. 272 backend tests pass.

### Performance
- New `backend/app/option_coverage_cache.py` + `option_coverage_cache` collection. `/api/options/coverage` served from a precomputed per-underlying summary (~8s → ~200ms) with a single-flight lock to prevent a startup stampede. Cache warmed on boot, refreshed after option-fetch jobs and after clearing option data.
- Data Warehouse page renders on the fast calls and loads the option heatmap independently.
- `compute_hygiene_plan` optimized from a 120s+ timeout to ~6s by replacing the `options_1m`→`option_contracts` `$lookup` join with a group on the embedded `underlying`/`expiry_date` fields, and aggregating spot coverage server-side.

### Correctness
- `warehouse.audit_integrity` is now holiday-aware (uses `nse_calendar.trading_days_in_range`); previously NSE holidays were counted as missing days. `summary.calendar_assumption == "nse_trading_calendar"`.

### Features
- **Data Hygiene UI** (`DataHygienePanel`): Check warehouse (plan) + Fill gaps (dependency-ordered execute), routed through the global job tracker. Data Warehouse page regrouped into Connection / Data Hygiene / Index Data / Option Data / Verify & Audit / Diagnostics sections.
- **Automatic warehouse catch-up** (`backend/app/warehouse_autoupdate.py`): runs on startup, on Upstox OAuth-connect, and daily at 18:00 IST; gated on Upstox connected; status + toggle UI; routes `GET/POST /api/warehouse/auto-update/{status,toggle,run}`.
- **Point-in-time lookup** (`backend/app/warehouse_lookup.py`, `GET /api/warehouse/lookup`): spot + derived ATM + nearest expiry + ATM CE/PE candles for a date/time, warehouse-only.
- **Candlestick chart** (`backend/app/warehouse_ohlc.py`, `GET /api/warehouse/ohlc/{instrument}`): server-side resample to 1m/5m/15m/1h/1d + intraday gap detection. `WarehouseChart` with OHLC crosshair legend, date/time locator (validate + snap + mark), gap banner.
- **NSE holiday-calendar modal** (`HolidayCalendarDialog`, `GET /api/calendar/holidays`).
- **Global background-job tracker** (`frontend/src/lib/jobs.jsx` `JobsProvider`): ingest/fetch/hygiene progress survives navigation (run IDs persisted to `localStorage`); active-jobs indicator in the top bar.
- **OAuth token-expiry countdown** in the global top bar (color-escalating) and the Upstox panel.

### UI cleanup
- Removed the "Made with Emergent" badge, `emergent-main.js` loader, and PostHog session-recording telemetry from `index.html`.
- Removed the obsolete yfinance ingest panel (kept read-only coverage cards).
- Backtest Run Journal moved into the Backtest Lab; Signal Journal repurposed as the deployment signal audit trail.
- Removed the redundant Raw Option Universe Audit panel (clear-options action relocated to Data Trust Audit; `/api/options/audit` route kept for programmatic use).

## [0.9.x] — Phase 4b Slices (Forward Testing Stack)

### Slice 9 — Deployment quality warnings + acknowledgment checkbox
- New module `backend/app/deployment_quality.py` with 5 checks: missing walk-forward, walk-forward IS/OOS divergence (OOS < IS × 0.7 OR explicit divergence flag), low trade count (< 30), weak Sharpe (< 0.5), large drawdown ratio (|max_dd|/total_pnl > 0.15)
- New route `GET /api/deployments/quality?source_type=...&source_id=...`
- `DeploymentCreateReq.acknowledged_warnings` required when warnings present (HTTP 400 `acknowledgment_required` otherwise)
- Quality snapshot stored on deployment as `quality_at_creation` plus `acknowledged_warnings` flag for audit
- Frontend: `QualityBadge` with severity-colored warning list and inline ack checkbox; Create button disabled until ack ticked when needed
- 15 new tests (223 total)

### Slice 8 — Strategy source SHA pinning + drift detection
- New module `backend/app/strategy_source_hash.py` — SHA-256 of plugin .py file, truncated to 16 hex
- Pin `strategy_source_sha` on deployment creation; evaluator compares pinned vs current on every tick
- On mismatch, auto-pause with `drift_reason="strategy_source_drift"` and full audit (pinned/current/timestamp)
- Pre-slice-8 deployments without a pinned SHA continue to operate (legacy compat)
- 14 new tests

### Slice 11 — Idempotency hardening (out-of-order)
- Unique partial index `signals_deployment_bar_unique` over `(deployment_id, candle_ts)` with `partialFilterExpression {deployment_id: {$exists: true, $type: "string"}}` so manual research signals are unaffected
- Evaluator catches Mongo duplicate-key (E11000) errors as `outcome="skipped"`, `reason="already_journaled"` and advances `last_evaluated_ts`
- Index added to `ensure_indexes()` and created live on running DB

### Slice 7 — Slippage model + post-hoc volatility detector
- New module `backend/app/slippage.py` with `SlippageConfig` (ATM 0.5pt, OTM1/ITM1 1pt, OTM2+/ITM2+ 2pt, expiry-day 30-min 2x)
- Wired into `simulate_paired_option_trades`; per-trade audit fields `raw_*`, `entry_slippage_pts`, `slippage_bucket`, `expiry_tail_applied`
- Override per backtest via `OptionBacktestReq.slippage_config`
- New module `backend/app/volatility.py` with `VolatilityConfig` (spike_threshold=2.5, realized_window=5, baseline=11250 bars). `annotate_volatility()` adds 4 columns
- New route `POST /api/volatility/audit`
- 30 new tests

### Slice 6.5 — Live tick → 1m OHLC roller
- New module `backend/app/live_candle_roller.py` subscribes to `UpstoxMarketStreamManager` broadcast and aggregates per-(instrument, minute) OHLC buckets
- Flushes on minute rollover via `persist_index_candles_bulk` to `candles_1m`
- Stale-bucket flush on 5s timeouts
- Subscribe-before-task-start to avoid producer/consumer race
- New routes `GET /api/live-candles/status`, `POST /api/live-candles/start`, `POST /api/live-candles/stop`
- Auto-starts on backend boot after WS auto-start; auto-flushes on shutdown
- 8 new tests
- Closes a real gap discovered 2026-05-29: Upstox historical endpoint returns empty for the same trading day

### Slice 6 — Data Hygiene workflow + NSE holiday calendar
- New module `backend/app/data_hygiene.py` computes diff vs desired warehouse (default 2024-11-27 → today, NIFTY+BANKNIFTY+SENSEX, ATM CE+PE, sample=1m)
- Returns prioritized actions per instrument (spot, contracts, option_candles) with ETA hints
- New module `backend/app/nse_calendar.py` with hand-curated NSE holidays for 2024–2026 plus `SPECIAL_SATURDAY_SESSIONS` (2025-02-01, 2026-02-01) and `SHIFTED_EXPIRY_DAYS` (e.g., 2026-01-14 SENSEX shift)
- New routes `POST /api/data-hygiene/{plan,execute}`, `GET /api/data-hygiene/status`
- Wired into hygiene plan so spot coverage no longer false-flags holidays
- 17 new tests

### Slice 5 — Pre-flight data realism panel + active-expiry contract picker fix
- New module `backend/app/deployment_preflight.py` checks spot coverage last 30 days, upcoming option expiries, active vs expired contracts, Upstox token state
- Per-instrument structural break notes (NIFTY weekly day rotation, BANKNIFTY weekly discontinued Nov 2024, SENSEX BSE Friday)
- New route `GET /api/deployments/preflight?instrument=...`
- Tightened `_resolve_option_contract` to filter `expiry_date >= today` with new blocker `option_contract_no_active_expiry`
- Frontend: `PreflightBadge` collapsible above Create button
- 8 new tests

### Slice 4 — Paper trade auto-creation on signal approval
- Approve route auto-creates a paper trade when signal carries `deployment_id` AND `deployment.mode == "paper"`
- Trade uses `lot_size` from option contract (Upstox-supplied), `lots` from `deployment.risk.default_lots` (default 1)
- Stamps `deployment_id` and `source="paper_auto_on_approval"`
- Failure to create trade does NOT roll back approval — records `paper_trade_error`
- Frontend: mode badge on pending signal card, "Approve + Paper" button label when applicable
- New form fields: DTE filter input, default lots, allow-overnight checkbox

### Slice 3 — Auto-square-off at 15:00 IST + expiry-day cutoff + dte_filter
- New module `backend/app/paper_squareoff.py` background loop
- Closes all OPEN paper trades once per market day at 15:00 IST. Skips trades whose deployment has `risk.allow_overnight=true`
- Exit price priority: WS tick → last_price → entry_price (zero-PnL fallback)
- Idempotent
- Expiry-day cutoff: blocks new signals on the deployment instrument's expiry day at 15:00 IST (looked up from `option_contracts.expiry_date`, never weekday-hardcoded)
- New deployment fields: `option_policy.dte_filter` (default `[0,1,2,3,4,5,6]`), `risk.allow_overnight` (default false)
- Audit trail extended with `bar_ts`, `decision_ts`, `next_expiry_iso`
- 14 new tests

### Slice 2 — Approval UI (Approve / Skip / Mark Blocked)
- New routes `POST /api/signals/{id}/approve` (CONFIRMED → TRIGGERED → ACTIVE with audit), `/skip` (CONFIRMED → SKIPPED → AUDITED), `/mark-blocked` (any non-AUDITED → AUDITED + blockers)
- Frontend: `PendingApprovalPanel` above existing console showing only CONFIRMED deployment-generated signals with three buttons + optional note input
- Auto-refresh signals list every 15s
- Evaluate-now button on each ACTIVE deployment card
- 6 new tests

### Slice 1 — 1m_close deployment evaluator
- New module `backend/app/deployment_evaluator.py`
- Pulls last N candles, runs strategy.evaluate() on closed bar, applies pretrade filter, picks ATM/OTM1/ITM1 contract step-aware from option_contracts
- Journals clean (CONFIRMED) or blocked (AUDITED with blockers) signals
- Time-of-day windows: blocks 09:15–09:25 and 14:50–15:30 IST
- `option_no_data` flag when contract has no candle in last 5 min
- Idempotency via `last_evaluated_ts`
- Concurrency rule: keep highest-score per `(instrument, candle_ts)`
- Background scheduler in `server.py` wakes 10s after each minute boundary during NSE market hours
- New routes `POST /api/deployments/{id}/evaluate-on-close`, `POST /api/deployments/evaluate-active`
- 13 new tests

## [0.8.0] — Phase 4 Foundation
- Upstox OAuth + encrypted token storage
- Upstox V3 read-only WebSocket market-data stream with sanitized tick persistence
- Upstox 1m index historical ingest with automatic chunk guidance and background jobs
- Option contract sync, expired contract backfill, option candle fetch with OI preservation
- Option Data Planner with preview-first workflow, ATM-only default, indexed lookup
- Option Coverage Heatmap and Raw Option Universe Audit
- Persistent market header (NIFTY 50, SENSEX, BANKNIFTY, GOLD FUT, BTCUSD, USDINR, GIFT NIFTY, MIDCPNIFTY) with WS-first fallback
- Theme: System / Black / White via CSS variables
- Offline signal lifecycle (`WATCHING → FORMING → CONFIRMED → TRIGGERED → ACTIVE → EXITED → AUDITED`)
- Manual paper trading journal with stop/target auto-close
- Strategy Deployment management foundation (CRUD only — evaluator added in Slice 1)

## [0.7.1] — Local Bootstrap Repair + Status Reconciliation
- Fixed backend syntax issue blocking local startup
- Added missing backend/frontend env examples and frontend `yarn.lock`
- Removed unavailable Emergent-only backend dependency and added runtime imports required locally
- Verified Docker Desktop + Compose stack on Windows (`mongo`, `backend`, `frontend` healthy)
- Removed obsolete Compose `version` key
- Updated dashboard/sidebar phase status to reflect Phase 4a scaffold and verified local deployment
- Rewrote handoff/setup notes for local PC development instead of hosted Emergent-only operation

## [0.7.0] — Phase 7: Local Deployment Package
- Added `docker-compose.yml` with mongo/backend/frontend services + persistent volume
- Added `backend/Dockerfile`, `frontend/Dockerfile` (multi-stage build → nginx)
- Added `frontend/nginx.conf` with gzip + SPA fallback + static caching
- Added `start.sh` (Mac/Linux) + `start.bat` (Windows) launchers
- Added `.env.example` templates for backend + frontend
- Added `docs/LOCAL_SETUP.md` step-by-step guide (Docker + Native)
- Added comprehensive documentation: `README.md`, `docs/ARCHITECTURE.md`, `docs/HANDOFF.md`, `docs/STRATEGY_PLUGINS.md`, `docs/API_REFERENCE.md`

## [0.6.5] — Phase 3.5: User-feedback Fixes
- Fixed: progress bar not filling during optimizer run (added `bg-info` Tailwind utility)
- Added: optimizer auto-saves best params as a full `backtest_run` (with trades + equity + walk-forward) linked via `optimization_job_id`
- Added: "View Best in Lab" button → navigates to `/backtest?run=<id>`
- Added: 3 export buttons on Optimizer (Config JSON, Result JSON, Alts CSV)
- Added: "Saved Presets" panel in Optimizer left sidebar
- Added: "Load preset (optimized params)" dropdown in Backtest Lab
- Added: URL deep-link `/backtest?preset=<name>` auto-applies preset
- Added: Stop button on running optimization (`POST /api/optimize/jobs/{id}/cancel`)
- Added: graceful cancellation — worker checks `cancelled` flag every 5 trials
- Added: CANCELLED status badge

## [0.6.0] — Phase 3: Auto-Optimizer
- New `/api/optimize/*` routes (start, list, get, delete, apply-as-preset)
- Optuna TPE (Bayesian), Grid Search (sampled), CMA-ES (Genetic) samplers
- 6 objectives: risk_adjusted (default), sharpe, profit_factor, total_pnl_pts, win_rate, neg_max_dd
- Walk-forward integrated; pre-compute indicators ONCE per job for 100× speedup
- Robustness scoring (±10/20% perturbation, % staying within 85% of best)
- Parameter importance + 2D heatmap of top-2 important params
- Top-N alternatives ranking
- Optimizer page with progress polling, best-so-far card, status badges, full result cards, job history

## [0.5.0] — Phase 2.5: BacktestLab Polish
- NumberSliderInput: combined slider + typeable number box
- Date window picker on backtest config
- Save with name + reload via "Load past run" dropdown
- Export Config JSON / Full Result JSON / Trades CSV
- Signal Journal: filter, bulk-select, bulk-delete, click-row-to-load via `/backtest?run=<id>` deep-link

## [0.4.0] — Phase 2: V1 Full Lab
- 6 built-in strategies: Confluence Scalper, VWAP Pullback Scalp, ORB, SMC Liquidity Sweep+FVG, Fibonacci Pullback, VWAP Mean Reversion
- Custom strategy plugin auto-discovery (drop `.py` file → restart)
- Data Warehouse v2 with per-day SHA-256 integrity hashes + coverage heatmap UI
- Multi-pane TradingView Lightweight Charts v5 (price + equity + drawdown synced)
- Pre-Trade Checklist: 3 profiles, 10+ configurable filters, anti-over-filter safeguard
- Statistical significance badge (Wilson 95% CI)
- Regime detector (ADX + Choppiness + ATR expansion)
- Signal funnel telemetry per backtest

## [0.1.0] — Phase 1: POC
- Single-file E2E proof
- yfinance ingestion → MongoDB persistence
- Vectorized indicators (EMA, RSI, MACD, ATR, VWAP, ADX, Choppiness)
- Confluence Scalper port
- Vectorized backtest with realistic Indian intraday cost model
- Walk-forward IS vs OOS validation
- Equity curve + drawdown series
- Statistical significance evaluation


## 2026-10-25 — Durable execution receipt storage (rebuilt and verified)

Approved additive `execution_receipt_events` persistence retains future approval decisions, submitted instructions and observed broker-book fills without rewriting trade-journal P&L. Strict identity checks, bounded deferred writes, duplicate suppression and explicit missing/conflicting evidence feed a separate persisted-evidence view. No extra broker polling or changed safety controls. Both images are rebuilt; running source parity, the unique collection index, receipt API and the user's Edge tab are verified. Mongo stayed running and no live test was performed. See `docs/PROPOSAL_IMPLEMENTATION_2026-10-24.md` for checks and capture limits.
