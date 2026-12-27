"""Paper-only observations. Consume sealed inputs, never request a quote."""

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.candle_versions import asof_candle
from app.nse_calendar import is_trading_day
from . import config, market, market_inputs
from .capture import _until, now_ms
from .config import GRACE_MS, IST, MINUTE, OPEN, SIDES, STUDIES, Session
from .observation_store import digest
from .strategies import forward_trials
from .terms import MissingEvidence, paise, require, stamp

log = logging.getLogger(__name__)
VERSION = "forward-setups-v1"
COLLECTION = "astra_forward_setups"
FIRST, LAST = 575, 870
WAKE, DEADLINE = GRACE_MS + 250, 20_000
FIELDS = ("open", "high", "low", "close")


def enabled():
    return config.live_view() and config.market_inputs()


def identity(s):
    return f"{VERSION}:{s.symbol}:{s.day}"


def _pair(cut, close):
    """Only the saved front catalogue. A missing side never moves the strike."""
    s, expiry = cut.s, cut.expiry
    require(
        date.fromisoformat(expiry).isoformat() == expiry
        and expiry >= s.day
        and is_trading_day(expiry)
        and cut.master_ms <= cut.end - 5 * MINUTE
        and 2 <= len(cut.terms) <= market.MAX_TERMS,
        "INVALID_MASTER",
    )
    keys, legs = set(), set()
    for t in cut.terms:
        token, key = t["instrument_key"], t["contract_key"]
        price, side = t["strike_paise"], t["side"]
        require(
            t["symbol"] == s.symbol
            and t["expiry"] == expiry
            and side in SIDES
            and token.startswith(s.study.segment + "|")
            and token.isascii()
            and token.split("|", 1)[1].isdigit()
            and key == token + "|" + expiry
            and stamp(price)
            and price == paise(t["strike"])
            and stamp(t["tick_paise"])
            and stamp(t["lot_size"])
            and key not in keys
            and (price, side) not in legs,
            "INVALID_LISTING",
        )
        keys.add(key)
        legs.add((price, side))
    strike = forward_trials.nearest(cut.terms, close)
    require(strike is not None, "MISSING_ATM")
    pair = {t["contract_key"]: t for t in cut.terms if t["strike_paise"] == strike}
    require(len(pair) == 2, "INCOMPLETE_ATM")
    return pair


def _prices(row):
    return {**{k: row[k] for k in FIELDS}, "volume": row.get("volume", 0)}


def _closed(s, doc, end, deadline):
    row = asof_candle(doc or {}, deadline)
    if (
        row
        and row.get("instrument") == s.symbol
        and doc.get("instrument_key", s.index_key) == s.index_key
        and stamp(row.get("ts")) == end - MINUTE
        and stamp(row.get("bar_end_ms")) == end
        and stamp(doc.get("bar_end_ts", end)) == end
        and end <= stamp(row.get("available_ms")) <= deadline
    ):
        return market._minute(s.index_key, row, end, row["available_ms"])
    return None


