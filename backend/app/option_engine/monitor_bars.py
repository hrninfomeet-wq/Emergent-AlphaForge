"""Read-only chart snippets for the local ASTRA monitor. Never request market data."""
import re
from datetime import date

from app.candle_versions import asof_candle
from app.nse_calendar import is_trading_day
from .config import GRACE_MS, MINUTE, OPEN, Session
from .evidence import option_bar
from .intrabar import BSE_LEAD_MS
from .market import BOOKS
from .market_inputs import SOURCE, WS_SOURCE, _key, _ws_key
from .terms import MissingEvidence, paise, require, stamp
from .tick_levels import SILENCE_MS

LIMIT = 60
CLOSE = 15 * 60 + 30
FIELDS = ("open", "high", "low", "close")


def _feed():
    # Borrow only the feed already attached to ASTRA's tick observer.
    from . import tick_watch
    owner = tick_watch._active
    return owner.stream if owner is not None else None


def _bar(ts, values):
    o, h, l, c = values
    if all(isinstance(v, int) and not isinstance(v, bool) and 0 < v < 10**12 for v in values) and (
        l <= min(o, c) <= max(o, c) <= h
    ):
        return dict(time=ts // 1000, open=o / 100, high=h / 100, low=l / 100, close=c / 100)


async def _contract(db, s, key, now):
    master = await db[BOOKS].find_one(
        {"_id": f"market-v1:{s.symbol}:{s.day}"},
        {"symbol": 1, "session": 1, "known_ms": 1, "expiry": 1,
         "terms": {"$elemMatch": {"instrument_key": key}}},
    )
    if not master or not s.at(0) <= stamp(master.get("known_ms")) <= now:
        return None, None
    expiry = master.get("expiry")
    terms = master.get("terms") or []
    require(master.get("session") == s.day and master.get("symbol") == s.symbol
            and isinstance(expiry, str) and date.fromisoformat(expiry).isoformat() == expiry
            and expiry >= s.day and is_trading_day(expiry) and len(terms) == 1
            and isinstance(terms[0], dict), "UNKNOWN_MONITOR_CONTRACT")
    term = terms[0]
    require(term.get("symbol") == s.symbol and term.get("instrument_key") == key
            and term.get("expiry") == expiry and term.get("contract_key") == key + "|" + expiry
            and term.get("side") in ("CE", "PE") and paise(term.get("strike"))
            and stamp(term.get("tick_paise")), "INVALID_MONITOR_CONTRACT")
    return term, stamp(master["known_ms"])


def _history_cursor(db, s, term, start, end):
    query = {"ts": {"$gte": start, "$lt": end}}
    if term:
        table = db.options_1m
        # MongoDB needs the explicit string predicate to use the partial
        # (contract_key, ts) index while legacy undated rows still exist.
        query["contract_key"] = {"$eq": term["contract_key"], "$type": "string"}
    else:
        table = db.candles_1m
        query["instrument"] = s.symbol
    return table.find(query).sort("ts", 1).limit(LIMIT).max_time_ms(500)


async def _history(db, s, term, known, start, end, now):
    closed = {}
    for row in await _history_cursor(db, s, term, start, end).to_list(length=LIMIT):
        ts = stamp(row.get("ts"))
        if not start <= ts < end or ts % MINUTE:
            continue
        if term:
            try:
                option_bar(s, term, row, ts, now)
            except MissingEvidence:
                continue
        else:
            row = asof_candle(row, now)
            if (not row or row.get("instrument") != s.symbol or stamp(row.get("available_ms")) < ts + MINUTE
                    or row.get("bar_end_ms", ts + MINUTE) != ts + MINUTE):
                continue
        bar = _bar(ts, [paise(row.get(f)) for f in FIELDS])
        if bar:
            closed[ts] = bar

    # The current options may be present only in the session cache. Project a
    # single contract, and never fetch a chain or re-use a different expiration.
    key = term["contract_key"] if term else s.index_key
    for source, key_of in ((SOURCE, _key), (WS_SOURCE, _ws_key)):
        missing = {key_of(s, (ts - s.at(0)) // MINUTE + 1): ts
                   for ts in range(start, end, MINUTE) if ts not in closed}
        if not missing:
            break
        projection = {k: 1 for k in ("session", "symbol", "expiry", "master_ms", "source",
                                     "minute", "received_ms", "sealed_ms", "requested_ms", "bars." + key)}
        cursor = db[BOOKS].find({"_id": {"$in": list(missing)}}, projection).max_time_ms(500)
        for doc in await cursor.to_list(length=len(missing)):
            ts = missing[doc["_id"]]
            stop = ts + MINUTE
            row = (doc.get("bars") or {}).get(key) or {}
            ws = source == WS_SOURCE
            sealed = stamp(doc.get("sealed_ms" if ws else "received_ms"))
            arrived = stamp(row.get("received_ms"))
            if (doc.get("source") != source or doc.get("symbol") != s.symbol or doc.get("session") != s.day
                    or doc.get("minute") != (stop - s.at(0)) // MINUTE
                    or (term and (doc.get("expiry") != term["expiry"] or doc.get("master_ms") != known))
                    or not s.at(0) <= stamp(doc.get("master_ms")) <= ts
                    or row.get("key") != key or row.get("final") is not True or row.get("end_ms") != stop
                    or not stop <= arrived <= sealed <= min(now, stop + GRACE_MS)
                    or (ws and not (row.get("source") == source and stop <= stamp(row.get("frame_ms")) <= arrived))
                    or (not ws and not (stop <= stamp(doc.get("requested_ms")) <= arrived == sealed))
                    or (term and not stamp(row.get("volume")))):
                continue
            bar = _bar(ts, [row.get(f) for f in FIELDS])
            if bar:
                closed[ts] = bar
    return [closed[ts] for ts in sorted(closed)]


def _frame_price(row, key, term, start, now, connection):
    """Validate the received frame. A BSE trade may still be ahead of the cutoff."""
    traded, frame, seen, opened = (stamp(row.get(k)) for k in
                                    ("ts", "received_ts", "ingest_ts", "stream_connected_ms"))
    lead = BSE_LEAD_MS if key.startswith("BSE_FO|") else 0
    price = paise(row.get("last_price"))
    if (row.get("instrument_key") != key or row.get("source") != "upstox_ws_v3"
            or row.get("initial_snapshot") is not False or row.get("inferred_clock")
            or not isinstance(connection, str) or not connection or row.get("stream_connection") != connection
            or not opened or not max(opened, start) <= min(traded, frame)
            or not frame <= seen <= now or traded > frame + lead):
        return 0
    if term and (price % term["tick_paise"] or row.get("expiry_date", term["expiry"]) != term["expiry"]
                 or any(row.get(k, term[k]) != term[k] for k in ("contract_key", "side", "strike", "expiry"))):
        return 0
    return price


def _trade(row, key, term, start, now, connection):
    if stamp(row.get("ts")) > now:
        return 0
    return _frame_price(row, key, term, start, now, connection)


async def _forming(db, s, key, term, start, now):
    stream = _feed()
    if stream is None:
        return None
    status = stream.status()
    if not status.get("connected") or key not in status.get("instrument_keys", ()):
        return None
    tick = stream.latest_tick_for(key) or {}
    conn = tick.get("stream_connection")
    fresh = max(start, now - SILENCE_MS)
    traded = stamp(tick.get("ts"))
    head = _frame_price(tick, key, term, fresh, now, conn)
    if not head or traded >= start + MINUTE:
        return None
    # Only baseline tokens have a persisted tape. Include the latest observed
    # print even if this option is held solely by an existing in-memory viewer.
    query = {"instrument_key": key, "ts": {"$gte": start, "$lte": min(traded, now)},
             "stream_connection": conn, "ingest_ts": {"$lte": tick["ingest_ts"]}}
    projection = {k: 1 for k in ("instrument_key", "source", "ts", "ingest_ts", "received_ts",
                                 "stream_connection", "stream_connected_ms", "initial_snapshot",
                                 "inferred_clock", "last_price", "contract_key", "side", "strike", "expiry",
                                 "expiry_date")}
    tape = await db.ticks.find(query, projection).sort("ts", 1).limit(513).max_time_ms(500).to_list(length=513)
    if len(tape) > 512:
        return None
    if traded <= now:
        price = head
    else:
        # A BSE frame can arrive before its trade timestamp. Keep the last fresh
        # same-connection print until then. A missing tape cannot supply a bar.
        price = next(filter(None, (_trade(r, key, term, fresh, now, conn) for r in reversed(tape))), 0)
        if not price:
            return None
    prices = list(filter(None, (_trade(r, key, term, start, now, conn) for r in tape)))
    prices.append(price)
    return _bar(start, (prices[0], max(prices), min(prices), price))


async def load(db, s: Session, instrument_key: str, now: int):
    require(s.at(0) <= stamp(now) < s.at(1440) and isinstance(instrument_key, str)
            and (instrument_key == s.index_key or re.fullmatch(s.study.segment + r"\|[0-9]{1,16}", instrument_key)),
            "INVALID_MONITOR_SCOPE")
    result = dict(instrument_key=instrument_key, timeframe="1m", bars=[], as_of_ms=now)
    if not s.regular or not s.at(OPEN) <= now < s.at(CLOSE):
        return result
    term = known = None
    if instrument_key != s.index_key:
        term, known = await _contract(db, s, instrument_key, now)
        if not term:
            return result
        result.update(expiry=term["expiry"], side=term["side"], strike=term["strike"])
    end = now // MINUTE * MINUTE
    start = max(s.at(OPEN), end - LIMIT * MINUTE)
    # Sample before historical reads so a later feed frame cannot replace an
    # eligible observation while we await the database.
    live = await _forming(db, s, instrument_key, term, end, now)
    if start < end:
        result["bars"] = await _history(db, s, term, known, start, end, now)
    if live:
        result["bars"].append(live)
    return result
