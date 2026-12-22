"""One-worker paper companion. Reads the persisted Upstox feed. No broker client.
The three control journals are read-only. Never backdate or rerun a decision.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime, timezone, timedelta
import logging
import os
import time

from fastapi import FastAPI, Query, HTTPException, Response
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

from app.book_pressure import (SYMBOLS, STEP_MS, VERSION, WAIT, MAX_GAP, advance,
                               assess, permitted, window)
from app.session_spec import session_spec

IST = timezone(timedelta(hours=5, minutes=30))
LOG = logging.getLogger(__name__)
CONTROL = ("original", "flow", "flow_chop")
# Only these fields are read. No account, execution or credential collections.
FIELDS = dict.fromkeys(("instrument_key", "last_price", "ingest_ts", "received_ts", "stream_connection",
                        "volume_traded_today", "best_ask_price", "best_bid_price", "best_ask_quantity",
                        "best_bid_quantity", "source", "initial_snapshot", "market_depth"), 1)
FIELDS["_id"] = 0


def clock():
    return time.time_ns()//1_000_000


def bounds(day):
    spec = session_spec(day)
    if spec.open_min != 555 or spec.expected_candles < 360:
        return 0, 0
    start = int(datetime.fromisoformat(day+"T09:15:00+05:30").timestamp()*1000)
    return start+6*60000, start+355*60000  # 09:21 to before 15:10, flat by 15:15


def tape(db, key, start, cutoff):
    # Use the existing (instrument_key, ts) index to bound work. Last trade
    # times may precede or lead frames. Local receipt controls availability.
    query = dict(instrument_key=key, ts={"$gte":start-60000},
                 ingest_ts={"$gte":start, "$lte":cutoff})
    return list(db.ticks.find(query, FIELDS).max_time_ms(1200))


def contract_pair(db, symbol, day, strike, cutoff, receipts=None):
    u = SYMBOLS[symbol][0]
    # Bind a reusable token to the actual dated contract watched at the time.
    # Require a fresh observed pair as well as the dated master.
    sample = db.premium_forward_quotes.find(dict(
        day=day, underlying_key=u, strike=strike, quote_source="upstox_stream",
        received_ms={"$gt":cutoff-15000,"$lte":cutoff}, sampled_ms={"$lte":cutoff}
    )).sort("received_ms",-1).limit(100)
    quotes = {}
    for q in sample:
        if q["quote_ms"] <= q["received_ms"] <= q["sampled_ms"] and q["expiry"] >= day:
            quotes.setdefault(q["option_type"],q)
    if set(quotes) != {"PE","CE"} or quotes["PE"]["expiry"] != quotes["CE"]["expiry"]:
        return {}
    pair = {}
    for side, q in quotes.items():
        matches = list(db.option_contracts.find(dict(underlying=symbol, strike=strike, side=side,
                      expiry_date=q["expiry"]), {"instrument_key":1,"lot_size":1}).limit(2))
        if len(matches)!=1 or "|".join(matches[0]["instrument_key"].split("|")[:2]) != q["instrument_key"]:
            return {}
        lot = matches[0].get("lot_size")
        if not isinstance(lot,int) or lot<=0:
            return {}
        pair[side] = dict(option_type=side, instrument_key=q["instrument_key"], underlying_key=u,
                          expiry=q["expiry"], strike=strike, lot_size=lot, kind="option")
        if receipts is not None:
            receipts[side] = {k:q[k] for k in ("instrument_key","received_ms","quote_ms","sampled_ms",
                                                "strike","option_type","expiry","underlying_key")}
    return pair


def observe(db, symbol, day, cutoff, evidence=None):
    key, step = SYMBOLS[symbol]
    def recent(k, conn=None):
        return window(tape(db,k,cutoff-35000,cutoff), k, cutoff, conn, spot=k==key)
    spot = recent(key)
    if not spot:
        return {"reason":"spot_gap"}
    strike = int(spot[-1]["last_price"]/step+.5)*step
    receipts = {}
    terms = contract_pair(db,symbol,day,strike,cutoff,receipts)
    if not terms:
        return {"reason":"pair_unavailable","strike":strike}
    legs = {side:recent(c["instrument_key"],spot[-1]["stream_connection"]) for side,c in terms.items()}
    result = assess(symbol,spot,legs,terms,cutoff)
    if evidence is not None and result["reason"] == "signal":
        # ticks is keyed by last trade, not by each spot/queue update.
        # Preserve the as-observed windows separately from mutable outcomes.
        evidence.update(spot=spot,legs=legs,terms=terms,receipts=receipts)
    return result


def prefix(day,symbol):
    return f"{VERSION}:{day}:{symbol}"


def record(db,day,symbol,cutoff,rows):
    bucket = prefix(day,symbol)
    decisions = db.book_paper_checks
    uid = f"{bucket}:{cutoff}"
    if decisions.find_one({"_id":uid},{"_id":1}):
        return
    blocked = permitted(rows,cutoff)
    evidence = {}
    result = {"reason":blocked} if blocked else observe(db,symbol,day,cutoff,evidence)
    # Keep measuring the rest of the session without reopening the attempt
    # budget. A locked observation has no entry, fill, P&L or chart marker.
    if blocked == "daily_lock":
        result["observation"] = observe(db,symbol,day,cutoff)
    observed = clock()
    if observed-cutoff>2000 or observed<cutoff:
        result = {"reason":"late"}
    doc = dict(result, _id=uid, version=VERSION, day=day, symbol=symbol,
               cutoff_ms=cutoff, decision_ms=observed)
    if result["reason"]=="signal":
        # Same atomic write for the immutable setup and the mutable paper state.
        trade = dict(result, day=day, symbol=symbol, arm="pressure", id=uid, decision_ms=observed,
                     entry_after_ms=observed+WAIT, last_ms=observed, state="pending")
        doc["trade"] = trade
        doc["input_window"] = evidence
    try:
        decisions.insert_one(doc)
    except DuplicateKeyError:
        pass


def evaluate_active(db,now):
    checks = db.book_paper_checks
    # A short lag allows the feed writer to finish its current batch. Use the
    # earliest observed eligible tick, never the most recent snapshot.
    watermark = now-450
    for d in checks.find({"version":VERSION,"trade.state":{"$in":["open","pending"]}},{"trade":1}):
        row = d["trade"]
        if watermark<=row["last_ms"]:
            continue
        if watermark-row["last_ms"]>MAX_GAP:
            updated = dict(row,state="unknown",reason="worker_gap",ended_ms=now)
        else:
            ticks = tape(db,row["contract"]["instrument_key"],row["last_ms"],watermark)
            updated = advance(row,ticks,watermark)
        if updated != row:
            change={"$set":{"trade":updated,"updated_ms":now}}
            if watermark-row["last_ms"]<=MAX_GAP:
                # Preserve the exact *sample* consumed, even if the main tick
                # store later overwrites the same last-trade timestamp.
                samples = [{k:t.get(k) for k in ("received_ts","ingest_ts","stream_connection",
                            "initial_snapshot","source","best_bid_price","best_ask_price",
                            "best_bid_quantity","best_ask_quantity")} for t in ticks
                           if row["last_ms"] < t["ingest_ts"] <= updated.get("ended_ms",watermark)]
                if samples:
                    change["$push"]={"samples":{"$each":samples}}
            checks.update_one({"_id":d["_id"],"trade.last_ms":row["last_ms"],"trade.state":row["state"]},
                              change)


def trades(db,day,symbol):
    query = {"version":VERSION, "day":day, "symbol":symbol, "trade":{"$exists":True}}
    return [x["trade"] for x in db.book_paper_checks.find(query,{"trade":1}).sort("cutoff_ms",1)]


def run_once(db,previous):
    now = clock()
    day = datetime.fromtimestamp(now/1000,IST).date().isoformat()
    start,end = bounds(day)
    active = start<=now<end
    slot = now//STEP_MS*STEP_MS
    evaluate_active(db,now)
    if previous != slot:
        # Never replay elapsed slots after downtime. A late launch begins with
        # the first subsequent complete decision slot.
        if active and previous is not None and now-slot<=2000:
            db.book_paper_sessions.update_one({"_id":VERSION+":"+day},
                {"$setOnInsert":{"started_ms":slot,"version":VERSION,"day":day}},upsert=True)
            for symbol in SYMBOLS:
                record(db,day,symbol,slot,trades(db,day,symbol))
        db.book_paper_sessions.update_one({"_id":VERSION},
            {"$set":dict(day=day,heartbeat_ms=clock(),active=active,error=None)},upsert=True)
    return slot, .40 if start<=now<end+320000 else 5


def summary(rows):
    closed = [r["net"] for r in rows if r["state"]=="closed"]
    return dict(attempts=len(rows),closed=len(closed),wins=sum(n>0 for n in closed),
                net_inr=round(sum(closed),2) if closed else None,
                **{k:sum(x["state"]==k for x in rows) for k in ("unknown","missed","pending","open")})


def report(db,day):
    now=clock()
    session=db.book_paper_sessions.find_one({"_id":VERSION+":"+day}) or {}
    worker=db.book_paper_sessions.find_one({"_id":VERSION},{"_id":0}) or {}
    worker["healthy"]=bool(worker and not worker.get("error") and 0<=now-worker["heartbeat_ms"]<15000)
    since=session.get("started_ms")
    result=dict(version=VERSION,day=day,as_of_ms=now,started_ms=since,worker=worker,symbols={},
                execution="sampled_persisted_quotes",promotion_eligible=False)
    for symbol in SYMBOLS:
        query=dict(day=day,symbol=symbol)
        events=db.book_paper_checks
        last=events.find_one(dict(query,version=VERSION),
            {"_id":0,"trade":0,"samples":0,"input_window":0,"connection":0,"observation":0},sort=[("cutoff_ms",-1)])
        rows=trades(db,day,symbol)
        for trade in rows:
            trade.pop("connection",None)
        controls=list(db.premium_forward_trades.find(query,{"_id":0,"plan":0}))
        arms={name:[r for r in controls if r["arm"]==name and since and r["decision_ms"]>=since]
              for name in CONTROL}
        arms["pressure"]=rows
        control=db.premium_forward_status.find_one({"_id":"premium-forward-1"},{"_id":0}) or {}
        control_ok=control.get("day")==day and control.get("active") and 0<=now-control["at_ms"]<45000
        by_reason={r["_id"]:r["n"] for r in events.aggregate([
            {"$match":dict(query,version=VERSION)},{"$group":{"_id":"$reason","n":{"$sum":1}}}])}
        counts=sum(by_reason.values())
        _,end=bounds(day)
        # The current slot is allowed two seconds to commit. Do not report a
        # transient hole or count a later in-progress slot against an old gap.
        through=min(now-2000,end-1)
        due=max(0,(through//STEP_MS-since//STEP_MS)+1) if since else 0
        completed=counts-int(bool(last and last["cutoff_ms"]>through))
        control_query=dict(query,decision_ms={"$gte":since},phase="decision")
        lock=events.find_one(dict(query,version=VERSION,reason={"$in":["unknown_lock","daily_lock"]}),
                             {"cutoff_ms":1},sort=[("cutoff_ms",1)])
        result["symbols"][symbol]=dict(latest=last,checks=counts,absent=max(0,due-completed),
            reasons=by_reason,control_active=bool(control_ok),trades=rows,
            locked_ms=lock["cutoff_ms"] if lock else None,
            control_checks=db.premium_forward_minutes.count_documents(control_query) if since else 0,
            control_gaps=db.premium_forward_minutes.count_documents(dict(control_query,gap=True)) if since else 0,
            summary={k:summary(v) for k,v in arms.items()})
    return result


def initialise(db):
    checks=db.book_paper_checks
    checks.create_index([("version",1),("day",1),("symbol",1),("cutoff_ms",1)],unique=True)
    checks.create_index([("version",1),("trade.state",1)],sparse=True)


async def worker_loop(db):
    previous=None
    while True:
        try:
            previous,delay=await asyncio.to_thread(run_once,db,previous)
        except Exception as exc:
            LOG.exception("Book pressure observation failed")
            previous,delay=None,1
            with suppress(Exception):
                await asyncio.to_thread(db.book_paper_sessions.update_one,{"_id":VERSION},
                    {"$set":{"heartbeat_ms":clock(),"active":False,"error":type(exc).__name__}},upsert=True)
        await asyncio.sleep(delay)


@asynccontextmanager
async def lifespan(app):
    client=MongoClient(os.getenv("MONGO_URL","mongodb://localhost:27017"),serverSelectionTimeoutMS=3000,
                       socketTimeoutMS=4000,connectTimeoutMS=3000)
    db=client[os.getenv("DB_NAME","alphaforge")]
    await asyncio.to_thread(initialise,db)
    app.state.db=db
    task=asyncio.create_task(worker_loop(db))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        client.close()


api=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)


@api.get("/api/charts/orderflow-forward")
def current(response:Response, day:str | None=Query(None,pattern=r"^\d{4}-\d{2}-\d{2}$")):
    try:
        iso=date.fromisoformat(day).isoformat() if day else datetime.now(IST).date().isoformat()
    except ValueError:
        raise HTTPException(400,"Invalid session date")
    response.headers["Cache-Control"]="no-store"
    return report(api.state.db,iso)