async def _spot(cut, book):
    """Keep the version available by each close +10s, including across later repairs."""
    s, m = cut.s, cut.minute
    query = dict(instrument=s.symbol, ts={"$gte": s.at(OPEN), "$lt": cut.end})
    docs = await cut.db.candles_1m.find(query, max_time_ms=1000).to_list(length=m - OPEN + 1)
    rows = {}
    require(len({d["ts"] for d in docs}) == len(docs), "AMBIGUOUS_SPOT")
    for doc in docs:
        i = (doc["ts"] - s.at(0)) // MINUTE + 1
        bar = _closed(s, doc, s.at(i), s.at(i) + GRACE_MS)
        if bar:
            rows[i] = bar
    if len(rows) != m - OPEN:
        # The shared recorder may have the original minute even when the chart does not.
        gaps = [i for i in range(OPEN + 1, m + 1) if i not in rows and cut.master_ms <= s.at(i - 1)]
        if gaps:
            window = market.MarketCut(cut.db, s, gaps[-1], book)
            window.local = cut.local
            sealed = await market_inputs.MinuteSeries.read(window, [s.index_key], start=gaps[0] - 1)
            for end, bar in sealed.slots[s.index_key].items():
                rows.setdefault((end - s.at(0)) // MINUTE, bar)
    # Warm-up only. The current minute must still have its own timely seal.
    # A later repair cannot retroactively change that signal or its input hash.
    if len(rows) != m - OPEN:
        for doc in docs:
            i = (doc["ts"] - s.at(0)) // MINUTE + 1
            if i not in rows and i < m:
                bar = _closed(s, doc, s.at(i), s.at(m - 1))
                if bar and bar["received_ms"] > s.at(i) + GRACE_MS:
                    rows[i] = dict(bar, recovered=True)
    require(
        all(
            i in rows and rows[i]["key"] == s.index_key and rows[i]["end_ms"] == s.at(i)
            for i in range(OPEN + 1, m + 1)
        ),
        "SPOT_GAP",
    )
    return rows


async def evaluate(db, s, m):
    book = await db[market.BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"})
    require(book, "NO_MASTER")
    cut = market.MarketCut(db, s, m, book)
    cut.local = {}  # Allow the existing sealed WS supplement, never the current LTP.
    rows = await _spot(cut, book)
    spot = {i: _prices(rows[i]) for i in range(OPEN + 1, m + 1)}
    pair = _pair(cut, spot[m]["close"])
    bars = await cut.option_bars(list(pair), start=m - 5)
    options = {}
    for key, t in pair.items():
        require(len(bars.get(key, [])) == 5, "OPTION_GAP")
        options[key] = {}
        for i, row in enumerate(bars[key], m - 4):
            require(
                row["key"] == key
                and row["end_ms"] == s.at(i)
                and row["volume"] > 0
                and all(row[k] % t["tick_paise"] == 0 for k in FIELDS),
                "INVALID_OPTION_MINUTE",
            )
            options[key][i] = _prices(row)
    proof = dict(
        inputs_hash=digest([cut.master_ms, pair, rows, bars]),
        recovered_minutes=sorted(i for i, r in rows.items() if r.get("recovered")),
    )
    signals = forward_trials.signals(m, spot, cut.terms, options)
    for signal in signals:
        key = signal["contract_key"]
        require(
            key in pair
            and signal["side"] == pair[key]["side"]
            and signal["spot"] == rows[m]["close"]
            and signal["premium"] == bars[key][-1]["close"]
            and all(stamp(signal[k]) % pair[key]["tick_paise"] == 0 for k in ("stop", "target"))
            and stamp(signal["stop"])
            and signal["stop"] < signal["premium"] < stamp(signal["target"]),
            "INVALID_REFERENCE",
        )
    return signals, pair, proof


def _event(s, signal, term, when, interval):
    rule = signal["rule_id"]
    require(isinstance(signal["reason"], str) and 0 < len(signal["reason"]) <= 300, "INVALID_RULE")
    return dict(
        id=f"{identity(s)}:{rule}",
        rule_id=rule,
        symbol=s.symbol,
        session=s.day,
        decision_ms=when,
        valid_until_ms=when + MINUTE,
        instrument_key=term["instrument_key"],
        expiry=term["expiry"],
        strike=term["strike"],
        side=term["side"],
        contract_key=term["contract_key"],
        interval_minutes=interval,
        entry=signal["premium"] / 100,
        reason=signal["reason"],
        **{k: signal[k] / 100 for k in ("spot", "premium", "stop", "target")},
    )


async def check(db, s, clock=now_ms):
    """One atomic append per boundary. No replay of a missed live opportunity."""
    started = clock()
    m, offset = divmod(started - s.at(0), MINUTE)
    if not (
        enabled() and FIRST <= m <= LAST and WAKE <= offset < DEADLINE and s.regular and is_trading_day(s.day)
    ):
        return "IDLE"
    due = {
        r["id"]: r["interval_minutes"]
        for r in forward_trials.RULES
        if s.symbol in r["symbols"] and m % r["interval_minutes"] == 0
    }
    if not due:
        return "IDLE"
    journal, key = db[COLLECTION], identity(s)
    prior = await journal.find_one({"_id": key}, {"last": 1, "used": 1})
    if prior and prior["last"] >= m:
        return "ALREADY_RECORDED"
    used = set(prior["used"] if prior else ())
    if not due.keys() - used:
        return "NO_PENDING_RULE"
    proof, reason = {}, "NO_SETUP"
    try:
        signals, pair, proof = await evaluate(db, s, m)
    except MissingEvidence as exc:
        signals, reason = [], str(exc)
    observed = clock()
    if not enabled() or not started <= observed < s.at(m) + DEADLINE:
        return "LATE"
    events = []
    for signal in signals:
        if signal["rule_id"] in due and signal["rule_id"] not in used:
            event = _event(s, signal, pair[signal["contract_key"]], observed, due[signal["rule_id"]])
            events.append(
                dict(
                    event,
                    evidence_cutoff_ms=s.at(m) + GRACE_MS,
                    observation_only=True,
                    recovered_warmup=bool(proof["recovered_minutes"]),
                )
            )
            used.add(signal["rule_id"])
    if events:
        reason = "OBSERVED"
    record = dict(
        minute=m,
        evidence_cutoff_ms=s.at(m) + GRACE_MS,
        observed_ms=observed,
        reason=reason,
        events=events,
        **proof,
    )
    record["digest"] = digest(record)
    scope = dict(
        symbol=s.symbol,
        session=s.day,
        version=VERSION,
        observation_only=True,
        expires_at=datetime.fromtimestamp(s.at(0) / 1000, timezone.utc) + timedelta(days=55),
    )
    try:
        updated = await journal.update_one(
            {"_id": key, "last": prior["last"] if prior else {"$exists": False}},
            {
                "$setOnInsert": scope,
                "$set": {"last": m, "used": sorted(used)},
                "$push": {"cuts" if events else "checks": record},
            },
            upsert=not prior,
        )
    except DuplicateKeyError:
        return "ALREADY_RECORDED"
    return reason if updated.modified_count or updated.upserted_id else "ALREADY_RECORDED"


async def load(db, s, cutoff):
    active = enabled()
    rules = [r for r in forward_trials.RULES if s.symbol in r["symbols"]]
    result = dict(
        symbol=s.symbol,
        session=s.day,
        status="ENABLED" if active else "DISABLED",
        as_of_ms=cutoff,
        observation_only=True,
        rules=rules,
        events=[],
    )
    if not active or cutoff < s.at(FIRST) + WAKE:
        return result
    scope = dict(_id=identity(s), symbol=s.symbol, session=s.day, version=VERSION, observation_only=True)
    doc = await db[COLLECTION].find_one(scope, {"cuts": 1}, max_time_ms=750)
    if not doc:
        return result
    seen = set()
    intervals = {r["id"]: r["interval_minutes"] for r in rules}
    for cut in doc.get("cuts", []):
        when, m = cut["observed_ms"], cut["minute"]
        if when > cutoff:
            continue
        require(
            cut["digest"] == digest({k: v for k, v in cut.items() if k != "digest"})
            and FIRST <= m <= LAST
            and s.at(m) + WAKE <= when < s.at(m) + DEADLINE,
            "INVALID_OBSERVATION",
        )
        for event in cut["events"]:
            rule = event["rule_id"]
            require(
                rule in intervals
                and intervals[rule] == event["interval_minutes"]
                and m % intervals[rule] == 0
                and rule not in seen
                and event["id"] == f"{identity(s)}:{rule}"
                and event["symbol"] == s.symbol
                and event["session"] == s.day
                and event["decision_ms"] == when
                and event["valid_until_ms"] == when + MINUTE
                and event["evidence_cutoff_ms"] == s.at(m) + GRACE_MS
                and event["observation_only"] is True,
                "INVALID_OBSERVATION",
            )
            seen.add(rule)
            result["events"].append(event)
    return result


async def run(db):
    """Best effort and isolated from the primary observer. Require TTL before any write."""
    indexed = False
    while enabled():
        try:
            if not indexed:
                await asyncio.wait_for(db[COLLECTION].create_index("expires_at", expireAfterSeconds=0), 5)
                indexed = True
            day = datetime.fromtimestamp(now_ms() / 1000, IST).date().isoformat()
            for symbol in STUDIES:
                try:
                    await asyncio.wait_for(check(db, Session(symbol, day), now_ms), 4)
                except Exception as exc:
                    log.warning("ASTRA %s paper check unavailable (%s)", symbol, type(exc).__name__)
        except Exception as exc:
            log.warning("ASTRA paper worker unavailable (%s)", type(exc).__name__)
        now = now_ms()
        await _until(now + ((WAKE - now) % MINUTE or MINUTE), now_ms, asyncio.sleep)
