"""Synthetic sealed frames. No application, provider, account or database access."""
from __future__ import annotations

from copy import deepcopy
import json
import math

import pytest

from app.option_engine.config import MINUTE, OPEN, Session
from app.option_engine.expiry_greeks import RATE, YEAR_SECONDS, solve
from app.option_engine.strategies.expiry import FILTER, START, evaluate
from app.option_engine.terms import MissingEvidence

NIFTY = Session("NIFTY", "2026-12-22")
SENSEX = Session("SENSEX", "2026-12-24")


def _quote(bid, received, oi=10000):
    return dict(bid_paise=bid, ask_paise=bid + 5, bid_qty=1300, ask_qty=1300,
                quote_ms=received - 100, received_ms=received, oi=oi, oi_ms=received - 2000)


def expiry_frames(session, name="S3", side="CE", variant="close"):
    """Minute -> complete test input. Final boundary produces a fresh trigger for side."""
    s = session
    atm, step, lot = (24000, 50, 65) if s.symbol == "NIFTY" else (80000, 100, 20)
    factor = 1 if s.symbol == "NIFTY" else 3 if name == "S3" else 2
    terms = []
    for number, (option, distance) in enumerate(
        (("CE", 0), ("PE", 0), ("PE", -1), ("CE", 1), ("CE", -1), ("PE", 1)), 100
    ):
        key = f"{s.study.segment}|{number}"
        terms.append(dict(instrument_key=key, contract_key=key + "|" + s.day, side=option,
                          strike_paise=(atm + distance * step) * 100, tick_paise=5, lot_size=lot))
    frames = {}
    for minute in range(START, START + 22):
        t, i = s.at(minute), minute - START
        cut = t + 7000
        morning = dict(start_ms=s.at(OPEN), end_ms=s.at(FILTER), minutes=FILTER - OPEN,
                       complete=True, received_ms=s.at(FILTER) + 1000,
                       pre_end_ms=s.at(START), pre_received_ms=s.at(START) + 1000,
                       open_paise=atm * 100, close_paise=atm * 100, pre_close_paise=atm * 100,
                       high_paise=atm * 100 + 500, low_paise=atm * 100 - 500,
                       vix_bps=1500, vix_ms=s.at(FILTER))
        frames[minute] = frame = dict(
            symbol=s.symbol, session=s.day, expiry=s.day, end_ms=t, received_ms=cut, variant=variant,
            expiry_ms=s.at(15 * 60 + 30), opening=morning,
            spot_paise=atm * 100, spot_ms=cut - 100, vix_bps=1500, vix_ms=cut - 200,
            terms=deepcopy(terms), universe_complete=True, master_ms=s.at(OPEN),
            books={}, bars={}, tape={})
        for term in terms:
            key = term["contract_key"]
            if term["strike_paise"] == atm * 100:
                frame["books"][key] = _quote(4500 * factor, cut)
                continue
            if term["side"] == "CE" and term["strike_paise"] < atm * 100:
                continue
            if term["side"] == "PE" and term["strike_paise"] > atm * 100:
                continue
            target = term["side"] == side
            vol = 100
            if name == "S3":
                o, h, low, c = 1350, 1400, 1300, 1350
                if target:
                    h = {4: 1650, 12: 1550}.get(i, h)
                    low = {8: 1200, 16: 1050}.get(i, low)
                    if i == 21 and variant == "close":
                        h, c, vol = 1750, 1700, 200
                elif i == 21:
                    low, c = 1150, 1200
            else:
                if target:
                    o, h, low, c = 750, 775, 700, 750
                    if i == 21:
                        h, c, vol = 950, 925, 250
                else:
                    o, h, low, c = 425, 450, 400, 425
            if i:
                frame["bars"][key] = dict(open_paise=o * factor, high_paise=h * factor,
                                          low_paise=low * factor, close_paise=c * factor, volume=vol,
                                          start_ms=t - MINUTE, end_ms=t, received_ms=t + 1000, final=True)
            bid = c * factor
            if variant == "bid" and target and i == 21:
                bid = 1650 * factor + (150 if s.symbol == "NIFTY" else 300)
                events = [dict(_quote(bid if j else bid - 5, cut - (5 - j) * 500),
                               connection="a", sequence=100 + j, snapshot=False) for j in range(6)]
                frame["tape"][key] = dict(through_ms=cut, complete=True, connection="a", drops=0, events=events)
            frame["books"][key] = _quote(bid, cut, 20000 if target else 10000)
    return frames


