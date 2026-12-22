"""Synthetic market prefixes for the offline directional lane. No data adapters."""
from copy import deepcopy
from datetime import date, timedelta
import json

import pytest

from app.nse_calendar import is_trading_day
from app.option_engine.config import MINUTE, OPEN, Session
from app.option_engine.strategies.directional import SCHEMA, evaluate
from app.session_spec import OPTIONS, session_spec

NIFTY = Session("NIFTY", "2026-12-22")
SENSEX = Session("SENSEX", "2026-12-24")
TRIGGER = {"S1": 585, "S6": 595, "S2": 660}


def _day_before(day):
    prior = date.fromisoformat(day) - timedelta(days=1)
    while not is_trading_day(prior.isoformat()):
        prior -= timedelta(days=1)
    return prior.isoformat()


def _series(s, key, minute, close, width=50):
    return [dict(key=key, end_ms=s.at(i), received_ms=s.at(i)+500, final=True,
                 open=close, high=close+width, low=close-width, close=close, volume=10)
            for i in range(OPEN+1, minute+1)]


def _paint(rows, end, close, **kwargs):
    for row in rows[end-OPEN-5:end-OPEN]:
        row.update(open=close, close=close, low=close-50, high=close+50)
        row.update(kwargs)


def _frame(name, s, expiry, side, minute):
    segment = s.study.segment
    atm, step = (25000, 50) if s.symbol == "NIFTY" else (82000, 100)
    direction = 1 if side == "CE" else -1
    current = s.at(minute)
    spot = 100*atm
    bars = {s.index_key: _series(s, s.index_key, minute, spot, 500)}
    future = dict(instrument_key=segment+"|999", symbol=s.symbol, expiry=expiry,
                  front=True, contract_key=f"{segment}|999|{expiry}")
    future_rows = bars[future["contract_key"]] = _series(s, future["contract_key"], minute, spot)
    _paint(future_rows, TRIGGER[name], spot+direction*(-300 if name == "S6" else 300))
    oi = {"current": {}, "prior": {}}
    terms = []
    for i, offset in enumerate((0, -1, 1, -2, 2)):
        for j, typ in enumerate(("CE", "PE")):
            token = f"{segment}|{101+2*i+j}"
            key = f"{token}|{expiry}"
            terms.append(dict(symbol=s.symbol, expiry=expiry, instrument_key=token, contract_key=key,
                              strike=atm+step*offset, side=typ, tick_paise=5, delta_ms=current,
                              delta_received_ms=current+500, delta_bps=5500 if typ == "CE" else -5500))
            rows = bars[key] = _series(s, key, minute, 10000)
            if not offset:
                if name == "S1":
                    _paint(rows, 580, 10600 if typ == side else 9900)
                    _paint(rows, 585, 11000 if typ == side else 9800)
                elif name == "S6" and typ == side:
                    _paint(rows, 595, 11000)
                elif name == "S2" and typ == side:
                    _paint(rows, 660, 11000, volume=15, open=10000, low=9950)
            for slot, lag in (("current", 0), ("prior", 15*MINUTE)):
                updated = current-lag
                value = (1000 if lag else (970 if typ == side else 1040)) if not offset else 500
                oi[slot][key] = dict(contract_key=key, updated_ms=updated, received_ms=updated+500, value=value)
    result = dict(schema=SCHEMA, symbol=s.symbol, session=s.day, expiry=expiry, future=future,
                  end_ms=current, received_ms=current+1000, bars=bars, terms=terms, master_ms=s.at(OPEN),
                  volume_mode="minute_delta", chain_complete=True, strike_step=step, prior_close=spot)
    if name == "S6":
        _paint(bars[s.index_key], 590, spot-direction*600,
               low=spot-(1200 if direction == 1 else 100), high=spot+(1200 if direction == -1 else 100))
        keys = [f"{segment[:3]}_EQ|member{i}" for i in range(5)]
        result["basket"] = dict(symbol=s.symbol, session=s.day, known_ms=s.at(OPEN),
                                adjusted=True, version="fixture", keys=keys)
        for i, key in enumerate(keys):
            rows = bars[key] = _series(s, key, minute, 5000, 500)
            for end in (590, 595, 600):
                _paint(rows, end, 5100 if i < (3 if direction == 1 else 2) else 4900)
    if name == "S2":
        result.update(oi=oi, cycle=dict(expiry=expiry, known_ms=s.at(OPEN), anchor=s.day,
                                      previous_expiry=_day_before(s.day), history={}))
    return result


