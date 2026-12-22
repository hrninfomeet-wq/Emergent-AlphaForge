# Signal Lab study protocol · 18 December 2026

## Decision

Can an index opening move support buying a dated option after a realistic delay?
Use this screen to reject weak ideas and identify candidates for prospective paper
observation. It cannot authorize an order. Keep existing journals and defaults intact.

## Frozen rules before measuring returns

1. Use regular NIFTY and SENSEX sessions from 25 November 2024 through 17 December
   2026. Report development through 2025, January–May 2026 validation and June
   onward separately. These dates overlap earlier research. None is a fresh
   prospective test. No parameter search or second attempt on the final block.
2. Compare the exact 09:15 IST opening print to the prior trading session's native
   Upstox daily close. Do not substitute a missing earlier date or the last minute.
   Require five complete, consecutive one-minute bars. At 09:20, measure the gap
   and compare the last close to the first three minutes' range.
3. For an absolute gap of at least 30 basis points, controls buy in the gap direction
   or against it. The candidate buys a call above that range or a put below it only
   if the other index also moved in that direction from its open through 09:19.
   Label agreement with the gap continuation and disagreement rejection. Inside
   the range, missing inputs or a conflicting other index mean no candidate.
   One decision per symbol per day. No outcome or whole-day label is an input.
4. Lock the nearest listed expiry and ATM strike at the decision close, ties up.
   Evaluate DTE 0, 1, 2 and longer separately in trading days from the dated master.
   Never replace a missing option with another. Require a traded signal minute,
   wait one full minute, enter at the 09:21 open and exit at the 09:31 open.
   This fixed ten-minute horizon measures directional value without assuming
   execution at touched stops. Missing execution data stays unresolved.
5. Use the chart premium fee model with dated lots, sale tax, modeled zero
   brokerage, adverse 0.40% per side and outward tick rounding. Stress at 0.80%
   and separately delay entry and exit a further minute. Include an earlier
   existing strategy comparison using its own entry rule. Report coverage,
   missing outcomes, net, realized drawdown, best-day dependence and win counts.
   Do not combine strategies' P&L into a portfolio.
6. A DTE and instrument combination merits extra paper study only with 30 or more
   resolved final-block trades, no unresolved cases, positive validation and
   final net, positive final net under each stress and without its best day,
   and a positive lower 95% five-session block-bootstrap bound. These thresholds
   are research choices. Even a pass needs prospective quotes and fill checks.
   Failed or thin cells remain visible with reasons. Never rank by win rate alone.

## Review checkpoints

Use one bounded pass per assignment and a targeted revision when a check fails.
Save evidence here and mark progress on the [work board](../AGENT_TODO.md).

| Owner | Assignment | Acceptance check and review |
|---|---|---|
| Sol | Trace the strategy registry and dispatch. Reproduce failures in opening timing and expiry filtering. Compare unrelated test failures against unchanged source. | Accepted the reproductions. The primary reviewer repeated the full baseline to resolve two ambiguous failures. |
| Luna | Locate prior signal ledgers, identify each price source and flag overlap or missing data. | Accepted the evidence map. Replaced the preliminary verification with an independent calculation using trading days and outward tick rounding. |
| Terra | Build an isolated cash study. Test missing sessions, invalid bars and selection changes during a request. | Requested calendar and stale-request corrections. Accepted after revision, tests and a browser check. |
| Primary reviewer | Freeze rules, reproduce defects, implement engine changes, reconcile prices, test the app and decide whether to prefer a rule. | Matched the independently priced opening ledger, checked a later Confluence period and verified the screens. No rule passed. Stop tuning on these dates. |

## Separate follow-up · Confluence

This is exploratory. The saved-run audit found positive DTE 2 totals for all
26 overlapping NIFTY Confluence runs with costs. The latest of their exits was
7 September 2026. Before inspecting later returns, freeze the first such saved
configuration by creation time (30 June) and replay on the current engine from
8 September through 17 December. Keep the stored entry settings and 28% target
and 18% stop, one lot, require exact candles and disable fetching. Compare
the saved 0.7% spread setting with 1.4%. Check entry quality separately by
using the opening study's delayed ten-minute pricing on the same signals.
Show all DTE groups including misses. These dates were used elsewhere in the
project. This comparison cannot qualify a live rule or change the opening test.