def _run(s, name, frames):
    state = {}
    for minute, frame in frames.items():
        state = evaluate(name, s, minute, s.day, frame, state)
    return state


def _cid(s, side="CE"):
    return f"{s.study.segment}|{103 if side == 'CE' else 102}|{s.day}"


@pytest.mark.parametrize("session", [NIFTY, SENSEX])
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("name,variant,reason", [
    ("S3", "close", "VOLUME_CLOSE"), ("S3", "bid", "BID_HOLD"), ("S4", "close", "VOLUME_SURGE")])
def test_both_expiries_and_sides(session, side, name, variant, reason):
    frames = expiry_frames(session, name, side, variant)
    original = deepcopy(frames)
    state = {}
    for minute, frame in frames.items():
        before = deepcopy(state)
        result = evaluate(name, session, minute, session.day, frame, state)
        assert before == state
        state = json.loads(json.dumps(result, allow_nan=False))
        if minute < max(frames):
            assert "candidate" not in state, state
    assert state["reason"] == reason
    candidate = state["candidate"]
    assert candidate["contract_key"] == _cid(session, side)
    assert candidate["side"] == side
    assert 0 < candidate["stop_paise"] < frame["books"][candidate["contract_key"]]["ask_paise"]
    assert candidate["stop_paise"] % 5 == 0
    assert original == frames
    assert _run(session, name, frames) == state


@pytest.mark.parametrize("name", ["S3", "S4"])
def test_opening_scope_and_closed_boundaries(name):
    s = NIFTY
    first = expiry_frames(s, name)[START]

    def check(frame):
        return evaluate(name, s, START, s.day, frame, {})["reason"]

    close = 900 if name == "S3" else 890
    assert evaluate(name, s, close, s.day, first, {}) == {"reason": "WINDOW_BLOCKED"}
    assert evaluate(name, s, START - 1, s.day, first, {}) == {"reason": "WINDOW_BLOCKED"}
    assert evaluate(name, s, START, "2026-12-29", first, {}) == {"reason": "NOT_EXPIRY_DAY"}
    assert check(None) == "FRAME_SCOPE"
    assert check(dict(first, received_ms=s.at(START) + 10001)) == "LATE_EXPIRY_FRAME"
    assert check(dict(first, vix_bps=1551)) == "VIX_VETO"
    assert check(dict(first, vix_ms=s.at(START))) == "STALE_VIX"
    assert check(dict(first, universe_complete=False)) == "INCOMPLETE_EXPIRY_MASTER"
    assert check(dict(first, terms=first["terms"] * 2)) == "AMBIGUOUS_DATED_TERM"
    assert check(dict(first, master_ms=s.at(START) + 1)) == "INCOMPLETE_EXPIRY_MASTER"
    assert check(dict(first, books={})) == "INCOMPLETE_SCAN"
    changes = [
        (dict(minutes=279), "INCOMPLETE_OPENING"),
        (dict(received_ms=s.at(FILTER) + 10001), "INCOMPLETE_OPENING"),
        (dict(high_paise=2500000), "RANGE_VETO"),
        (dict(pre_close_paise=2430000), "PRE_MOVE_VETO"),
        (dict(vix_bps=1551), "OPENING_VIX_VETO"),
        (dict(vix_ms=s.at(FILTER) - 5001), "OPENING_VIX_VETO"),
    ]
    for bad, reason in changes:
        assert check(dict(first, opening=dict(first["opening"], **bad))) == reason
    limit = 120 if name == "S3" else 100
    boundary = dict(first["opening"], high_paise=2421600, low_paise=2400000,
                    pre_close_paise=2400000 + 240 * limit, vix_bps=1550)
    assert check(dict(first, opening=boundary, vix_bps=1550)) == "PAIR_PINNED"
    assert check(dict(first, opening=dict(boundary, high_paise=2421601))) == "RANGE_VETO"
    assert check(dict(first, opening=dict(boundary, pre_close_paise=2400001 + 240 * limit))) == "PRE_MOVE_VETO"


