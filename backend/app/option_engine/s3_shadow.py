"""Expiry-only paired S3 experiment. No live signal, broker or order interfaces."""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os

from pymongo.errors import DuplicateKeyError

from app.nse_calendar import is_trading_day
from . import expiry_data, latency, market, market_inputs, s3_books, simulation
from .capture import _until, now_ms
from .config import GRACE_MS, IST, MINUTE, STUDIES, Session
from .s3_spot import original_minutes, verify_regime
from .strategies import expiry, s3_compression as base, s3_pullback as rule
from .terms import MissingEvidence, require, stamp

log = logging.getLogger(__name__)
COLLECTION = "astra_s3_pullback_shadow"
FLAG = "ALPHAFORGE_ASTRA_S3_PULLBACK"
VERSION = "s3-pullback-shadow-v1"
FIRST, LAST, END = base.FIRST, base.LAST, s3_books.LAST
WAKE = 20_000   # Evaluate after persistence, never extend the +10 s evidence cutoff.
VETO = {"NO_COMPRESSION", "NO_EXPANSION", "NO_OPPOSITE_WEAKNESS", "NO_PREMIUM_STRENGTH"}


def enabled():
    return os.getenv(FLAG) == "1" and s3_books.enabled()


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def initial(s, master):
    return dict(_id=f"{s.symbol}:{s.day}", version=VERSION, observation_only=True,
                symbol=s.symbol, session=s.day, expiry=s.day, master_ms=master["known_ms"],
                catalogue=digest(sorted(master["terms"], key=lambda t: t["contract_key"])),
                expires_at=datetime.fromtimestamp(s.at(0)/1000, timezone.utc)+timedelta(days=55),
                last=FIRST-1, cuts=[], arms={k:dict(setup=None, gaps=0, counts={})
                                          for k in ("pullback","compression")})


async def _books(cut, terms):
    tokens = {v["instrument_key"] for v in terms}
    ticks = await s3_books.ticks(cut, tokens, cut.now)
    books = expiry_data._books([dict(t, expiry=cut.s.day) for t in terms], ticks)
    return {k: {f:v for f,v in row.items() if f not in ("oi","oi_ms")} for k,row in books.items()}


def signal(arm, s, m, spot):
    if arm == "pullback":
        return rule.pattern(s, m, spot, s.at(m)+GRACE_MS)
    # Use the same sealed ATM anchor. Compression only needs the last 15 closes.
    side = base.direction(s, m, spot[-15:])
    return {"side": side} if side else None


async def select(cut, arm, spot, out):
    """Pin and confirm before inspecting liquidity. Book failure consumes the slot."""
    s, m = cut.s, cut.minute
    pattern = signal(arm, s, m, spot)
    if not pattern:
        return "NO_PATTERN"
    out["side"] = pattern["side"]
    pair = base.pin(s, m, spot[-16], cut.terms, cut.master_ms)
    keys = [t["contract_key"] for t in pair.values()]
    out["pair"] = keys
    # Only original sealed I1 observations. No historical option-candle substitutions.
    inputs = await market_inputs.MinuteSeries.read(cut, keys, start=m-15)
    series = inputs.complete()
    if arm == "pullback":
        candidate = rule.confirm(s, m, pattern, pair, series)
    else:
        candidate = base.compression(s, m, pattern["side"], pair, series)
        if candidate["reason"] != "SETUP":
            return candidate["reason"]
    selected = pair[candidate["side"]]
    setup = dict(minute=m, decision_ms=cut.now, side=candidate["side"], term=selected,
                 floor_paise=candidate["floor_paise"], spot=spot, premiums=series, path=[])
    try:
        setup["books"] = await _books(cut, list(pair.values()))
        base.gate(pair, setup["books"], candidate, cut.now)
        setup["state"] = "PENDING_ENTRY"
    except MissingEvidence as exc:
        setup["state"] = str(exc)
    return setup


