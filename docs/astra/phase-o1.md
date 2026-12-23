# ASTRA O1 · Observation quality and preparation

The code checkpoint is `e20b0dc`, based on the installed Phase N revision `1499bed`. The changes use the existing observer, daily preparation task, feed viewer, session cache and read-only journal. They introduce no strategy threshold, execution path, separate recorder, new worker or database migration.

## Reading the journal

Open **Signal Journal → ASTRA Replay → Open live journal**. Expand the index coverage panel, then **Session diagnostics**. A cleared preparation cache can leave **No saved check** after the close. The last saved OI and delta counts carry their own timestamp and a historical label. They cannot establish current readiness.

The existing `GET /api/option-engine/lab/signals` endpoint accepts a symbol, session and optional `as_of_ms`. The additional `diagnostics` object is a read-time summary. [Projection](../../backend/app/option_engine/live_view.py) and [classification](../../backend/app/option_engine/diagnostics.py) use the same cut as the chart.

- Each row groups one strategy, source and study variant. Strict and locally timed observations may overlap. Never add them as independent opportunities.
- Checks count new recorded decisions, including window restrictions. Repeated five-minute waits are excluded. Signals count distinct raw IDs before any shared consensus. A single S5 check can generate two IDs. The dedicated S5 receipt wins over its shared copy, including when the shared observer started later.
- **Data gaps** identify evidence failures. **No setup** means the recorded strategy rule did not confirm, including an S5 minute with no crossing. **Restricted** includes time, expiry and vetoes. **Other** includes setup transitions, warmups and unclassified reasons. The API provides reason counts. The most prominent reason prioritizes data issues and demotes routine waiting and closed windows.
- Missing minutes measure holes between the first and last shared observations in each source. They cannot attest the time before startup, after shutdown, S5 completeness or ticks inside a minute. Remaining gaps are never reconstructed from later data.
- A read checks shared receipt checksums and replays the visible S5 prefix. Full shared replay additionally requires the stored evidence blocks. The diagnostic summary does not write back to either journal.

## Saved session review · 23 December 2026 IST

The four shared journals replayed from their evidence blocks. Each had 258 consecutive minute receipts from 10:42 through 14:59. The independent current-expiry S5 records also replayed. NIFTY's dated series was 29 December and SENSEX's was 24 December. Neither was a same-day expiry on this recording date.

| Strategy | NIFTY | SENSEX | Interpretation |
| --- | --- | --- | --- |
| S1 | 48 missing or unproven master checks | 48 unproven | No valid pre-open contract evidence |
| S2 | 45 missing or unproven | 45 unproven | No inference about the reclaim rule |
| S3 | 60 in-window expiry restrictions | 60 in-window expiry restrictions | Requires expiry day |
| S4 | 50 in-window expiry restrictions | 50 in-window expiry restrictions | Requires expiry day |
| S5 | 279 checks, 100 data gaps, 177 waiting, one opening, one close, zero signals | 278 checks, 95 data gaps, 180 waiting, one opening, one close, one signal | Uses its own earlier clock |
| S6 | 42 missing or unproven | 42 unproven | No inference about divergence |

The directional and expiry counts above omit closed windows. The local S1, S2 and S4 rows repeated the corresponding strict gates. Missing pre-open proof does not identify a specific provider failure. The temporary catalogue was no longer available for inspection.

- S5 received all 15 requested NIFTY opening bars and all 18 requested SENSEX bars. This does not demonstrate 20 of 20 for either index. Keep the complete dated shortlist requirement.
- Of the S5 data gaps, 69 NIFTY and 59 SENSEX decisions arrived too late. The last late decisions in both records occurred just before 10:42:10. See the [earlier timer investigation](phase-k.md). Additional gaps were unavailable spot evidence (29 and 33) and missing intervals (two and three). Historical skips remain unchanged.
- The SENSEX 82,400 PE observation at 10:27:10.053, expiring 24 December, preceded the shared observer. Its durable ID is `s5-current-close-v2:SENSEX:2026-12-23:627:PE:signal`. The check one millisecond earlier must exclude it. From its receipt onward it must appear once.
- At the last retained field cut of 14:40, NIFTY showed 360 OI and 349 delta sightings across 376 listings. SENSEX showed 268 OI and 265 delta sightings across 382 listings. These are historical local observations. They cannot certify exchange field times, an uninterrupted comparison, or the next session.

