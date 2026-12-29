"""S7 through the production worker, disposable journal and actual chart API. No external feed."""
from datetime import datetime
from unittest.mock import AsyncMock
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from app.option_engine import s7_observer as worker
from app.option_engine.config import IST, MINUTE, Session
from app.option_engine.strategies import s7_reversal as rule
from app.option_engine.terms import MissingEvidence
from app.routers import astra_lab
from tests.test_astra_shared_observer import database

DAY, EXPIRY = "2026-12-30", "2026-12-31"
S = Session("SENSEX", DAY)
CE, PE = "BSE_FO|813001", "BSE_FO|813002"
STRIKE = 81300


def bar(o, h, low, c, volume=100):
    return dict(open=o, high=h, low=low, close=c, volume=volume)


def path(peak):
    rows = [bar(96, 98, 93, 97) for _ in range(10)]
    rows[0]["high"] = peak
    return rows + [bar(94, 98, 90, 92), bar(92, 102, 92, 100, 160)]


@pytest.mark.parametrize("peak", [98, 179.95, 180, 200, 225, 225.05, 600, 9000])
def test_drawdown_is_context_only(peak):
    hit = rule.recovery(path(peak))
    assert hit["drawdown_pct"] == round((peak - 90) * 100 / peak, 4)
    assert (hit["normal_range"], hit["volume_ratio"]) == (5, 1.6)


def test_adapts_volume_range_hold_and_candle_order():
    rows = path(200)
    rows[-1]["volume"] = 99
    assert not rule.recovery(rows)
    for r in rows[:-2]:
        r.update(volume=80, high=103.05)
    assert not rule.recovery(rows)
    for r in rows[:-2]:
        r.update(high=103)
    assert rule.recovery(rows)
    rows[-1]["low"] = 89.95
    assert not rule.recovery(rows)
    rows[-1].update(low=92, close=98)
    assert not rule.recovery(rows)
    with pytest.raises(MissingEvidence):
        rule.recovery(rows[1:])


def frame(key, b):
    return dict(instrument_key=key, initial_snapshot=False, ts=b + 45_200, received_ts=b + 45_300,
                ingest_ts=b + 45_400, stream_connection="fixture", stream_connected_ms=b - MINUTE,
                source="upstox_ws_v3", last_price=82073.25, best_ask_price=100, best_bid_price=99.5,
                best_ask_quantity=20, best_bid_quantity=20)


def setup(s, minute, side):
    b = s.at(minute)
    history = [bar(82100, 82120, 82080, 82105) for _ in range(14)]
    if side == "CE":
        history += [bar(82045, 82050, 82000, 82030), bar(82030, 82080, 82005, 82070)]
    else:
        history += [bar(82160, 82180, 82130, 82150), bar(82150, 82160, 82040, 82060)]
    history = [dict(**z, instrument="SENSEX", instrument_key=s.index_key, ts=b + (i-16)*MINUTE,
                    bar_status="final", bar_end_ms=b + (i-15)*MINUTE, available_ms=b + (i-15)*MINUTE + 300)
               for i, z in enumerate(history)]
    master = [dict(underlying=s.symbol, underlying_key=s.index_key, strike=STRIKE, instrument_key=k,
                   expiry_date=EXPIRY, source="current_option_contract", lot_size=20,
                   side=name, master_snapshot_at=b-30*MINUTE) for name, k in (("CE", CE), ("PE", PE))]
    snaps = []
    for j in range(6):
        t = b - j * MINUTE
        row = {"strike": STRIKE}
        for name, k in (("CE", CE), ("PE", PE)):
            row[name.lower()] = dict(instrument_key=k, oi=50000 + j * (20 if side == name else -20),
                                     volume=5000 - 100*j, ask_price=100, bid_price=99.5, ask_qty=20, bid_qty=40)
        snaps.append(dict(instrument=s.symbol, session_date=s.day, expiry_date=EXPIRY, requested_expiry_date=EXPIRY,
                          underlying_key=s.index_key, ts=t, received_at_ms=t+45_250, captured_at_ms=t+45_000,
                          source="upstox_rest_v2", strike_count=1, strikes=[row]))
    return history, master, snaps


@pytest.mark.parametrize("field,value", [("bid_qty", 0), ("bid_price", 98.95), ("volume", 4300),
                                        ("oi", 50100), ("instrument_key", PE)])
def test_rejects_alias_oi_and_liquidity(field, value):
    _, terms, docs = setup(S, 666, "CE")
    master = {r["instrument_key"]: dict(r, expiry=EXPIRY) for r in terms}
    docs[0]["strikes"][0]["ce"][field] = value
    assert not rule.screen(S, EXPIRY, docs, master, S.at(666)+46_000, "CE")[0]


def test_stale_or_mismatched_chain():
    _, terms, docs = setup(S, 666, "PE")
    master = {r["instrument_key"]: dict(r, expiry=EXPIRY) for r in terms}
    t = docs[0]["received_at_ms"]
    picks, matched = rule.screen(S, EXPIRY, docs, master, t, "PE")
    assert matched == 2 and picks[0]["term"]["instrument_key"] == PE
    with pytest.raises(MissingEvidence):
        rule.screen(S, EXPIRY, docs, master, t+75001, "PE")
    docs[3]["requested_expiry_date"] = DAY
    with pytest.raises(MissingEvidence):
        rule.screen(S, EXPIRY, docs, master, t, "PE")


