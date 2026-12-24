"""No provider calls, live database or external hooks."""
from types import SimpleNamespace

import pytest

from app.option_engine import expiry_data
from app.option_engine.config import GRACE_MS, Session
from app.option_engine.market_inputs import MinuteSeries
from app.option_engine.strategies import s3_compression as rule
from app.option_engine.terms import MissingEvidence
from scripts import astra_s3_compression as study

S = Session("NIFTY", "2026-12-22")
M = rule.FIRST
CUT = S.at(M) + GRACE_MS


def term(side, strike, token):
    key = f"NSE_FO|{token}"
    return dict(side=side, strike_paise=strike, contract_key=key+"|"+S.day,
                instrument_key=key, tick_paise=5, lot_size=65)


PAIR = {"CE": term("CE", 10000, 1), "PE": term("PE", 10000, 2)}
TERMS = list(PAIR.values()) + [term("CE", 10040, 3), term("PE", 10040, 4)]


def spot(close=10200, minute=M):
    bars = [study.bar(S, i, S.index_key, (10020, 10100, 9900, 10020))
            for i in range(minute-15, minute+1)]
    bars[-1].update(high=max(close, 10100), low=min(close, 9900), close=close)
    return bars


def premium(side="CE", trough=900, chosen=1500, opposite=550):
    data = {}
    for leg, t in PAIR.items():
        key = t["contract_key"]
        bars = [study.bar(S, i, key, (1000, 2000, 800, trough, 65.0)) for i in range(M-14,M-4)]
        for i in range(M-4,M+1):
            c = (chosen if side == leg else opposite) if i == M else trough
            bars.append(study.bar(S, i, key, (trough, max(trough,c), min(trough,c), c, 65.0)))
        data[key] = bars
    return data


@pytest.mark.parametrize("closing,side", [(10100,None),(9900,None),(10101,"CE"),(9899,"PE")])
def test_strict_breakout_and_anchor(closing,side):
    for minute in (M, rule.LAST):
        rows = spot(closing, minute)
        assert rule.direction(S, minute, rows[1:]) == side
        assert rule.pin(S, minute, rows[0], TERMS, S.at(minute-15)) == PAIR


def test_anchor_late_missing_or_changed():
    bars = spot()
    with pytest.raises(MissingEvidence, match="MISSING_ATM"):
        rule.pin(S, M, bars[0], TERMS[1:], S.at(555))
    with pytest.raises(MissingEvidence, match="INCOMPLETE_EXPIRY_MASTER"):
        rule.pin(S, M, bars[0], TERMS, S.at(M-15)+1)
    with pytest.raises(MissingEvidence, match="INVALID_RECEIPT"):
        rule.pin(S, M, bars[1], TERMS, S.at(555))
    with pytest.raises(MissingEvidence, match="MISSING_BARS"):
        rule.direction(S, M, bars[2:])
    for minute in (M-5, M+1, rule.LAST+5):
        with pytest.raises(MissingEvidence, match="WINDOW_BLOCKED"):
            rule.direction(S, minute, bars[1:])


@pytest.mark.parametrize("side", ["CE","PE"])
def test_sync_sums_not_independent_highs(side):
    rows = premium(side)
    got = rule.compression(S, M, side, PAIR, rows)
    assert got["reason"] == "SETUP" and got["floor_paise"] == 1200
    assert got["contract_key"] == PAIR[side]["contract_key"]
    for values,code in ((dict(trough=1000),"NO_COMPRESSION"),
                        (dict(chosen=1450),"NO_EXPANSION"),
                        (dict(opposite=900),"NO_OPPOSITE_WEAKNESS")):
        assert rule.compression(S, M, side, PAIR, premium(side,**values))["reason"] == code
    for t in PAIR.values():
        rows[t["contract_key"]][4].update(close=1100)
    assert rule.compression(S, M, side, PAIR, rows)["reason"] == "NO_EXPANSION"


@pytest.mark.parametrize("update", [dict(volume=0),dict(volume=True),dict(key="wrong"),
                                     dict(close=905.5),dict(final=False),dict(received_ms=CUT+1)])
