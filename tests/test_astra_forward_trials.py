"""Exercise the actual selected rules through the observer as well as the replay clock."""

import pytest

from app.option_engine import forward_setups as paper, config
from app.option_engine.config import Session
from app.option_engine.strategies import forward_trials as rules
from scripts.astra_forward_study import execute, metrics, EXIT
from tests.test_astra_s3_shadow_mongo import database
from tests.test_astra_forward_setups import seed, DAY


def setup_bars(symbol, side):
    # All prices in paise. Prior close is outside the first fifteen-minute range.
    prices = {i: dict(open=1000000, low=999900, high=1000100, close=1000000) for i in range(556, 581)}
    high = (side == "CE") == (symbol == "SENSEX")
    prev = 1000200 if high else 999800
    prices[575] = dict.fromkeys(("open", "low", "high", "close"), prev)
    if symbol == "SENSEX":
        prices[580] = dict.fromkeys(("open", "low", "high", "close"), prev)
    return prices


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol,name", [("NIFTY", "failed"), ("SENSEX", "retest")])
@pytest.mark.parametrize("side", ["CE", "PE"])
async def test_real_registry_observation(database, monkeypatch, symbol, name, side):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    db, restart = database
    s = Session(symbol, DAY)
    terms = await seed(db, s)
    for m, prices in setup_bars(symbol, side).items():
        await db.candles_1m.update_one({"ts": s.at(m - 1)}, {"$set": {k: p / 100 for k, p in prices.items()}})
    assert await paper.check(db, s, lambda: s.at(575) + paper.WAKE) == "NO_SETUP"
    at = s.at(580) + paper.WAKE
    assert await paper.check(db, s, lambda: at) == "OBSERVED"
    assert not (await paper.load(restart, s, at - 1))["events"]
    (event,) = (await paper.load(restart, s, at))["events"]
    assert event["side"] == side and event["rule_id"] == name
    assert event["contract_key"] == terms[int(side == "PE")]["contract_key"]
    assert (event["entry"], event["stop"], event["target"]) == (10, 8, 14)
    assert event["observation_only"] and "9,999.00 to 10,001.00" in event["reason"]
    assert await paper.check(restart, s, lambda: s.at(585) + paper.WAKE) == "NO_PENDING_RULE"
    assert not await db[config.SHARED_JOURNAL].count_documents({})


@pytest.mark.parametrize("symbol", ["SENSEX", "NIFTY"])
def test_causal_prefix_both_sides_and_premium_gate(symbol):
    spot = setup_bars(symbol, "CE")
    terms = [
        dict(symbol=symbol, side=k, strike_paise=1000000, expiry="2026-12-31", contract_key=k, tick_paise=5)
        for k in ["CE", "PE"]
    ]
    opts = {k: {m: dict(open=1000, close=1000, volume=1) for m in range(576, 581)} for k in ["CE", "PE"]}
    assert bool(rules.signals(580, spot, terms, opts)) == (symbol == "NIFTY")
    opts["CE"][580]["close"] = 1005
    out = rules.signals(580, spot, terms, opts)
    assert len(out) == 1 and out[0]["stop"] == 805 and out[0]["target"] == 1410
    spot[581] = {"close": 999}
    assert rules.signals(580, spot, terms, opts) == out
    assert not list(rules.triggers(581, spot, symbol))
    assert not list(rules.triggers(875, spot, symbol))
    assert rules.nearest(terms, 1005100) is None
    assert not rules.signals(580, spot, terms[:1], opts)
    opts["PE"][576]["volume"] = 0
    assert not rules.signals(580, spot, terms, opts)
    del spot[563]
    assert not list(rules.triggers(580, spot, symbol))


def test_next_full_open_and_stop_first():
    s = Session("NIFTY", DAY)
    path = {581: dict(open=50), 582: dict(open=995, low=795, high=1405), 583: dict(open=725)}
    args = (s, 580, path, 65, 5, 800, 1400)
    row = execute(*args)
    assert (row["first"], row["last"], row["buy"], row["sale"]) == (581, 582, 1000, 720)
    assert row["exit_reason"] == "STOP" and row["stress"] < row["net"] < -280 * 65
    assert execute(*args, delay=1)["state"] == "OUTSIDE_PLAN"
    del path[583]
    assert execute(*args)["state"] == "PATH_GAP"
    del path[582]
    assert execute(*args)["state"] == "ENTRY_GAP"


def test_exit_open_precedes_intraminute_extremes():
    s = Session("SENSEX", DAY)
    path = {EXIT: dict(open=1000, low=900, high=1100), EXIT + 1: dict(open=1150, low=100, high=2600)}
    row = execute(s, EXIT - 2, path, 20, 5, 800, 1400)
    assert row["exit_reason"] == "TIME" and row["sale"] == 1145 and row["last"] == EXIT


def test_concentration_uses_days_and_only_priced_outcomes():
    day = lambda d, n: dict(
        state="PRICED", day=d, net=n, stress=n - 10, earlier_gaps=0, delayed={"state": "PATH_GAP"}
    )
    result = metrics([day("a", 30), day("a", 20), day("b", -40), {"state": "ENTRY_GAP"}])
    assert result == dict(n=3, attempts=4, wins=2, net=10, stress=-20, n_late=0, late=0, ex_best=-40, gaps=0)