async def decide(db, s, master, m, state):
    """Minute m is an end time. Never read a later revision as the original event."""
    start = m - rule.LOOKBACK
    query = dict(instrument=s.symbol, ts={"$gte":s.at(start), "$lt":s.at(m)})
    docs = await db.candles_1m.find(query, max_time_ms=1500).to_list(length=rule.LOOKBACK+1)
    rows = original_minutes(s, docs, start, m)
    cut = market.MarketCut(db, s, m, master)
    cut.local = {}  # Explicitly allow the sealed local WS supplement.
    item = dict(minute=m, decision_ms=cut.now, spot_count=len(rows), spot_hash=digest(rows))
    for name, arm in state["arms"].items():
        detail = item[name] = {}
        if arm["setup"]:
            detail["reason"] = "AFTER_FIRST_SETUP"
            continue
        try:
            width = rule.LOOKBACK if name == "pullback" else 16
            window = [rows[i] for i in range(m-width+1,m+1) if i in rows]
            require(len(window) == width, "MISSING_ORIGINAL_SPOT")
            result = await select(cut, name, window, detail)
        except MissingEvidence as exc:
            result = str(exc)
        if isinstance(result, dict):
            arm["setup"] = result
            result["prior_gaps"] = arm["gaps"]
            detail["reason"] = "SETUP"
        else:
            detail["reason"] = result
            if result not in VETO and result != "NO_PATTERN":
                arm["gaps"] += 1
        counts = arm["counts"]
        counts[detail["reason"]] = counts.get(detail["reason"], 0) + 1
    state["cuts"].append(item)


async def follow(cut, setup):
    """One-lot quote simulation only. Require a fresh book at every sampled minute."""
    if setup["state"] not in ("PENDING_ENTRY","TRACKING") or cut.minute <= setup["minute"]:
        return
    t = setup["term"]
    tick, lot = t["tick_paise"], t["lot_size"]
    first = setup["minute"] + 1
    require(cut.minute == first + len(setup["path"]), "NONCONTIGUOUS_PATH")
    try:
        books = await _books(cut, [t])
        quote = expiry._book(t, books.get(t["contract_key"]), cut.now)
    except MissingEvidence as exc:
        setup.update(state="ENTRY_UNPRICED" if cut.minute == first else "EXIT_PATH_GAP",
                     missing_minute=cut.minute, reason=str(exc))
        return
    setup["path"].append(dict(quote, minute=cut.minute))
    bid = quote["bid_paise"]
    if cut.minute == first:
        entry = quote["ask_paise"] + tick
        stop = simulation.stop(dict(strategy="S3", structure=setup["floor_paise"], tick_paise=tick), entry)
        if not 0 < stop < bid:
            setup["state"] = "INVALID_STOP"
            return
        setup.update(state="TRACKING", entry=entry, peak=entry, stop=stop)
        return
    setup["peak"] = max(setup["peak"], bid)
    setup["stop"] = simulation.peak_trail("S3", setup["entry"], setup["peak"], 0, tick, setup["stop"])
    if bid <= setup["stop"] or cut.minute == first+base.HORIZON:
        sale = bid - tick
        if sale <= 0:
            setup["state"] = "EXIT_UNPRICED"
            return
        fees = simulation.charges(cut.s.symbol, {"brokerage":20}, setup["entry"], sale, lot, cut.now)
        setup.update(state="SIMULATED_BOOKS", last=cut.minute, exit=sale, fees=fees,
                     net=(sale-setup["entry"])*lot-fees, reason="STOP" if bid <= setup["stop"] else "TIME")

def record_marker(s, setup, *, early=False):
    """Measure only a newly persisted, displayable marker. No additional reads."""
    try:
        from .shadow_view import _marker
        event = _marker(s, setup, setup["observed_ms"], early=early)
        book = setup["books"][event["contract_key"]]
        latency.produced(event, feed_ms=stamp(book["quote_ms"]), received_ms=stamp(book["received_ms"]))
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError, AttributeError):
        return