def test_scan_nearest_pair_lower_bound_and_replacement():
    s = NIFTY
    frames = expiry_frames(s)
    added = dict(frames[START]["terms"][3], instrument_key="NSE_FO|150",
                 contract_key="NSE_FO|150|" + s.day, strike_paise=2410000)
    state = {}
    for minute, frame in frames.items():
        frame["terms"].append(added)
        frame["books"][added["contract_key"]] = _quote(1000, frame["received_ms"])
        if minute >= 849:
            frame["books"][_cid(s)] = _quote(995, frame["received_ms"])
        state = evaluate("S3", s, minute, s.day, frame, state)
        selected = state["pair"]["CE"]["contract_key"]
        if minute < 850:
            assert selected == _cid(s)
        else:
            assert selected == added["contract_key"]
            assert state["history"] == {"CE": {}, "PE": {}}
            assert "candidate" not in state
            break


def test_causal_pivots_ignore_ties_and_reject_incomplete_pair():
    s = NIFTY
    frames = expiry_frames(s)
    old = {}
    for minute, frame in frames.items():
        old = evaluate("S3", s, minute, s.day, frame, old)
        if minute == 845:
            assert not old["history"]["CE"]["pivots"]
        if minute == 846:
            p, = old["history"]["CE"]["pivots"]
            assert p == dict(kind="high", price=1650, pivot_ms=s.at(844), confirmed_ms=s.at(846),
                             available_ms=s.at(846) + 1000)
    frames[846]["bars"][_cid(s)]["high_paise"] = 1650
    assert "candidate" not in _run(s, "S3", frames)
    del frames[851]
    assert _run(s, "S3", frames)["reason"] == "EXPIRY_SEQUENCE_GAP"


@pytest.mark.parametrize("variant", ["close", "bid"])
def test_opposite_is_required_on_both_branches(variant):
    s = NIFTY
    frames = expiry_frames(s, variant=variant)
    row = frames[861]["bars"][_cid(s, "PE")]
    row.update(low_paise=1300, close_paise=1350)
    assert _run(s, "S3", frames)["reason"] == "NO_CONFIRMED_RECLAIM"
    # A 15% decline is independently sufficient, even with a lower prior low.
    frames[858]["bars"][_cid(s, "PE")].update(high_paise=1600, close_paise=1600, low_paise=1200)
    row["close_paise"] = 1360
    assert _run(s, "S3", frames)["candidate"]["side"] == "CE"
    row["close_paise"] = 1365
    assert "candidate" not in _run(s, "S3", frames)


def test_hold_rejects_sparse_or_restarted_tape_and_a_late_dip():
    s = NIFTY
    frames = expiry_frames(s, variant="bid")
    final = frames.pop(861)
    state = _run(s, "S3", frames)
    for fault in ("drops", "sparse", "gap", "future", "snapshot", "connection", "dip", "short", "stale"):
        frame = deepcopy(final)
        tape = frame["tape"][_cid(s)]
        events = tape["events"]
        if fault == "drops":
            tape["drops"] = 1
        elif fault == "sparse":
            del events[2:5]
        elif fault == "gap":
            events[2]["sequence"] += 1
        elif fault == "future":
            events[1]["quote_ms"] = frame["received_ms"] + 1
        elif fault == "snapshot":
            events[1]["snapshot"] = True
        elif fault == "connection":
            events[3]["connection"] = "reconnect"
        elif fault == "dip":
            events[3]["bid_paise"] -= 5
        elif fault == "short":
            for i, event in enumerate(events):
                correction = len(events) - i - 1
                event["quote_ms"] += correction
                event["received_ms"] += correction
        else:
            tape["through_ms"] -= 1
        result = evaluate("S3", s, 861, s.day, frame, state)
        assert "candidate" not in result, fault
    delayed = deepcopy(final)
    delayed["bars"][_cid(s, "PE")]["received_ms"] = delayed["received_ms"] - 100
    assert evaluate("S3", s, 861, s.day, delayed, state)["reason"] == "BID_TAPE_INVALID"
    assert "candidate" not in evaluate("S3", s, 861, s.day, dict(final, variant="close"), state)


