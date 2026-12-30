"""An independent first early resumption on expiry. No vote, order or simulated fill."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.nse_calendar import is_trading_day
from . import market, market_inputs, s3_books, s3_shadow
from .capture import _until, now_ms
from .config import GRACE_MS, IST, MINUTE, STUDIES, Session
from .s3_spot import original_minutes, verify_regime
from .strategies import s3_compression as base, s3_early
from .terms import MissingEvidence, require

VERSION = "s3-anchored-chart-v1"
WAKE = GRACE_MS + s3_books.SEAL_MS + 50
log = logging.getLogger(__name__)


def identity(s):
    return f"{VERSION}:{s.symbol}:{s.day}"


async def candidate(db, s, m, master):
    end = s3_early.aligned(m)
    query = dict(instrument=s.symbol, ts={"$gte":s.at(end-25), "$lt":s.at(m)})
    docs = await db.candles_1m.find(query, max_time_ms=1000).to_list(length=26)
    rows = original_minutes(s, docs, end-25, m)
    spot = [rows[i] for i in range(end-24, m+1) if i in rows]
    cut = market.MarketCut(db, s, m, master)
    setup = s3_early.pattern(s, m, spot, cut.now)
    if not setup:
        return None
    pair = base.pin(s, end, spot[9], cut.terms, cut.master_ms)
    cut.local = {}
    keys = [t["contract_key"] for t in pair.values()]
    series = (await market_inputs.MinuteSeries.read(cut, keys, start=m-15)).complete()
    result = s3_early.confirm(s, m, setup, pair, series)
    return cut, result, pair, spot, series


async def check(db, s, clock=now_ms):
    start = clock()
    m, offset = divmod(start - s.at(0), MINUTE)
    if not (s3_shadow.enabled() and s.regular and is_trading_day(s.day) and m % 5
            and base.FIRST < m < base.LAST and WAKE <= offset < 20_000):
        return "IDLE"
    journal = db[s3_shadow.COLLECTION]
    # The earlier aligned decision has priority even after a worker restart.
    original = await journal.find_one({"_id": f"{s.symbol}:{s.day}", "version": s3_shadow.VERSION,
                                       "symbol": s.symbol, "session": s.day, "expiry": s.day,
                                       "observation_only": True, "last": {"$gte": m - m % 5}},
                                      {"arms.pullback.setup.minute": 1, "master_ms": 1, "catalogue": 1})
    if not original or original.get("arms", {}).get("pullback", {}).get("setup"):
        return "NO_OPEN_STUDY"
    key = identity(s)
    previous = await journal.find_one({"_id": key}, {"last": 1, "consumed": 1})
    if previous and (previous["consumed"] or previous["last"] >= m):
        return "ALREADY_RECORDED"
    master = await db[market.BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    require(master and master["symbol"] == s.symbol and master["session"] == master["expiry"] == s.day
            and master["known_ms"] == original["master_ms"]
            and s3_shadow.digest(sorted(master["terms"], key=lambda t: t["contract_key"])) == original["catalogue"],
            "WRONG_MASTER")
    result = None
    reason = "NO_PATTERN"
    fields = {}
    try:
        result = await candidate(db, s, m, master)
        if result:
            cut, setup, pair, spot, series = result
            books = await s3_shadow._books(cut, list(pair.values()))
            base.gate(pair, books, setup, cut.now)
            fields["setup"] = dict(minute=m, decision_ms=cut.now, side=setup["side"],
                                   term=pair[setup["side"]], floor_paise=setup["floor_paise"],
                                   books=books, spot=spot[-1:], inputs_hash=s3_shadow.digest([spot, series]))
            reason = "EARLY_SHADOW"
    except MissingEvidence as exc:
        reason = str(exc)
    observed = clock()
    if observed < start or observed >= s.at(m) + 20_000:
        return "LATE"
    if "setup" in fields:
        fields["setup"]["observed_ms"] = observed
    fields.update(last=m, consumed=result is not None, checked_ms=observed)
    # Keep only a short reason per cut and one compact setup. A failed book
    # consumes that first opportunity and cannot be repriced on the next bar.
    scope = dict(_id=key, symbol=s.symbol, session=s.day, expiry=s.day, observation_only=True,
                 version=VERSION, expires_at=datetime.fromtimestamp(s.at(0)/1000, timezone.utc)+timedelta(days=55))
    try:
        updated = await journal.update_one(
            {"_id": key, "last": {"$lt": m}, "consumed": False},
            {"$setOnInsert": scope, "$set": fields, "$push": {"checks": {"minute": m, "reason": reason}}},
            upsert=not previous,
        )
    except DuplicateKeyError:
        return "ALREADY_RECORDED"
    if not (updated.modified_count or updated.upserted_id):
        return "ALREADY_RECORDED"
    if "setup" in fields:
        from .tick_watch import chart_changed
        s3_shadow.record_marker(s, fields["setup"], early=True)
        chart_changed(db, s)
    return reason


async def events(db, s, cutoff):
    if not (s3_shadow.enabled() and s.regular and cutoff >= s.at(base.FIRST+1) + WAKE):
        return []
    query = dict(_id=identity(s), symbol=s.symbol, session=s.day, expiry=s.day,
                 observation_only=True, consumed=True, version=VERSION)
    query["setup.observed_ms"] = {"$lte":cutoff}
    try:
        doc = await asyncio.wait_for(db[s3_shadow.COLLECTION].find_one(query, {"setup":1}), 0.25)
        if not doc:
            return []
        from .shadow_view import _marker
        return [_marker(s, doc["setup"], cutoff, early=True)]
    except (TimeoutError, PyMongoError, MissingEvidence, TypeError, KeyError, ValueError,
            AttributeError, IndexError, ArithmeticError):
        return []


async def run(db):
    while s3_shadow.enabled():
        now = now_ms()
        target = now + ((WAKE-now) % MINUTE or MINUTE)
        day = datetime.fromtimestamp(now/1000, IST).date().isoformat()
        minute = (now - Session("NIFTY",day).at(0)) // MINUTE
        if base.FIRST < minute < base.LAST and minute % 5:
            for symbol in STUDIES:
                try:
                    verify_regime()
                    await asyncio.wait_for(check(db, Session(symbol,day)), 3)
                except Exception as exc:
                    log.warning("ASTRA %s early S3 unavailable (%s)", symbol, type(exc).__name__)
        await _until(target, now_ms, asyncio.sleep)