def scenario(name, session=None, expiry=None, side="CE"):
    """Return chronological (IST minute, sealed frame) pairs for parent replay tests."""
    session = session or NIFTY
    boundaries = {"S1": (570, 575, 580, 585), "S6": (590, 595), "S2": (660,)}
    return [(m, _frame(name, session, expiry or session.day, side, m)) for m in boundaries[name]]


def _run(name, session=NIFTY, side="CE", change=None, expiry=None):
    state = {}
    for minute, frame in scenario(name, session, expiry, side):
        if minute == TRIGGER[name] and change:
            change(frame)
        state = evaluate(name, session, minute, expiry or session.day, frame, state)
        json.dumps(state, allow_nan=False)
        if minute < TRIGGER[name]:
            assert "candidate" not in state
    return state


@pytest.mark.parametrize("session", [NIFTY, SENSEX])
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("name", TRIGGER)
def test_fresh_single_trigger_and_json_roundtrip(name, side, session):
    result = _run(name, session, side)
    assert "candidate" in result, result
    proposal = result["candidate"]
    assert proposal["contract_key"] == f"{session.study.segment}|{101 if side == 'CE' else 102}|{session.day}"
    assert proposal["side"] == side and proposal["conviction_bps"] == 10000
    assert 0 < proposal["stop_paise"] < 11000 and proposal["stop_paise"] % 5 == 0
    original = deepcopy(result)
    minute, frame = scenario(name, session, side=side)[-1]
    for repeat in (minute, minute-5, minute+1):
        assert "candidate" not in evaluate(name, session, repeat, session.day, frame, result)
    assert result == original


@pytest.mark.parametrize("name", TRIGGER)
@pytest.mark.parametrize("problem", ["missing", "late", "zero", "ohlc", "unfinal", "swapped", "wrong_month", "future"])
def test_invalid_minutes_never_trigger(name, problem):
    def damage(frame):
        term = frame["terms"][0]
        rows = frame["bars"][term["contract_key"]]
        if problem == "missing":
            rows.pop(1)
        elif problem == "late":
            rows[-1]["received_ms"] = frame["received_ms"] + 1
        elif problem == "zero":
            rows[0]["volume"] = 0
        elif problem == "ohlc":
            rows[-1]["close"] = rows[-1]["high"]+1
        elif problem == "unfinal":
            rows[1]["final"] = False
        elif problem == "swapped":
            rows[-1]["key"] = frame["terms"][1]["contract_key"]
        elif problem == "wrong_month":
            term["expiry"] = "2027-01-01"
        else:
            rows[-1]["end_ms"] += MINUTE
    assert "candidate" not in _run(name, change=damage)


def test_s1_gap_own_leg_delta_and_repeat_gates():
    m, frame = scenario("S1")[-1]
    assert evaluate("S1", NIFTY, m, NIFTY.day, dict(frame, prior_close=2450000), {})["reason"] == "OPENING_GAP"
    frame["terms"][0]["delta_bps"] = 6100
    chosen = evaluate("S1", NIFTY, m, NIFTY.day, frame, {})
    assert chosen["candidate"]["contract_key"] == frame["terms"][2]["contract_key"]
    assert chosen["candidate"]["stop_paise"] == chosen["structural_stop_paise"] == 9940
    frame["terms"][0]["delta_ms"] -= MINUTE+1
    assert evaluate("S1", NIFTY, m, NIFTY.day, frame, {})["reason"] == "DELTA_UNAVAILABLE"
    later = _frame("S1", NIFTY, NIFTY.day, "CE", 590)
    for t, price in zip(later["terms"], (11000, 9800)):
        _paint(later["bars"][t["contract_key"]], 590, price)
    _paint(later["bars"][later["future"]["contract_key"]], 590, 2500300)
    assert evaluate("S1", NIFTY, 590, NIFTY.day, later, _run("S1"))["reason"] == "ALREADY_CONFIRMED"


def test_s1_reanchor_requires_three_new_completed_bars():
    m, frame = scenario("S1")[-1]
    for i in range(2):
        key = f"NSE_FO|{111+i}"
        extra = dict(frame["terms"][i], strike=25150, instrument_key=key, contract_key=key+"|"+NIFTY.day)
        frame["terms"].append(extra)
        frame["bars"][extra["contract_key"]] = _series(NIFTY, extra["contract_key"], m, 10000)
    _paint(frame["bars"][NIFTY.index_key], m, 2515000)
    result = evaluate("S1", NIFTY, m, NIFTY.day, frame, {})
    assert result["anchor"] == m and result["strike"] == 25150
    assert result["reason"] == "PAIR_WARMUP" and "candidate" not in result


