"""Exercise the anchored early observation against disposable, dated Mongo fixtures."""
from copy import deepcopy
from datetime import date

import pytest

from app.option_engine import config, market_inputs, s3_books, s3_minute, s3_shadow, shadow_view
from app.option_engine.market import BOOKS
from tests.test_astra_s3_shadow_mongo import database, _seed, JOURNAL
from tests.test_astra_s3_pullback import window, contracts


async def seed(db, s, side, m):
    await _seed(db, s, side, 65 if side == "CE" else 20)
    # Hold the original five-minute breakout and pullback fixed. Set up the
    # actual close at m and independently retain the later, unobserved bars.
    original = window(s,665,side == "CE")
    prefix = original[:m-640]
    prefix[-1] = dict(original[-1],end_ms=s.at(m),received_ms=s.at(m)+500)
    for row in prefix:
        await db.candles_1m.update_one({"ts":row["end_ms"]-config.MINUTE},
                                      {"$set":{k:row[k]/100 for k in ("open","high","low","close")}})
    pair, series = contracts(s,m,side)
    for i in range(m-14,m+1):
        bars = {key:dict(rows[i-(m-14)],received_ms=s.at(i)+4000) for key,rows in series.items()}
        await db[BOOKS].update_one({"_id":market_inputs._key(s,i)},{"$set":{"bars":bars}})
    assert await s3_shadow.checkpoint(db, s, s.at(660)+20000) == "SCANNING"
    return pair


@pytest.mark.asyncio
@pytest.mark.parametrize("s,side", [(config.Session("NIFTY","2026-12-29"),"CE"),
                                    (config.Session("SENSEX","2026-12-31"),"PE")])
@pytest.mark.parametrize("m", [661,662,663,664])
async def test_first_anchored_price_is_isolated_and_time_scoped(database,s,side,m):
    db, restart = database
    pair = await seed(db,s,side,m)
    q = {"_id":f"{s.symbol}:{s.day}"}
    prior = deepcopy(await db[JOURNAL].find_one(q))
    clock = s.at(m)+s3_minute.WAKE
    assert await s3_minute.check(db,s,lambda:clock-1) == "IDLE"
    assert await s3_minute.check(db,s,lambda:clock) == "EARLY_SHADOW"
    assert not await s3_minute.events(db,s,clock-1)
    e, = await s3_minute.events(restart,s,clock)
    assert e["variant"] == "controlled_pullback_1m" and e["kind"] == "shadow"
    assert e["decision_ms"] == s.at(m)+10000 and e["observed_ms"] == clock
    assert e["contract_key"] == pair[side]["contract_key"] and e["premium"] == 12.05
    assert e["signal_id"] is None and e["observation_only"] and "plan" not in e
    assert not await shadow_view.events(db,s,clock)
    assert await s3_minute.check(restart,s,lambda:clock) == "ALREADY_RECORDED"
    assert await db[JOURNAL].find_one(q) == prior
    assert not await db[config.SHARED_JOURNAL].count_documents({})
    assert not await db[config.COLLECTION].count_documents({})
    doc = await db[JOURNAL].find_one({"_id":s3_minute.identity(s)})
    assert doc["consumed"] and len(doc["checks"]) == 1
    assert "premiums" not in doc["setup"]
    assert 0 < (doc["expires_at"].date() - date.fromisoformat(s.day)).days <= 55


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["book", "primary", "stale", "missing", "late", "aligned"])
async def test_no_price_substitution_or_second_opportunity(database,damage):
    db, restart = database
    s, m = config.Session("NIFTY","2026-12-29"), 661
    await seed(db,s,"CE",m)
    cutoff = s.at(m)+config.GRACE_MS
    now = s.at(m)+s3_minute.WAKE
    if damage == "aligned":
        assert await s3_minute.check(db,s,lambda:s.at(665)+s3_minute.WAKE) == "IDLE"
        return
    if damage == "book":
        await db[BOOKS].update_one({"_id":s3_books._key(s,cutoff)},{"$set":{"ticks":[]}})
    if damage == "primary":
        await db[JOURNAL].update_one({"_id":f"{s.symbol}:{s.day}"},
                                     {"$set":{"arms.pullback.setup":{"minute":660}}})
    if damage == "stale":
        await db.candles_1m.update_one({"ts":s.at(m-1)},{"$set":{"available_ms":cutoff+1}})
    if damage == "missing":
        await db[BOOKS].delete_one({"_id":market_inputs._key(s,m-1)})
    if damage == "late":
        now = s.at(m)+20000
    assert await s3_minute.check(db,s,lambda:now) != "EARLY_SHADOW"
    assert not await s3_minute.events(db,s,now)
    if damage == "book":
        assert await s3_minute.check(restart,s,lambda:now+config.MINUTE) == "ALREADY_RECORDED"
