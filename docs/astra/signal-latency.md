# ASTRA signal latency

## Checkpoint 1 · Evidence definition

Capture timing without adding a dependency to a signal, changing the decision clock or delaying the chart for a receipt. Keep the active strategy classifier and trading controls unchanged. On storage failure prefer losing a timing sample over delaying a quote.

1. Separate the last causal input, the decision and the acknowledgement of a new observation. For a closed bar show the intentional wait after the close separately from the display delay. A quote gap or a timer is not a market tick.
2. Match each original event by ID and symbol/session. Independently record the first valid browser receipt and the first draw on the index and exact option. A live API response alone cannot prove either chart was drawn. Distinguish actual badge drawing from a native marker's eligible render frame. Neither measures physical screen scanout.
3. Keep user chart samples separate from an automated monitor that deliberately selects the signalled option on demand. Count newly opened or changed panes separately. Exclude playback, hidden panes, wrong contracts and pre-existing events from warm latency statistics. Losing the connection or an invalid clock is a gap.
4. At each 28 December checkpoint show sample counts, median, p95 and maximum in milliseconds, including missing measurements. Include quiet cuts for both indices. If a strategy has no eligible events its chart timing stays untested. Do not infer a trade, fill or expected return.
