"""Synthetic closed frames. No feed, database or broker calls."""
from copy import deepcopy
import json
from unittest.mock import AsyncMock, Mock

import pytest

from app.option_engine.strategies import s3_reclaim as model
from app.option_engine import expiry_data, market_inputs
from app.option_engine.market import MarketCut
from app.option_engine.strategies.expiry import START
from tests.test_astra_expiry import NIFTY, SENSEX, expiry_frames


def run(s, frames):
    prior = {}
    for minute, frame in frames.items():
        before = deepcopy(prior)
        state = model.evaluate(s, minute, frame, prior)
        assert before == prior
        prior = json.loads(json.dumps(state, allow_nan=False))
        assert len(model.watched(prior)) <= 16
        assert all(len(h["bars"]) <= 20 for h in prior.get("cache", {}).values())
    return prior


def rescan_fixture():
    """One nearer call at 14:00, a second observed call enters the band at 14:10."""
    s = NIFTY
    frames = expiry_frames(s)
    first = f"NSE_FO|103|{s.day}"
    second = f"NSE_FO|111|{s.day}"
    for m, f in frames.items():
        f["terms"].append(dict(f["terms"][3], instrument_key="NSE_FO|111", contract_key=second,
                               strike_paise=2410000))
        f["books"][second] = dict(f["books"][first])
        if m > START:
            # Distinct volumes make copying from the original pin detectable.
            f["bars"][second] = dict(f["bars"][first], contract_key=second)
            f["bars"][first]["volume"] = 9000
        if m >= START + 10:
            f["books"][first].update(bid_paise=2300, ask_paise=2305)
    return frames, first, second


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("side", ["CE", "PE"])
def test_each_rule_reclaims_its_own_high_on_a_closed_bar(s, side):
    frames = expiry_frames(s, side=side)
    original = deepcopy(frames)
    state = run(s, frames)
    assert state["reason"] == "SWING_RECLAIM"
    assert state["strict_reason"] == "VOLUME_CLOSE"
    assert state["candidate"]["side"] == state["strict_candidate"]["side"] == side
    assert state["history"][side]["prior_volume"] == 20 * 100
    assert frames == original


def test_reselected_strike_uses_observed_bar_history_and_no_signal_on_the_switch():
    frames, first, second = rescan_fixture()
    switch = run(NIFTY, {m: f for m, f in frames.items() if m <= START + 10})
    assert switch["pair"]["CE"]["contract_key"] == second
    assert switch["reason"] == "PAIR_PINNED" and "candidate" not in switch
    assert len(switch["history"]["CE"]["bars"]) == 10
    assert switch["cache"][first]["bars"][-1]["volume"] == 9000
    state = run(NIFTY, frames)
    assert state["history"]["CE"]["prior_volume"] == 2000
    assert state["candidate"]["contract_key"] == state["strict_candidate"]["contract_key"] == second


@pytest.mark.parametrize("bad", ["missing", "future", "wrong", "zero", "bad_tick", "off_minute"])
def test_unpinned_gap_restarts_only_that_contract_and_never_inherits_old_strike_volume(bad):
    frames, first, second = rescan_fixture()
    f = frames[START + 5]
    row = f["bars"][second]
    if bad == "missing":
        del f["bars"][second]
    elif bad == "future":
        row["received_ms"] = f["received_ms"] + 1
    elif bad == "wrong":
        row["contract_key"] = first
    elif bad == "zero":
        row["volume"] = 0
    elif bad == "bad_tick":
        row["low_paise"] += 1
    else:
        row["end_ms"] -= 60000
    state = run(NIFTY, frames)
    assert len(state["history"]["CE"]["bars"]) == 16
    assert state["history"]["PE"]["prior_volume"] == 2000
    assert "candidate" not in state and "strict_candidate" not in state


def test_pullback_requires_prior_swing_but_not_two_lower_highs():
    frames = expiry_frames(NIFTY)
    key = f"NSE_FO|103|{NIFTY.day}"
    frames[START + 4]["bars"][key]["high_paise"] = 1400
    state = run(NIFTY, frames)
    assert state["candidate"]["side"] == "CE"
    assert state["strict_reason"] == "NO_CONFIRMED_RECLAIM"
    assert "strict_candidate" not in state


