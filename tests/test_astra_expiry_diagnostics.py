"""A rejected expiry opening is one decision, even when every later cut is unarmed."""
from copy import deepcopy

import pytest

from app.option_engine import live_view, local_fields, observation_store, observer
from app.option_engine.config import Session
from app.option_engine.diagnostics import Diagnostics, category
from app.option_engine.strategies.expiry import START, STOP
from scripts.astra_master_check import strategies

S = Session("SENSEX", "2026-12-24")
GAP = "EXPIRY_SEQUENCE_GAP"


def _journal(local, opening):
    doc = dict(_id=observer.identity(S, local=local),
               version=local_fields.VERSION if local else observer.VERSION,
               steps=[], blocks={}, state={})
    names = local_fields.NAMES if local else observer.ARMS
    for minute in range(START, STOP["S4"]):
        inputs = {name: "WINDOW_BLOCKED" for name in names}
        for name in names:
            if name in STOP:
                inputs[name] = opening if minute == START else GAP
        packet = dict(minute=minute, expiry=S.day, inputs=inputs,
                      decision_ms=S.at(minute) + 11000, mode=local_fields.MODE if local else None)
        doc["state"], step, blocks = observation_store._transition(S, doc["state"], packet, local)
        doc["steps"].append(step)
        doc["blocks"].update(blocks)
    doc["checkpoint"] = observation_store.digest(doc["state"])
    return doc


def test_same_expiry_different_causes_verified_receipts_and_monitor():
    strict, local = _journal(False, "INVALID_SPOT_PREFIX"), _journal(True, "RANGE_VETO")
    original = deepcopy((strict, local))
    cutoff = S.at(STOP["S4"])
    view = live_view._project(S, cutoff, strict, local, None)
    rows = {r["mode"]: r for r in view["diagnostics"]["rows"] if r["strategy"] == "S4"}
    a, b = rows["strict"], rows[local_fields.MODE]
    assert a["reasons"] == {"INVALID_SPOT_PREFIX": 1, "EXPIRY_OPENING_UNAVAILABLE": 49}
    assert b["reasons"] == {"RANGE_VETO": 1, "EXPIRY_OPENING_REJECTED": 49}
    assert a["top_reason"] == "INVALID_SPOT_PREFIX" and b["top_reason"] == "RANGE_VETO"
    assert a["top_count"] == b["top_count"] == a["data_gaps"] == 1
    assert b["data_gaps"] == 0
    assert a["checks"] == b["checks"] == a["restricted"] + 1 == b["restricted"] == 50
    states = strategies(S, view, S.day, STOP["S4"])["S4"]
    assert states["strict"]["state"] == "INPUT_GAPS"
    assert states[local_fields.MODE]["state"] == "RULE_BLOCKED"
    assert {d["reason"] for d in view["decisions"] if d["strategy"] == "S4"} == {GAP}
    assert not view["events"] and not view["master_decisions"]
    early = live_view._project(S, S.at(START + 1), strict, local, None)
    assert all(r["checks"] == 1 for r in early["diagnostics"]["rows"] if r["strategy"] == "S4")
    assert (strict, local) == original
    for is_local, doc in enumerate((strict, local)):
        report = observation_store.report(S, doc, cutoff, local=bool(is_local), verify=True)
        assert report["strategies"]["S4"]["reason"] == GAP


def _observe(stats, minute, reason, name="S4", expiry=S.day):
    when = S.at(minute) + 11000
    stats.observe(dict(minute=minute, expiry=expiry, decision_ms=when, signals=[],
                       strategies={name: dict(reason=reason, decision_ms=when)}), False)


@pytest.mark.parametrize("name", ["S3", "S4"])
@pytest.mark.parametrize("reason", [
    "PRE_MOVE_VETO", "OPENING_VIX_VETO", "VIX_VETO", "NO_OTM_PAIR_IN_BAND", "INCOMPLETE_SCAN",
])
def test_only_contiguous_followups_in_the_strategy_window(name, reason):
    stats = Diagnostics(S)
    _observe(stats, START, reason, name)
    for minute in range(START + 1, STOP[name]):
        _observe(stats, minute, GAP, name)
    row, = stats.summary()["rows"]
    failed = category(reason) == "data_gaps"
    followup = "EXPIRY_OPENING_UNAVAILABLE" if failed else "EXPIRY_OPENING_REJECTED"
    assert row["reasons"] == {reason: 1, followup: STOP[name] - START - 1}
    assert row["top_reason"] == reason and row["data_gaps"] == int(failed)
    _observe(stats, STOP[name], GAP, name)
    assert stats.summary()["rows"][0]["reasons"][GAP] == 1


@pytest.mark.parametrize("opening,followup,offset,expiry", [
    ("PAIR_PINNED", "VIX_VETO", 1, S.day),
    ("RANGE_VETO", "EXPIRY_READ_UNAVAILABLE", 1, S.day),
    ("RANGE_VETO", GAP, 2, S.day),
    ("RANGE_VETO", GAP, 1, "2026-12-31"),
    ("UNKNOWN", GAP, 1, S.day),
])
def test_unrelated_or_interrupted_sequence_gaps_are_preserved(opening, followup, offset, expiry):
    stats = Diagnostics(S)
    _observe(stats, START, opening, expiry=expiry)
    _observe(stats, START + offset, followup)
    _observe(stats, START + offset + 1, GAP)
    summary = stats.summary()
    row, = summary["rows"]
    assert row["reasons"][GAP] == (2 if followup == GAP else 1)
    assert summary["gaps"]["strict"] == offset - 1
    assert category(GAP) == "data_gaps"
