"""Phase T. Price references are projections of observations, never simulated fills."""

from copy import deepcopy

import pytest

from app.option_engine import live_view, market, observer
from app.option_engine.chart_levels import price_plan
from app.option_engine.config import OPEN, SHARED_JOURNAL
from app.option_engine.observation_store import _transition, digest, report
from app.option_engine.policy import ARMS
from tests import test_astra_phase_j_signals as matrix
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_shared_observer import _packet, database
from tests.test_option_engine_capture import isolated


def _signal(s, name):
    key = s.study.segment + "|101"
    term = dict(
        symbol=s.symbol,
        instrument_key=key,
        contract_key=key + "|" + s.day,
        expiry=s.day,
        side="CE",
        strike=25000 if s == NIFTY else 82000,
        tick_paise=5,
    )
    event = dict(
        term,
        kind="signal",
        strategy=name,
        premium=100.05,
        decision_ms=s.at(660),
        stop=None if name == "S5" else 80,
        details=dict(premium_basis="Best ask" if name in ("S3", "S4") else "Closed option candle"),
    )
    return event, term


@pytest.mark.parametrize(
    "name,expected",
    [
        ("S1", [(124.15, 5000)]),  # 1.2 x 20.05 risk rounds up to 24.10 on a 5-paise grid.
        ("S2", [(130.15, 5000)]),
        ("S3", [(200.10, 4000)]),
        ("S4", [(300.15, 3300), (600.30, 3300)]),
        ("S5", []),
        ("S6", []),
    ],
)
def test_price_precision_and_stage_sizes(name, expected):
    event, term = _signal(NIFTY, name)
    plan = price_plan(NIFTY, event, [term], NIFTY.at(OPEN))
    assert plan["tick_paise"] == 5 and plan["entry"] == event["premium"]
    assert [(t["price"], t["portion_bps"]) for t in plan["targets"]] == expected
    assert plan["stop"] == (65.05 if name == "S5" else event["stop"])


def test_observed_tick_can_differ_from_five_paise_and_be_known_exactly_at_the_decision():
    event, term = _signal(SENSEX, "S1")
    event["premium"], term["tick_paise"] = 100.25, 25
    plan = price_plan(SENSEX, event, [term], event["decision_ms"])
    assert plan["tick_paise"] == 25 and plan["targets"] == [dict(price=124.75, portion_bps=5000)]


@pytest.mark.parametrize(
    "damage",
    [
        {"symbol": "NIFTY"},
        {"strike": 82100},
        {"strike_paise": 8210000},
        {"side": "PE"},
        {"instrument_key": "BSE_FO|102"},
        {"contract_key": "BSE_FO|101|2027-01-01"},
        {"expiry": "2027-01-01"},
        {"tick_paise": True},
        {"tick_paise": 0},
        {"tick_paise": 10},
    ],
)
def test_unverified_or_inconsistent_tick_only_gives_indicative_paise(damage):
    event, term = _signal(SENSEX, "S5")
    plan = price_plan(SENSEX, event, [dict(term, **damage)], SENSEX.at(OPEN))
    assert plan["tick_paise"] is None and plan["stop"] == 65.04
    assert event["stop"] is None


def test_no_invented_price_or_risk_and_no_duplicate_or_future_tick():
    event, term = _signal(NIFTY, "S1")
    at = event["decision_ms"]
    assert price_plan(NIFTY, dict(event, kind="setup"), [term], at) is None
    assert price_plan(NIFTY, dict(event, details={"premium_basis": "Best ask"}), [term], at) is None
    for value in (None, True, -1, 0, 100.051, float("nan"), float("inf")):
        assert price_plan(NIFTY, dict(event, premium=value), [term], at) is None
    for stop in (None, True, 100.05, 101):
        plan = price_plan(NIFTY, dict(event, stop=stop), [term], at)
        assert plan["stop"] is None and plan["targets"] == []
    for terms, known in (([], at), ([term, term], at), ([term], at + 1), ([term], NIFTY.at(0) - 1)):
        plan = price_plan(NIFTY, event, terms, known)
        assert plan["tick_paise"] is None and plan["targets"][0]["price"] == 124.11


def test_projected_event_and_nested_details_are_detached_from_sealed_receipts():
    ((minute, frame),) = scenario("S2", NIFTY)
    packet = dict(_packet(NIFTY, minute, S2=frame), view_version=live_view.VERSION)
    state, step, blocks = _transition(NIFTY, {}, packet)
    doc = dict(
        _id=observer.identity(NIFTY),
        version=observer.VERSION,
        steps=[step],
        blocks=blocks,
        state=state,
        checkpoint=digest(state),
    )
    saved = deepcopy(doc)
    at = packet["decision_ms"]
    (event,) = live_view._project(NIFTY, at, doc, None, None)["events"]
    assert "plan" not in event
    event["plan"] = price_plan(NIFTY, event, [], None)
    event["details"]["premium_basis"] = "changed outside the journal"
    assert doc == saved
    assert report(NIFTY, doc, at, verify=True)["signals"][0]["signal_id"] == event["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("s,side", [(NIFTY, "CE"), (SENSEX, "PE")])
@pytest.mark.parametrize("name", ARMS)
async def test_signal_only_projection_and_rewind(database, monkeypatch, isolated, tmp_path, s, side, name):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    await matrix.test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, name, side)
    table = database[SHARED_JOURNAL]
    saved = await table.find_one({"_id": observer.identity(s)})
    (raw,) = report(s, saved, s.at(900), verify=True)["signals"]
    at = raw["decision_ms"]
    before = await live_view.load(database, s, at - 1)
    assert all(e["kind"] != "signal" and "plan" not in e for e in before["events"])
    view = await live_view.load(database, s, at)
    (event,) = [e for e in view["events"] if "plan" in e]
    assert event["id"] == event["signal_id"] == raw["signal_id"] and event["kind"] == "signal"
    plan = event["plan"]
    assert plan["entry"] == event["premium"] and plan["trail"]
    assert plan["entry_basis"] == ("Best ask" if name in ("S3", "S4") else "Closed option candle")
    assert event["target"] is None
    assert len(plan["targets"]) == {"S4": 2, "S5": 0, "S6": 0}.get(name, 1)
    assert plan["spot_target"] == event["details"].get("spot_target")
    assert (plan["spot_target"] is not None) == (name == "S6")
    if name == "S5":
        assert event["stop"] is None and plan["tick_paise"] is None
        assert plan["stop"] == (60.94 if s == NIFTY else 170.63)
        # A later master must not reprice an earlier standalone S5 signal.
        term = {k: event[k] for k in ("symbol", "expiry", "instrument_key", "contract_key", "strike", "side")}
        book = dict(
            _id=f"market-v1:{s.symbol}:{s.day}",
            symbol=s.symbol,
            session=s.day,
            expiry=s.day,
            known_ms=at + 1,
            terms=[dict(term, tick_paise=5)],
        )
        await database[market.BOOKS].insert_one(book)
        later = await live_view.load(database, s, at + 1)
        assert later["readiness"]["master_known_ms"] == at + 1
        assert [e["plan"] for e in later["events"] if "plan" in e] == [plan]
    else:
        assert plan["tick_paise"] == 5 and plan["stop"] == event["stop"] == raw["stop_paise"] / 100
        # The daily catalogue is temporary, but the step retains its own dated terms.
        await database[market.BOOKS].delete_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
        archived = await live_view.load(database, s, at)
        assert [e["plan"] for e in archived["events"] if "plan" in e] == [plan]
        assert archived["readiness"]["master"] == "MISSING"
    assert await table.find_one({"_id": saved["_id"]}) == saved
