"""Offline routing over verified ASTRA observation shapes. No broker or live state."""
from copy import deepcopy

import pytest

from app.option_engine.config import OPEN, REFERENCE
from app.option_engine.live_view import master_decisions
from app.option_engine.master_router import route
from tests.test_astra_directional import NIFTY, SENSEX


REASONS = dict(S1="EXPANSION_SETUP", S2="SQUEEZE_SETUP", S3="BID_HOLD",
               S4="PIVOT_BREAK", S5="CLOSE_AT_OR_ABOVE_150_PERCENT", S6="FAILED_BREAK_SETUP")


def _view(s, *names, minute=630, expiry=None):
    expiry = expiry or s.day
    when = s.at(minute) + 21_000
    events, decisions = [], []
    for name in names:
        key = s.study.segment + "|42"
        clock = s.at(minute) + 10_500 if name == "S5" else when
        identity = f"{s.key}:{minute}:CE:signal" if name == "S5" else f"{minute}:{name}"
        base = s.study.band[0] / 100
        e = dict(symbol=s.symbol, session=s.day, strategy=name, side="CE", mode="strict",
                 expiry=expiry, instrument_key=key, contract_key=key + "|" + expiry,
                 id=identity, signal_id=identity, reason=REASONS[name], kind="signal",
                 decision_ms=clock, spot=23700, strike=23700, premium=base * 1.5, details={})
        if name == "S5":
            e["details"] = dict(base=base, trigger=1.5 * base)
            events.append(dict(e, kind="setup", reason="REFERENCE_FROZEN", premium=base,
                               id=f"{s.key}:{REFERENCE}:CE:opening", decision_ms=s.at(REFERENCE) + 10_400,
                               signal_id=None))
        events.append(e)
        decisions.append(dict(mode="strict", strategy=name, decision_ms=clock, reason=e["reason"]))
    return dict(symbol=s.symbol, session=s.day, expiry=expiry, status="ENABLED", events=events,
                decisions=decisions, view_gaps=[], as_of_ms=when, master_decisions=master_decisions(s, events, when),
                readiness=dict(master="PREOPEN", master_known_ms=s.at(540), master_expiry=expiry,
                               cycle=True, basket=True, local=True))


def _bars(s, minute=630, step=100):
    bars = []
    for m in range(OPEN + 1, minute + 1):
        price = 2_370_000 + (m - OPEN) * step
        bars.append(dict(key=s.index_key, final=True, end_ms=s.at(m), received_ms=s.at(m)+500,
                         open=price, high=price+10, low=price-10, close=price))
    return bars


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
def test_one_current_observation_failed_module_isolation_and_fresh_restart(s):
    view = _view(s, "S1", "S2")
    view["readiness"]["cycle"] = False
    before = deepcopy(view)
    chosen = route(s, view)
    assert chosen["strategy"] == "S1" and chosen["observation_only"] is True
    assert any(row["strategy"] == "S2" for row in chosen["blocked"])
    assert view == before and route(s, view) == chosen
    assert route(s, dict(view, as_of_ms=s.at(631)+500))["signal_id"] is None
    fresh = _view(s, "S1", "S2", minute=635)
    assert route(s, fresh)["strategy"] == "S2"
    assert route(s, _view(s))["signal_id"] is None


def test_logged_input_loss_and_view_gap_are_scoped_and_no_setup_does_not_vote():
    view = _view(NIFTY, "S1")
    view["decisions"].extend([dict(view["decisions"][0], strategy="S2", reason="OI_MISSING"),
                              dict(view["decisions"][0], strategy="S6", reason="NO_DIVERGENCE")])
    result = route(NIFTY, view)
    assert result["strategy"] == "S1"
    assert [row["reason"] for row in result["blocked"]] == ["OI_MISSING"]
    view["view_gaps"] = [view["decisions"][0]]
    assert route(NIFTY, view)["signal_id"] is None


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("name", ["S1", "S2", "S6"])
def test_real_reducer_receipts_route_without_rewriting_a_missing_s5_or_peer(s, name, monkeypatch):
    from app.option_engine import live_view, observer
    from app.option_engine.observation_store import _transition
    from tests.test_astra_directional import scenario
    from tests.test_astra_shared_observer import _packet

    monkeypatch.setattr(live_view, "local_enabled", lambda: False)
    tape = dict(scenario(name, s, side="PE"))
    journal = dict(_id=observer.identity(s), version=observer.VERSION, steps=[])
    state = {}
    for m in range(min(tape), max(tape) + 1):
        packet = _packet(s, m, S5="MISSED_OPENING", **({name: tape[m]} if m in tape else {}))
        packet["view_version"] = live_view.VERSION
        state, step, _ = _transition(s, state, packet)
        journal["steps"].append(step)
    view = live_view._project(s, packet["decision_ms"], journal, None, None)
    view["readiness"] = _view(s)["readiness"]
    result = route(s, view, bars=tape[max(tape)]["bars"][s.index_key])
    assert result["strategy"] == name and result["side"] == "PE"
    assert result["signal_id"] == state["statuses"][name]["signal_id"]
    assert any(b["reason"] == "MISSED_OPENING" for b in result["blocked"])


