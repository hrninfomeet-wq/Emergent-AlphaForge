"""One dated, read-only consensus across independently preserved strategy journals."""
from copy import deepcopy

from app.option_engine import live_view
from app.option_engine.config import MINUTE
from tests.test_astra_directional import NIFTY, SENSEX


def _event(s, name, side, *, delay=0, mode="strict", kind="signal", **extra):
    identity = f"{s.symbol}:{mode}:{name}:{side}:{delay}"
    return dict(id=identity, kind=kind, signal_id=identity if kind == "signal" else None,
                mode=mode, strategy=name, side=side, symbol=s.symbol, session=s.day,
                contract_key=f"{s.study.segment}|{1 if side == 'CE' else 2}|{s.day}",
                decision_ms=s.at(630) + 10_000 + delay, **extra)


def test_master_respects_two_clocks_and_leaves_the_s5_record_unchanged():
    s = NIFTY
    opening = _event(s, "S5", "CE")
    later = _event(s, "S1", "PE", mode="local_ws_v1", delay=10_000)
    rows = [opening, later, _event(s, "S6", "CE", kind="armed"),
            _event(s, "S3", "CE", delay=MINUTE)]
    original = deepcopy(rows)
    first, = live_view.master_decisions(s, rows, later["decision_ms"] - 1)
    assert first["reason"] == "OBSERVATION_ONLY" and first["side"] == "CE"
    assert first["signal_ids"] == [opening["id"]]
    blocked, next_cut = live_view.master_decisions(s, rows, s.at(632))
    assert blocked["reason"] == "SIDE_CONFLICT" and blocked["side"] is None
    assert blocked["decision_ms"] == later["decision_ms"]
    assert set(blocked["signal_ids"]) == {opening["id"], later["id"]}
    assert next_cut["side"] == "CE" and rows == original


def test_master_cannot_count_two_lanes_as_two_strategies_or_revive_a_veto():
    s = SENSEX
    a = _event(s, "S1", "CE")
    b = _event(s, "S1", "CE", mode="local_ws_v1")
    other = _event(s, "S2", "CE")
    for rows, reason in (([a, b], "OBSERVATION_ONLY"), ([other, b, a], "SAME_SIDE_CONFIRMATION"),
                         ([dict(a, arbitration="SIDE_CONFLICT"), b], "SIDE_CONFLICT")):
        group, = live_view.master_decisions(s, rows, s.at(631))
        assert group["reason"] == reason
        assert group["side"] == (None if reason == "SIDE_CONFLICT" else "CE")
        assert len(group["signal_ids"]) == len(rows)
        assert [group] == live_view.master_decisions(s, rows[::-1], s.at(631))


def test_early_s5_waits_for_both_expected_journals_at_the_same_minute(monkeypatch):
    s = SENSEX
    e = _event(s, "S5", "CE")
    monkeypatch.setattr(live_view, "local_enabled", lambda: True)
    now = e["decision_ms"]
    observed = {629: {True, False}, 630: {False}}
    pending, = live_view.master_decisions(s, [e], now, observed)
    assert pending["pending"] and pending["side"] is None
    observed[630].add(True)
    done, = live_view.master_decisions(s, [e], now + 10_000, observed)
    assert not done["pending"] and done["side"] == "CE"
    monkeypatch.setattr(live_view, "local_enabled", lambda: False)
    strict, = live_view.master_decisions(s, [e], now, {630: {False}})
    assert not strict["pending"] and strict["side"] == "CE"
