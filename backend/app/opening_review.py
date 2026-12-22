"""Read-only archive and reconstruction using the already recorded market feed.

There is no order client, trading worker, market subscription or ledger write.
A sampled quote comparison must not be counted as a prospective fill.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
from pathlib import Path

from app.candle_versions import asof_candle
from app.instruments import INSTRUMENT_KEYS
from app.nse_calendar import YEAR_LAST_VERIFIED
from app.opening_study import (MINUTE, SYMBOLS, VERSION, decision, opening_ms,
                               positive, preceding_session)
from app.premium_chart import cost
from app.session_spec import session_spec
from app.shadow_context import VERSION as CONTEXT_VERSION

IST = timezone(timedelta(hours=5, minutes=30))
WAIT_MS = 10_000  # allow final minute revisions to arrive, still before 09:21
QUOTE_WINDOW = 5_000


@lru_cache(maxsize=1)
def evidence():
    with Path(__file__).with_name("opening_study_data.json").open(encoding="utf8") as f:
        data = json.load(f)
    if data.get("version") != VERSION:
        raise ValueError("Opening study version mismatch")
    return data


def sample(rows, at, now, field, lot):
    """First observed post-gate market. Never search ahead for a nicer price."""
    # Mongo decodes epoch milliseconds as bson.int64.Int64 (an int subclass).
    eligible = [r for r in rows if all(isinstance(r.get(k), int) and not isinstance(r[k], bool)
                                        for k in ("quote_ms", "received_ms", "sampled_ms"))
                and at <= r["quote_ms"] <= r["received_ms"] <= r["sampled_ms"] <= min(now, at + QUOTE_WINDOW)]
    if not eligible:
        return None
    r = min(eligible, key=lambda q: q["sampled_ms"])
    if (r.get("quote_source") != "upstox_stream" or r["sampled_ms"]-r["quote_ms"] > 2500
            or not all(positive(r.get(k)) for k in ("bid", "ask", field+"_qty"))
            or r["bid"] >= r["ask"] or r[field+"_qty"] < lot):
        return None
    if any(q["sampled_ms"] == r["sampled_ms"] and q.get(field) != r[field] for q in eligible):
        return None
    return {"price": r[field], "sampled_ms": r["sampled_ms"], "quote_ms": r["quote_ms"]}


async def quote_comparison(db, obs, now):
    # Bind the received quote to its own expiry AND side AND strike, even if
    # its exchange token has since been reused. No last-price fallback.
    symbol, day = obs["symbol"], obs["day"]
    expiry, strike, side = obs["expiry"], obs["strike"], obs["side"]
    contracts = await db.option_contracts.find(dict(underlying=symbol, expiry_date=expiry,
        strike=strike, side=side), {"instrument_key": 1, "lot_size": 1}).limit(2).to_list(length=2)
    if len(contracts) != 1:
        return {"state": "unknown_contract"}
    lot = contracts[0].get("lot_size")
    key = str(contracts[0].get("instrument_key") or "").split("|")
    if (type(lot) is not int or lot < 1 or len(key) not in (2, 3) or not key[1].isdigit()
            or key[0] != ("NSE_FO" if symbol == "NIFTY" else "BSE_FO")
            or len(key) == 3 and key[2] not in (expiry, date.fromisoformat(expiry).strftime("%d-%m-%Y"))):
        return {"state": "unknown_contract"}
    outcome = {"state": "waiting", "lot": lot}
    for field, offset in (("ask", 1), ("bid", 11)):
        stamp = obs["decision_ms"] + offset * MINUTE
        if now < stamp + QUOTE_WINDOW:
            return outcome
        query = dict(day=day, instrument_key="|".join(key[:2]), underlying_key=INSTRUMENT_KEYS[symbol],
                     strike=strike, option_type=side, expiry=expiry,
                     received_ms={"$gte": stamp, "$lte": stamp+QUOTE_WINDOW})
        rows = await db.premium_forward_quotes.find(query, {"_id": 0}).limit(64).to_list(length=64)
        quote = sample(rows, stamp, now, field, lot) if len(rows) < 64 else None
        if not quote:
            return dict(outcome, state="missing_"+field)
        outcome[field] = quote
    buy, sell = outcome["ask"]["price"], outcome["bid"]["price"]
    fees = cost(symbol, buy, sell, lot, day)
    return dict(outcome, state="sampled", buy=buy, sell=sell, fees=fees,
                net=round((sell-buy)*lot-fees, 2))


async def recorded_open(db, day, now):
    start = opening_ms(day)
    cutoff = start+5*MINUTE+WAIT_MS
    prior = preceding_session(day)
    series = {}
    for symbol in SYMBOLS:
        rows = await db.candles_1m.find(
            dict(instrument=symbol, ts={"$gte": start, "$lt": start+5*MINUTE}),
            {"_id": 0}).sort("ts", 1).limit(6).to_list(length=6)
        series[symbol] = [asof_candle(r, cutoff) for r in rows] if len(rows) == 5 else []
    observations = {}
    for symbol in SYMBOLS:
        ref = await db.chart_option_context_seeds.find_one(
            {"_id": f"{CONTEXT_VERSION}:{symbol}:{day}:reference",
             "available_ms": {"$gt": 0, "$lte": cutoff}}, {"bars."+prior: 1})
        daily = (ref or {}).get("bars", {})
        nearest = await db.option_contracts.find_one(
            {"underlying": symbol, "expiry_date": {"$gte": day}},
            {"expiry_date": 1}, sort=[("expiry_date", 1)])
        expiry = (nearest or {}).get("expiry_date")
        if expiry and date.fromisoformat(expiry).year > YEAR_LAST_VERIFIED:
            expiry = None
        obs = decision(day, symbol, series, daily, expiry)
        if not series[symbol] or any(bar is None for bar in series[symbol]):
            obs["reason"] = "missing_opening_minutes"
        if obs["side"]:
            obs["result"] = await quote_comparison(db, obs, now)
        observations[symbol] = obs
    return observations


async def review(db, day=None, *, now=None):
    instant = now if now is not None else datetime.now(IST)
    today = instant.astimezone(IST).date().isoformat()
    day = day or today
    data = evidence()
    if not data["first"] <= day <= today:
        raise ValueError("Choose a session within the study period or up to today.")
    now_ms = int(instant.timestamp()*1000)
    source, observations = "archive", data["archive"].get(day)
    if observations is None:
        spec = session_spec(day)
        if int(day[:4]) > YEAR_LAST_VERIFIED:
            source = "calendar_unverified"
        elif spec.open_min != 555 or spec.expected_candles != 375:
            source = "outside_regular_session"
        elif now_ms < opening_ms(day)+5*MINUTE+WAIT_MS:
            source = "waiting"
        else:
            source = "recorded"
            observations = await recorded_open(db, day, now_ms)
    last_trigger = next((d for d, entries in reversed(data["archive"].items())
                         if any(r["side"] for r in entries.values())), None)
    return dict(version=VERSION, day=day, today=today, now_ms=now_ms, source=source,
                research_only=True, observations=observations or {}, latest_example=last_trigger,
                first=data["first"], last=data["last"], counts=data["counts"], stats=data["stats"])
