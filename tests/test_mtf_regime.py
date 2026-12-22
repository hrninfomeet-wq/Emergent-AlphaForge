from decimal import Decimal

from app.mtf_regime import build_reference, compare_outcomes, path_efficiency, verdict
from app.mtf_resumption import MINUTE, prior_session_dates, session_bounds


def test_reference_uses_only_complete_prior_sessions_and_matches_the_clock_slot():
    day = "2026-12-03"
    _, cutoff, end, _ = session_bounds(day)
    days = set()
    previous = day
    for _ in range(23):
        _, previous = prior_session_dates(previous)
        days.add(previous)
    rows = []
    for prior in days:
        _, start, stop, _ = session_bounds(prior)
        rows.extend({"ts": stamp, "close": 100 + i} for i, stamp in enumerate(range(start, stop, MINUTE)))
    omitted, *_ = sorted(days, reverse=True)
    _, missing, _, _ = session_bounds(omitted)
    rows = [r for r in rows if r["ts"] != missing]
    # This day's spot values and a revision that arrived after the reference cutoff cannot be learned.
    rows += [{"ts": stamp, "close": 1000} for stamp in range(cutoff, end, MINUTE)]
    latest = max(r["ts"] for r in rows if r["ts"] < cutoff)
    next(r for r in rows if r["ts"] == latest).update(
        close=8000, available_ms=cutoff + MINUTE, bar_status="final", bar_revision=2,
        bar_history=[{"close": 459, "bar_status": "final", "available_ms": latest + MINUTE}],
    )
    model = build_reference(rows, cutoff)
    assert len(model["days"]) == 20
    assert omitted not in model["days"] and day not in model["days"]
    assert model["slots"]["76"] == {"median": 1., "observations": 20}
    assert verdict(model, 76, -1., "PE")["decision"] == "retain"
    assert verdict(model, 76, -1., "CE")["decision"] == "skip"
    assert verdict(model, 76, path_efficiency([100] * 16), "CE")["decision"] == "unavailable"
    assert verdict(model, 15, 1., "CE")["decision"] == "unavailable"


def test_comparison_keeps_expiry_and_trigger_cohorts_and_excludes_unknown_outcomes():
    day = "2026-12-03"
    base = {"session": day, "target_expiry": day, "trigger_timeframe": "1m"}
    def record(status, decision, net, **overrides):
        return {**base, "status": status, "adaptive_filter": {"decision": decision}, "net_rupees": net, **overrides}
    results = compare_outcomes([
        record("closed", "retain", 101.05), record("closed", "skip", -31.03),
        record("expired", "retain", None), record("blocked", "retain", None),
        record("closed", "unavailable", 999), record("unresolved", "skip", None),
        record("closed", "retain", -50, trigger_timeframe="5m"),
        record("closed", "retain", -90, target_expiry=None, features={"expiry_rollover": True}),
    ])
    row = next(r for r in results if r["expiry_route"] == "same_day" and r["trigger"] == "1m")
    assert (row["opportunities"], row["paired"], row["closed"], row["sessions"]) == (6, 3, 2, 1)
    assert row["baseline_net"] == float(Decimal("101.05") - Decimal("31.03"))
    assert row["filter_net"] == 101.05
    assert len(results) == 3
