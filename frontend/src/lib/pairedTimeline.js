// Price coordinates and logical indices differ between spot and a contract.
// Link by timestamp and retain the source's whitespace beyond the last bar.
export function pairedTimeline() {
  const panes = [];
  let leader = 0;
  let updating = false;
  let enabled = true;

  function copyRange(from) {
    if (updating || !enabled || leader !== from) return;
    const source = panes[from]?.runtime.timeScale, target = panes[1 - from]?.runtime.timeScale;
    if (!source || !target) return;
    const range = source.getVisibleRange();
    const logical = source.getVisibleLogicalRange();
    if (!range || !logical || range.from >= range.to) return;
    const first = source.timeToIndex(range.from), last = source.timeToIndex(range.to);
    const start = target.timeToIndex(range.from, true), end = target.timeToIndex(range.to, true);
    // Do not jump to unrelated candles when the two loaded sessions do not intersect.
    if (first == null || last == null || start == null || end == null || end <= start) return;
    const next = { from: start + logical.from - first, to: end + logical.to - last };
    if (next.to <= next.from) return;
    const prior = target.getVisibleLogicalRange();
    if (prior && Math.abs(prior.from - next.from) < 0.01 && Math.abs(prior.to - next.to) < 0.01) return;
    updating = true;
    try { target.setVisibleLogicalRange(next); } finally { updating = false; }
  }
  function attach(index, runtime) {
    const old = panes[index];
    if (old) old.runtime.timeScale?.unsubscribeVisibleLogicalRangeChange(old.changed);
    panes[index] = null;
    if (!runtime) return;
    const changed = () => copyRange(index);
    panes[index] = { runtime, changed };
    runtime.timeScale?.subscribeVisibleLogicalRangeChange(changed);
  }
  return {
    attach,
    lead(index) { leader = index; },
    sync(on) { enabled = on; if (on) copyRange(leader); },
    crosshair(index, time) {
      if (!updating && enabled) panes[1 - index]?.runtime.setCrosshair(time);
    },
  };
}
