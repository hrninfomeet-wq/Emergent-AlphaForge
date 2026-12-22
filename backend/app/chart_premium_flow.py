"""Shared ranked-chain study for spot and option charts. Paper annotations only."""
from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from itertools import groupby

from app.chart_data import IST
from app.chart_premium_signals import SYMBOLS, TERMS
from app.chart_research import closed_bars
from app.db import get_db
from app.instruments import contract_identity_key, INSTRUMENT_KEYS
from app.nse_calendar import is_trading_day
from app.premium_chain import load_book
from app.premium_chart import _prefix, FIRST_DECISION, LAST_DECISION, SPREAD, tick
from app.premium_flow import FIRST, LAST, SQUARE, VERSION, chop_test, evaluate_flow, settle
from app.session_spec import session_spec, SESSION_OPEN_MIN


def terms_match(contract, quote):
    return all(contract.get(k) == quote.get(k) for k in TERMS if k != "lot_size")


def _bars(rows, identity=None):
    out = []
    for _, matches in groupby(rows, key=lambda r: r["ts"]):
        r = next(matches)
        if next(matches, None) is not None:
            continue
        if (r.get("repair_pending_ms") or r.get("bar_status") not in (None, "final")
                or (r.get("bar_end_ts") or r.get("bar_end_ms") or r["ts"] + 60000) > r["ts"] + 60000
                or r["ts"] % 60000):
            continue
        if identity and contract_identity_key(r["instrument_key"], r["expiry_date"]) != identity:
            continue
        out.append(dict(time=r["ts"] // 1000, **{k: r.get(k) for k in ("open", "high", "low", "close", "volume")}))
    return out


async def archived_contract(key, expiry, strike, side):
    """Dated terms for research only. Never resolve a historical token as a current option."""
    symbol = "NIFTY" if key.startswith("NSE_FO|") else "SENSEX" if key.startswith("BSE_FO|") else None
    if not symbol or key.count("|") != 1:
        return None
    terms = await get_db().option_contracts.find(dict(
        underlying=symbol, expiry_date=expiry, strike=strike, side=side
    ), {"instrument_key": 1, "lot_size": 1}).to_list(length=5)
    identity = contract_identity_key(key, expiry)
    lots = {t.get("lot_size") for t in terms if contract_identity_key(t["instrument_key"], expiry) == identity}
    if len(lots) != 1 or type(lot := lots.pop()) is not int or lot <= 0:
        return None
    return dict(kind="option", instrument_key=key, underlying_key=INSTRUMENT_KEYS[symbol],
                option_type=side, expiry=expiry, strike=strike, lot_size=lot)


async def saved_index(db, symbol, start, count):
    rows = await db.candles_1m.find({"instrument": symbol, "ts": {
        "$gte": start * 1000, "$lt": (start + 60 * count) * 1000}}, {"_id": 0, "bar_history": 0}
    ).sort("ts", 1).to_list(length=count)
    return _bars(rows)


async def prior_range(db, symbol, day):
    prior = datetime.fromisoformat(day).date() - timedelta(days=1)
    while not is_trading_day(prior.isoformat()):
        prior -= timedelta(days=1)
    spec = session_spec(prior.isoformat())
    start = int(datetime.combine(prior, datetime.min.time(), IST).timestamp()) + spec.open_min * 60
    bars = await saved_index(db, symbol, start, spec.expected_candles)
    if bars and _prefix(bars, start, option=False) == spec.expected_candles:
        return max(b["high"] for b in bars), min(b["low"] for b in bars)
    return None


async def saved_option(db, symbol, quote, start, count):
    query = dict(underlying=symbol, expiry_date=quote["expiry"], strike=quote["strike"], side=quote["option_type"])
    identity = contract_identity_key(quote["instrument_key"], quote["expiry"])
    terms = await db.option_contracts.find(query, {"instrument_key": 1, "lot_size": 1}).to_list(length=5)
    lots = {t.get("lot_size") for t in terms
            if contract_identity_key(t["instrument_key"], quote["expiry"]) == identity}
    if len(lots) != 1 or type(lot := lots.pop()) is not int or lot <= 0:
        return None, []
    contract = {k: quote[k] for k in TERMS if k != "lot_size"}
    contract["lot_size"] = lot
    query["ts"] = {"$gte": start * 1000, "$lt": (start + 60 * count) * 1000}
    rows = await db.options_1m.find(query).sort("ts", 1).to_list(length=count * 2)
    return contract, _bars(rows, identity)


async def current_tape(service, key, start, count, clock, quote=None):
    history = await service.history(key, "1m", limit=600, before=None)
    actual = history["instrument"]
    if (actual["instrument_key"] != key or history["timeframe"] != "1m"
            or (quote is None and actual["kind"] != "index")
            or (quote is not None and not terms_match(actual, quote))):
        raise ValueError("Candle identity changed. Reselect the contract.")
    bars = [b for b in closed_bars(history, "1m", clock()) if start <= b["time"] < start + 60 * count]
    return actual, bars


class FlowSource:
    """Share chain and index reads across tiles. Cache only one-minute decision inputs."""
    def __init__(self):
        self.cache = OrderedDict()
        self.locks = {}

    async def read(self, db, service, symbol, day, start, count, live, clock, *, book=None):
        key = (symbol, day, count, live)
        lock = self.locks.setdefault(symbol, asyncio.Lock())
        async with lock:
            if key in self.cache:
                return self.cache[key]
            cutoff = (start + 60 * count) * 1000
            async def spot():
                if not live:
                    return await saved_index(db, symbol, start, count)
                return (await current_tape(service, INSTRUMENT_KEYS[symbol], start, count, clock))[1]
            async def chain():
                return book if book is not None else await load_book(db, symbol, day, start, cutoff, live)
            result = await asyncio.gather(spot(), chain(),
                                          saved_index(db, "INDIAVIX", start, count), prior_range(db, symbol, day))
            if _prefix(result[0], start, option=False) == count and result[1].rows:
                self.cache[key] = result
                while len(self.cache) > 4:
                    self.cache.popitem(last=False)
            return result


_source = FlowSource()


def selections(book, start, count, exact, live):
    """Rank the chain before reading any option outcome or candle availability."""
    groups = {}
    leaders = {}
    sides = [exact["option_type"]] if exact else ["CE", "PE"]
    for i in range(count - 1 if live else FIRST, min(count, LAST + 1)):
        pullback_slot = FIRST_DECISION <= i <= LAST_DECISION and (i - FIRST_DECISION) % 5 == 0
        for side in sides:
            ranks = book.ranked((start + (i + 1) * 60) * 1000, side)
            quote = (next((r for r in ranks if terms_match(exact, r)), None) if exact
                     else ranks[0] if ranks else None)
            if i == count - 1 and quote:
                leaders[side] = quote
            if quote and (pullback_slot or quote["burst"]):
                identity = contract_identity_key(quote["instrument_key"], quote["expiry"])
                groups.setdefault(identity, {})[i] = quote
    return groups, leaders


async def find_plans(db, service, symbol, start, count, exact, live, inputs, clock, *,
                     strict_chop=False, replay_option=None):
    spot, book, vix, previous = inputs
    groups, leaders = selections(book, start, count, exact, live)
    candidates = []
    series = {}
    missing = False
    blocked = False
    for identity, snapshots in groups.items():
        quote = next(iter(snapshots.values()))
        if live:
            contract, bars = await current_tape(service, quote["instrument_key"], start, count, clock, quote)
        else:
            contract, bars = await (replay_option or saved_option)(db, symbol, quote, start, count)
        if (not contract or type(contract.get("lot_size")) is not int or contract["lot_size"] <= 0
                or exact and any(contract.get(k) != exact.get(k) for k in TERMS)):
            missing = True
            continue
        filtered = {i: r for i, r in snapshots.items() if r["depth"] >= contract["lot_size"]}
        state, row = evaluate_flow(bars, spot, start, count, symbol, quote["option_type"],
                                   contract["lot_size"], identity, expiry=quote["expiry"],
                                   strike=quote["strike"], vix=vix, previous=previous, square=SQUARE,
                                   flows=filtered, first=count-1 if live else FIRST, strict_chop=strict_chop)
        missing |= state == "gap"
        blocked |= state == "filtered"
        if row:
            row["contract"] = {k: contract[k] for k in TERMS}
            # Keep the original limit and signal candle even after a better fill.
            decision_index = (row["decision_ms"] // 1000 - start) // 60 - 1
            row["limit"] = tick(bars[decision_index]["close"] * (1 + SPREAD), True)
            if not live and not exact:
                series[row["id"]] = bars[:_prefix(bars, start, option=True)]
            candidates.append(row)
    # One paper attempt per direction on an index, one on an exact option.
    chosen = {}
    for row in sorted(candidates, key=lambda r: r["decision_ms"]):
        chosen.setdefault(row["contract"]["option_type"], row)
    selected = list(chosen.values())
    replay = {r["id"]: series[r["id"]] for r in selected if r["id"] in series}
    return selected, leaders, missing, replay, blocked


def receipt_key(day, subject, side, strict_chop):
    # Keep existing Flow receipts addressable when the switch is off.
    scope = f"{VERSION}:strict" if strict_chop else VERSION
    return f"{scope}:{day}:{subject}:{side}"


async def live_receipts(db, day, instrument, strict_chop):
    """Reuse a passing plan across switches without judging it on later candles."""
    exact = instrument["kind"] == "option"
    sides = [instrument["option_type"]] if exact else ["CE", "PE"]
    subjects = [instrument["instrument_key"]]
    if exact:
        subjects.append(instrument["underlying_key"])
    keys = {side: [receipt_key(day, key, side, mode) for key in subjects
                   for mode in (strict_chop, not strict_chop)] for side in sides}
    ids = [key for group in keys.values() for key in group]
    docs = await db.premium_flow_receipts.find({"_id": {"$in": ids}}).to_list(length=len(ids))
    by_key = {doc["_id"]: doc for doc in docs}
    result = {}
    for side, group in keys.items():
        for key in group:
            doc = by_key.get(key)
            # Old receipts contain no contemporaneous verdict. Never reconstruct one.
            if not doc or (strict_chop and doc.get("chop_allowed") is not True):
                continue
            if exact and any(doc["plan"]["contract"].get(k) != instrument.get(k) for k in TERMS):
                continue
            result[side] = doc
            break
    return result


async def advance(db, service, doc, start, count, clock):
    """Pin each observed post-decision bar once. Races can only extend the prefix."""
    row, plan = doc["row"], doc["plan"]
    if row["status"] in ("closed", "missed"):
        return row
    contract = plan["contract"]
    first = (plan["decision_ms"] // 1000 - start) // 60
    seen = doc["bars"]
    if count <= first + len(seen):
        return row
    actual, bars = await current_tape(service, contract["instrument_key"], start, count, clock, contract)
    if actual.get("lot_size") != contract["lot_size"]:
        raise ValueError("Contract lot changed.")
    after = [b for b in bars if b["time"] >= start + (first + len(seen)) * 60]
    usable = _prefix(after, start + (first + len(seen)) * 60, option=True)
    frozen = seen + after[:usable]
    if not usable:
        return dict(row, status="unresolved") if row["status"] == "open" else row
    # walk only reads from the first wait minute. Its indices are session-relative.
    _, updated = settle(plan, [None] * first + frozen, start, count,
                        SYMBOLS[contract["underlying_key"]], contract["lot_size"])
    result = await db.premium_flow_receipts.update_one(
        {"_id": doc["_id"], "observed": len(seen)},
        {"$set": {"bars": frozen, "row": updated, "observed": len(frozen),
                  "updated_ms": int(clock() * 1000)}})
    if not result.matched_count:
        return (await db.premium_flow_receipts.find_one({"_id": doc["_id"]}))["row"]
    return updated


async def flow_frame(service, instrument, timeframe, as_of_ms=None, *, strict_chop=False,
                     clock=time.time, db=None, source=None):
    live = as_of_ms is None
    wall = int(clock() * 1000)
    cutoff = wall if live else as_of_ms
    exact = instrument if instrument.get("kind") == "option" else None
    symbol = SYMBOLS.get(instrument.get("underlying_key") if exact else instrument.get("instrument_key"))
    if not (symbol and 0 < cutoff <= wall and timeframe in ("1m", "5m")
            and instrument.get("kind") in ("index", "option")):
        raise ValueError("Choose NIFTY or SENSEX and a past or current minute.")
    local = datetime.fromtimestamp(cutoff / 1000, IST)
    day = local.date().isoformat()
    start = int(local.replace(hour=9, minute=15, second=0, microsecond=0).timestamp())
    count = min(SQUARE + 1, (cutoff // 1000 - start) // 60)
    if exact and (exact.get("expiry", "") < day or exact.get("option_type") not in ("CE", "PE")
                  or type(exact.get("lot_size")) is not int or exact["lot_size"] <= 0):
        raise ValueError("Choose a dated option with known terms.")

    def frame(reason, signals=(), leaders=None, status="waiting"):
        if any(s["status"] == "pending" and cutoff >= s["decision_ms"] + 120_000 for s in signals):
            reason = "Entry window ended. Missing traded minutes prevent fill verification."
        elif any(s["status"] == "unresolved" for s in signals):
            reason = "Missing post-entry minutes. Outcome unknown."
        return dict(instrument=instrument, timeframe=timeframe, as_of_ms=cutoff, version=VERSION,
                    strict_chop=strict_chop,
                    status="ready" if signals else status, reason=reason, signals=list(signals),
                    leaders=leaders or {}, basis="observed" if live else "historical_bar_close")

    session = session_spec(day)
    if session.open_min != SESSION_OPEN_MIN or session.expected_candles <= SQUARE:
        return frame("Outside a regular session. Use Bar replay for prior sessions.")
    if count <= FIRST:
        return frame("Building the opening range. First check at 09:36 IST.")
    if db is None:
        db = get_db()
    if live:
        existing = await live_receipts(db, day, instrument, strict_chop)
        if len(existing) == (1 if exact else 2) or count > LAST + 1:
            rows = [await advance(db, service, d, start, count, clock) for d in existing.values()]
            return frame("Recorded paper plans." if rows else "No recorded plan by 15:10 IST.", rows)
    inputs = await (source or _source).read(db, service, symbol, day, start, count, live, clock)
    plans, leaders, missing, series, blocked = await find_plans(
        db, service, symbol, start, count, exact, live, inputs, clock, strict_chop=strict_chop,
        replay_option=None if live else getattr(source, "replay_option", None))
    if live:
        wrote = False
        for row in plans:
            side = row["contract"]["option_type"]
            if side in existing:
                continue
            observed = int(clock() * 1000)
            if observed >= row["decision_ms"] + 60_000 or row["status"] != "pending":
                continue  # An expired opportunity cannot be backdated into a live alert.
            key = receipt_key(day, instrument["instrument_key"], side, strict_chop)
            allowed = strict_chop or chop_test(inputs[0][:count], side)["allow"]
            row["observed_ms"] = observed
            await db.premium_flow_receipts.update_one({"_id": key}, {"$setOnInsert": {
                "plan": row, "row": row, "bars": [], "observed": 0, "chop_allowed": allowed}}, upsert=True)
            wrote = True
        if wrote:
            existing = await live_receipts(db, day, instrument, strict_chop)
        plans = [await advance(db, service, d, start, count, clock) for d in existing.values()]
    if plans:
        detail = " · ".join(f"{p['contract']['strike']:g} {p['contract']['option_type']} {p['status']}" for p in plans)
        result = frame(("Paper · " if live else "Reconstructed bars · ") + detail, plans, leaders)
        if series:
            result["replay_series"] = series
        return result
    if not inputs[1].rows:
        return frame("No timestamped chain receipts for this session.", status="unavailable")
    if blocked:
        return frame("Strict sideways filter blocked the setup.", leaders=leaders)
    if missing or _prefix(inputs[0], start, option=False) < count:
        return frame("Waiting for complete traded minutes and dated contract terms.", leaders=leaders)
    if not leaders:
        if exact:
            return frame("This contract has no eligible quote in the latest chain.")
        return frame("No fresh liquid chain candidate. No signal.")
    if live:
        i = count - 1
        if not any(leg["burst"] for leg in leaders.values()):
            if i < FIRST_DECISION:
                return frame("Waiting for premium strength, falling OI and rising gamma. Pullback checks start at 12:05 IST.", leaders=leaders)
            if i > LAST_DECISION or (i-FIRST_DECISION) % 5:
                return frame("Waiting for premium strength, falling OI and rising gamma.", leaders=leaders)
    return frame("Monitoring closed minutes. No qualifying setup.", leaders=leaders)