@pytest.mark.parametrize("name,limit", [("S3", 200), ("S4", 250)])
def test_no_fallback_from_bad_evidence_or_sticky_candidates(name, limit):
    s = NIFTY
    frames = expiry_frames(s, name)
    final = frames.pop(861)
    state = _run(s, name, frames)
    for change in ({"volume": limit - 1}, {"final": False}, {"volume": 0}, {"volume": True},
                   {"received_ms": final["received_ms"] + 1}, {"start_ms": final["end_ms"]}):
        damaged = deepcopy(final)
        damaged["bars"][_cid(s)].update(change)
        assert "candidate" not in evaluate(name, s, 861, s.day, damaged, state)
    fired = evaluate(name, s, 861, s.day, final, state)
    assert "candidate" in fired
    assert "candidate" not in evaluate(name, s, 861, s.day, final, fired)
    later = _later(final, 1)
    assert "candidate" not in evaluate(name, s, 862, s.day, later, fired)


def _later(frame, minutes):
    row = deepcopy(frame)
    for item in [row, *row["books"].values(), *row["bars"].values()]:
        for k in ("start_ms", "end_ms", "quote_ms", "received_ms", "vix_ms", "spot_ms", "oi_ms"):
            if k in item:
                item[k] += minutes * MINUTE
    return row


def test_climax_has_to_precede_ema_reversal():
    s = NIFTY
    frames = expiry_frames(s)
    frames[861]["bars"][_cid(s)]["volume"] = 300
    pos = dict(contract_key=_cid(s), filled_ms=s.at(859), entry_paise=500, peak_paise=1700)
    frames[861]["position"] = pos
    state = _run(s, "S3", frames)
    assert state["reason"] == "POSITION_OPEN"
    after = _later(frames[861], 1)
    after["bars"][_cid(s)].update(close_paise=1300, volume=100)
    assert evaluate("S3", s, 862, s.day, after, state)["exit_reason"] == "CLIMAX_REVERSAL"
    after["position"]["filled_ms"] = s.at(861)
    assert "exit_reason" not in evaluate("S3", s, 862, s.day, after, state)


@pytest.mark.parametrize("session", [NIFTY, SENSEX])
def test_s4_uses_the_dated_index_close_not_the_longer_segment_session(session):
    frames = expiry_frames(session, "S4")
    assert _run(session, "S4", frames)["candidate"]["side"] == "CE"
    frames[max(frames)]["expiry_ms"] = session.at(15 * 60 + 45)
    rejected = _run(session, "S4", frames)
    assert rejected["reason"] == "EXPIRY_CLOCK_MISMATCH"
    assert "candidate" not in rejected


def test_s4_earlier_high_can_trigger_without_surge_volume():
    frames = expiry_frames(NIFTY, "S4")
    frames[855]["bars"][_cid(NIFTY)]["high_paise"] = 800
    frames[861]["bars"][_cid(NIFTY)].update(close_paise=805, volume=1)
    result = _run(NIFTY, "S4", frames)
    assert result["reason"] == "PIVOT_BREAK"
    assert result["candidate"]["stop_paise"] == 465
    assert result["greeks"]["conservative_ratio"] > 1.2
    assert result["greeks"]["forward_paise"] == 2400000


@pytest.mark.parametrize("name,reason", [
    ("oi", "NO_OI_DOMINANCE"), ("old_oi", "UNVERIFIED_OI"), ("skew", "OI_CLOCK_SKEW"),
    ("rank", "THETA_RANK_UNCERTAIN"), ("book", "UNUSABLE_BOOK"),
    ("atm", "STALE_BOOK"), ("expiry", "EXPIRY_CLOCK_MISMATCH"), ("vix", "VIX_VETO")])
def test_s4_vetoes(name, reason):
    s = NIFTY
    inputs = expiry_frames(s, "S4")
    final = inputs[861]
    target = final["books"][_cid(s)]
    if name == "oi":
        target["oi"] = 10000
    elif name == "old_oi":
        target["oi_ms"] = final["received_ms"] - 240001
    elif name == "skew":
        target["oi_ms"] -= 1001
    elif name == "rank":
        final["books"][_cid(s, "PE")] = _quote(705, final["received_ms"])
    elif name == "book":
        target["ask_paise"] = target["bid_paise"] - 5
    elif name == "atm":
        final["books"][final["terms"][0]["contract_key"]]["quote_ms"] -= 1000
    elif name == "expiry":
        final["expiry_ms"] -= MINUTE
    else:
        final["vix_bps"] = 1551
    result = _run(s, "S4", inputs)
    assert result["reason"] == reason
    assert "candidate" not in result


