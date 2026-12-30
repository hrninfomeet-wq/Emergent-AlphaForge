"""Closed-bar, dated identity and execution boundaries for the S3 morning study."""
from types import SimpleNamespace

import pytest

from app.option_engine import expiry_data
from app.option_engine.config import GRACE_MS, Session
from app.option_engine.market_inputs import MinuteSeries
from app.option_engine.strategies import s3_morning as rule
from app.option_engine.terms import MissingEvidence
from scripts import astra_history_price as price
from scripts import astra_s3_morning as study

S = Session("NIFTY", "2026-12-22")
M = rule.FIRST
CUT = S.at(M) + GRACE_MS


def spot(sign=1, retrace=10, final=40, m=M):
    # 30-point rise, orderly consolidation and resumption by default.
    spans = [(15*i//10, 15*(i+1)//10) for i in range(20)]
    spans += [(30, 30-retrace)] * 5 + [(30-retrace, final)] * 5
    result = []
    for i, (open_, close) in enumerate(spans, m-29):
        o, c = (10_000 + sign*v for v in (open_, close))
        result.append(study.bar(S, i, S.index_key, (o, max(o,c), min(o,c), c)))
    return result


def term(n, strike, side="CE"):
    token = f"NSE_FO|{n}"
    return dict(contract_key=token+"|"+S.day, instrument_key=token, strike_paise=strike,
                tick_paise=5, lot_size=65, side=side)


T = term(1, 10_000)
LADDER = [T, term(2, 10_040), term(3, 10_000, "PE"), term(4, 10_040, "PE")]
B = dict(contract_key=T["contract_key"], bid_paise=1000, ask_paise=1010,
         bid_qty=65, ask_qty=65, received_ms=CUT, quote_ms=CUT-1000)


def option():
    return [study.bar(S, i, T["contract_key"], (950, 1010, 910, 1005, 123.0))
            for i in range(M-4, M+1)]


@pytest.mark.parametrize("sign,depth,close,expected", [
    (1, 10, 31, ("resumption", "CE")), (-1, 10, 31, ("resumption", "PE")),
    (1, 15, 14, ("reversal", "PE")), (-1, 16, 12, ("reversal", "CE")),
    (1, 10, 30, None), (1, 15, 15, None), (1, 0, 40, None),
    (1, 10, 10, None), (-1, 18, 40, None)
])
def test_pullback_boundary_and_symmetry(sign, depth, close, expected):
    for minute in (M, rule.LAST):
        got = rule.pattern(S, minute, spot(sign, depth, close, minute))
        assert (None if got is None else (got["variant"], got["side"])) == expected


@pytest.mark.parametrize("minute", [M-5, M+1, rule.LAST+5])
def test_schedule(minute):
    with pytest.raises(MissingEvidence, match="WINDOW_BLOCKED"):
        rule.pattern(S, minute, spot(m=minute))


def test_impulse_and_timing():
    rows = spot()
    rows[9].update(close=10_000, low=10_000)
    assert rule.pattern(S, M, rows) is None
    rows = spot()
    rows[0]["high"] += 100
    assert rule.pattern(S, M, rows) is None
    with pytest.raises(MissingEvidence, match="MISSING_BARS"):
        rule.pattern(S, M, spot()[1:])
    rows = spot()
    rows[11]["received_ms"] += GRACE_MS + 1
    with pytest.raises(MissingEvidence, match="INVALID_RECEIPT"):
        rule.pattern(S, M, rows)


def test_anchor_tie_and_missing_exact_leg():
    setup = rule.pattern(S, M, spot())
    assert setup["anchor_paise"] == 10_020
    assert rule.contract(S, M, setup, LADDER, S.at(M-5)) == T
    with pytest.raises(MissingEvidence, match="MISSING_ATM"):
        rule.contract(S, M, setup, LADDER[1:], S.at(M-5))
    with pytest.raises(MissingEvidence, match="INCOMPLETE_EXPIRY_MASTER"):
        rule.contract(S, M, setup, LADDER, S.at(M-5)+1)


@pytest.mark.parametrize("update", [dict(key="other"), dict(final=False), dict(volume=0),
    dict(volume=True), dict(volume=1.5), dict(close=999), dict(low=0), dict(received_ms=CUT+1)])
def test_option_exactness(update):
    bars = option()
    bars[3].update(update)
    with pytest.raises(MissingEvidence):
        rule.premium(S, M, T, bars)


def test_volume_weight_and_stop():
    rows = option()
    assert rule.premium(S, M, T, rows) == 805
    rows[1].update(high=1400, volume=10_000)
    with pytest.raises(MissingEvidence, match="NO_PREMIUM_STRENGTH"):
        rule.premium(S, M, T, rows)
    with pytest.raises(MissingEvidence, match="WRONG_CONTRACT"):
        rule.premium(Session(S.symbol, "2026-12-21"), M, T, rows)


@pytest.mark.parametrize("change", [dict(quote_ms=CUT-1001), dict(ask_qty=64),
                                    dict(received_ms=CUT+1), dict(contract_key="other")])
def test_book_is_separate(change):
    assert rule.gate(T, 805, B, CUT) is None
    with pytest.raises(MissingEvidence):
        rule.gate(T, 805, dict(B, **change), CUT)


@pytest.mark.asyncio
async def test_read_only_adapter(monkeypatch):
    async def read(cut, keys, start):
        assert start == M - 30 and keys == [S.index_key]
        return MinuteSeries(cut, keys, start, {S.index_key: spot()})

    async def options(keys, start):
        assert start == M-5 and keys == [T["contract_key"]]
        return {keys[0]: option()}

    async def ticks(cut, keys, now):
        assert keys == {T["instrument_key"]} and now == CUT
        return {T["instrument_key"]: dict(best_bid_price=10.00, best_ask_price=10.10,
                                         best_bid_quantity=65, best_ask_quantity=65,
                                         ingest_ts=CUT, received_ts=CUT-30)}

    monkeypatch.setattr(MinuteSeries, "read", read)
    monkeypatch.setattr(expiry_data, "_ticks", ticks)
    cut = SimpleNamespace(s=S, minute=M, now=CUT, end=S.at(M), expiry=S.day, terms=LADDER,
                          master_ms=S.at(550), option_bars=options)
    seen = set()
    got = await rule.observe(cut, seen)
    assert got["observation_only"] and got["contract_key"] == T["contract_key"]
    assert await rule.observe(cut, seen) is None
    cut.expiry = "2026-12-29"
    with pytest.raises(MissingEvidence, match="NOT_EXPIRY_DAY"):
        await rule.observe(cut, set())


def test_pricing_and_extra_minute():
    path = {m: (1000, 1010, 990, 1000, 10) for m in range(M-1,M+18)}
    e = dict(**T, premium_paise=1000, structural_stop_paise=800, minute=M,
             decision_ms=CUT, strategy="S3")
    base = price.outcome(e, S, path, rule.HORIZON)
    late = study.delayed(e, S, path)
    assert (base["first"], base["last"]) == (M+1, M+16)
    assert (late["first"], late["last"]) == (M+2, M+17)
    assert base["net"] == -10*T["lot_size"] - base["fees"] < 0
    assert base["net_stress"] == -20*T["lot_size"] - base["fees_stress"]
    assert e["decision_ms"] == CUT and e["structural_stop_paise"] == 800
    path.pop(M)
    assert study.delayed(e, S, path) == dict(state="WAIT_GAP")


def test_unpriced_and_disjoint_results():
    r = study.result([dict(state="PATH_GAP")])
    assert r["priced"] == 0 and r["net_ex_best"] is None
    d = [dict(symbol="SENSEX", day=x, counts={"NO_PATTERN":16}, events={})
         for x in ("2026-08-31", "2026-09-01")]
    r = study.summarize(d)["groups"]
    assert r["reversal/both/all"]["dates"] == 2
    assert r["resumption/SENSEX/earlier"]["dates"] == r["resumption/SENSEX/later"]["dates"] == 1
