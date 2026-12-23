"""P1 controls. Both indices, generated data and a disposable store only."""

from copy import deepcopy
import json
from unittest.mock import AsyncMock

import pytest

from app.option_engine import (expiry_data, lab, live_view, observer, policy,
                               shadow, shadow_inputs, shadow_store)
from app.option_engine.config import SHARED_JOURNAL, SHARED_FLAG, shadow_enabled
from app.option_engine.observation_store import report
from app.option_engine.sample import sample
from app.option_engine.terms import MissingEvidence
from app.routers import astra_lab
from tests import test_astra_phase_j_signals as matrix
from tests import test_astra_local_matrix as local_matrix
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_shared_observer import database, isolated

FLAG = "ALPHAFORGE_ASTRA_SHADOW"


@pytest.fixture(params=[NIFTY, SENSEX], ids=["NIFTY", "SENSEX"])
def s(request):
    return request.param


def raw(s, minute, *offers):
    now = s.at(minute) + observer._wake(minute)
    return dict(minute=minute, expiry=s.day, decision_ms=now,
                signals=[dict(signal_id=f"{name}-{side}-{minute}", strategy=name, side=side,
                              contract_key=s.study.segment + "|" + name[1] + "|" + s.day,
                              decision_ms=now) for name, side in offers])


def context(s, row, **patch):
    m = row["minute"]
    now = s.at(m) + 10_000
    market = dict(symbol=s.symbol, session=s.day, expiry=s.day, minute=m, received_ms=now,
                  vix_bps=1430, vix_ms=now-100, members=5, above=4, gap_bps=0, range_bps=38,
                  basket=["version", "1", "2", "3", "4", "5"], pair="pair", pair_paise=10100,
                  reference_paise=10000, future_key="front", oi=100, oi_ms=now, future_close=10000)
    market.update(patch)
    return dict(market=market, liquidity={o["signal_id"]: None for o in row["signals"]})


def trend(s, minute=610):
    state = {}
    for m in range(minute-5, minute):
        r = raw(s, m)
        state, _ = shadow.decide(s, state, r, context(s, r))
    return state


def test_priority_conflict_cooldown_and_preserved_sources(s):
    old = trend(s)
    r = raw(s, 610, ("S1", "CE"), ("S5", "CE"), ("S2", "PE"), ("S6", "PE"))
    original = deepcopy(r)
    data = context(s, r, oi=80, future_close=10200, pair_paise=11000)
    state, vote = shadow.decide(s, old, r, data)
    assert vote["selected_id"] == "S1-CE-610"
    assert {"TREND_EXPANSION", "STRADDLE_EXPANSION", "SHORT_COVERING_PROXY"} <= set(vote["flags"])
    assert {o["strategy"]: o["reason"] for o in vote["decisions"]} == {
        "S1": "WOULD_SELECT", "S5": "SAME_SIDE_CONFIRMATION", "S6": "TREND_VETO", "S2": "BREADTH_CONFLICT"}
    assert r == original and not old["cooldowns"]
    assert shadow.decide(s, old, dict(r, signals=r["signals"][::-1]), data)[1] == vote
    cfg = policy.settings(dict(enabled=list(policy.ARMS), priority=["S5","S4","S3","S2","S1","S6"]))
    assert shadow.decide(s, old, r, data, cfg=cfg)[1]["selected_id"] == "S5-CE-610"
    with pytest.raises(MissingEvidence, match="SHADOW_CLOCK"):
        shadow.decide(s, state, r, data)
    later = raw(s, 611, ("S1", "CE"))
    _, next_vote = shadow.decide(s, state, later, context(s, later))
    assert next_vote["decisions"][0]["reason"] == "SHADOW_COOLDOWN"
    assert "SHORT_COVERING_SQUEEZE" not in next_vote["flags"]


