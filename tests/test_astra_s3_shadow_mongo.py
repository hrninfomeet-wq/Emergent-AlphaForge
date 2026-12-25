"""Disposable Mongo only. Full S3 shadow decisions with real dated candles and sealed books."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import pytest_asyncio

from app.option_engine import market_inputs, s3_books, simulation
from app.option_engine.config import GRACE_MS, MINUTE, OPEN, SHARED_FLAG, Session
from app.option_engine.market import BOOKS, discard_after
from tests import disposable_mongo_url
from tests.test_astra_s3_pullback import contracts, window

M = 660
JOURNAL = "astra_s3_pullback_shadow"


@pytest_asyncio.fixture
async def database(monkeypatch):
    url = disposable_mongo_url()
    from motor.motor_asyncio import AsyncIOMotorClient

    for flag in (SHARED_FLAG, "ALPHAFORGE_ASTRA_LOCAL_WS", "ALPHAFORGE_ASTRA_MARKET_INPUTS",
                 "ALPHAFORGE_ASTRA_BOOKS", s3_books.FLAG, "ALPHAFORGE_ASTRA_S3_PULLBACK"):
        monkeypatch.setenv(flag, "1")
    name = "tmp_astra_s3_shadow_" + uuid4().hex
    writer = AsyncIOMotorClient(url, serverSelectionTimeoutMS=2000)
    restart = AsyncIOMotorClient(url, serverSelectionTimeoutMS=2000)
    try:
        yield writer[name], restart[name]
    finally:
        await writer.drop_database(name)
        writer.close()
        restart.close()


def _books(s, terms, m, side, master_ms):
    cutoff = s.at(m) + GRACE_MS
    ticks = []
    for t in terms:
        bid = (13 if m == M + 11 else 12) if t["side"] == side else 8
        ticks.append(dict(instrument_key=t["instrument_key"], contract_key=t["contract_key"],
                          expiry_date=s.day, source="upstox_ws_v3", initial_snapshot=False,
                          ts=cutoff-300, received_ts=cutoff-200, ingest_ts=cutoff-100,
                          best_bid_price=bid, best_ask_price=bid+0.05,
                          best_bid_quantity=100, best_ask_quantity=100))
    return dict(_id=s3_books._key(s, cutoff), symbol=s.symbol, session=s.day, expiry=s.day,
                master_ms=master_ms, cutoff=cutoff, sealed_ms=cutoff+80, ticks=ticks,
                keys=[t["instrument_key"] for t in terms], astra_discard_after=discard_after(s, s.day))


async def _seed(db, s, side, lot):
    pair, paths = contracts(s, M, side)
    known, expiry = s.at(OPEN-1), discard_after(s, s.day)
    terms = [dict(t, symbol=s.symbol, expiry=s.day, dte=0, strike=100, lot_size=lot) for t in pair.values()]
    docs = [dict(_id=f"market-v1:{s.symbol}:{s.day}", symbol=s.symbol, session=s.day,
                 expiry=s.day, known_ms=known, terms=terms, future=None, astra_discard_after=expiry)]
    candles = []
    spot = window(s, M, side == "CE")
    for m in range(M-24, M+12):
        end = s.at(m)
        src = spot[min(m, M) - (M-24)]
        prices = {k: src[k]/100 for k in ("open", "high", "low", "close")}
        candles.append(dict(instrument=s.symbol, instrument_key=s.index_key, ts=end-MINUTE,
                            bar_status="final", bar_revision=1, bar_end_ms=end, available_ms=end+500,
                            bar_source="upstox_ws_v3", volume=0, **prices))
        bars = {s.index_key: dict(src, end_ms=end, received_ms=end+4000)}
        if m > M-15:
            for key, rows in paths.items():
                bars[key] = dict(rows[min(m, M) - (M-14)], end_ms=end, received_ms=end+4000)
        docs.append(dict(_id=market_inputs._key(s,m), symbol=s.symbol, session=s.day, expiry=s.day,
                         master_ms=known, source=market_inputs.SOURCE, minute=m,
                         requested_ms=end+3000, received_ms=end+4000, bars=bars, gaps={},
                         astra_discard_after=expiry))
        if m >= M:
            docs.append(_books(s, terms, m, side, known))
    await db.candles_1m.insert_many(candles)
    await db[BOOKS].insert_many(docs)
    return pair[side]["contract_key"]


@pytest.mark.asyncio
@pytest.mark.parametrize("s,side,lot", [
    (Session("NIFTY", "2026-12-29"), "CE", 65),
    (Session("SENSEX", "2026-12-31"), "PE", 20),
])
async def test_shadow_survives_restart_and_revision_without_writing_live_data(database, s, side, lot):
    from app.option_engine import s3_shadow

    db, reopened = database
    contract = await _seed(db, s, side, lot)
    key = {"_id": f"{s.symbol}:{s.day}"}
    assert await s3_shadow.checkpoint(db, s, s.at(M)+19_999) == "MASTER_READY"
    assert not await db[JOURNAL].find_one(key)
    assert await s3_shadow.checkpoint(db, s, s.at(M) + 20_000) == "SCANNING"
    first = await db[JOURNAL].find_one(key)
    assert first["last"] == M
    due = datetime.fromtimestamp(s.at(0)/1000, timezone.utc) + timedelta(days=55)
    assert first["expires_at"].replace(tzinfo=timezone.utc) == due
    assert await db[JOURNAL].count_documents({"expires_at":{"$lte":due}}) == 1
    event = first["arms"]["pullback"]["setup"]
    assert event["minute"] == M and event["side"] == side and event["state"] == "PENDING_ENTRY"
    assert first["observation_only"] and event["term"]["contract_key"] == contract
    assert len(event["spot"]) == 25 and len(event["premiums"]) == 2
    assert all(len(rows) == 15 for rows in event["premiums"].values())
    assert not first["arms"]["compression"]["setup"]

    # A later provider correction removes the apparent pullback. It cannot rewrite an issued decision.
    anchor = {"instrument": s.symbol, "ts": s.at(M-6)}
    old = await db.candles_1m.find_one(anchor, {"_id": 0})
    new_close = 104 if side == "CE" else 96
    await db.candles_1m.update_one(anchor, {"$set": dict(
        bar_history=[old], available_ms=s.at(M)+25_000, bar_revision=2, close=new_close,
        high=max(new_close, old["high"]), low=min(new_close, old["low"]))})
    before = {k: await db[k].find().sort("_id",1).to_list(None) for k in (BOOKS, "candles_1m")}
    await s3_shadow.checkpoint(reopened, s, s.at(M)+30_000)
    assert await reopened[JOURNAL].find_one(key) == first

    for m in range(M+1, M+12):
        assert await s3_shadow.checkpoint(reopened, s, s.at(m)+20_000) == "SCANNING"
        current = await reopened[JOURNAL].find_one(key)
        assert current["last"] == m
        assert current["cuts"][0] == first["cuts"][0]
        event = current["arms"]["pullback"]["setup"]
        assert event["minute"] == M and event["side"] == side
        if m < M+11:
            assert event["state"] == "TRACKING"
    assert event["state"] == "SIMULATED_BOOKS"
    assert event["last"] == M+11 and event["reason"] == "TIME"
    assert [r["minute"] for r in event["path"]] == list(range(M+1,M+12))
    fees = simulation.charges(s.symbol, {"brokerage":20}, 1210, 1295, lot, s.at(M+11)+GRACE_MS)
    assert event["net"] == (1295-1210)*lot-fees
    assert await db[JOURNAL].count_documents({}) == 1
    assert set(await db.list_collection_names()) == {BOOKS, "candles_1m", JOURNAL}
    for collection, original in before.items():
        assert await db[collection].find().sort("_id",1).to_list(None) == original


@pytest.mark.asyncio
async def test_holiday_no_master_nonexpiry_and_isolation(database, monkeypatch):
    from app.option_engine import s3_shadow as shadow

    db, _ = database
    holiday = Session("SENSEX","2026-12-25")
    await shadow.poll(db,holiday.at(M))
    worker = await db[JOURNAL].find_one({"_id":"worker"})
    assert worker["symbols"] == {"NIFTY":"CLOSED","SENSEX":"CLOSED"}
    s = Session("SENSEX","2026-12-29")
    now = s.at(M)+20000
    assert await shadow.checkpoint(db,s,now) == "NO_MASTER"
    await db[BOOKS].insert_one(dict(_id=f"market-v1:{s.symbol}:{s.day}",expiry="2026-12-31"))
    assert await shadow.checkpoint(db,s,now) == "NOT_EXPIRY_DAY"
    assert await shadow.checkpoint(db,s,holiday.at(M)) == "WRONG_SESSION_DATE"
    monkeypatch.setenv(shadow.FLAG, "0")
    assert await shadow.checkpoint(db,s,now) == "DISABLED"
    assert await db[JOURNAL].count_documents({}) == 1


@pytest.mark.asyncio
async def test_missing_later_quote_is_terminal_even_after_recovery(database):
    from app.option_engine import s3_shadow as shadow
    db, reopened = database
    s = Session("SENSEX", "2026-12-31")
    await _seed(db, s, "PE", 20)
    key = {"_id":s3_books._key(s,s.at(M+2)+GRACE_MS)}
    old = await db[BOOKS].find_one(key)
    await db[BOOKS].update_one(key, {"$set":{"ticks":[]}})
    await shadow.checkpoint(db,s,s.at(M+2)+20000)
    await db[BOOKS].replace_one(key,old)
    await shadow.checkpoint(reopened,s,s.at(M+11)+20000)
    event = (await db[JOURNAL].find_one({"_id":f"{s.symbol}:{s.day}"}))["arms"]["pullback"]["setup"]
    assert event["state"] == "EXIT_PATH_GAP" and event["missing_minute"] == M+2
    assert len(event["path"]) == 1 and "net" not in event


@pytest.mark.asyncio
async def test_catchup_keeps_original_pullback_and_consumes_missing_book(database):
    from app.option_engine import s3_shadow

    db, reopened = database
    s = Session("NIFTY", "2026-12-29")
    await _seed(db, s, "CE", 65)
    # Cold start with a corrected historical candle already present and a missing decision book.
    anchor = {"instrument": s.symbol, "ts": s.at(M-6)}
    old = await db.candles_1m.find_one(anchor, {"_id":0})
    await db.candles_1m.update_one(anchor, {"$set": dict(
        bar_history=[old], available_ms=s.at(M)+25_000, bar_revision=2, close=104, high=104)})
    await db[BOOKS].update_one({"_id":s3_books._key(s,s.at(M)+GRACE_MS)}, {"$set":{"ticks":[]}})
    assert await s3_shadow.checkpoint(db,s,s.at(821)+20_000) == "COMPLETE"
    key = {"_id": f"{s.symbol}:{s.day}"}
    record = await db[JOURNAL].find_one(key)
    assert record["last"] == 821 and [r["minute"] for r in record["cuts"]] == list(range(660,811,5))
    attempt = record["arms"]["pullback"]["setup"]
    assert attempt["minute"] == M and attempt["state"] == "MISSING_OR_MISMATCHED_BOOK"
    assert not attempt["path"] and "net" not in attempt
    assert all(row["pullback"]["reason"] == "AFTER_FIRST_SETUP" for row in record["cuts"][1:])
    assert await s3_shadow.checkpoint(reopened,s,s.at(822)+20_000) == "COMPLETE"
    assert await reopened[JOURNAL].find_one(key) == record