def test_opposite_leg_mandatory(update):
    rows = premium()
    rows[PAIR["PE"]["contract_key"]][7].update(update)
    with pytest.raises(MissingEvidence):
        rule.compression(S, M, "CE", PAIR, rows)


def test_both_books_required_at_cut():
    books = {t["contract_key"]: dict(bid_paise=1495, ask_paise=1505, bid_qty=65, ask_qty=65,
                                     quote_ms=CUT-1000, received_ms=CUT) for t in PAIR.values()}
    got = rule.compression(S, M, "CE", PAIR, premium())
    assert rule.gate(PAIR, books, got, CUT) is None
    books[PAIR["PE"]["contract_key"]]["quote_ms"] -= 1
    with pytest.raises(MissingEvidence, match="STALE_BOOK"):
        rule.gate(PAIR, books, got, CUT)


@pytest.mark.asyncio
@pytest.mark.parametrize("first_book", [True, False])
async def test_only_one_observation_on_session(monkeypatch, first_book):
    async def read(cut, keys, start):
        assert start == M-16
        return MinuteSeries(cut, keys, start, {S.index_key: spot()})

    async def options(keys, start):
        assert start == M-15 and set(keys) == set(premium())
        return premium()

    async def ticks(cut, keys, now):
        assert keys == {t["instrument_key"] for t in PAIR.values()} and now == CUT
        return {key: dict(best_bid_price=14.95, best_ask_price=15.05,
                          best_bid_quantity=65, best_ask_quantity=65,
                          ingest_ts=CUT, received_ts=CUT-5) for key in keys}

    monkeypatch.setattr(MinuteSeries, "read", read)
    monkeypatch.setattr(expiry_data, "_ticks", ticks)
    cut = SimpleNamespace(s=S, minute=M, now=CUT, end=S.at(M), expiry=S.day, terms=TERMS,
                          master_ms=S.at(550), option_bars=options)
    seen = set()
    if not first_book:
        async def missing(*args):
            return {}
        monkeypatch.setattr(expiry_data, "_ticks", missing)
        with pytest.raises(MissingEvidence, match="MISSING_OR_MISMATCHED_BOOK"):
            await rule.observe(cut, seen)
        monkeypatch.setattr(expiry_data, "_ticks", ticks)
        assert seen == {(S.symbol, S.day)}
        assert await rule.observe(cut, seen) is None
        return
    got = await rule.observe(cut, seen)
    assert got["observation_only"] and got["contract_key"] == PAIR["CE"]["contract_key"]
    assert got["regime"]["reason"] == "INITIAL_BREAK"
    assert got["horizon_minutes"] == 10
    assert await rule.observe(cut, seen) is None
    challenger = set()
    with pytest.raises(MissingEvidence, match="INITIAL_BREAK"):
        await rule.observe(cut, challenger, require_regime=True)
    assert await rule.observe(cut, challenger, require_regime=True) is None

    async def held(cut, keys, start):
        rows = spot()
        rows[-2].update(close=10150, high=10150)
        return MinuteSeries(cut, keys, start, {S.index_key: rows})
    monkeypatch.setattr(MinuteSeries, "read", held)
    got = await rule.observe(cut, set(), require_regime=True)
    assert got["regime"]["eligible"] and got["observation_only"]
    async def no_quotes(*args):
        return {}
    monkeypatch.setattr(expiry_data, "_ticks", no_quotes)
    blocked = set()
    with pytest.raises(MissingEvidence, match="MISSING_OR_MISMATCHED_BOOK"):
        await rule.observe(cut, blocked, require_regime=True)
    assert await rule.observe(cut, blocked, require_regime=True) is None


def test_ten_minute_horizon_and_delay():
    path = {m: (1000, 1010, 990, 1000, 10) for m in range(M-1,M+13)}
    event = dict(PAIR["CE"], premium_paise=1000, structural_stop_paise=800, minute=M,
                 decision_ms=CUT, strategy="S3")
    r = study.score(S, event, path)
    assert (r["first"],r["last"]) == (M+1,M+11)
    assert (r["delayed"]["first"],r["delayed"]["last"]) == (M+2,M+12)
    assert r["net"] == -10*65 - r["fees"]
    assert r["net_stress"] == -20*65 - r["fees_stress"]