def test_unknown_gaps_ties_and_no_stale_confirmation(s):
    r = raw(s, 610, ("S2","CE"), ("S2","PE"))
    _, vote = shadow.decide(s, {}, r, context(s, r, above=3))
    assert vote["selected_id"] is None and {o["reason"] for o in vote["decisions"]} == {"BREADTH_CONFLICT"}
    _, no_book = shadow.decide(s, {}, r, dict(context(s, r), liquidity={}))
    assert {o["reason"] for o in no_book["decisions"]} == {"BOOK_UNAVAILABLE"}
    old = trend(s)
    offer = raw(s, 610, ("S1", "CE"))
    for damage in ({"session": "2025-01-01"}, {"expiry":"2027-01-01"}, {"vix_ms":s.at(611)},
                   {"members":4}, {"received_ms":s.at(610)+10001}, {"pair":"rotated"}, {"basket":["rotated"]}):
        _, result = shadow.decide(s, old, offer, context(s, offer, **damage))
        assert not result["selected_id"] and "TREND_EXPANSION" not in result["flags"]
    skipped = raw(s, 612, ("S1","CE"))
    _, unknown = shadow.decide(s, old, skipped, context(s, skipped))
    assert unknown["gap"] and unknown["issue"] == "NO_FRESH_REGIME" and not unknown["selected_id"]
    with pytest.raises(MissingEvidence, match="DUPLICATE_SIGNAL"):
        shadow.decide(s, old, dict(offer, signals=offer["signals"]*2), context(s, offer))


def test_market_categories_and_sixth_strategy(s):
    r = raw(s, 610, ("S6","PE"))
    _, base = shadow.decide(s, {}, r, context(s, r, above=2))
    assert base["selected_id"] == "S6-PE-610"
    for damage, flag, reason in [
        (dict(pair_paise=9700), "RANGE_THETA_BLEED", "RANGE_VETO"),
        (dict(vix_bps=2001), "HIGH_VIX_EVENT", "HIGH_VIX_VETO"),
    ]:
        _, record = shadow.decide(s, {}, r, context(s, r, **damage))
        assert flag in record["flags"] and record["decisions"][0]["reason"] == reason
    gap = raw(s, 610, ("S5","CE"))
    _, result = shadow.decide(s, trend(s), gap, context(s, gap, gap_bps=-90, oi=90, future_close=9500))
    assert {"GAP_DOWN", "LONG_UNWINDING_PROXY"} <= set(result["flags"])
    assert result["decisions"][0]["reason"] == "GAP_VETO"
    _, untimed = shadow.decide(s, trend(s), gap, context(s, gap, oi_ms=None, oi=90, future_close=9500))
    assert "LONG_UNWINDING_PROXY" not in untimed["flags"]


def test_expiry_independent_and_gap_sensitive(s):
    first = raw(s, 840)
    opening = dict(received_ms=s.at(835)+2000)
    state, _ = shadow.decide(s, {}, first, dict(opening={"S3": opening, "S4": opening}))
    for m in (841,842):
        r = raw(s, m, ("S3", "CE"), ("S4", "CE"))
        data = dict(expiry_sources=["S3", "S4"],
                    expiry_vix=dict(ts=r["decision_ms"]-250, received_ms=r["decision_ms"]-50, bps=1400),
                    liquidity={o["signal_id"]: None for o in r["signals"]})
        _, check = shadow.decide(s, state, r, data)
        assert check["selected_id"] == ("S3-CE-841" if m == 841 else None)
        data["expiry_vix"]["ts"] = s.at(m+1)
        assert not shadow.decide(s, state, r, data)[1]["selected_id"]


def test_expiry_filters_do_not_borrow_evidence(s):
    first = raw(s, 840)
    # A 1.1% pre-move is within the S3 limit but fails the S4 limit.
    start, end, arm = s.at(555), s.at(835), s.at(840)
    opening = dict(start_ms=start, end_ms=end, minutes=280, complete=True, received_ms=end+100,
                   pre_end_ms=arm, pre_received_ms=arm+50, open_paise=10000, high_paise=10050,
                   low_paise=10000, close_paise=10050, pre_close_paise=10110, vix_bps=1400, vix_ms=end)
    frame = dict(symbol=s.symbol, session=s.day, expiry=s.day, end_ms=arm, received_ms=arm+10000,
                 opening=opening, vix_ms=arm+9900, vix_bps=1400)
    evidence = {}
    shadow_inputs._expiry(s, first, {"S3": frame, "S4": frame}, evidence)
    assert list(evidence["opening"]) == ["S3"]
    state, _ = shadow.decide(s, {}, first, evidence)
    r = raw(s, 841, ("S3", "CE"), ("S4", "CE"))
    vix = dict(ts=r["decision_ms"]-250, received_ms=r["decision_ms"]-50, bps=1400)
    data = dict(expiry_vix=vix, expiry_sources=["S3", "S4"],
                liquidity={o["signal_id"]: None for o in r["signals"]})
    _, vote = shadow.decide(s, state, r, data)
    assert [o["reason"] for o in vote["decisions"]] == ["WOULD_SELECT", "MISSING_EXPIRY_CONTEXT"]
    _, no_s3 = shadow.decide(s, state, r, dict(data, expiry_sources=["S4"]))
    assert not no_s3["selected_id"]


