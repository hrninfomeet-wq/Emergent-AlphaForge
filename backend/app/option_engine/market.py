"""Dated, read-only market views for all strategy families. No quote subscriptions."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from pymongo.errors import DuplicateKeyError

from app.candle_versions import asof_candle
from app.chain_snapshot import CHAIN_SOURCE
from app.session_spec import OPTIONS, session_spec
from app.shadow_market import (
    MASTER, VENUES, NIFTY_ARCHIVE, NIFTY_LIST, SENSEX_LIST, SENSEX_CHECK, _contracts, _membership, _public,
)

from .config import GRACE_MS, IST, MINUTE, OPEN
from .evidence import option_bar
from .terms import MissingEvidence, front, paise, require, stamp

BOOKS = "astra_session_cache"
PRUNE_FIELD = "astra_discard_after"
MAX_TERMS = 4096


def discard_after(s, expiry):
    # UTC BSON date, not epoch milliseconds. Respect nonstandard session closes.
    close = max(session_spec(s.day, OPTIONS, index_expiry=d).close_min for d in (None, expiry))
    return datetime.fromtimestamp(s.at(close + 30) / 1000, timezone.utc)


def parse_master(s, blob, known):
    from .strategies.directional import listed_wings

    futures = []
    options = _contracts(blob, s.symbol, s.day, futures=futures)
    tokens = {f["instrument_key"] for f in futures}
    require(len(tokens) == len(futures) and not set(options).intersection(tokens), "AMBIGUOUS_ACTIVE_TOKEN")
    expiry, dte = front(
        s,
        [
            dict(underlying=s.symbol, expiry_date=d, first_seen_at=known)
            for d in {o["expiry"] for o in options.values()}
        ],
        known,
    )
    terms, legs = [], set()
    for token, o in sorted(options.items()):
        if o["expiry"] != expiry:
            continue
        strike, tick = paise(o["strike"]), paise(o["tick_size"])
        leg = (strike, o["side"])
        require(strike and tick and leg not in legs, "AMBIGUOUS_DATED_TERM")
        legs.add(leg)
        terms.append(
            dict(
                symbol=s.symbol,
                contract_key=token + "|" + expiry,
                instrument_key=token,
                expiry=expiry,
                side=o["side"],
                strike=o["strike"],
                strike_paise=strike,
                tick_paise=tick,
                lot_size=o["lot_size"],
                dte=dte,
            )
        )
    require(2 <= len(terms) <= MAX_TERMS, "INCOMPLETE_EXPIRY_MASTER")
    # The complete exchange file can contain one-sided distant strikes. Attest
    # precisely those listings here, never infer them from a sparse chain or feed.
    try:
        wings = listed_wings(terms)
    except MissingEvidence as exc:
        raise MissingEvidence("INCOMPLETE_EXPIRY_MASTER") from exc
    futures.sort(key=lambda f: f["expiry"])
    future = None
    if futures and (len(futures) == 1 or futures[0]["expiry"] < futures[1]["expiry"]):
        future = dict(futures[0], front=True)
    return dict(terms=terms, expiry=expiry, future=future, listed_wings_v1=wings)


async def session_book(db, s, clock):
    """Share one first-write-only public catalogue across restarts and strategies."""
    collection = db[BOOKS]
    key = f"market-v1:{s.symbol}:{s.day}"
    row = await collection.find_one({"_id": key})
    if not row:
        response = await _public(MASTER.format(VENUES[s.symbol]))
        published = parsedate_to_datetime(response.headers["last-modified"])
        known = clock()
        require(
            published.astimezone(IST).date().isoformat() == s.day
            and int(published.timestamp() * 1000) <= known < s.at(1440),
            "STALE_MASTER",
        )
        book = await asyncio.to_thread(parse_master, s, response.content, known)
        expiry = book["expiry"]
        if expiry > s.day:
            earlier = await db.option_contracts.find_one(
                {"underlying": s.symbol, "expiry_date": {"$gte": s.day, "$lt": expiry}}, {"_id": 1}
            )
            require(not earlier, "EARLIER_LISTING_PRESENT")
        # Download time alone does not prove the dated list was usable before open.
        validated = clock()
        require(known <= validated < s.at(1440), "INVALID_MASTER_CLOCK")
        row = dict(
            book,
            _id=key,
            symbol=s.symbol,
            session=s.day,
            known_ms=validated,
            astra_discard_after=discard_after(s, expiry),
        )
        try:
            await collection.insert_one(row)
        except DuplicateKeyError:
            row = await collection.find_one({"_id": key})
    require(
        row
        and row["symbol"] == s.symbol
        and row["session"] == s.day
        and s.at(0) <= stamp(row["known_ms"]) <= clock(),
        "WRONG_MASTER",
    )
    return row


def _minute(key, row, end, received):
    prices = {field: paise(row.get(field)) for field in ("open", "high", "low", "close")}
    require(
        0
        < prices["low"]
        <= min(prices["open"], prices["close"])
        <= max(prices["open"], prices["close"])
        <= prices["high"],
        "INVALID_OHLC",
    )
    return dict(key=key, final=True, end_ms=end, received_ms=received, **prices)


class MarketCut:
    """One symbol and boundary. No exact-bar query can see beyond its own seal."""

    def __init__(self, db, s, minute, book, context=None):
        self.db, self.s, self.minute = db, s, minute
        self.local = None  # Explicit opt-in. Strict cuts never consult receipt-time evidence.
        self.listed_wings = book.get("listed_wings_v1", [])
        self.end, self.now = s.at(minute), s.at(minute) + GRACE_MS
        self.terms, self.expiry, self.master_ms = book["terms"], book["expiry"], stamp(book["known_ms"])
        self.cache = {}
        self.context = dict(
            symbol=s.symbol, session=s.day, expiry=self.expiry, known_ms=self.master_ms, future=book["future"]
        )
        if (
            context
            and context.get("symbol") == s.symbol
            and context.get("session") == s.day
            and context.get("expiry") == self.expiry
            and s.at(0) <= stamp(context.get("known_ms")) <= s.at(OPEN)
        ):
            for field in ("basket", "cycle", "volume_mode"):
                if field in context:
                    self.context[field] = context[field]
            self.context["known_ms"] = max(self.master_ms, stamp(context["known_ms"]))
        require(
            s.at(0) <= self.master_ms <= self.end and book["session"] == s.day and book["symbol"] == s.symbol,
            "UNPROVEN_MASTER",
        )

    async def spot_bars(self):
        if "spot" in self.cache:
            return self.cache["spot"]
        from .market_inputs import MinuteSeries

        s = self.s
        series = await MinuteSeries.read(self, [s.index_key])
        if not series.missing:
            self.cache["spot"] = series.complete()[s.index_key]
            return self.cache["spot"]
        try:
            return await self._warehouse_spot(series)
        except MissingEvidence:
            from .recovery_inputs import warm

            recovered = await warm(self, [s.index_key])
            if not recovered:
                raise
            self.cache["spot"] = recovered[s.index_key]
            return self.cache["spot"]

    async def _warehouse_spot(self, series):
        s = self.s
        query = {"instrument": s.symbol, "ts": {"$gte": s.at(OPEN), "$lt": self.end}}
        rows = await self.db.candles_1m.find(query).sort("ts", 1).to_list(length=self.minute - OPEN + 1)
        require(len(rows) <= self.minute - OPEN, "INVALID_SPOT_PREFIX")
        for row in rows:
            start = stamp(row.get("ts"))
            if not series.uncovered(s.index_key, start):
                continue
            end = start + MINUTE
            bar = asof_candle(row, end + GRACE_MS)
            require(
                bar
                and bar.get("instrument") == s.symbol
                and stamp(bar.get("ts")) == start
                and stamp(row.get("bar_end_ts", end)) == stamp(bar.get("bar_end_ms", end)) == end
                and end <= stamp(bar.get("available_ms")) <= end + GRACE_MS,
                "INVALID_SPOT_PREFIX",
            )
            series.add(_minute(s.index_key, bar, end, stamp(bar["available_ms"])))
        bars = series.complete().get(s.index_key)
        require(bars, "INCOMPLETE_SPOT_PREFIX")
        self.cache["spot"] = bars
        return bars

    async def option_bars(self, keys, start=OPEN):
        if not keys:
            return {}
        terms = {t["contract_key"]: t for t in self.terms}
        require(
            OPEN <= start < self.minute and len(keys) <= 16 and set(keys) <= terms.keys(),
            "WRONG_OPTION_SCOPE",
        )
        from .market_inputs import MinuteSeries

        series = await MinuteSeries.read(self, keys, start)
        keys = series.missing
        if not keys:
            return series.complete()
        n = self.minute - start
        query = {"contract_key": {"$in": list(keys)}, "ts": {"$gte": self.s.at(start), "$lt": self.end}}
        limit = n * len(keys)
        docs = await self.db.options_1m.find(query).sort("ts", 1).to_list(length=limit + 1)
        require(len(docs) <= limit, "AMBIGUOUS_OPTION_MINUTE")
        for row in docs:
            key = row["contract_key"]
            ts = stamp(row.get("ts"))
            if not series.uncovered(key, ts):
                continue
            try:
                receipt = option_bar(self.s, terms[key], row, ts, ts + MINUTE + GRACE_MS)
                bar = _minute(key, row, ts + MINUTE, receipt["received_ms"])
                require(int(row["volume"]) == row["volume"], "INVALID_OPTION_VOLUME")
                series.add(dict(bar, volume=int(row["volume"])))
            except MissingEvidence:
                continue
        observed = series.complete()
        if start == OPEN:
            from .recovery_inputs import warm

            observed.update(await warm(self, [k for k in keys if k not in observed]))
        return observed

    async def chain(self):
        if "chain" not in self.cache:
            self.cache["chain"] = await self.db.chain_snapshots.find_one(
                {
                    "instrument": self.s.symbol,
                    "underlying_key": self.s.index_key,
                    "source": CHAIN_SOURCE,
                    "session_date": self.s.day,
                    "expiry_date": self.expiry,
                    "requested_expiry_date": self.expiry,
                    "captured_at_ms": {"$gte": self.end - 4 * MINUTE, "$lte": self.now},
                    "received_at_ms": {"$lte": self.now},
                },
                sort=[("received_at_ms", -1), ("_id", -1)],
            )
        require(self.cache["chain"], "NO_DATED_CHAIN")
        return self.cache["chain"]
