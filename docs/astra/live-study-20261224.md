# ASTRA live inputs and historical challenge · 24 December 2026

## Checkpoint 1 · design before outcome scoring

Build from 0f1ac6c. Live availability is the constraint. A stored candle can validate the closed-bar condition but cannot establish historical quote arrival or a fill. This study adds no warehouse series. The only extra instrument-level evidence belongs in the two local ASTRA study folders with a maximum 56-day retention from creation. Keep shared charts and original broker and audit records separate.

- S2. Check an expanded bounded reserve pinned before the open against the original prior-session strike selection. Keep all OI, basket integrity, volume and time checks.
- S3. Keep a separate bounded volume window per exact contract across rotations. Compare the original reclaim logic and a simpler confirmed high, pullback and volume reclaim with opposing weakness. Never combine two contracts' volume histories.
- S4. Test replacement of the very low premium, Greek-dependent setup with two mutually exclusive responses to a break of the 14:00–14:15 spot range. Require the first close outside from inside. At the next close test either further continuation or rejection back inside. Pick the nearest strictly OTM contract for that direction using the breakout close. Require a rising, traded premium candle at confirmation, a valid book and a one-lot ask within ₹2,500. No missing-strike substitution. Keep the first qualifying setup per rule per session before 14:50. Use an 80% signal premium floor plus the prior S4 one-lot simulation constraints, exit by 15:18. Compare two-tick friction, ten-minute exit, and wider books. Assess each index separately. Do not tune levels after seeing outcomes.
- S5. Keep the deployed breakout parameters fixed. Cross-check the saved decisions against quote evidence, losses under input dropouts, and costs.

Evaluate dated expiries through 24 December 2026. Use 1 September 2026 as the chronological split used by the previous study. Both periods have been inspected in prior work. No blind holdout or live profitability claim. New ideas are observation-only until forward evidence exists.
