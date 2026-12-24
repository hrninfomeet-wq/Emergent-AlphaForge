# Paired Charts implementation

Work in the isolated codex/charts-pair branch based on the installed Phase U revision 21c1682. Keep Classic and the dedicated receipt route. No changes to workers, strategy gates, option selection by the engine or broker endpoints.

## Checkpoints and review assignments

- [x] Baseline. Compare the installed build with the checkout and reproduce the existing layout tests. The original working folder predates ASTRA. The Phase U worktree passed all 12 ChartTerminal tests before integration.
- [x] Contract safety. Bind a trade to one verified option and reject stale or mismatched previews, including re-used keys. The 54 tests across pairedTrading, ChartTrading and ChartCanvas passed, including delayed Instant previews after unmount, replacement or history and mismatched expiry, side, strike and mode.
- [ ] Workspace. Persist independent NIFTY and SENSEX pairs. Verify the shared interval, linked cursor and time window, saved Classic layout, and replay isolation.
- [ ] Observation display. Render a small decision marker and a single edge plan. Inspect the same receipt from the marker and from Why. Reject stale or conflicting levels.
- [ ] Release. Test both sides, narrow screens, trading controls and Journal links under network isolation. Record the preview address, build, verification and rollback.

Review assignments were scoped to the marker renderer, observation bar, and the release path. Each owner checks the assigned component in isolation. The integration review checks the actual execution context, feature preservation, and built app. Stop at an isolated preview if changing the installed app would interrupt Phase U observation or introduce a build mismatch.