async def checkpoint(db, s, now):
    """Advance in order. A stale or concurrent worker cannot replace a prior decision."""
    if not enabled():
        return "DISABLED"
    if datetime.fromtimestamp(now/1000, IST).date().isoformat() != s.day:
        return "WRONG_SESSION_DATE"
    if not is_trading_day(s.day) or not s.regular:
        return "CLOSED"
    if now < s.at(FIRST-1):
        return "WAITING"
    collection = db[COLLECTION]
    prior = await collection.find_one({"_id": f"{s.symbol}:{s.day}"})
    if prior and prior["last"] == END:
        return "COMPLETE"
    if now >= s.at(16*60):
        return "INCOMPLETE" if prior else "OUTSIDE_WINDOW"
    master = await db[market.BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    if not master:
        return "NO_MASTER"
    if master["expiry"] != s.day:
        return "NOT_EXPIRY_DAY"
    require(master["symbol"] == s.symbol and master["session"] == s.day
            and s.at(0) <= stamp(master["known_ms"]) <= now, "INVALID_MASTER")
    through = min(END, (now-s.at(0)-WAKE)//MINUTE)
    if through < FIRST:
        return "MASTER_READY"
    if prior and through <= prior["last"]:
        return "SCANNING"
    expiry._master(s, dict(terms=master["terms"], master_ms=master["known_ms"],
                            universe_complete=True), now)
    state = initial(s, master)
    if prior:
        require(all(state[k] == prior[k] for k in ("version","master_ms","catalogue","observation_only")),
                "MASTER_OR_VERSION_CHANGED")
        state = prior
    for m in range(state["last"]+1, through+1):
        if m <= LAST and (m-FIRST)%5 == 0:
            await decide(db, s, master, m, state)
            # Stamp only a newly qualified observation. A catch-up can run much later
            # than the evidence cutoff, and later simulated outcomes must not move it.
            setup = state["arms"]["pullback"]["setup"]
            if setup and setup["minute"] == m and setup["state"] == "PENDING_ENTRY":
                setup["observed_ms"] = max(now, now_ms())
        sampled = False
        for arm in state["arms"].values():
            if arm["setup"] and arm["setup"]["state"] in ("PENDING_ENTRY","TRACKING"):
                await follow(market.MarketCut(db, s, m, master), arm["setup"])
                sampled = True
        # Store completed cuts and price-path samples immediately, even during catch-up.
        if m < through and (m-FIRST)%5 and not sampled:
            continue
        last = state["last"]
        state.update(last=m, checked_ms=now)
        if last == FIRST-1:
            try:
                await collection.insert_one(state)
            except DuplicateKeyError:
                return "CONCURRENT_UPDATE"
        else:
            result = await collection.replace_one({"_id":state["_id"], "last":last}, state)
            if not result.matched_count:
                return "CONCURRENT_UPDATE"
        marker = state["arms"]["pullback"]["setup"]
        if marker and marker["minute"] == m and "observed_ms" in marker:
            record_marker(s, marker)
    return "COMPLETE" if through == END else "SCANNING"


async def poll(db, now):
    """No strategy runs on a holiday. The heartbeat distinguishes idle from stopped."""
    day = datetime.fromtimestamp(now/1000, IST).date().isoformat()
    states = {}
    for symbol in STUDIES:
        try:
            states[symbol] = await asyncio.wait_for(checkpoint(db, Session(symbol,day), now), 12)
        except MissingEvidence as exc:
            states[symbol] = str(exc)
        except Exception as exc:
            states[symbol] = "CHECK_FAILED"
            log.warning("S3 shadow %s checkpoint unavailable (%s)", symbol, type(exc).__name__)
    await db[COLLECTION].replace_one({"_id":"worker"}, dict(
        _id="worker", checked_ms=now, session=day, version=VERSION, observation_only=True,
        symbols=states, expires_at=datetime.fromtimestamp(now/1000,timezone.utc)+timedelta(days=1)),
        upsert=True)


async def run(db):
    """Dedicated collection only. Failure here never terminates a trading worker."""
    ready = False
    while enabled():
        started = now_ms()
        # VM timers can wake just before :20. Never poll the preceding slot
        # or skip the target if a startup check spans its boundary.
        target = started + ((WAKE - started) % MINUTE or MINUTE)
        try:
            if not ready:
                verify_regime()
                await db[COLLECTION].create_index("expires_at", expireAfterSeconds=0)
                ready = True
                log.info("ASTRA S3 pullback shadow enabled for %s", sorted(STUDIES))
            await poll(db, started)
        except Exception as exc:
            log.warning("S3 shadow worker unavailable (%s)", type(exc).__name__)
        await _until(target, now_ms, asyncio.sleep)