## Failure handling

[Market catalogue](../../backend/app/option_engine/market.py) readiness uses the completion of parsing and the earlier-listing check. A file downloaded before the open but validated after it remains late. Each pinned S2 or S6 section is visible from its own proof time, even when the other section is pinned later.

Before the open, daily preparation reports the most recent known contract-list failure on its next check. A stale publication retries at the next eligible minute. Rate limits and transport failures retain the five-minute interval. One expiring failure record per index and day stores a code and time. Existing manual files retain priority. No provider requests are made by the journal.

[Local field tracking](../../backend/app/option_engine/local_ws.py) clears continuity and ambiguous queued readings after a manager restart or reconnect. Repeated readings require two qualifying publications on the new connection. S2 needs a fresh uninterrupted 15-minute OI comparison. A delayed eligible check is preferable to comparing unrelated sessions. Interrupted data never changes a sealed observation.

## Exchange calendar

The 2027 equity and index derivatives closure dates match the three notices issued on 22 December 2026. [NSE derivatives](https://nsearchives.nseindia.in/content/circulars/FAOP78112.pdf) · [NSE cash](https://nsearchives.nseindia.in/content/circulars/CMTR78111.pdf) · [BSE equity and derivatives](https://www.bseindia.com/downloads/UploadDocs/Notices/20261222-8/20261222-8.pdf)

All ten weekday closures are encoded. Nine additional holidays already fall on weekends. Closed days have zero expected bars and no active trading or auction minutes. **29 October 2027** remains closed pending published Muhurat hours. Recheck the notices before enabling that special session. Phase N and next-session lookup respect the verified-year boundary. Some general calendar helpers still fall back to weekdays beyond 2027. An exchange calendar alone cannot establish an actual expiry. Always use the nearest dated listing and reject a closed-day front contract.

## O2 · Authenticated live validation

Keep the existing 24 December SENSEX monitor and read-only inputs intact. After the operator authenticates Upstox, verify the dated master, front future, S2 history, S6 membership and feed before 09:15 IST. Confirm opening coverage at 09:20:10. Observe the S1 warmup, S2 OI comparison and ranking, S6 constituent continuity, 13:55 VIX and S3/S4 expiry inputs from 14:00. Verify the journal and both chart prices against each actual signal ID. Report each missing input, veto or absent setup separately. Leave the rules unchanged if no signal occurs.

The offline checks cannot guarantee fresh provider coverage, a real signal or a trading outcome. No live or paper order may be placed by this study.

## Verification and recovery

On 23 December the full backend run passed 8,344 tests with four expected [implied-volatility precision cases](../../tests/test_greeks.py). The focused run passed 971 tests, including two retry checks added after the full run started. These runs overlap. The client passed 441 React and 64 Node tests and the production build compiled.

Use [calendar](../../tests/test_astra_calendar_o1.py), [feed recovery](../../tests/test_astra_feed_recovery_o1.py), [diagnostics](../../tests/test_astra_diagnostics_o1.py) and [journal identity](../../tests/test_astra_live_view.py) tests with disposable storage and offline doubles. Check all six strategies for both indices and both option sides. Compare the installed API against the saved replay and use an isolated browser to verify the actual journal and two chart markers.

For a release fault, restore the paired Phase N images using its unchanged observation configuration and read-only input mount. Check the application fingerprint, journal IDs and companion services. Never delete observations to conceal an earlier gap. The Phase N reader ignores the temporary failure key.
