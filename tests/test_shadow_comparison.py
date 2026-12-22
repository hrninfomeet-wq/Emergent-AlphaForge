from copy import deepcopy

from datetime import date, timedelta

from app.shadow_comparison import VERSION, compare, qualify
from app.shadow_evidence import SETUP
from app.shadow_inputs import StageLatency


def test_trend_filters_and_reversals_are_distinct():
    frame = dict(room_status="known", room_r=1.5, anchor_r=0.75, alignment="mixed")
    c = dict(setup=SETUP, entry_spot=25000, invalid_spot=24900, target_spot=25150)
    assert qualify(frame, c)["decision"] == "skip"
    assert qualify(dict(frame, alignment="aligned"), c)["decision"] == "take"
    for setup in ("sensex_mean_reversion", "sweep_retest"):
        assert qualify(frame, dict(c, setup=setup))["decision"] == "take"
        assert qualify(dict(frame, anchor_r=1.01), dict(c, setup=setup))["decision"] == "skip"
    assert qualify(dict(frame, room_r=1.49, alignment="aligned"), c)["decision"] == "skip"
    assert qualify(dict(frame, room_status="incomplete_context"), c)["decision"] == "unknown"


def test_net_drawdown_and_missed_winners_share_original_opportunities():
    day = "2026-11-18"

    def row(stamp, status, net, decision):
        return dict(
            session=day,
            setup=SETUP,
            decision_ms=stamp,
            exit_ms=stamp + 1,
            status=status,
            net_rupees=net,
            challenger=dict(version=VERSION, decision=decision),
        )

    rows = [
        row(1, "closed", -120, "skip"),
        row(3, "closed", 80, "skip"),
        row(5, "expired", 0, "take"),
        row(7, "closed", -20, "unknown"),
        row(9, "unresolved", None, "take"),
        row(11, "blocked", None, "unknown"),
    ]
    other = [
        dict(rows[0], session="2026-11-21"),
        dict(rows[1], session="2026-11-20"),
        dict(rows[0], challenger=dict(version="old", decision="take")),
    ]
    initial = deepcopy(rows)
    summary, model = compare(rows + other, [day, "2026-11-21"], "2026-11-21")
    out = summary["by_setup"][SETUP]
    assert rows == initial
    assert (out["opportunities"], out["settled"], out["filled"]) == (6, 4, 3)
    assert (out["missed_winners"], out["avoided_losses"]) == (1, 1)
    assert (out["baseline_net_per_opportunity"], out["challenger_net_per_opportunity"]) == (-15, -5)
    assert (out["baseline_drawdown_rupees"], out["challenger_drawdown_rupees"]) == (120, 20)
    assert out["paired_interval"] is None and out["forward_paired_interval"] is None
    assert not model["eligible"] and not out["eligible"] and model["version"] == VERSION


def test_latency_by_stage_drops_negative_and_resets_on_new_session():
    latency = StageLatency()
    for delay in range(1, 21):
        latency.add("SENSEX", "day", 100, 100 + delay, 122 + delay)
    latency.add("SENSEX", "day", 100, 96, 101)
    assert latency.snapshot("SENSEX", "day") == dict(
        samples=20, close_to_durable_p95_ms=19, durable_to_decision_p95_ms=22, close_to_decision_p95_ms=41
    )
    assert not latency.snapshot("NIFTY", "day")["samples"]
    assert not latency.snapshot("SENSEX", "tomorrow")["samples"]


def test_uplift_outside_eligible_alerts_cannot_release_filter(monkeypatch):
    import app.shadow_comparison as trial

    monkeypatch.setattr(trial, "build_evidence", lambda *a, **kw: {"eligible": True})
    days = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(140)]
    rows = []
    for i, day in enumerate(days):
        for j, (net, eligible) in enumerate(((-100, False), (10, True), (5, True))):
            rows.append(
                dict(
                    session=day,
                    setup=SETUP,
                    status="closed",
                    net_rupees=net,
                    decision_ms=3 * i + j,
                    challenger=dict(version=VERSION, decision="skip"),
                    baseline_probability={"eligible": eligible},
                )
            )
    out = compare(rows, days, "2026-11-21")[0]["by_setup"][SETUP]
    assert out["forward_paired_interval"][0] > 0 and out["alert_uplift_interval"][1] < 0
    assert not out["eligible"]
