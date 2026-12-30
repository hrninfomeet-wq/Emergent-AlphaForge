"""Exact clocks, one-sided boundaries and no second choice after the book check."""
from types import SimpleNamespace

import pytest

from app.option_engine import expiry_data
from app.option_engine.config import GRACE_MS, Session
from app.option_engine.market_inputs import MinuteSeries
from app.option_engine.strategies import s3_reversals as rule
from app.option_engine.terms import MissingEvidence
from scripts.astra_s3_morning import bar

S = Session("NIFTY", "2026-12-22")
M = 660


def candles(s, m, upper=True, failed=True):
    rows = [bar(s, n, s.index_key, (10000, 10100, 9900, 10000)) for n in range(m-14, m+1)]
    rows[-2]["high" if upper else "low"] = 10200 if upper else 9800
    if failed:
        rows[-2]["close"] = 10200 if upper else 9800
    return rows


def legs(s, m, side):
    terms, series = {}, {}
    for i, leg in enumerate(("CE","PE")):
        k = f"{s.study.segment}|{100+i}"
        key = k+"|"+s.day
        terms[leg] = dict(contract_key=key, side=leg, instrument_key=k,
                          strike_paise=10000, tick_paise=5, lot_size=65)
        last = 1500 if side == leg else 500
        series[key] = [bar(s, n, key, (1000, 1500, 500, last if n == m else 1000, 65))
                       for n in range(m-14, m+1)]
    return terms, series


@pytest.mark.parametrize("s",[S,Session("SENSEX","2026-12-24")])
@pytest.mark.parametrize("m",[660,810])
@pytest.mark.parametrize("upper",[True,False])
@pytest.mark.parametrize("failed",[True,False])
def test_two_disjoint_reversals(s, m, upper, failed):
    rows = candles(s, m, upper, failed)
    rows[-1]["close"] = 10100 if upper else 9900  # equality is inside
    setup = rule.pattern(s, m, rows, s.at(m)+GRACE_MS)
    side = "PE" if upper else "CE"
    assert setup["family"] == (rule.FAILED if failed else rule.SWEEP)
    assert setup["side"] == side and setup["level_paise"] == rows[-1]["close"]
    pair, paths = legs(s, m, side)
    got = rule.confirm(s, m, setup, pair, paths)
    assert got["floor_paise"] == 1200 and got["contract_key"] == pair[side]["contract_key"]


@pytest.mark.parametrize("fault",["touch","two_wicks","two_closes","gap_open","still_outside"])
def test_neither(fault):
    rows = candles(S, M, failed=False)
    if fault == "touch":
        rows[-2]["high"] = 10100
    if fault == "two_wicks":
        rows[-3]["low"] = 9800
    if fault == "two_closes":
        rows[-2]["close"] = 10200
        rows[-3].update(low=9800, close=9800)
    if fault == "gap_open":
        rows[-2]["open"] = 10200
    if fault == "still_outside":
        rows[-1].update(close=10200,high=10200)
    assert rule.pattern(S, M, rows, S.at(M)+GRACE_MS) is None


@pytest.mark.parametrize("fault",["spot_late","wrong_cut","gap","strike","token","stale",
                                  "volume","weak","opposite","out_of_session","wrong_minute"])
def test_evidence_failures(fault):
    rows = candles(S,M)
    terms, data = legs(S,M,"PE")
    chosen = data[terms["PE"]["contract_key"]]
    other = data[terms["CE"]["contract_key"]]
    if fault == "spot_late": rows[1]["received_ms"] += GRACE_MS+1
    if fault == "gap": other.pop(3)
    if fault == "strike": terms["PE"]["strike_paise"] += 5
    if fault == "token": terms["PE"]["instrument_key"] = "BSE_FO|1"
    if fault == "stale": chosen[-2]["received_ms"] += GRACE_MS+1
    if fault == "volume": other[9]["volume"] = 0
    if fault == "weak": chosen[-1]["close"] = 1000
    if fault == "opposite": other[-1]["close"] = 1000
    m = 655 if fault == "out_of_session" else M
    with pytest.raises(MissingEvidence):
        setup = rule.pattern(S, m, rows, S.at(m)+GRACE_MS+int(fault=="wrong_cut"))
        rule.confirm(S, m+int(fault=="wrong_minute"), setup, terms, data)


@pytest.mark.asyncio
@pytest.mark.parametrize("missing",[True,False])
async def test_each_family_claimed_once_including_failed_quotes(monkeypatch, missing):
    pair, data = legs(S,M,"PE")
    cut = SimpleNamespace(s=S, minute=M, now=S.at(M)+GRACE_MS, end=S.at(M), expiry=S.day,
                          terms=list(pair.values()), master_ms=S.at(555))
    seen = set()
    failed = True

    async def read(cut, keys, start):
        anchor = bar(S,M-15,S.index_key,(10000,10100,9900,10000))
        return MinuteSeries(cut, keys, start, {S.index_key:[anchor,*candles(S,M,failed=failed)]})

    async def options(keys, start):
        return data

    async def ticks(cut, keys, now):
        return {k:dict(best_bid_price=14.95, best_ask_price=15.05, best_bid_quantity=65,
                       best_ask_quantity=65, ingest_ts=now, received_ts=now-1)
                for k in keys if not missing or k == pair["PE"]["instrument_key"]}

    cut.option_bars = options
    monkeypatch.setattr(MinuteSeries, "read", read)
    monkeypatch.setattr(expiry_data, "_ticks", ticks)
    if missing:
        with pytest.raises(MissingEvidence, match="MISSING_OR_MISMATCHED_BOOK"):
            await rule.observe(cut,seen)
    else:
        result = await rule.observe(cut,seen)
        assert result["observation_only"] and result["family"] == rule.FAILED
    missing = False
    assert await rule.observe(cut,seen) is None
    failed = False
    assert (await rule.observe(cut,seen))["family"] == rule.SWEEP
    assert len(seen) == 2 and await rule.observe(cut,seen) is None