def test_s1_veto_both_legs_above_and_rewritten_prefix():
    def both(frame):
        _paint(frame["bars"][frame["terms"][1]["contract_key"]], 585, 10100)
    assert "candidate" not in _run("S1", change=both)
    def revise(frame):
        frame["bars"][NIFTY.index_key][1]["high"] += 1
    assert _run("S1", change=revise)["reason"] == "PREFIX_CHANGED"


def test_s6_recheck_breadth_and_arming_deadline():
    (first, arm), (second, snap) = scenario("S6")
    armed = evaluate("S6", NIFTY, first, NIFTY.day, arm, {})
    assert armed["reason"] == "ARMED" and "candidate" not in armed
    invalid = deepcopy(snap)
    for key in invalid["basket"]["keys"][:2]:
        _paint(invalid["bars"][key], second, 4900)
    assert evaluate("S6", NIFTY, second, NIFTY.day, invalid, armed)["reason"] == "ARM_INVALIDATED"
    third = _frame("S6", NIFTY, NIFTY.day, "CE", 600)
    assert evaluate("S6", NIFTY, 600, NIFTY.day, third, armed)["reason"] == "ARM_INVALIDATED"
    for frame in (snap, third):
        _paint(frame["bars"][frame["terms"][0]["contract_key"]], second, 10000)
    waiting = evaluate("S6", NIFTY, second, NIFTY.day, snap, armed)
    assert waiting["reason"] == "WAIT_SNAPBACK"
    assert evaluate("S6", NIFTY, 600, NIFTY.day, third, waiting)["reason"] == "ARM_EXPIRED"
    _paint(third["bars"][third["terms"][0]["contract_key"]], 600, 11000)
    _paint(third["bars"][third["future"]["contract_key"]], 600, 2499700)
    assert evaluate("S6", NIFTY, 600, NIFTY.day, third, waiting)["candidate"]["side"] == "CE"


def test_s6_requires_five_adjusted_members_and_future_approach():
    _, frame = scenario("S6")[0]
    frame["basket"]["adjusted"] = False
    assert evaluate("S6", NIFTY, 590, NIFTY.day, frame, {})["reason"] == "INVALID_BASKET"
    frame["basket"]["adjusted"] = True
    frame["basket"]["keys"][0] = frame["basket"]["keys"][1]
    assert evaluate("S6", NIFTY, 590, NIFTY.day, frame, {})["reason"] == "INVALID_BASKET"
    def away(frame):
        _paint(frame["bars"][frame["future"]["contract_key"]], 595, 2500200)
    assert _run("S6", change=away)["reason"] == "WAIT_SNAPBACK"


@pytest.mark.parametrize("slot", ["prior", "current"])
def test_s2_timestamp_is_provider_update_not_retrieval(slot):
    def move(frame, seconds):
        row = frame["oi"][slot][frame["terms"][0]["contract_key"]]
        row["updated_ms"] -= seconds*1000
    assert "candidate" in _run("S2", change=lambda f: move(f, 240))
    for seconds in (241, -1):
        assert _run("S2", change=lambda f: move(f, seconds))["reason"] == "OI_STALE"


def test_s2_full_chain_rank_and_oi_floor_and_optional_booster():
    def demote(frame):
        for t in frame["terms"][2:8:2]:
            frame["oi"]["current"][t["contract_key"]]["value"] = 2000
    assert _run("S2", change=demote)["reason"] == "OUTSIDE_TOP_THREE"
    def change(frame, slot, index, value):
        frame["oi"][slot][frame["terms"][index]["contract_key"]]["value"] = value
    assert _run("S2", change=lambda f: change(f, "current", 0, 971))["reason"] == "INSUFFICIENT_OI_DROP"
    assert _run("S2", change=lambda f: change(f, "prior", 0, 0))["reason"] == "OI_MISSING"
    assert _run("S2", change=lambda f: change(f, "current", 8, 0))["reason"] == "OI_MISSING"
    assert _run("S2", change=lambda f: change(f, "prior", 1, 0))["candidate"]["conviction_bps"] == 7500


def test_s2_volume_warmup_uses_twenty_previous_full_bars():
    early = _frame("S2", NIFTY, NIFTY.day, "CE", 655)
    assert evaluate("S2", NIFTY, 655, NIFTY.day, early, {})["reason"] == "VOLUME_WARMUP"
    def reduce(frame):
        frame["bars"][frame["terms"][0]["contract_key"]][-1]["volume"] -= 1
    assert _run("S2", change=reduce)["reason"] == "WEAK_VOLUME"


