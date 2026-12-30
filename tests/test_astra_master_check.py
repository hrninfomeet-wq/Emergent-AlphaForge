"""Read-only checkpoint semantics. No network or database needed."""
import json
from datetime import datetime

import pytest

from app.option_engine.config import IST, OPEN, Session
from scripts import astra_master_check as check

S = Session("SENSEX", "2026-12-24")


def when(h, m):
    return datetime(2026, 12, 24, h, m, tzinfo=IST)


def test_calendar_and_segment_boundary():
    assert check.next_session(when(15, 44)) == S.day
    assert check.next_session(when(15, 45)) == "2026-12-28"
    assert not check.regular("2026-12-25")
    assert not check.regular("2026-12-26")


def test_future_no_session_queries_or_user_data(monkeypatch, tmp_path):
    paths = []

    def get(path):
        paths.append(path)
        return {"session_id": "secret", "last_error": "secret", "token": "secret", "connected": True}

    monkeypatch.setattr(check, "get", get)
    result = check.report(None, "2026-12-28", when(18, 0))
    assert result["phase"] == "PENDING"
    assert set(paths) == {"upstox/status", "upstox/stream/status", "live-feed/health"}
    assert "secret" not in json.dumps(result)
    assert set(result["symbols"]) == {"SENSEX", "NIFTY"}
    for row in result["symbols"].values():
        assert row["strict_summary"] == {f"S{i}": "PENDING" for i in range(1, 7)}
        assert not row["errors"]
    check.save(tmp_path, result)
    result["checked_ist"] = when(18, 5).isoformat()
    check.save(tmp_path, result)
    snapshots = list(tmp_path.glob("*.json"))
    assert len(snapshots) == len(list(tmp_path.iterdir())) == 4
    for path in snapshots:
        saved = json.loads(path.read_text())
        assert saved["session"] == result["session"] and saved["symbol"] in path.name


@pytest.mark.parametrize("name,reason,expiry,expected", [
    ("S1", "MISSING_FUTURES_PREFIX", S.day, "INPUT_GAPS"),
    ("S2", "NO_OI_DOMINANCE", S.day, "NO_SETUP"),
    ("S3", "WINDOW_BLOCKED", "2026-12-29", "NOT_ELIGIBLE"),
    ("S4", "RANGE_VETO", S.day, "RULE_BLOCKED"),
    ("S5", "WATCHING", S.day, "WATCH"),
    ("S6", "WINDOW_BLOCKED", S.day, "NO_RECEIPT"),
    ("S1", "UNKNOWN_RULE", S.day, "UNCLASSIFIED"),
])
def test_decisions(name, reason, expiry, expected):
    row = check.classify(S, name, [{"signals": 0, "reasons": {reason: 1}}], expiry, 900)
    assert row["state"] == expected


def test_lane_separation_signal_does_not_hide_missing_inputs():
    diagnostics = {"rows": [
        dict(mode="strict", strategy="S1", signals=1, reasons={"MISSING_TIMED_DELTA": 4}),
        dict(mode=check.MODE, strategy="S1", signals=0, reasons={"NO_EXPANSION": 2}),
    ]}
    result = check.strategies(S, {"diagnostics": diagnostics}, S.day, 590)
    assert result["S1"]["strict"]["state"] == "SIGNAL_RECORDED"
    assert result["S1"]["strict"]["counts"]["data_gaps"] == 4
    assert result["S1"][check.MODE]["state"] == "NO_SETUP"
    assert set(result["S5"]) == set(result["S3"]) == {"strict"}
    assert result["S4"]["strict"]["state"] == "PENDING"


