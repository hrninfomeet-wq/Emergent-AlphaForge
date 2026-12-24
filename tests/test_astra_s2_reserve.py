"""Exact-contract S2 prior histories. Pure fixtures, no broker or database."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.option_engine import daily_cycle, daily_history, directional_data, market, preopen_study, s2_reserve
from app.option_engine.config import OPEN
from app.option_engine.terms import MissingEvidence, stamp
from tests.test_astra_daily_history import S, PREV, _term, _rows, _payload


@pytest.fixture
def case(monkeypatch):
    for setting in ("OBSERVER", "LOCAL_WS", "MARKET_INPUTS", "PREOPEN_STUDY", "DAILY_PREP", "ADAPTIVE_INPUTS"):
        monkeypatch.setenv("ALPHAFORGE_ASTRA_" + setting, "1")
    terms = []
    for i in range(34):
        strike = 83000 + (i//2-8) * 100
        terms.append(dict(_term(1000+i, ("CE", "PE")[i%2]), strike=strike, strike_paise=strike*100))
    book = dict(symbol=S.symbol, session=S.day, expiry=S.day, terms=terms, known_ms=S.at(525), future={})
    core = daily_cycle._select(S, book, 8300000)
    keys = [t["contract_key"] for t in core]
    cycle = dict(keys=keys, previous_expiry="2026-12-22", anchor=PREV.day, known_ms=S.at(530),
                 reference=dict(day=PREV.day, price_paise=8300000, received_ms=S.at(527)),
                 source="daily-cycle", version=preopen_study.DAILY_CYCLE_VERSION,
                 received_ms=S.at(530), published_ms=S.at(530), expiry=S.day, schema="astra-manifest-v1")
    db = MagicMock()
    db.options_1m.find.return_value.to_list = AsyncMock(return_value=[])
    db[market.BOOKS].find_one = AsyncMock(return_value=None)
    db[market.BOOKS].insert_one = AsyncMock()
    good = _payload(_rows(core[0], PREV.day))
    reader = SimpleNamespace(history=AsyncMock(return_value=good))
    return SimpleNamespace(db=db, book=book, core=core, cycle=cycle, reader=reader, good=good)


def test_exact_bounded_selection_without_subscription_change(case):
    original = deepcopy(case.cycle)
    extra = s2_reserve.select(S, case.book, 8300000, case.cycle["keys"])
    assert len(extra) == 16
    assert not set(case.cycle["keys"]) & {t["contract_key"] for t in extra}
    assert {t["strike"] for t in extra + case.core} == set(range(82400, 83700, 100))
    assert case.cycle == original
    with pytest.raises(MissingEvidence, match="CUSTOM_CYCLE_SELECTION"):
        s2_reserve.select(S, case.book, 8300000, case.cycle["keys"][:-1])


@pytest.mark.asyncio
async def test_partial_primary_history_keeps_only_exact_complete_contracts(case):
    sparse = deepcopy(case.good)
    sparse["data"]["candles"].pop()
    case.reader.history.side_effect = [sparse] + [case.good]*9
    raw, counts = await daily_history.available(case.db, S, case.book, [PREV.day, S.day], case.core,
                                                case.reader, lambda: S.at(530))
    missing = case.core[0]["contract_key"]
    assert counts["missing_histories"] == {missing: "INCOMPLETE_PRIOR_SESSION"}
    cycle = daily_cycle._freeze(S, case.book, dict(case.cycle, acquisition=counts), [PREV.day, S.day], raw)
    context = dict(symbol=S.symbol, session=S.day, expiry=S.day, known_ms=S.at(530), cycle=cycle)
    cut = market.MarketCut(case.db, S, 680, case.book, context)
    with pytest.raises(MissingEvidence, match="MISSING_STRICT_CYCLE"):
        await directional_data._history(cut, cut.terms)
    cut.local = {}
    result = await directional_data._history(cut, cut.terms)
    assert set(result["history"][PREV.day]) == set(case.cycle["keys"]) - {missing}
    assert len(cycle["keys"]) == 10
    case.db[market.BOOKS].find_one.side_effect = TimeoutError
    narrowed = await directional_data._history(cut, cut.terms)
    assert narrowed.pop("reserve_unavailable") is True and narrowed == result
    with pytest.raises(MissingEvidence, match="ANCHOR_INCOMPLETE"):
        cycle["frozen"][PREV.day].pop(next(iter(raw)))
        await directional_data._history(cut, cut.terms)


@pytest.mark.asyncio
async def test_budget_and_identity_failures_never_become_partial_primary(case):
    case.reader.history.side_effect = [case.good, MissingEvidence("RATE_LIMITED")]
    with pytest.raises(MissingEvidence, match="RATE_LIMITED"):
        await daily_history.available(case.db, S, case.book, [PREV.day, S.day], case.core,
                                      case.reader, lambda: S.at(530))
    assert case.reader.history.await_count == 2


@pytest.mark.asyncio
async def test_reserve_clock_cache_and_tamper_guards(case):
    case.cycle.update(preopen_sha256="a"*64, variant=preopen_study.CYCLE)
    original = deepcopy(case.cycle)
    table = case.db[market.BOOKS]
    status = await s2_reserve.prepare(case.db, S, case.book, case.cycle, case.reader,
                                      lambda: S.at(540), S.at(550))
    assert status == {"selected": 16, "usable": 16, "gaps": {}}
    assert case.reader.history.await_count == 16 and case.cycle == original
    row = table.insert_one.await_args.args[0]
    assert S.at(930) < stamp(row[market.PRUNE_FIELD]) < S.at(1440)
    table.find_one.return_value = row
    assert await s2_reserve.prepare(case.db, S, case.book, case.cycle, case.reader,
                                    lambda: S.at(541), S.at(550)) == status
    assert case.reader.history.await_count == 16
    cut = market.MarketCut(case.db, S, 680, case.book)
    cut.local = True
    base = dict(history={PREV.day: {}}, provenance=case.cycle, variant=preopen_study.CYCLE,
                known_ms=case.cycle["known_ms"])
    anchor = await s2_reserve.extend(cut, case.cycle, base)
    cut.frame = dict(cycle=anchor)
    key = anchor["reserve"]["keys"][0]
    info = anchor["history"][PREV.day][key]
    assert len(preopen_study.prior_bars(cut, PREV.day, info, key=key)) == 78
    assert base["history"] == {PREV.day: {}}
    with pytest.raises(MissingEvidence, match="INVALID_FROZEN_HISTORY"):
        preopen_study.prior_bars(cut, PREV.day, info, key=case.cycle["keys"][0])
    row["payload"]["price_paise"] += 1
    with pytest.raises(MissingEvidence, match="INVALID_FROZEN_HISTORY"):
        await s2_reserve.extend(cut, case.cycle, base)
    anchor["reserve"]["known_ms"] = S.at(OPEN)
    with pytest.raises(MissingEvidence, match="INVALID_FROZEN_HISTORY"):
        preopen_study.prior_bars(cut, PREV.day, info, key=key)


@pytest.mark.asyncio
async def test_late_reserve_never_queries_source(case):
    with pytest.raises(MissingEvidence, match="PREP_CUTOFF"):
        await s2_reserve.prepare(case.db, S, case.book, case.cycle, case.reader,
                                 lambda: S.at(OPEN), S.at(OPEN))
    case.reader.history.assert_not_awaited()
    case.db[market.BOOKS].insert_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_optional_rate_limit_keeps_completed_reserve_only(case):
    case.cycle.update(preopen_sha256="a"*64, variant=preopen_study.CYCLE)
    case.reader.history.side_effect = [case.good, MissingEvidence("RATE_LIMITED")]
    status = await s2_reserve.prepare(case.db, S, case.book, case.cycle, case.reader,
                                      lambda: S.at(540), S.at(550))
    assert status == {"selected": 16, "usable": 1, "gaps": {"RATE_LIMITED": 1}, "deferred": 14}
    assert case.reader.history.await_count == 2
    saved = case.db[market.BOOKS].insert_one.await_args.args[0]["payload"]["history"]
    assert len(saved[PREV.day]) == 1
