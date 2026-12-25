"""Closed prices can provide early chart evidence. They cannot vote or create a trade."""

from dataclasses import replace
from copy import deepcopy

import pytest

from app.option_engine import config, tick_watch, market_inputs, market_regime, path_regime
from app.option_engine.minute_price import price_result
from app.option_engine.terms import MissingEvidence
from app.option_engine.watch_rules import _level
from tests.test_astra_tick_u import enable, service, s
from tests.test_astra_shared_observer import database


def bar(s, m, key, p):
    return dict(open=p, high=p, low=p, close=p, key=key, volume=4,
                end_ms=s.at(m), received_ms=s.at(m)+3500, final=True)


def seed(s, name, side, local=False):
    token = s.study.segment + "|1234"
    term = dict(side=side, strike=25000, tick_paise=5, instrument_key=token,
                contract_key=token+"|"+s.day)
    extra = {}
    reason = "VWAP_RECLAIM"
    if name == "S1":
        reason = "STRADDLE_LEAD"
        extra.update(other=s.study.segment+"|1235", ceiling=9000)
    if name == "S6":
        reason = "SPOT_SNAPBACK"
        extra.update(other=s.index_key, spot_range=(2499000, 2501000))
    level = _level(s, name, term, s.day, s.at(660)+11250, s.at(665), 10000, reason, local, **extra)
    data = {term["contract_key"]: 10000}
    if name == "S1":
        data[level.other + "|" + s.day] = 8995
    if name == "S6":
        data[s.index_key] = 2500000
    return level, data


@pytest.mark.parametrize("direction", [1, -1])
def test_path_uses_every_observed_bar_and_no_future_or_adjacent_session(s, direction):
    bars = [bar(s, i, s.index_key, 2500000+direction*(i-645)*100) for i in range(646,661)]
    at = s.at(660)+4000
    result = path_regime.classify(s, bars, 660, at)
    assert result["state"] == ("TREND_UP" if direction == 1 else "TREND_DOWN")
    assert result["efficiency_pct"] == 100
    assert path_regime.classify(s, bars+[bar(s,661,s.index_key,1999)], 660, at) == result
    for broken in [bars[1:], bars+[bars[3]], [dict(bars[0],session="2026-12-01"),*bars[1:]],
                   [*bars[:-1],dict(bars[-1],received_ms=at+1)]]:
        assert path_regime.classify(s, broken, 660, at)["state"] == "UNKNOWN"
    for i in (1, 3, 5, 7):
        bars[i].update(high=3000000,close=3000000)
    assert market_regime.master_view(s,bars,660,at)["state"].startswith("TREND")
    assert path_regime.classify(s,bars,660,at)["state"] == "RANGE"
    assert path_regime.measure(100, [100]*15) == (0,0)


@pytest.mark.parametrize("name", ["S1","S2","S6"])
@pytest.mark.parametrize("side", ["CE","PE"])
def test_sealed_close_wrong_token_unavailable_or_late_are_distinct(s, name, side):
    level, data = seed(s, name, side)
    rows = {k:[bar(s,661,k,p)] for k,p in data.items()}
    now = s.at(661)+3600
    assert price_result(s,level,661,rows,now,False)[0]
    for field, value in (("key","wrong"), ("received_ms", now+1), ("volume",0), ("final",False),
                         ("end_ms",s.at(662)), ("low",9999)):
        edited = deepcopy(rows)
        edited[level.event["contract_key"]][0][field] = value
        with pytest.raises(MissingEvidence):
            price_result(s,level,661,edited,now,False)
    if len(data) == 2:
        rows.pop(list(data)[1])
        with pytest.raises(MissingEvidence):
            price_result(s,level,661,rows,now,False)
    for minute in (660,665,666):
        with pytest.raises(MissingEvidence):
            price_result(s,level,minute,rows,s.at(minute)+4000,False)


def test_retest_low_before_reference_not_used(s):
    level, _ = seed(s, "S2", "CE")
    level = replace(level, retest=True)
    key = level.event["contract_key"]
    rows = lambda m: {key:[dict(bar(s,m,key,10025), low=9995)]}
    assert price_result(s,level,661,rows(661),s.at(661)+4400,False)[:2] == (False,False)
    assert price_result(s,level,662,rows(662),s.at(662)+4400,False)[:2] == (True,True)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["S1", "S2", "S6"])
@pytest.mark.parametrize("local", [True, False])
async def test_committed_price_wakes_the_chart_before_consensus_and_never_writes_a_signal(
        s, monkeypatch, database, name, local):
    enable(monkeypatch)
    monkeypatch.setenv("ALPHAFORGE_ASTRA_MARKET_INPUTS", "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    owner, _ = service(database)
    monkeypatch.setattr(tick_watch, "_active", owner)
    level, data = seed(s, name, "CE", local)
    mode = level.event["mode"]
    book = dict(symbol=s.symbol, session=s.day, expiry=s.day, terms=[], future=None, known_ms=s.at(540))
    owner.books[s.symbol] = book
    owner.preview.replace(s, name, mode, [level], level.start)
    tokens = {k.removesuffix("|"+s.day):k for k in data}
    item = dict(s=s, tokens=tokens, expiry=s.day, keep=set(), master_ms=book["known_ms"])

    async def arrive(m):
        end = s.at(m)
        quotes = []
        for token, key in tokens.items():
            px = data[key]/100
            quotes.append(dict(instrument_token=token, prev_ohlc=dict(ts=end-60000, open=px,
                               high=px, low=px, close=px, volume=4)))
        await market_inputs._save(database, item, quotes, m, end+3000, end+3500)
        assert owner.early.wake.is_set()
        await owner.early.poll(owner, lambda:end+3600)
        return owner.early.visible(s, end+3600)

    row, = await arrive(661)
    assert row["kind"] == "early" and row["premium"] == 100 and row["signal_id"] is None
    assert row["decision_ms"] == s.at(661)+3600 and row["closed_minute_ms"] == s.at(661)
    assert row["valid_until_ms"] == s.at(662)+20000 and row["observation_only"]
    assert not owner.early.visible(s,s.at(661)+3599)
    assert not owner.early.visible(s,s.at(662)+20000)
    assert owner.preview.commits[s.symbol] == (s.day, row["decision_ms"])
    assert not owner.tracks and not owner.preview.events
    data[level.event["contract_key"]] -= 5
    lost, = await arrive(662)
    assert lost["kind"] == "invalidated" and lost["reason"] == "PRICE_CLOSE_FAILED"
    data[level.event["contract_key"]] += 5
    assert (await arrive(663))[0]["kind"] == "early"
    await owner.early.poll(owner, lambda:s.at(664)+10250)
    gap, = owner.early.visible(s,s.at(664)+10251)
    assert gap["reason"] == "EARLY_DATA_GAP" and gap["premium"] is None
    owner.early.retire(s, mode, 665)
    assert not owner.early.rows
    assert not await database[config.SHARED_JOURNAL].count_documents({})
    assert not await database[config.COLLECTION].count_documents({})
