"""Determinism, evidence gates and non-execution boundaries. No provider calls."""
import ast
from copy import deepcopy
from pathlib import Path

import pytest
from bson import BSON

from app.option_engine.config import AUDIT_FLAG, CAPTURE_FLAG, FLAG, FIRST_SIGNAL, REFERENCE, END
from app.option_engine.kernel import AUDIT, GATED, arbitrate, reduce_step
from app.option_engine.terms import MissingEvidence
from .test_option_engine import NIFTY, Tape, bson_copy


@pytest.fixture(autouse=True)
def observer(monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.setenv(AUDIT_FLAG, "1")
    monkeypatch.delenv(CAPTURE_FLAG, raising=False)


@pytest.mark.asyncio
async def test_prefix_and_restart_even_after_configuration_change(monkeypatch):
    db = Tape()
    snapshots = []
    for minute in range(REFERENCE, FIRST_SIGNAL+1):
        price = 110 if minute == FIRST_SIGNAL else None
        assert await db.record(minute, price, price)
        snapshots.append((db.now, db.read()))
        assert not await db.record(minute, 999, 999)
        if minute == REFERENCE+2:
            saved = bson_copy(db.journal.doc)
            db = Tape()
            db.journal.doc = saved
            monkeypatch.delenv(AUDIT_FLAG)
    for cut, recorded in snapshots:
        assert db.read(cut) == recorded
        assert db.read(cut, False)["audit"] == recorded["audit"]
        assert all(a["decision_ms"] <= cut and a["version"] == AUDIT for a in recorded["audit"])
    end = db.read()
    assert len({a["id"] for a in end["audit"]}) == 3*len(snapshots)
    assert [a["kind"] for a in end["audit"][-3:]] == ["market","regime","arbitration"]
    result = end["audit"][-1]
    assert result["reason"] == "SIDE_CONFLICT" and result["side"] is None
    assert {c["id"] for c in result["candidates"]} == {e["id"] for e in db.signals}
    assert len(db.signals) == 2
    assert result["reasons"]["S1"] == "MISSING_FIXED_PAIR_FUTURES"
    assert result["reasons"]["S6"] == "MISSING_DATED_BREADTH"
    assert all(result["reasons"][k] == v for k,v in GATED.items())
    db.journal.doc["steps"][-1]["audit"][-1]["reason"] = "CHANGED"
    assert db.read(cut-1) == snapshots[-2][1]
    with pytest.raises(MissingEvidence, match="AUDIT_DIVERGED"):
        db.read()


@pytest.mark.asyncio
async def test_disabled_session_stays_v2_only_and_unrelated_recorder_is_inert(monkeypatch):
    monkeypatch.delenv(AUDIT_FLAG)
    db = Tape()
    await db.record(REFERENCE)
    monkeypatch.setenv(AUDIT_FLAG,"1")
    await db.record(REFERENCE+1)
    assert "audit" not in db.read() and "kernel" not in db.journal.doc["state"]
    packet = dict(db.journal.doc["steps"][0]["packet"], kernel_version="future")
    with pytest.raises(MissingEvidence, match="UNKNOWN_KERNEL"):
        reduce_step(NIFTY,None,packet)


def test_conflicts_duplicates_and_order_independence():
    first = dict(id="a",strategy="S1",side="CE")
    second = dict(id="b",strategy="S5",side="CE")
    assert arbitrate([first, second, first]) == arbitrate([second, first, first])
    assert arbitrate([first, second])["reason"] == "SAME_SIDE_CONFIRMATION"
    assert arbitrate([first, first])["duplicates"] == 1
    assert arbitrate([])["reason"] == "NO_CANDIDATE"
    with pytest.raises(MissingEvidence, match="CANDIDATE_ID_COLLISION"):
        arbitrate([first,dict(first,side="PE")])


def frame(minute):
    end = NIFTY.at(minute)
    def leg(i,side,price,vwap):
        key = f"NSE_FO|{i}"
        return dict(strike=25000, side=side, key=key, contract_key=key+"|"+NIFTY.day, volume=30,
                    close=price, vwap=vwap, delta_bps=5500 if side=="CE" else -5500)
    return dict(schema="sealed-5m-v1", symbol=NIFTY.symbol, session=NIFTY.day, expiry=NIFTY.day,
                end_ms=end, received_ms=end+1500, minutes=list(range(minute-4,minute+1)),
                vix_bps=1500, basket="sample-v1", members=[
                    dict(key=str(i),close=99 if i < 1 else 101,vwap=100,volume=30,new_high=False,new_low=False)
                    for i in range(5)],
                future=dict(key="NSE_FO|9",expiry=NIFTY.day,contract_key="NSE_FO|9|"+NIFTY.day,
                            close=113, vwap=104, volume=120, opening_low=100, opening_high=110),
                legs={"CE":leg(1,"CE",110+minute-575,100),"PE":leg(2,"PE",95,100)},
                spot=dict(prior_count=6,prior_low=92,prior_high=110,high=115,low=97,close=113))


@pytest.mark.asyncio
async def test_separate_setup_state_no_unverified_adapters_or_research_chart_events():
    db = Tape()
    state = None
    for minute in range(REFERENCE,596):
        await db.record(minute)
        packet = deepcopy(db.journal.doc["steps"][-1]["packet"])
        if minute % 5 == 0:
            one, six = frame(minute), frame(minute)
            if minute >= 590:
                one["received_ms"] += 10000  # a late S1 input must not disable S6
                for member in six["members"][:3]:
                    member["close"] = 99
                six["legs"]["PE"]["close"] = 104
                if minute == 595:
                    six["spot"].update(high=109,close=107)
            packet["research"] = {"S1":one,"S6":six}
        state, events, audit = reduce_step(NIFTY, state, packet)
        assert all(e["strategy"] == "S5" for e in events)
        result = audit[-1]
        if minute == 585:
            assert result["reasons"]["S1"] == "EXPANSION_SETUP"
            assert audit[-2]["direction"] == "CE" and result["side"] == "CE"
        if minute == 590:
            assert result["reasons"]["S1"] == "INCOMPLETE_FIVE_MINUTES"
            assert result["reasons"]["S6"] == "ARMED" and result["side"] is None
    assert result["reasons"]["S6"] == "FAILED_BREAK_SETUP" and result["side"] == "PE"
    assert not db.signals


@pytest.mark.asyncio
async def test_wrong_expiry_incomplete_basket_and_gap_do_not_inherit_setup():
    from app.option_engine.strategies.research import evaluate
    data = frame(595)
    packet = dict(minute=595,research={"S1": data})
    data["expiry"] = "2027-01-05"
    assert evaluate(NIFTY,"S1",packet,NIFTY.day,{})[0]["reason"] == "FRAME_SCOPE"
    data["expiry"] = NIFTY.day
    data["members"].pop()
    assert evaluate(NIFTY,"S1",packet,NIFTY.day,{})[0]["reason"] == "INCOMPLETE_BREADTH"
    db = Tape()
    await db.record(REFERENCE)
    await db.record(FIRST_SIGNAL, 110, 110)
    assert db.read()["audit"][-1]["reason"] == "NO_CANDIDATE"
    assert "INPUT_GAP" in db.read()["audit"][-2]["flags"]


@pytest.mark.asyncio
async def test_audit_storage_is_bounded_and_restart_matches_continuous():
    db = Tape()
    for minute in range(REFERENCE, END+1):
        await db.record(minute)
    assert db.read()["verified"]
    assert len(BSON.encode(db.journal.doc)) < 2_000_000


def test_no_broker_order_paper_or_runtime_imports_in_observer():
    root = Path(__file__).resolve().parents[1] / "backend/app"
    sources = [*(root/"option_engine").rglob("*.py"), root/"routers/option_engine.py"]
    allowed = {"app.chain_snapshot","app.dte","app.instruments","app.nse_calendar","app.db",
               "app.option_flow","app.session_spec","app.candle_versions","app.option_engine.config",
               "app.option_engine.replay","app.upstox_client","app.option_costs","app.shadow_market"}
    for path in sources:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
            if isinstance(node,ast.ImportFrom) and not node.level and node.module.startswith("app."):
                assert node.module in allowed
                if node.module == "app.shadow_market":
                    assert path.name == "market.py"
                    assert {n.name for n in node.names} == {
                        "MASTER", "VENUES", "_public", "_contracts", "_membership",
                        "NIFTY_ARCHIVE", "NIFTY_LIST", "SENSEX_LIST", "SENSEX_CHECK",
                    }
                if node.module == "app.option_costs":
                    assert path.name == "simulation.py"
                    assert {n.name for n in node.names} == {"cost_config_for_exchange", "round_trip_charges"}
                if node.module == "app.upstox_client":
                    assert {n.name for n in node.names} <= {"_authenticated_get","_base_url","normalize_option_contracts",
                                                          "market_read_pressure","MarketRateLimit",
                                                          "get_connection_status"}
            if isinstance(node,ast.Import):
                assert all(not n.name.startswith("app") for n in node.names)
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
                assert node.func.attr not in {"post","delete","put","patch","place_order","modify_order","cancel_order"}