def test_s2_anchor_and_first_bounce_cannot_borrow_a_strikes_history():
    m, frame = scenario("S2")[-1]
    cycle = frame["cycle"]
    prior = cycle["previous_expiry"]
    cycle.update(previous_expiry=_day_before(prior), anchor=prior)
    assert evaluate("S2", NIFTY, m, NIFTY.day, frame, {})["reason"] == "ANCHOR_INCOMPLETE"
    y = Session(NIFTY.symbol, prior)
    cycle["history"][prior] = {term["contract_key"]: _series(y, term["contract_key"],
                              session_spec(prior, OPTIONS).close_min, 8000) for term in frame["terms"]}
    rows = frame["bars"][frame["terms"][0]["contract_key"]]
    _paint(rows, 655, 10100)
    result = evaluate("S2", NIFTY, m, NIFTY.day, frame, {})
    assert result["trigger"] == "FIRST_BOUNCE"
    _paint(rows, 650, 10100)
    _paint(rows, 655, 10100, low=9900)
    assert "candidate" not in evaluate("S2", NIFTY, m, NIFTY.day, frame, {})
    del cycle["history"][prior][frame["terms"][0]["contract_key"]]
    assert evaluate("S2", NIFTY, m, NIFTY.day, frame, {})["reason"] == "ANCHOR_INCOMPLETE"


def _held(name, minute, partial=False):
    old = _run(name)
    frame = _frame(name, NIFTY, NIFTY.day, "CE", minute)
    frame["position"] = dict(contract_key=old["candidate"]["contract_key"], entry_paise=11000,
                             stop_paise=10000, filled_ms=old["received_ms"]+1, partial_filled=partial)
    return old, frame


@pytest.mark.parametrize("name,target", [("S1", 12200), ("S2", 12500)])
def test_post_fill_risk_threshold_and_breakeven(name, target):
    m = TRIGGER[name]+5
    old, frame = _held(name, m)
    frame["position"].update(bid_ms=frame["received_ms"], bid_paise=target)
    assert evaluate(name, NIFTY, m, NIFTY.day, frame, old)["partial_bps"] == 5000
    frame["position"]["bid_paise"] -= 1
    assert "partial_bps" not in evaluate(name, NIFTY, m, NIFTY.day, frame, old)
    frame["position"]["partial_filled"] = True
    assert evaluate(name, NIFTY, m, NIFTY.day, frame, old)["trail_paise"] == (11010 if name == "S1" else 11000)


def test_strategy_specific_thesis_exits_and_degraded_oi():
    old, frame = _held("S1", 595)
    assert evaluate("S1", NIFTY, 595, NIFTY.day, frame, old)["exit_reason"] == "STRADDLE_BELOW_VWAP"
    old, frame = _held("S6", 605)
    _paint(frame["bars"][frame["future"]["contract_key"]], 600, 2499700)
    assert evaluate("S6", NIFTY, 605, NIFTY.day, frame, old)["partial_bps"] == 5000
    _paint(frame["bars"][NIFTY.index_key], 605, old["thesis"]["wick"]-501)
    assert evaluate("S6", NIFTY, 605, NIFTY.day, frame, old)["exit_reason"] == "TRAP_WICK_BREACHED"
    old, frame = _held("S2", 665)
    frame["oi"]["current"][frame["position"]["contract_key"]]["value"] = 1050
    assert evaluate("S2", NIFTY, 665, NIFTY.day, frame, old)["exit_reason"] == "OI_REVERSAL"
    frame.pop("oi")
    degraded = evaluate("S2", NIFTY, 665, NIFTY.day, frame, old)
    assert degraded["reason"] == "OI_EXIT_UNAVAILABLE" and "exit_reason" not in degraded


def test_exact_expiry_pin_and_second_s2_tier():
    old = _run("S1")
    other = _frame("S1", NIFTY, "2026-12-29", "CE", 590)
    refused = evaluate("S1", NIFTY, 590, "2026-12-29", other, old)
    assert refused["reason"] == "PINNED_EXPIRY_CHANGED" and "candidate" not in refused
    m, frame = scenario("S2")[-1]
    atm, otm = (frame["terms"][i]["contract_key"] for i in (0, 4))
    _paint(frame["bars"][atm], m, 10000, volume=10)
    _paint(frame["bars"][otm], m, 11000, volume=15, open=10000, low=9950)
    frame["oi"]["current"][otm]["value"] = 970
    frame["oi"]["prior"][otm]["value"] = 1000
    assert evaluate("S2", NIFTY, m, NIFTY.day, frame, {})["candidate"] == dict(
        side="CE", contract_key=otm, conviction_bps=7500, stop_paise=9940
    )