@pytest.mark.parametrize("bad", ["book", "volume", "opposite", "expiry", "vix", "tape", "clock"])
def test_challenger_does_not_bypass_existing_guards(bad):
    frames = expiry_frames(NIFTY)
    f = frames[START + 21]
    ce = f"NSE_FO|103|{NIFTY.day}"
    pe = f"NSE_FO|102|{NIFTY.day}"
    if bad == "book":
        del f["books"][ce]
    elif bad == "volume":
        f["bars"][ce]["volume"] = 199
    elif bad == "opposite":
        f["bars"][pe].update(low_paise=1300, close_paise=1350)
    elif bad == "expiry":
        f["expiry"] = "2026-12-29"
    elif bad == "vix":
        f["vix_bps"] = 1551
    elif bad == "tape":
        f["variant"] = "bid"
    else:
        f["received_ms"] = f["end_ms"] + 10001
    state = run(NIFTY, frames)
    assert "candidate" not in state and "strict_candidate" not in state


def test_watch_is_limited_by_live_read_cap_including_far_pins():
    terms = {}
    pair = {}
    for side, sign in (("CE", 1), ("PE", -1)):
        for i in range(1, 25):
            key = f"{side}-{i}"
            terms[key] = dict(side=side, contract_key=key, strike_paise=2400000 + sign * 5000 * i)
            pair[side] = terms[key]
    selected = set(model._select(terms, 2400000, pair))
    assert selected == {f"{side}-{i}" for side in pair for i in [1, 2, 3, 4, 5, 6, 7, 24]}


def test_no_carry_on_duplicate_or_skipped_cut():
    frames = expiry_frames(NIFTY)
    prior = model.evaluate(NIFTY, START, frames[START], {})
    assert model.evaluate(NIFTY, START, frames[START], prior)["reason"] == "DUPLICATE_OPENING"
    assert model.evaluate(NIFTY, START + 2, frames[START + 2], prior)["reason"] == "EXPIRY_SEQUENCE_GAP"


@pytest.mark.asyncio
async def test_live_frame_omits_a_missing_optional_bar_without_losing_the_pinned_pair(monkeypatch):
    frames, first, optional = rescan_fixture()
    prior = model.evaluate(NIFTY, START, frames[START], {})
    assert optional in model.watched(prior)
    f = frames[START + 1]
    db = Mock()
    db.options_1m.find.return_value.sort.return_value.to_list = AsyncMock(return_value=[])
    terms = [dict(t, expiry=NIFTY.day) for t in f["terms"]]
    book = dict(terms=terms, session=NIFTY.day, symbol=NIFTY.symbol, expiry=NIFTY.day,
                known_ms=f["master_ms"], future=None)
    cut = MarketCut(db, NIFTY, START + 1, book)
    ticks = {NIFTY.index_key: dict(last_price=f["spot_paise"] / 100, ts=cut.now),
             expiry_data.VIX: dict(last_price=15, ts=cut.now)}
    observed = {}
    for term in prior["pair"].values():
        key = term["contract_key"]
        ticks[term["instrument_key"]] = dict(received_ts=cut.now - 100, ingest_ts=cut.now,
                                              best_bid_price=13.5, best_ask_price=13.55,
                                              best_bid_quantity=650, best_ask_quantity=650)
        bar = f["bars"][key]
        observed[key] = [dict(key=key, end_ms=cut.end, received_ms=bar["received_ms"],
                              volume=bar["volume"], final=True,
                              **{p: bar[p + "_paise"] for p in ("open", "high", "low", "close")})]
    monkeypatch.setattr(expiry_data, "_ticks", AsyncMock(return_value=ticks))
    monkeypatch.setattr(market_inputs, "prefixes", AsyncMock(return_value=observed))
    frame = await expiry_data._frame(cut, model.watched(prior))
    assert set(frame["bars"]) == set(observed) and optional not in frame["bars"]
    state = model.evaluate(NIFTY, START + 1, frame, prior)
    assert state["reason"] == "NO_SWING_RECLAIM"
    assert state["cache"][first]["bars"][-1]["volume"] == 9000
    assert optional not in state["cache"]
