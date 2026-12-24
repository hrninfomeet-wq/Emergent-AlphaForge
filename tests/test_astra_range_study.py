import asyncio
from types import SimpleNamespace

import pytest

from app.option_engine import expiry_data
from app.option_engine.config import Session, GRACE_MS
from app.option_engine.market_inputs import MinuteSeries
from app.option_engine.strategies import s4_range as rule
from app.option_engine.terms import MissingEvidence
from scripts.astra_range_study import bar, summarize

S = Session("NIFTY", "2026-12-22")
M = 857
END = S.at(M)
CUT = END + GRACE_MS


def series(a=101, b=102):
    return {i: bar(S, i, S.index_key, (95, max(100, c), min(90, c), c))
            for i, c in [(i, 95) for i in range(841, 856)] + [(856, a), (857, b)]}


def term(n, k, side="CE"):
    token = f"NSE_FO|{n}"
    return dict(contract_key=token+"|"+S.day, instrument_key=token, strike_paise=k,
                tick_paise=5, lot_size=65, side=side)


T = term(1, 102)
TERMS = [term(2, 101), term(3, 103), T, term(4, 99, "PE")]
B = dict(contract_key=T["contract_key"], bid_paise=945, ask_paise=955, bid_qty=65,
         ask_qty=65, received_ms=CUT, quote_ms=CUT-1000)


def premium(qty=123.0):
    return bar(S, M, T["contract_key"], (920, 960, 910, 950), qty)


@pytest.mark.parametrize("a,b,expect", [
    (101, 102, ("continuation","CE")), (89, 88, ("continuation","PE")),
    (101, 100, ("rejection","PE")), (89, 92, ("rejection","CE")),
    (100, 101, None), (101, 89, None), (103, 102, None), (101, 101, None),
])
def test_closed_bar_patterns(a, b, expect):
    rows = series(a, b)
    rows[M+1] = None  # future rows are immaterial
    setup = rule.pattern(S, M, rows)
    assert (None if not setup else (setup["rule"], setup["side"])) == expect


def test_no_chase_no_lookahead():
    setup = rule.pattern(S, M, series())
    assert rule.select(S, M, setup, TERMS, S.at(555)) == T
    with pytest.raises(MissingEvidence, match="LATE_MASTER"):
        rule.select(S, M, setup, TERMS, END)
    with pytest.raises(MissingEvidence, match="AMBIGUOUS"):
        rule.select(S, M, setup, TERMS+[T], S.at(555))
    with pytest.raises(MissingEvidence, match="WRONG_EXPIRY"):
        rule.confirm(Session(S.symbol, "2026-12-21"), M, T, premium(), B)


def test_decision_clock_and_range():
    rows = series()
    rows[841]["received_ms"] += GRACE_MS + 1
    with pytest.raises(MissingEvidence, match="MISSING_RANGE_BAR"):
        rule.pattern(S, M, rows)
    for m in (856, 890):
        with pytest.raises(MissingEvidence, match="WINDOW"):
            rule.pattern(S, m, series())


@pytest.mark.parametrize("change,reason", [
    (dict(quote_ms=CUT-1001),"STALE"), (dict(received_ms=CUT+1),"STALE"),
    (dict(ask_qty=64),"UNUSABLE"), (dict(ask_paise=4000,bid_paise=3995),"OVER_BUDGET"),
    (dict(contract_key="wrong"),"MISMATCHED"), (dict(bid_paise=960),"UNUSABLE"),
])
def test_quote_gate(change, reason):
    with pytest.raises(MissingEvidence, match=reason):
        rule.confirm(S, M, T, premium(), dict(B, **change))


def test_volume_and_price():
    assert rule.confirm(S, M, T, premium(), B) == 760
    for qty in (None, 0, True, 1.1):
        with pytest.raises(MissingEvidence, match="INVALID_PREMIUM"):
            rule.confirm(S, M, T, premium(qty), B)
    for k,v in (("close", 951), ("low", 940), ("end_ms", END-1), ("key", "other")):
        with pytest.raises(MissingEvidence):
            rule.confirm(S, M, T, dict(premium(), **{k:v}), B)


def test_adapter_uses_one_leg_and_deduplicates(monkeypatch):
    async def read(cut, keys, start):
        assert start == 840 and keys == [S.index_key]
        return MinuteSeries(cut, keys, start, {S.index_key: list(series().values())})

    async def options(keys, start):
        assert keys == [T["contract_key"]] and start == M-1
        return {keys[0]: [premium()]}

    async def ticks(cut, keys, now):
        assert keys == {T["instrument_key"]} and now == CUT
        return {T["instrument_key"]: dict(best_bid_price=9.45, best_ask_price=9.55,
                                         best_bid_quantity=65, best_ask_quantity=65,
                                         ingest_ts=CUT, received_ts=CUT-30)}

    monkeypatch.setattr(MinuteSeries, "read", read)
    monkeypatch.setattr(expiry_data, "_ticks", ticks)
    cut = SimpleNamespace(s=S, minute=M, now=CUT, end=END, expiry=S.day, terms=TERMS,
                          master_ms=S.at(550), option_bars=options)
    seen = set()
    first = asyncio.run(rule.observe(cut, seen))
    assert first["observation_only"] and first["contract_key"] == T["contract_key"]
    assert asyncio.run(rule.observe(cut, seen)) is None


def test_paired_cost_comparison_excludes_gaps():
    gap = dict(state="PATH_GAP")
    full = dict(state="PRICED", net=20, net_stress=0, fees=10)
    row = dict(archive={"ticks":"NONE", "tick_archive":"NONE"}, ten_minute=full)
    result = summarize([dict(row, **gap), dict(row, **dict(full, net=-100))])
    assert result["paired"] == 1 and result["paired_delta"] == 120
    assert result["ten_minute"]["without_best"] == 20