@pytest.mark.parametrize("ws", [False, True])
def test_support_missing_late_zero_volume_and_disjoint_rows(ws):
    keys = {"spot": S.index_key, "future": "BSE_FO|123|2026-12-29"}
    expected = range(OPEN + 1, OPEN + 7)
    rows = []
    for minute in expected:
        end = S.at(minute)
        bars = {key: dict(key=key, end_ms=end, final=True, volume=1, received_ms=end + 1,
                          open=2, high=3, low=1, close=2, source=check.market_inputs.WS_SOURCE, frame_ms=end)
                for key in keys.values()}
        key_fn = check.market_inputs._ws_key if ws else check.market_inputs._key
        row = {"minute": minute, "bars": bars, ("sealed_ms" if ws else "received_ms"): end + 1,
               "_id": key_fn(S, minute), "master_ms": S.at(OPEN), "requested_ms": end}
        if minute == OPEN + 2:
            bars[keys["future"]]["volume"] = 0
        if minute == OPEN + 3:
            continue
        if minute == OPEN + 4:
            row["sealed_ms" if ws else "received_ms"] = end + 10001
        if minute == OPEN + 5:
            bars.pop(keys["spot"])
            row["gaps"] = {S.index_key: "WRONG_MINUTE"}
        rows.append(row)
    result = check.source_counts(S, rows, expected, keys, ws)
    assert result["documents"]["valid"] == 4
    assert result["all_support"] == dict(valid=2, missing=4, first_missing="09:17", continuous_prefix=1)
    assert result["inputs"]["future"]["valid"] == 3
    assert result["gaps"] == {"NO_VALID_BAR": 1, "INVALID_CUT": 1, "WRONG_MINUTE": 1}
    assert result["explicit_flat_future"] == 0
    quiet = rows[1]["bars"].pop(keys["future"])
    rows[1]["quiet_future"] = quiet
    assert check.source_counts(S, rows, expected, keys, ws)["explicit_flat_future"] == 0
    quiet.update(low=2, high=2)
    counted = check.source_counts(S, rows, expected, keys, ws)
    assert counted["explicit_flat_future"] == 1 and counted["inputs"] == result["inputs"]
    assert counted["all_support"] == result["all_support"] and "NO_VALID_BAR" not in counted["gaps"]


def test_after_ttl_absence_is_not_missing_input():
    state = check.support(None, S, 975, S.day, S.at(975))
    assert state == {"state": "TTL_ELAPSED", "discard_after_ist": "2026-12-24T16:15:00+05:30"}


def test_lost_api_fails_closed(monkeypatch):
    def unavailable(path):
        raise ValueError("secret")

    monkeypatch.setattr(check, "get", unavailable)
    r = check.checkpoint(None, S, when(16, 20))
    assert "LIVE_VIEW_UNAVAILABLE" in r["errors"]
    assert "secret" not in json.dumps(r)
    assert set(r["strict_summary"].values()) == {"NO_RECEIPT"}


def test_preopen_readiness_preserves_bounded_failure_details(monkeypatch):
    daily = dict(status="PARTIAL", master="READY", upstox="SESSION_PRESENT", cycle="PINNED",
                 basket="CASH_MEMBERSHIP_UNAVAILABLE", checked_ms=S.at(530), next_retry_ms=S.at(533),
                 cycle_keys=10, missing_histories=1, prior_sessions=2, s2_reserve=dict(selected=16, usable=12))
    unsafe = dict(daily, token="secret", member_count=True, master_failed_ms=-1,
                  s2_reserve=dict(daily["s2_reserve"], gaps={"secret": 4}, deferred=2**53))
    state = dict(master="PREOPEN", s2_quote_limit_exceeded=True, daily=unsafe, notes=["secret"])
    monkeypatch.setattr(check, "projection", lambda *_: dict(status="ENABLED", readiness=state))
    monkeypatch.setattr(check, "support", lambda *_: {"state": "PENDING"})
    result = check.checkpoint(None, S, when(8, 51))
    assert result["readiness"] == dict(master="PREOPEN", s2_quote_limit_exceeded=True, daily=daily)
    assert "secret" not in json.dumps(result)


def test_daily_status_code_only_and_missing_projection():
    assert check.readiness_summary({}) == {}
    assert check.readiness_summary({"daily": None}) == {}
    daily = dict(status="BLOCKED", master="MASTER_TIMEOUT", s2_reserve="PREP_CUTOFF",
                 basket="provider error: secret", cycle="A" * 65, upstox=["secret"])
    assert check.readiness_summary({"daily": daily}) == {
        "daily": dict(status="BLOCKED", master="MASTER_TIMEOUT", s2_reserve="PREP_CUTOFF")
    }