@pytest.mark.parametrize("side", ["CE", "PE"])
def test_forward_model_against_independent_spot_formulation(side):
    from statistics import NormalDist
    forward, strike, years, sigma = 2400000, 2405000, 4200 / YEAR_SECONDS, .22
    def price(t):
        discount = math.exp(-RATE * t)
        spot = discount * forward
        vol = sigma * math.sqrt(t)
        d1 = (math.log(spot / strike) + (RATE + sigma**2 / 2) * t) / vol
        call = spot * NormalDist().cdf(d1) - strike * discount * NormalDist().cdf(d1 - vol)
        return call if side == "CE" else call + strike * discount - spot
    out = solve(forward, strike, years, price(years), side, 5)
    assert out["iv"] == pytest.approx(sigma, abs=1e-9)
    assert out["residual_ticks"] < 1e-6
    dt = 5 / YEAR_SECONDS
    assert out["theta_paise_day"] == pytest.approx((price(years-dt) - price(years+dt)) / (2*dt*365),
                                                  rel=1e-5)


@pytest.mark.parametrize("years,premium,reason", [
    (0, 500, "INVALID_GREEK_INPUT"), (300/YEAR_SECONDS, 500, "INVALID_GREEK_INPUT"),
    (math.nan, 500, "INVALID_GREEK_INPUT"), (4200/YEAR_SECONDS, math.inf, "INVALID_GREEK_INPUT"),
    (4200/YEAR_SECONDS, 2500000, "PRICE_OUTSIDE_BOUNDS"),
    (4200/YEAR_SECONDS, 500000, "IV_UNBRACKETED"),
    (4200/YEAR_SECONDS, 1e-9, "INSUFFICIENT_VEGA")])
def test_no_inverted_or_fabricated_greek_on_bad_price(years, premium, reason):
    with pytest.raises(MissingEvidence, match=reason):
        solve(2400000, 2405000, years, premium, "CE", 5)


@pytest.mark.parametrize("fault,reason", [
    ("term", "INVALID_DATED_TERM"), ("token", "PINNED_TERM_CHANGED"),
    ("book", "MISSING_OR_MISMATCHED_BOOK"), ("bar", "INCOMPLETE_OPTION_MINUTE"),
    ("impossible_atm", "IV_UNBRACKETED")])
def test_mismatched_terms_and_impossible_paired_mids(fault, reason):
    s = NIFTY
    f = expiry_frames(s, "S4")
    frame = f[861]
    if fault == "term":
        frame["terms"][3]["expiry_date"] = "2026-12-29"
    elif fault == "token":
        frame["terms"][3]["strike_paise"] += 1
    elif fault == "book":
        frame["books"][_cid(s)]["contract_key"] = _cid(s, "PE")
    elif fault == "bar":
        frame["bars"][_cid(s)]["contract_key"] = _cid(s, "PE")
    else:
        for term in frame["terms"][:2]:
            frame["books"][term["contract_key"]] = _quote(500000, frame["received_ms"])
    assert _run(s, "S4", f)["reason"] == reason


def test_position_exit_after_entry_cutoff_does_not_require_new_entry_filters():
    s = NIFTY
    f = expiry_frames(s)
    last = f[861]
    state = _run(s, "S3", f)
    for minute in range(862, 901):
        frame = _later(last, minute - 861)
        frame["position"] = dict(contract_key=_cid(s), filled_ms=s.at(861) + 12000,
                                 entry_paise=1700, peak_paise=4500)
        frame["bars"][_cid(s)]["volume"] = 1000 if minute == 899 else 100
        if minute == 900:
            frame["bars"][_cid(s)]["close_paise"] = 1300
        del frame["vix_ms"], frame["spot_ms"], frame["books"]
        state = evaluate("S3", s, minute, s.day, frame, state)
        assert "candidate" not in state
    assert state["exit_reason"] == "CLIMAX_REVERSAL"


def test_ipc_roundtrip_does_not_convert_a_close_into_a_bid_trigger():
    frames = json.loads(json.dumps(expiry_frames(NIFTY, "S3", "CE", "bid")))
    final = frames.pop("861")
    prior = _run(NIFTY, "S3", {int(m): f for m, f in frames.items()})
    final["tape"] = {}
    final["bars"][_cid(NIFTY)].update(high_paise=1750, close_paise=1700, volume=250)
    assert evaluate("S3", NIFTY, 861, NIFTY.day, final, prior)["reason"] == "BID_TAPE_INCOMPLETE"
