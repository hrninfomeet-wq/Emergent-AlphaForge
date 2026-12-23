# Phase T · ASTRA on charts

**Observation only.** The approved Phase T build retains the [O2 SENSEX check](phase-o1.md), daily preparation and the dated inputs. O2 runs separately against the installed app. Keep its schedule and files intact. The cards have no order action and require no credentials to inspect stored evidence.

## Using the chart

1. In Charts, open NIFTY, SENSEX or the corresponding dated option at **1m** or **5m**. The frontend build argument `REACT_APP_ASTRA_LIVE_DEFAULT=1` opens eligible live tiles with **ASTRA Live** on. It defaults to zero in other builds. You can turn it off on the tile. The default never activates a historical cursor or **ASTRA Replay**. If a tab predates deployment, reload it.
2. Hover the BUY CE or BUY PE marker or the compact latest signal beside the layer name. Leave the marker to dismiss the preview. The candles keep their positions. A chart without a matching signal has no BUY chip.
3. Click or tap to pin a card. Keyboard users can focus the chip and press Enter. Select **Why?** for the evidence, regime where available and original ID. Use the linked chart or journal for deeper inspection. Click outside the card, press Escape or use the close button to dismiss it. Where points overlap, click the marker and choose a signal. The receipt selector also reaches earlier signals.
4. Read the source, strategy, strike, expiry, direction and IST decision time together. The card separates spot points from option rupees. An index chart anchors markers to spot. Only an exact option match by instrument, date, strike and side gets temporary price lines. A missing decision candle leaves the marker unplotted. S5 shares its original identifier across the current-expiry study and ASTRA.
5. Blue marks the entry reference or simulated entry, red the initial stop, green the targets and amber the current trail when available. Setups, armed observations, invalidations and direction conflicts have no entry plan. The live chart link opens the original decision, so later observations stay out of that historical view.

## Reading the levels

The [price plan](../../backend/app/option_engine/chart_levels.py) uses the confirmed observation and the [simulator's price rules](../../backend/app/option_engine/simulation.py). S3 and S4 use the recorded best ask. The other strategies use the recorded closed option candle. A reference does not establish an entry fill. R below is entry reference minus the initial stop in premium points. Portions describe the strategy rule, without assuming that the position size would permit a partial.

| Strategy | Premium objective | Protection or other exit |
| --- | --- | --- |
| S1 | 1.2R above entry for 50% | After a partial, protect entry plus two ticks. The structural trail also needs EMA and VWAP. |
| S2 | 1.5R above entry for 50% | After a partial, protect entry. A higher swing-based trail needs a confirmed low. |
| S3 | 2× entry for 40% | Protect entry after a partial. Above 2.5× entry, trail at 80% of peak bid. |
| S4 | 3× and 6× entry for 33% each | Trail at 75% of peak bid after the second partial. |
| S5 | Trailing exit | Move to entry at 1.4× and trail at 80% of peak bid from 1.8×. |
| S6 | Structural exit | Futures VWAP and spot range. A recorded spot objective is displayed in index points only. |

The recorded stop takes precedence. S5 derives its initial stop using the same simulator floor. For new shared observations the observer retains only the dated contract fields needed for precision, separately checksummed against the original step. Older receipts can use an exact master known by the decision time. With no verified tick the card labels derived levels **Indicative**. No later price, nearby candle or different expiry repairs missing evidence.

## Optional bid sampling

The card, price references and saved replay work without the sampler. Enable prospective tracking using `ALPHAFORGE_ASTRA_CHART_WATCH=1` with `ALPHAFORGE_ASTRA_OBSERVER=1` and `ALPHAFORGE_ASTRA_LIVE_VIEW=1`. Tracking defaults off independently of the display switch. In the approved local release enable both and leave P1 shadow comparisons off. Hiding a tile does not disable server observations.

- [The sampler](../../backend/app/option_engine/chart_watch.py) registers exact contracts after a committed observation. The next observation uses a sealed expiry book first. A brief in-process listener also covers quotes received for temporary viewers outside the persistent tick archive. It shares the existing stream, takes no upstream lease, and is cancelled at the observer wake time if unfinished. Only accepted bid evidence is saved after the original observation commits.
- A dropped queue, socket change, invalid book or silent watched token leaves a gap. The archive may supply an unwatched token. A later revision of a watched quote cannot replace the missing sample. No new broker request, scheduled service, order or paper position is created.
- Each index and source watches at most 32 distinct contracts per session, starting after registration. The sampler has a one-second budget per call. The local query rejects more than 512 rows. Each minute uses the bid available at the minute boundary plus ten seconds. Only a fresh book at the cutoff can move a level. Wrong or missing contracts, stale or crossed books and missing minutes cannot establish touches.
- Compact `astra-chart-watch-v1` records in the existing observation collection bind each sample to the committed step. A conditional update prevents duplicate advances. The reader checks the stored chain up to the requested time and keeps strict and local observations separate. Hovering never writes to the journal.
- **Target touched**, **Stop touched** and **Trail raised** describe sampled bids. They cannot establish an intraminute path, fill, partial sale, complete structural trail or P&L. A touched threshold can display conditional protection. The first observed stop ends tracking for that signal. Check the last update and gap count before interpreting a level.
- **ASTRA Replay** shows simulated entries, partials, trails and exits from [the saved lifecycle](phase-ps.md) through its cursor. It never fills an unfilled signal with the observed premium. A shared candle can have one marker with multiple underlying receipts.

## Validation and rollback

On 23 December 2026, implementation `ef08ad6` was checked in a separate worktree using a disposable database, mocked sources and an isolated production client build.

| Check | Observed result |
| --- | --- |
| Full backend regression | 8,494 passed, four expected IV precision failures in `test_greeks.py`, 32 warnings |
| Final focused backend run, including the two additional end-to-end identity checks | 1,121 passed, seven warnings. This overlaps the full suite. |
| React and Node | 504 tests across 52 React suites and 64 Node tests passed. Production compilation passed with dependency maintenance notices. |
| Chrome with synthetic data | NIFTY CE and SENSEX PE on both index and option charts plus a 410 px wide option view. The card opened and dismissed without moving the plot. Pin, evidence and Escape worked. No write requests. |
| Evidence boundaries | [Price and contract tests](../../tests/test_astra_chart_levels.py) and [sampling tests](../../tests/test_astra_chart_watch.py) covered both indices, all six rule sets, duplicate observations, interrupted or invalid books, replay cutoffs, modified evidence and identity after daily master removal. |

These offline checks do not establish live coverage or trading performance. During O2, compare a real marker's exact ID, decision time and date to its journal entry. Check bid observations on the current chart and confirm the original journal link excludes later changes. A session with no qualifying signals leaves that check open. Release verification is recorded outside the repo under `%LOCALAPPDATA%/AlphaForge/releases/20261223-astra-t/`.

Hide the chart layer to remove previews and guides. Disable the optional sampling flag in a subsequent build to stop future sampling. Preserve the original observations and existing evidence. Rolling back to the prior build requires no database migration.