def test_no_downgrade_on_wide_book_or_lost_strength():
    rows, terms, docs = setup(S, 666, "CE")
    master = {r["instrument_key"]: dict(r, expiry=EXPIRY, contract_key=r["instrument_key"]+"|"+EXPIRY) for r in terms}
    b = S.at(666)
    pick = rule.screen(S, EXPIRY, docs, master, b+46_000, "CE")[0][0]
    args = (S, 666, pick, rows[-2], rule.recovery(path(200)), frame(S.index_key, b))
    with pytest.raises(MissingEvidence, match="ILLIQUID"):
        rule.marker(*args, dict(frame(CE, b), best_bid_price=93), b+46_000)
    with pytest.raises(MissingEvidence, match="WRONG_BOOK_CONTRACT"):
        rule.marker(*args, dict(frame(CE, b), expiry_date=DAY), b+46_000)
    with pytest.raises(MissingEvidence, match="STALE_BOOK"):
        rule.marker(*args[:-1], frame(S.index_key, b+4000), None, b+50_001)
    with pytest.raises(MissingEvidence, match="STALE_SPOT"):
        rule.marker(*args, None, b+55_000)
    assert not rule.marker(*args, dict(frame(CE, b), best_bid_price=97.8, best_ask_price=98), b+46_000)
    assert rule.marker(*args, None, b+46_000)["details"]["book_source"] == "CHAIN_LOCAL"
    assert rule.levels(100.05) == (88.05, 120.1, 130.1)


async def exercise(db, monkeypatch, day=DAY, minute=666, side="CE", peak=98, stream_book=True):
    s = Session("SENSEX", day)
    b = s.at(minute)
    t = b + 46_000
    rows, master, docs = setup(s, minute, side)
    await db.candles_1m.insert_many(rows)
    await db.option_contracts.insert_many(master + [dict(master[0], instrument_key="BSE_FO|77777")])
    await db.chain_snapshots.insert_many(docs)
    monkeypatch.setenv("ALPHAFORGE_ASTRA_OBSERVER", "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    monkeypatch.delenv("ALPHAFORGE_ASTRA_SHADOW", raising=False)
    monkeypatch.setattr(astra_lab, "get_db", lambda: db)
    monkeypatch.setattr(astra_lab, "datetime", SimpleNamespace(now=lambda zone: datetime.fromtimestamp(t/1000, IST)))
    stream = SimpleNamespace(latest_tick_for=lambda k: frame(k, b) if stream_book or k == s.index_key else None)
    candles = [[datetime.fromtimestamp((b+(i-12)*MINUTE)/1000, IST).isoformat(),
                *[r[f] for f in ("open", "high", "low", "close", "volume")]]
               for i, r in enumerate(path(peak))]
    read = AsyncMock(return_value=dict(status="success", data={"candles": list(reversed(candles))}))
    monkeypatch.setattr(worker.MarketData, "_get", read)
    # Real worker, only substitute the market transport and clock.
    result = await worker.asyncio.wait_for(worker.check(db, stream, s, clock=lambda: t), 5)
    assert result == ("OBSERVED", 1, 2, 0)
    key = CE if side == "CE" else PE
    assert read.await_count == 1 and key.replace("|", "%7C") in read.await_args.args[0]
    app = FastAPI()
    app.include_router(astra_lab.api)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://offline.invalid") as c:
        params = dict(symbol="SENSEX", session=day)
        url = "/option-engine/lab/signals"
        before = await c.get(url, params=dict(params, as_of_ms=t-1))
        assert before.status_code == 200 and not before.json().get("shadow_events")
        response = await c.get(url, params=params)
        assert response.status_code == 200, response.text
        response = response.json()
        assert response["status"] == "ENABLED" and not response["events"]
        event, = response["shadow_events"]
        assert event["side"] == side and event["instrument_key"] == key and event["expiry"] == EXPIRY
        assert event["kind"] == "shadow" and event["strategy"] == "S7"
        assert not event["signal_id"] and "plan" not in event and event["observation_only"] is True
        assert (event["premium"], event["stop"], event["target"], event["target2"]) == (100, 88, 120, 130)
        assert event["observed_ms"] == event["decision_ms"] == t
        assert event["details"]["book_source"] == ("WS_FRAME" if stream_book else "CHAIN_LOCAL")
        assert event["details"]["drawdown_pct"] == round(100*(1-90/peak), 4)
        assert not await worker._record(db, event, {})
        assert len(await worker.events(db, s, t)) == 1
        assert not await worker.events(db, Session("NIFTY", day), t)
        assert read.await_count == 1
        return response


@pytest.mark.asyncio
@pytest.mark.parametrize("day,minute,side,peak,ws", [(DAY, 571, "CE", 98, True), (DAY, 666, "PE", 200, False),
                                                    (EXPIRY, 760, "CE", 600, False), (EXPIRY, 929, "PE", 110, True)])
async def test_end_to_end(database, monkeypatch, day, minute, side, peak, ws):
    response = await exercise(database, monkeypatch, day, minute, side, peak, ws)
    event, = response["shadow_events"]
    await database[worker.COLLECTION].insert_one(dict(_id="bad", session=day, version=rule.VERSION,
        observed_ms=event["observed_ms"], observation_only=True, event=["bad data"]))
    assert await worker.events(database, Session("SENSEX", day), event["observed_ms"]) == [event]
    await database[worker.COLLECTION].update_one({"_id": event["id"]}, {"$set": {"event.premium": 123}})
    assert not await worker.events(database, Session("SENSEX", day), event["observed_ms"])


@pytest.mark.asyncio
async def test_outside_window_and_symbol():
    for symbol, minute in (("SENSEX", 570), ("SENSEX", 930), ("NIFTY", 700)):
        assert (await worker.check(None, None, Session(symbol, DAY), clock=lambda: S.at(minute)+6000))[0] == "IDLE"