def test_measured_regime_and_exact_clock(s):
    m, frame = list(scenario("S6", s))[-1]
    at = frame["received_ms"]
    opening = dict(index_key=s.index_key, ts=s.at(556), received_ms=s.at(556), open=100, prior_close=99)
    ticks = {expiry_data.VIX:dict(ts=at-200,received_ts=at-100,ingest_ts=at,last_price=14.512)}
    row = shadow_inputs.metrics(s, m, s.day, frame, opening, ticks, local=False)
    assert row["gap_bps"] == 102 and row["vix_bps"] == 1452 and row["members"] == 5
    assert row["received_ms"] == at and row["pair"].count(s.day)==2
    ticks[expiry_data.VIX]["ingest_ts"] = at+1
    with pytest.raises(MissingEvidence, match="STALE_VIX"):
        shadow_inputs.metrics(s, m, s.day, frame, opening, ticks, local=False)


def test_offline_trace_is_additive_and_priority_validated():
    tape = sample()
    original = lab.replay(tape)
    compared = lab.replay(tape, shadow=True)
    routing = compared.pop("routing")
    assert {r["symbol"] for r in routing} == {"NIFTY","SENSEX"} and original == compared
    assert {o["source_id"] for r in routing for o in r["decisions"]} == {
        r["source_id"] for r in original["receipts"] if r["kind"] == "signal"}
    for r in routing:
        earlier = lab.replay(tape, as_of_ms=r["decision_ms"]-1, shadow=True)
        assert all(x["decision_ms"]<r["decision_ms"] for x in earlier["routing"])
    for order in ([], ["S1"] * 6, ["S1","S2"], list(policy.ARMS)+["S9"], "S1", None):
        with pytest.raises(MissingEvidence, match="INVALID_PRIORITY"):
            policy.settings(dict(priority=order))
    assert "priority" not in policy.settings()
    req = json.dumps(dict(tape=tape, shadow=True, settings=dict(priority=list(policy.ARMS)))).encode()
    assert json.loads(astra_lab.compute(req).body)["routing"][0]["priority"] == list(policy.ARMS)
    with pytest.raises(MissingEvidence, match="CHECKPOINT_MISMATCH"):
        lab.replay(tape, dict(priority=list(policy.ARMS)), checkpoint=original["checkpoint"])


@pytest.mark.asyncio
@pytest.mark.parametrize("name", policy.ARMS)
@pytest.mark.parametrize("side", ["CE", "PE"])
async def test_real_observer_saves_separate_replayable_votes(database, monkeypatch, isolated, tmp_path, s, name, side):
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    await matrix.test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, name, side)
    raw_key = observer.identity(s)
    table = database[SHARED_JOURNAL]
    primary = await table.find_one({"_id": raw_key})
    study = await table.find_one({"_id": shadow_store.key(s, False)})
    assert len(study["steps"]) == len(primary["steps"])
    through = primary["steps"][-1]["result"]["decision_ms"]
    raw_report = report(s, primary, through, verify=True)
    ident = raw_report["signals"][0]["signal_id"]
    past = shadow_store.summary(s, primary, study, through-1, local=False)
    assert not past["decisions"]
    view = await live_view.load(database, s, through)
    lane = view["shadow"]["lanes"][0]
    assert lane["status"] == "VERIFIED" and lane["decisions"][0]["signal_id"] == ident
    assert lane["compared_minutes"] == lane["raw_minutes"] == len(primary["steps"])
    assert lane["unmatched"] == [] and any(e["signal_id"] == ident for e in view["events"])
    await table.update_one({"_id":study["_id"]},{"$set":{"steps.0.decision.selected_id":"changed"}})
    damaged = await live_view.load(database, s, through)
    assert damaged["shadow"]["lanes"][0]["status"] == "UNAVAILABLE"
    assert damaged["events"] == view["events"]
    monkeypatch.delenv(FLAG)
    assert "shadow" not in await live_view.load(database, s, through)
    assert await table.find_one({"_id":raw_key}) == primary


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["S1", "S2", "S4"])
async def test_local_candidate_never_confirms_its_strict_peer(database, monkeypatch, isolated, tmp_path, s, name):
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    await local_matrix.test_independent_journals(database, isolated, monkeypatch, tmp_path,
                                                 s, name, "PE", True)
    view = await live_view.load(database, s, s.at(900))
    strict, local = view["shadow"]["lanes"]
    assert strict["status"] == local["status"] == "VERIFIED"
    assert strict["mode"] == "strict" and not strict["decisions"]
    assert local["mode"] == "local_ws_v1" and len(local["decisions"]) == 1
    assert local["decisions"][0]["signal_id"].startswith(observer.identity(s, local=True))


