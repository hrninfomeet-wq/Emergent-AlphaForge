"""Causality and decision gates, with no market-data or broker dependency."""
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from bson.int64 import Int64

from app import book_paper
from app.book_pressure import SYMBOLS, window, assess, permitted

DAY = "2026-12-16"
T = int(datetime.fromisoformat(DAY+"T11:25:00+05:30").timestamp()*1000)


def streams(symbol, side):
    index, _ = SYMBOLS[symbol]
    price, lot = (25800, 65) if symbol == "NIFTY" else (84000, 20)
    sign = 1 if side == "CE" else -1
    spot, legs, terms = [], {}, {}
    for option in ("CE","PE"):
        terms[option] = dict(strike=price, instrument_key="FO|"+option, underlying_key=index,
                             option_type=option, lot_size=lot, expiry="2026-12-17")
        legs[option] = []
    for i in range(31):
        stamp = Int64(T-30000+i*1000)
        base = dict(ingest_ts=stamp, received_ts=Int64(stamp-65), source="upstox_ws_v3",
                    stream_connection="a",initial_snapshot=False)
        spot.append(dict(base,instrument_key=index,last_price=price*(1+sign*(i-30)*.000012)))
        for o in terms:
            bid = round(200 + (i-30)*(.10 if side==o else -.10),2)
            legs[o].append(dict(base,instrument_key=terms[o]["instrument_key"],
                           best_bid_price=bid,best_ask_price=bid+.10,
                           best_bid_quantity=lot*4,best_ask_quantity=lot*3,
                           volume_traded_today=lot*(10+i*4),
                           market_depth=[dict(bid_quantity=lot*4,ask_quantity=lot*3)]*5))
    return spot,legs,terms


@pytest.mark.parametrize("symbol", SYMBOLS)
@pytest.mark.parametrize("side", ["CE", "PE"])
def test_decision_is_invariant_to_later_spikes(symbol,side):
    spot,legs,terms=streams(symbol,side)
    before=assess(symbol,spot,legs,terms,T)
    assert before["reason"]=="signal" and before["side"]==side
    assert before["stop"] < before["ask"] < before["limit"] < before["target1"] < before["target2"]
    def clean(series, is_spot=False):
        future=dict(series[-1],ingest_ts=T+1,last_price=.05,best_bid_price=0)
        return window([future]+series,series[0]["instrument_key"],T,"a",spot=is_spot)
    assert assess(symbol,clean(spot,True),{s:clean(l) for s,l in legs.items()},terms,T)==before


def test_suppression_and_contract_integrity():
    spot,legs,terms=streams("SENSEX","PE")
    def reason():
        return assess("SENSEX",spot,legs,terms,T)["reason"]
    assert reason()=="signal"
    legs["CE"][-1]["best_ask_price"]=202.25
    legs["CE"][-1]["best_bid_price"]=202.15
    assert reason()=="opposite_not_fading"
    legs["PE"][-1]["best_bid_price"]=199.5
    assert reason()=="bid_not_holding"
    for p in spot:
        p["last_price"]=84000
    assert reason()=="sideways"
    legs["PE"][-1]["volume_traded_today"]=1
    assert reason()=="participation"
    terms["CE"]["expiry"]="2026-12-24"
    assert reason()=="contract_mismatch"


@pytest.mark.parametrize("patch", [dict(received_ts=T+1), dict(stream_connection="b"),
                                  dict(initial_snapshot=True), dict(best_ask_price=1)])
def test_broken_or_reconnected_window_rejected(patch):
    _,legs,terms=streams("NIFTY","CE")
    legs["CE"][-1].update(patch)
    assert not window(legs["CE"],terms["CE"]["instrument_key"],T,"a")


def test_locks_and_no_backfill():
    closed=dict(state="closed",net=-300,ended_ms=T-180000)
    assert permitted([closed],T) is None
    assert permitted([closed],T-1)=="cooldown"
    assert permitted([dict(closed,net=-1500)],T)=="daily_lock"
    assert permitted([dict(closed,state="unknown")],T)=="unknown_lock"
    assert permitted([dict(closed,state="open")],T)=="in_trade"


def test_after_daily_lock_keep_observation_without_creating_attempt(monkeypatch):
    db=MagicMock()
    db.book_paper_checks.find_one.return_value=None
    monkeypatch.setattr(book_paper,"clock",lambda:T+300)
    monkeypatch.setattr(book_paper,"observe",lambda *args:{"reason":"signal","pressure":.2})
    book_paper.record(db,DAY,"SENSEX",T,[dict(state="missed",ended_ms=T-200000)]*4)
    doc=db.book_paper_checks.insert_one.call_args.args[0]
    assert doc["reason"]=="daily_lock" and doc["observation"]["reason"]=="signal"
    assert "trade" not in doc


def test_evidence_never_reappends_previously_consumed_receipt(monkeypatch):
    db=MagicMock()
    row=dict(state="pending",last_ms=T,contract={"instrument_key":"FO|CE"})
    db.book_paper_checks.find.return_value=[dict(_id="test",trade=row)]
    monkeypatch.setattr(book_paper,"tape",lambda *args:[{"ingest_ts":t} for t in [T,T+100,T+300]])
    monkeypatch.setattr(book_paper,"advance",lambda *args:dict(row,state="missed",ended_ms=T+100))
    book_paper.evaluate_active(db,T+1000)
    change=db.book_paper_checks.update_one.call_args.args[1]
    assert [s["ingest_ts"] for s in change["$push"]["samples"]["$each"]]==[T+100]


def test_signal_replays_from_frozen_inputs_even_after_ticks_change(monkeypatch):
    spot,legs,terms=streams("SENSEX","PE")
    key=SYMBOLS["SENSEX"][0]
    db=MagicMock()
    db.book_paper_checks.find_one.return_value=None
    db.premium_forward_quotes.find.return_value.sort.return_value.limit.return_value=[
        dict(t,quote_ms=T-1200,received_ms=T-1100,sampled_ms=T-1000) for t in terms.values()]
    def contracts(q,projection):
        result=MagicMock()
        result.limit.return_value=[terms[q["side"]]]
        return result
    db.option_contracts.find.side_effect=contracts
    monkeypatch.setattr(book_paper,"clock",lambda:T+300)
    monkeypatch.setattr(book_paper,"tape",lambda db,k,*args:spot if k==key else legs[k.split("|")[1]])
    book_paper.record(db,DAY,"SENSEX",T,[])
    doc=db.book_paper_checks.insert_one.call_args.args[0]
    frozen=doc["input_window"]
    assert "input_window" not in doc["trade"] and set(frozen["receipts"])=={"PE","CE"}
    spot[-1]=dict(spot[-1],last_price=99999)
    replay=assess("SENSEX",frozen["spot"],frozen["legs"],frozen["terms"],T)
    assert replay["reason"]=="signal" and all(doc[k]==v for k,v in replay.items())
