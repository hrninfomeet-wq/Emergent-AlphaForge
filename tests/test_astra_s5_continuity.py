"""Evidence, isolation and clock boundaries for pinned S5 recovery. No trading feed."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.option_engine import config, coordinator, features, market_inputs as mi, quote_window
from app.option_engine import s5_continuity as recovery
from app.option_engine.strategies import s5
from app.option_engine.terms import MissingEvidence

S = config.Session("NIFTY", "2026-12-24")
M = 611
E = S.at(M)
K = E+config.GRACE_MS
D = "2026-12-29"


@pytest.fixture
def fixture(monkeypatch):
    for flag in ("OBSERVER", "LOCAL_WS", "MARKET_INPUTS", "ADAPTIVE_INPUTS", "BOOKS"):
        monkeypatch.setenv("ALPHAFORGE_ASTRA_"+flag, "1")
    for flag in ("CURRENT_OBSERVER", "CURRENT_CAPTURE", "CURRENT_INDEX"):
        monkeypatch.setenv("ALPHAFORGE_S5_"+flag, "1")
    monkeypatch.delenv("ALPHAFORGE_S5_FULL_STRIP", raising=False)
    pins, bars = {}, {}
    for i, side in enumerate(config.SIDES):
        token = f"NSE_FO|{4100+i}"
        key = token+"|"+D
        pins[side] = dict(contract_key=key, instrument_key=token, expiry=D, dte=2, side=side,
                          strike=25000+i*50, lot_size=65, above=False, used=False,
                          base_paise=6000, opening_id="frozen-"+side)
        bars[key] = dict(key=key, open=7000, low=6000, high=9600, close=9000-i*100, volume=650,
                         end_ms=E, final=True, received_ms=E+3000)
    terms = [dict(t, tick_paise=5, strike_paise=t["strike"]*100) for t in pins.values()]
    known = S.at(550)
    state = dict(done=False, last=M-1, through_ms=E-50000, source="shortlist", pins=pins, batch_index=True)
    scope = dict(symbol=S.symbol, session=S.day, expiry=D)
    master = dict(scope, known_ms=known, terms=terms)
    rest = dict(scope, _id=mi._key(S, M), source=mi.SOURCE, minute=M, master_ms=known, bars=bars,
                gaps={}, requested_ms=E+2000, received_ms=E+3000)
    ws = dict(deepcopy(rest), _id=mi._ws_key(S, M), source=mi.WS_SOURCE, sealed_ms=K)
    for leg in ws["bars"].values():
        leg.update(source=mi.WS_SOURCE, frame_ms=E+1000)
    spot = dict(instrument=S.symbol, ts=E-config.MINUTE, close=25100, available_ms=E+100,
                bar_status="final", bar_source="upstox_ws_v3")
    primary = dict(scope, _id=f"{S.key}:{M}", version=config.VERSION, slot=M, started_ms=E+1000,
                   sealed=True, sealed_ms=E+1500, expected_bar_ms=E-config.MINUTE, deadline_ms=K,
                   batch_index=True, pinned_keys=list(bars), dte=2, rows=[], index=None,
                   attempts=[dict(error="RATE_LIMITED", keys=[S.index_key]+[p["instrument_key"] for p in terms])],
                   coverage=dict(requested=2, received=0, failed=2,
                                 issues={k: "RATE_LIMITED" for k in bars}))
    docs = {rest["_id"]: rest, ws["_id"]: ws, f"market-v1:{S.symbol}:{S.day}": master,
            primary["_id"]: primary, S.key: {"state":state}}
    db = MagicMock()
    db.candles_1m.find_one = AsyncMock(return_value=spot)
    db[mi.BOOKS].find_one = AsyncMock(side_effect=lambda q,*a: docs.get(q["_id"]))
    return SimpleNamespace(**locals())


async def collect(f):
    packet = dict(minute=M)
    await coordinator._collect(f.db, S, f.state, packet)
    return dict(packet, decision_ms=K+50)


@pytest.mark.asyncio
@pytest.mark.parametrize("ws,reason", [(True, "RATE_LIMITED"), (False,"MARKET_BUSY"),
                                         (False,"BUDGET_EXHAUSTED"), (True,"OHLC_TIMEOUT")])
async def test_exact_pair_primary_evidence_preserved(fixture, ws, reason):
    f = fixture
    f.primary["attempts"][0]["error"] = reason
    f.primary["coverage"]["issues"] = {k: reason for k in f.bars}
    old = deepcopy(f.primary)
    if ws:
        f.docs.pop(f.rest["_id"])
    packet = await collect(f)
    assert f.primary == old and packet["capture"]["failed"] == 2
    proof = packet["capture"]["recovery"]
    assert proof["cause"] == reason
    assert proof["source"] == (mi.WS_SOURCE if ws else mi.SOURCE)
    state, events = s5.advance(S, f.state, packet)
    assert events[0]["kind"] == "signal" and events[0]["side"] == "CE"
    assert state["pins"]["CE"]["used"] and not state["pins"]["PE"]["used"]
    assert s5.advance(S, f.state, deepcopy(packet)) == (state, events)
    packet["bars"][0]["volume"] = 0
    with pytest.raises(MissingEvidence):
        features.checked_bars(S, packet, f.terms)


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", [
    "late", "wrong_master", "missing", "split", "bad_clock", "off_grid", "zero", "forming",
    "wrong_term", "wrong_side", "bad_source", "duplicate", "conflict", "stale_spot",
    "early_spot", "late_spot", "wrong_spot", "wrong_minute", "stream_conflict", "disabled",
    "missing_identity", "unavailable", "wrong_dte"
])
async def test_fail_closed(fixture, problem, monkeypatch):
    f = fixture
    a,b = f.bars
    if problem == "late": f.ws["sealed_ms"] = K+1
    if problem == "wrong_master": f.ws["master_ms"] += 1
    if problem == "missing": f.docs.pop(f.rest["_id"]); f.docs.pop(f.ws["_id"])
    if problem == "split": f.bars.pop(a); f.ws["bars"].pop(b)
    if problem == "bad_clock": f.ws["bars"][a]["frame_ms"] = E-1
    if problem == "off_grid": f.bars[b]["open"] += 1
    if problem == "zero": f.bars[b]["volume"] = 0
    if problem == "forming": f.bars[a]["final"] = False
    if problem == "wrong_term": f.terms[0]["strike_paise"] += 1
    if problem == "wrong_side": f.terms[0]["side"] = "PE"
    if problem == "bad_source": f.rest["source"] = "historical"
    if problem == "duplicate": f.terms.append(f.terms[0])
    if problem == "conflict": f.bars[a]["close"] += 5; f.bars.pop(b)
    if problem == "stale_spot": f.spot["bar_status"] = "forming"
    if problem == "early_spot": f.spot["available_ms"] = E-1
    if problem == "late_spot": f.spot["available_ms"] = K+1
    if problem == "wrong_spot": f.spot["instrument"] = "SENSEX"
    if problem == "wrong_minute": f.bars[b]["end_ms"] += config.MINUTE
    if problem == "stream_conflict": f.ws["gaps"][b] = "CONFLICTING_STREAM_MINUTE"
    if problem == "disabled": monkeypatch.delenv("ALPHAFORGE_ASTRA_ADAPTIVE_INPUTS")
    if problem == "missing_identity": f.primary["pinned_keys"].pop()
    if problem == "unavailable": f.db.candles_1m.find_one.side_effect = TimeoutError
    if problem == "wrong_dte": f.primary["dte"] = 0
    with pytest.raises(MissingEvidence):
        await collect(f)


def test_cannot_recover_opening_or_mutate_partial_batches(fixture):
    f = fixture
    assert not recovery.eligible(S, config.REFERENCE, f.terms, f.primary)
    for change in (dict(rows=[{}]), dict(attempts=[]), dict(attempts=2*f.primary["attempts"]),
                   dict(deadline_ms=K+1), dict(pinned_keys=[])):
        assert not recovery.eligible(S, M, f.terms, dict(f.primary, **change))
    f.primary["coverage"]["issues"] = {key:"ZERO_VOLUME" for key in f.bars}
    assert not recovery.eligible(S,M,f.terms,f.primary)


@pytest.mark.asyncio
async def test_prearmed_bucket_is_not_replaced(fixture):
    f = fixture
    tokens = await mi._pins(f.db, S.day)
    assert set(tokens.values()) == set(f.bars)
    token, key = next(iter(tokens.items()))
    from app.upstox_stream import UpstoxMarketStreamManager
    stream = object.__new__(UpstoxMarketStreamManager)
    stream._i1_windows = {}
    tick = dict(instrument_key=token, received_ts=E, ingest_ts=E+50, initial_snapshot=False,
                mode="full", source="upstox_ws_v3", stream_connection="one", stream_connected_ms=E-90000)
    frame = dict(marketOHLC=dict(ohlc=[dict(ts=E-config.MINUTE, interval="I1",
                                           open=60, high=95, low=60, close=90, vol=125)]))
    store = f.db[mi.BOOKS]
    store.insert_one = AsyncMock()
    item = dict(s=S, expiry=D, tokens=tokens, master_ms=f.master["known_ms"])
    with stream.watch_i1(tokens, E-config.MINUTE) as records:
        stream._observe_i1(tick, frame)
        await mi._observe(f.db, stream, [item], list(tokens), M, E,
                          lambda: K-1000, asyncio.sleep, (tokens, records))
    assert not stream._i1_windows
    doc = store.insert_one.await_args.args[0]
    assert doc["bars"][key]["received_ms"] == E+50 and len(doc["gaps"]) == 1


def test_expiry_followup_does_not_extend_signal_windows(fixture,monkeypatch):
    assert mi.STOP == 900 and quote_window.END == 900
    assert mi.input_stop(S, S.day) == 902 and mi.input_stop(S, D) == 900
    assert quote_window.window_end() == 901
    monkeypatch.delenv("ALPHAFORGE_ASTRA_ADAPTIVE_INPUTS")
    assert mi.input_stop(S, S.day) == quote_window.window_end() == 900