@pytest.mark.asyncio
async def test_failure_cannot_block_raw_observation(database, monkeypatch, s):
    monkeypatch.setenv(SHARED_FLAG,"1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW","1")
    monkeypatch.delenv(FLAG, raising=False)
    assert not shadow_enabled()
    save = AsyncMock(side_effect=RuntimeError("shadow unavailable"))
    monkeypatch.setattr(shadow_store, "record", save)
    for minute in (590,591):
        if minute==591:
            monkeypatch.setenv(FLAG,"1")
        assert await observer.observe_once(database, s, None, lambda:s.at(minute)+20_000)
    assert save.await_count==1
    doc = await database[SHARED_JOURNAL].find_one({"_id": observer.identity(s)})
    assert len(doc["steps"])==2 and report(s,doc,s.at(592),verify=True)["status"]=="OBSERVED"


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", [None, "future", "wrong_expiry", "thin", "stale_vix"])
async def test_live_path_with_dated_books(database, monkeypatch, isolated, tmp_path, s, damage):
    for flag in (SHARED_FLAG, FLAG, "ALPHAFORGE_ASTRA_LIVE_VIEW"):
        monkeypatch.setenv(flag, "1")
    monkeypatch.delenv("ALPHAFORGE_ASTRA_LOCAL_WS", raising=False)
    book, first, last = await matrix._directional(database, s, "S6", "CE", False, monkeypatch, tmp_path)
    for term in book["terms"]:
        term["lot_size"] = 10
    for minute in range(first, last+1):
        at = s.at(minute) + 10000
        normal = dict(source="upstox_ws_v3", initial_snapshot=False, ts=at-100, received_ts=at-50)
        await database.ticks.insert_one(dict(normal, instrument_key=expiry_data.VIX, last_price=13.0,
                                             ingest_ts=at + int(damage == "stale_vix")))
        if minute == last:
            await database.ticks.insert_many([dict(
                normal, instrument_key=term["instrument_key"], contract_key=term["contract_key"],
                expiry_date="2027-01-01" if damage == "wrong_expiry" else s.day,
                ingest_ts=at + int(damage == "future"), best_bid_price=100.0, best_ask_price=100.05,
                best_bid_quantity=100, best_ask_quantity=1 if damage == "thin" else 100,
            ) for term in book["terms"]])
        assert await observer.observe_once(database, s, book, lambda: s.at(minute)+20000)
    view = await live_view.load(database,s,s.at(last+1))
    lane = view["shadow"]["lanes"][0]
    signal, = [e for e in view["events"] if e["signal_id"]]
    assert lane["decisions"][0]["signal_id"] == signal["id"]
    if damage:
        expected = "STALE_VIX" if damage=="stale_vix" else "BOOK_UNAVAILABLE"
        assert lane["decisions"][0]["reason"] == expected
        assert not lane["latest"]["selected_id"]
    else:
        assert lane["latest"]["selected_id"] == signal["id"], lane
        assert lane["latest"]["eligibility"]["S6"]["CE"] == "REGIME_ELIGIBLE"
        assert lane["latest"]["metrics"]["members"] == 5
