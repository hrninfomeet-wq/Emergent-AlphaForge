from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from bson import BSON

from app.option_engine.config import Session, REFERENCE, MINUTE
from app.option_engine.terms import MissingEvidence, freeze
from app.option_engine.evidence import index_bar, option_bar, recorder_manifest


def market(s):
    at = s.at(557)
    spot = 25100 if s.symbol == "NIFTY" else 82500
    leg = 63 if s.symbol == "NIFTY" else 170
    pair = {"strike": spot}
    terms = []
    for num, side in enumerate(("CE", "PE")):
        key = f"{s.study.segment}|{900 + num}"
        pair[side.lower()] = dict(instrument_key=key, ltp=leg)
        terms.append(dict(underlying=s.symbol, underlying_key=s.index_key, side=side, strike=spot,
                          expiry_date=s.day, instrument_key=key, source="current_option_contract",
                          lot_size=65 if s.symbol == "NIFTY" else 20, first_seen_at=at - 2000,
                          master_snapshot_at=at - 1000, weekly=True))
    return dict(instrument=s.symbol, underlying_key=s.index_key, expiry_date=s.day, source="upstox_rest_v2",
                requested_expiry_date=s.day, captured_at_ms=at, received_at_ms=at + 100,
                ts=at, session_date=s.day, strikes=[pair], strike_count=1), terms


@pytest.mark.parametrize("symbol,day", [("NIFTY","2026-12-22"),("SENSEX","2026-12-24"),
                                         ("NIFTY","2026-12-29"),("SENSEX","2026-12-31"),
                                         ("NIFTY","2026-12-21")])
def test_dated_expiry_not_weekday_or_weekly_flag(symbol, day):
    s = Session(symbol, day)
    chain, master = market(s)
    for term in master:
        term["weekly"] = False
    master += [{**r, "expiry_date":"2027-01-05"} for r in master]
    assert [t["expiry"] for t in freeze(s,chain,master)["contracts"]] == [day, day]
    with pytest.raises(MissingEvidence, match="NOT_CURRENT_EXPIRY"):
        freeze(s, {**chain,"expiry_date":"2027-01-05"}, master)
    with pytest.raises(MissingEvidence, match="NOT_CURRENT_EXPIRY"):
        freeze(s, chain, master[2:])


@pytest.mark.parametrize("fault", ["late", "other_venue", "wrong_side", "duplicate", "dated_alias",
                                   "partial", "late_master", "unknown", "missing", "other_expiry"])
def test_reject_ambiguous_or_future_evidence(fault):
    s = Session("NIFTY", "2026-12-22")
    chain, rows = market(s)
    if fault == "late": chain["received_at_ms"] += 10001
    if fault == "duplicate": rows.append(rows[0])
    if fault == "other_venue": rows[0]["instrument_key"] = "BSE_FO|900"
    if fault == "wrong_side": rows[0]["side"] = "PE"
    if fault == "dated_alias": rows[0]["contract_key"] = "NSE_FO|900|2027-01-05"
    if fault == "partial": chain["strike_count"] += 1
    if fault == "late_master": rows[0]["master_snapshot_at"] = s.at(559)
    if fault == "unknown": rows[0]["source"] = "expired_option_contract"
    if fault == "missing": rows.pop()
    if fault == "other_expiry": chain["requested_expiry_date"] = "2026-12-29"
    with pytest.raises(MissingEvidence):
        freeze(s, chain, rows)


def test_receipt_time_and_previous_revision():
    s = Session("SENSEX","2026-12-24")
    term = freeze(s, *market(s))["contracts"][0]
    end = s.at(REFERENCE)
    candle = dict(ts=end-MINUTE, instrument=s.symbol, close=75000, available_ms=end+100,
                  bar_status="final", bar_revision=1)
    assert index_bar(s, {**candle,"available_ms":end+11000,"bar_history":[candle]},
                     end-MINUTE, end+10000)["revision"] == 1
    row = dict(underlying=s.symbol, instrument_key=term["instrument_key"], expiry_date=s.day,
               contract_key=term["contract_key"], strike=term["strike"], side="CE", open=170, low=160,
               high=180, close=175, ts=end-MINUTE, bar_end_ts=end, volume=40,
               last_retrieved_at=datetime.fromtimestamp((end+10000)/1000, timezone.utc))
    assert option_bar(s,term,row,end-MINUTE,end+10000)["close_paise"] == 17500
    stored = BSON.encode(candle).decode()
    assert index_bar(s, stored, end-MINUTE, end+10000)["available_ms"] == end+100
    chain, rows = market(s)
    assert freeze(s, BSON.encode(chain).decode(), rows)["received_ms"] == chain["received_at_ms"]
    for fault in (dict(last_retrieved_at=end+10001), dict(expiry_date="2027-01-07"),
                  dict(close=float("nan")), dict(volume=0), dict(ts=end), dict(side="PE")):
        with pytest.raises(MissingEvidence):
            option_bar(s,term,{**row,**fault},end-MINUTE,end+10000)


def test_strike_cap_is_frozen_before_outcome_and_independent_of_query_order():
    s = Session("SENSEX", "2026-12-24")
    chain, template = market(s)
    rows, strikes = [], []
    for n in range(14):
        strike = 81000 + n * 100
        pair = {"strike":strike}
        for i, t in enumerate(template):
            key = "BSE_FO|" + str(1000 + 2*n+i)
            rows.append({**t, "instrument_key":key, "strike":strike})
            pair[t["side"].lower()] = dict(instrument_key=key, ltp=175+n)
        strikes.append(pair)
    chain.update(strikes=strikes, strike_count=len(strikes))
    result = freeze(s, chain, rows)
    assert result["candidates"] == {"CE":14, "PE":14}
    assert len(result["contracts"]) == 20
    assert max(t["strike"] for t in result["contracts"]) == 81900
    chain["strikes"].reverse()
    assert freeze(s, chain, list(reversed(rows))) == result


@pytest.mark.asyncio
async def test_recorder_is_read_only_different_cohort():
    s = Session("NIFTY","2026-12-22")
    source = AsyncMock()
    source.find_one.side_effect = [dict(kind="universe", session=s.day, symbol=s.symbol,
                                        expiry="2027-01-05", recorded_ms=s.at(558)), None]
    assert (await recorder_manifest(SimpleNamespace(astra_s5_capture=source),s,s.at(561)))["status"] == "NOT_DTE0"
    assert [call[0] for call in source.mock_calls] == ["find_one","find_one"]
