# Adaptive Reversal Zones (chart indicator)

Research-only frontend overlay. Add it from **Charts → Indicators → Adaptive Reversal Zones → Add indicator** on an intraday NIFTY or SENSEX chart. It is disabled by default; existing chart layout storage saves the optional indicator instance. The range period defaults to 20 and the projection multiplier to 1.382. These are research defaults, not tested optimal parameters.

## Price families and visual interpretation

- Traditional daily central pivot, S1–S3 and R1–R3 from the preceding archived daily HLC.
- Fibonacci 0.618 and 1.618 extensions from that pivot; treated as the same evidence family as Traditional pivots.
- Daily EMA34 and EMA36, calculated using only prior daily observations and a conventional SMA seed.
- Running-session high/low ± multiplier × median range of preceding daily observations; dynamic projections use completed, contiguous session bars only.
- Nearby 50-point NIFTY / 100-point SENSEX round numbers corroborate other candidate levels.
- Cluster adjacent levels within a volatility-adjusted tolerance: 0.1 × median range; maximum cluster span 0.2 × median range. Grades A (3+ distinct families), B (2) and C (1) represent confluence, never win rates. The nearest three zones per side plus the nearest extra grade A per side and any at-price zone are displayed. Green=potential support, red=potential resistance, amber=at-level watch.
- ○ = touched zone (watch); ▲/▼ = later chart-candle reclaim plus prior candle structure break; × = close through invalidation edge. The first touch freezes its zone; the next completed candles cannot move that zone retrospectively. Cues are research annotations, not entries, and do not modify any trading or order overlay.

The current session's zones are drawn from the first visible session bar for static levels and from the latest completed chart bar for a dynamic snapshot. The details bar shows the cutoff, price bounds, source labels and latest cue. Current projected zones should not be interpreted as historical lines visible before their computation. Replay uses the visible cursor and only preceding-session daily data. It is archive-based reconstruction, not evidence that all data was received at the historical time.

## Next-session preview

On live charts the session close triggers a preview even without another tick. The summary gives the next trading date and the day used to calculate it. For example, after 24 December 2026 the holiday and weekend move the preview to 28 December. The calendar includes exceptional weekend sessions. Missing calendar coverage suppresses the preview.

The latest input is the completed index session assembled from contiguous one-minute candles (375 in a regular session, through 15:29 IST). The chart requests this tape even on higher timeframes. A missing candle clears the stale levels and shows a waiting message with bounded retries. After a later repair, reopen the indicator to retry. All earlier daily observations come from the archive.

The preview draws the static graded levels at the last real candle. It carries no prior touches, reclaims, invalidations or intraday range projections. The first new session candle restores intraday mode. Projections and cues need completed bars. Historical views and replay stay on the selected session.

## Data limitations

### ASTRA integration checks · 23 December 2026

The study uses the chart's daily history reader. The date comes from visible candles at the replay clock. A loading, picking or mismatched cursor suspends the study. Dated chart hours apply when available. The regular index cutoff follows `backend/app/session_spec.py` at 15:15 IST from 3 August through 6 December 2026 and 15:30 otherwise. Receipt-level provenance remains unavailable to this chart calculation.

The first missing completed candle ends the usable prefix, including a gap at the end of the series. Previously observed cue markers remain on their own candles. New projections and cues wait for contiguous history. The summary reports the last covered date and time, and distinguishes the cue's decision time from its candle. Archive reconstruction can change after a data repair. These annotations never promote or suppress an ASTRA signal, and leave the S5 and ASTRA receipt IDs untouched.

The chart history endpoint is read only and the additional prior daily request occurs only when the indicator is enabled for a supported instrument/date. The last preceding **archived** daily candle is used: its closing print may differ from the official closing index. Do not substitute a later close. Missing prior range warm-up suppresses the indicator; a missing opening or interior chart bar suppresses dynamic projections and cues. The chart's ordinary feed freshness and indicator as-of clock remain separately visible. This initial version does not use VIX or breadth/option OI and does not emit any trade, journal or broker command.

## Validation

- Node regression: traditional S3 = 25,248.25 and Fibonacci 1.618 extension = 25,249.4606 from the reported Dec 21 OHLC. Replay prefix, incomplete session and exact instrument tests; grade counts distinct families, not the number of formulas.
- React regression: selector and persistence, disabled network requests, prior-day-scoped daily read, summary, primitive cleanup, existing ChartCanvas behavior.
- Optimized production frontend build compiled successfully.
- Independent local synthetic browser fixture, not live app: selected Adaptive Reversal Zones from Indicators and observed red/green graded bands and cue symbols. The summary showed an A support band 25,241.72–25,256.53 with S3, range −1.382, Fibonacci −1.618 and round 25,250. Browser fixture and temporary server were closed after verification.
- Historical tests of the earlier naked S3/range touch rules showed weak success rates. No profitability, live acceptance or prospective high-probability reversal claim.

The merged frontend keeps the indicator optional. Check the current application version before any future rollout. The separate local main contains additional unpublished chart features.