@pytest.mark.parametrize("fault", ["pending", "conflict", "expiry", "recovered", "scope", "future", "ids"])
def test_vetoes_are_never_overridden_by_the_router(fault):
    s = NIFTY
    view = _view(s, "S1")
    event, = view["events"]
    group, = view["master_decisions"]
    if fault == "pending":
        group.update(pending=True, side=None)
    elif fault == "conflict":
        group.update(reason="SIDE_CONFLICT", side=None)
    elif fault == "expiry":
        event["expiry"] = "2027-01-05"
    elif fault == "recovered":
        event["details"]["recovered_history"] = True
    elif fault == "scope":
        view["symbol"] = "SENSEX"
    elif fault == "future":
        view["as_of_ms"] -= 1
    else:
        group["signal_ids"].append("unavailable")
    assert route(s, view, bars=_bars(s))["signal_id"] is None


@pytest.mark.parametrize("name", ["S3", "S4"])
def test_expiry_arms_cannot_run_on_a_non_expiry_session(name):
    assert route(NIFTY, _view(NIFTY, name, minute=850))["strategy"] == name
    assert route(NIFTY, _view(NIFTY, name, minute=850, expiry="2026-12-29"))["signal_id"] is None


def test_s5_is_one_frozen_comparison_even_if_cycle_and_basket_missing():
    view = _view(SENSEX, "S5", "S2", "S6")
    view["readiness"].update(cycle=False, basket=False)
    assert route(SENSEX, view)["strategy"] == "S5"
    # The shared S5 decision is the same receipt. A different pin cannot establish the comparison.
    view["events"][0]["contract_key"] = "BSE_FO|7|" + SENSEX.day
    assert route(SENSEX, view)["signal_id"] is None


def test_duplicates_yield_one_strict_reference_and_disagreements_abstain():
    s = NIFTY
    view = _view(s, "S1")
    original = view["events"][0]
    ws = dict(original, mode="local_ws_v1", id="local", signal_id="local")
    view["events"].insert(0, ws)
    view["decisions"].append(dict(view["decisions"][0], mode=ws["mode"]))
    view["master_decisions"] = master_decisions(s, view["events"], view["as_of_ms"])
    assert route(s, view)["signal_id"] == original["id"]
    ws["strike"] += 100
    assert route(s, view)["signal_id"] is None


def test_study_needs_its_own_prerequisite_and_cannot_borrow_strict_inputs():
    view = _view(NIFTY, "S2")
    for row in [view["events"][0], view["decisions"][0]]:
        row.update(mode="local_ws_v1", variant="preopen_cycle_v1")
    assert route(NIFTY, view)["signal_id"] is None
    view["readiness"].update(preopen_cycle=True, cycle=False)
    assert route(NIFTY, view)["strategy"] == "S2"


def test_regime_uses_only_causal_complete_index_windows_and_never_synthesizes_a_signal():
    s = NIFTY
    view = _view(s, "S6", "S1")
    default = route(s, view)
    assert default["strategy"] == "S6" and default["regime"]["state"] == "UNKNOWN"
    bars = _bars(s)
    result = route(s, view, bars=bars)
    assert result["strategy"] == "S1" and result["regime"]["state"] == "TREND_UP"
    assert result["regime"]["opening_high_paise"] == bars[4]["high"]
    assert result["regime"]["range_bps"] > 0 and result["regime"]["mean_move_bps"] > 0
    assert result == route(s, view, bars=_bars(s, minute=631))
    idle = route(s, _view(s), bars=bars)
    assert idle["signal_id"] is None and idle["regime"]["state"] == "TREND_UP"
    assert route(s, view, bars=_bars(s, step=-100))["regime"]["state"] == "TREND_DOWN"
    assert route(s, view, bars=_bars(s, step=0))["regime"]["state"] == "RANGE"
    for rows in [bars[:-1], bars + [bars[-1]], bars[:-1] + [dict(bars[-1], received_ms=s.at(630)+10001)],
                 bars[:-1] + [dict(bars[-1], key=SENSEX.index_key)], bars[:-1] + [dict(bars[-1], high=1)]]:
        assert route(s, view, bars=rows)["regime"]["state"] == "UNKNOWN"
