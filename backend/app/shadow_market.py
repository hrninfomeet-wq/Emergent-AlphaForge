"""Forward-only market inputs for the index shadow journal. All broker calls are GETs."""
from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import logging
import math
import re
import time
from collections import Counter, deque
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote as encode_key, urlencode

import httpx

from app import upstox_client
from app.nse_calendar import MUHURAT_SESSIONS, is_trading_day
from app.option_flow import IST
from app.session_spec import OPTIONS, SPOT, session_spec

log = logging.getLogger(__name__)
NIFTY_LIST = "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv"
NIFTY_ARCHIVE = "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"
SENSEX_LIST = "https://www.bseindices.com/AsiaIndexAPI/api/Codewise_Indices/w?code=16"
SENSEX_CHECK = "https://groww.in/indices/sp-bse-sensex"
MASTER = "https://assets.upstox.com/market-quote/instruments/exchange/{}.csv.gz"
VENUES = {"NIFTY": "NSE", "SENSEX": "BSE"}
SIZES = {"NIFTY": 50, "SENSEX": 30}
MINUTE = 60_000
BUCKET = 5 * MINUTE
BREADTH_CAPTURE_MS = 55_000
QUOTE_MAX_AGE = 5_000
BAR_FIELDS = ("open", "high", "low", "close", "volume")
ISIN = re.compile(r"IN[A-Z0-9]{9}[0-9]")


def _clock():
    return time.time_ns() // 1_000_000


def _local(stamp):
    return datetime.fromtimestamp(stamp / 1000, tz=IST)


def _regular(stamp, segment):
    local = _local(stamp)
    day = local.date().isoformat()
    spec = session_spec(day, segment)
    minute = local.hour * 60 + local.minute
    return (day not in MUHURAT_SESSIONS and is_trading_day(day)
            and spec.contains(minute) and not spec.in_cas(minute))


async def _public(url):
    async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response


def _member_keys(symbol, isins):
    suffixes = list(isins)
    if (len(suffixes) != SIZES[symbol] or len(set(suffixes)) != len(suffixes)
            or not all(isinstance(i, str) and ISIN.fullmatch(i) for i in suffixes)):
        raise ValueError("incomplete or ambiguous index membership")
    return sorted(f"{VENUES[symbol]}_EQ|{i}" for i in suffixes)


def _sensex_members(official, live_page, day):
    table = official["Table"]
    script = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', live_page, re.S)
    if not script:
        raise ValueError("current SENSEX membership unavailable")
    props = json.loads(script[1])["props"]["pageProps"]
    index = props["indexData"]
    if props["isBse"] is not True or index["header"]["searchId"] != "sp-bse-sensex":
        raise ValueError("unexpected SENSEX page")
    rows = [item["header"] for item in index["childAssets"]]
    dates = {date.fromisoformat(r["TransDate"][:10]) for r in table}
    reference = next(iter(dates)) if len(dates) == 1 else None
    if (not reference or not 0 <= (date.fromisoformat(day) - reference).days <= 45
            or len(table) != 30 or any(r["index_Code"] != 16 for r in table)
            or len({r["SCRIP_CODE"] for r in table}) != 30
            or {r["SCRIP_CODE"] for r in table} != {r["bseScriptCode"] for r in rows}):
        raise ValueError("SENSEX provider scrip lists disagree or reference is stale")
    return _member_keys("SENSEX", (r["isin"] for r in rows)), reference.isoformat()


async def _membership(symbol, day):
    if symbol == "SENSEX":
        official, broker = await asyncio.gather(_public(SENSEX_LIST), _public(SENSEX_CHECK))
        keys, reference = _sensex_members(official.json(), broker.text, day)
        return {"keys": keys, "sources": [SENSEX_LIST, SENSEX_CHECK], "provider_date": reference}
    for url in (NIFTY_ARCHIVE, NIFTY_LIST):
        try:
            response = await _public(url)
            rows = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
            keys = _member_keys("NIFTY", (r["ISIN Code"].strip() for r in rows if r["Series"] == "EQ"))
            return {"keys": keys, "sources": [url]}
        except (httpx.HTTPError, KeyError, ValueError):
            if url == NIFTY_LIST:
                raise


def _positive(x):
    return type(x) in (int, float) and math.isfinite(x) and x > 0


def _traded_bar(bar):
    return (all(_positive(bar.get(field)) for field in BAR_FIELDS)
            and bar["low"] <= min(bar["open"], bar["close"])
            <= max(bar["open"], bar["close"]) <= bar["high"])


def _closed_bars(payload, keys, expected):
    result = {}
    duplicates = set()
    for row in (payload.get("data") or {}).values():
        key = row.get("instrument_token")
        if key not in keys:
            continue
        bar = row.get("prev_ohlc") or {}
        if bar.get("ts") != expected:
            continue
        if not _traded_bar(bar):
            continue
        if key in result:
            duplicates.add(key)
        result[key] = {f: bar[f] for f in (*BAR_FIELDS, "ts")}
    return {k: v for k, v in result.items() if k not in duplicates}


def _intraday_bar(payload, expected):
    matched = None
    for row in (payload.get("data") or {}).get("candles") or ():
        if not isinstance(row, list) or not row or not isinstance(row[0], str):
            continue
        try:
            stamp = datetime.fromisoformat(row[0])
        except ValueError:
            continue
        if stamp.tzinfo is None or stamp.timestamp() != expected / 1000:
            continue
        if matched is not None:
            return None
        matched = dict(zip(BAR_FIELDS, row[1:6]))
    return matched if matched is not None and _traded_bar(matched) else None


def _contracts(blob, symbol, day, *, futures=None):
    """Use the broker's CSV schema, whose tick_size is in rupees (JSON uses paise)."""
    venue = VENUES[symbol] + "_FO"
    contracts = {}
    with gzip.open(io.BytesIO(blob), "rt", encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            if (futures is not None and row["exchange"] == venue and row["instrument_type"] == "FUTIDX"
                    and row["name"] == symbol and row["expiry"] >= day):
                key = row["instrument_key"]
                expiry = date.fromisoformat(row["expiry"]).isoformat()
                if not re.fullmatch(venue + r"\|[0-9]+", key) or key.split("|")[1] != row["exchange_token"]:
                    raise ValueError("invalid index future identity")
                futures.append(dict(instrument_key=key, symbol=symbol, expiry=expiry,
                                    contract_key=f"{key}|{expiry}"))
                continue
            if (row["exchange"] != venue or row["instrument_type"] != "OPTIDX"
                    or row["name"] != symbol or row["expiry"] < day):
                continue
            key = row["instrument_key"]
            if (not re.fullmatch(venue + r"\|[0-9]+", key)
                    or key.split("|")[1] != row["exchange_token"]
                    or row["option_type"] not in ("CE", "PE")):
                raise ValueError("invalid index option master identity")
            expiry = date.fromisoformat(row["expiry"]).isoformat()
            strike, tick = float(row["strike"]), float(row["tick_size"])
            lot = int(row["lot_size"])
            if key in contracts or not all(_positive(x) for x in (strike, tick, lot)):
                raise ValueError("invalid index option specification")
            contracts[key] = dict(instrument_key=key, symbol=symbol, expiry=expiry, strike=strike,
                                  side=row["option_type"], lot_size=lot, tick_size=tick)
    if not contracts:
        raise ValueError("empty active contract master")
    return contracts


def _select(book, side, spot, day, *, target_expiry=None):
    if not book or side not in ("CE", "PE") or not _positive(spot):
        return None, "invalid_atm_inputs"
    listed = sorted({r["expiry"] for r in book.values() if r["expiry"] >= day})
    future = [expiry for expiry in listed if expiry > day]
    if target_expiry is not None and target_expiry not in listed:
        return None, "requested_expiry_unavailable"
    if target_expiry is None and not future:
        return None, "next_listed_expiry_unavailable"
    expiry = target_expiry or future[0]
    chain = [r for r in book.values() if r["expiry"] == expiry]
    strikes = sorted({r["strike"] for r in chain})
    # A missing pair in a truncated chain must not turn a distant strike into ATM.
    spacings = Counter(b - a for a, b in zip(strikes, strikes[1:]))
    if not spacings:
        return None, "atm_ladder_unavailable"
    step = min(spacings, key=lambda gap: (-spacings[gap], gap))
    strike = min(strikes, key=lambda k: (abs(k - spot), k))
    if abs(strike - spot) > step / 2:
        return None, "atm_strike_missing"
    matches = [r for r in chain if r["strike"] == strike and r["side"] == side]
    if len(matches) != 1:
        return None, "atm_contract_missing_or_ambiguous"
    return dict(matches[0], expiry_rollover=listed[0] == day and expiry > day, front_expiry=listed[0]), None


def _source_ms(value):
    if isinstance(value, str) and not value.isdigit():
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError("missing quote timezone")
        return int(parsed.timestamp() * 1000)
    return int(value)


def _quote_rows(payload):
    rows = {}
    for row in (payload.get("data") or {}).values():
        key = row.get("instrument_token") if isinstance(row, dict) else None
        if isinstance(key, str):
            rows[key] = None if key in rows else row
    return rows


def _book_quote(row, contract, received):
    if not row or row.get("instrument_token") != contract["instrument_key"]:
        return {"reason": "exact_quote_missing"}
    quote_ms, traded = _source_ms(row["timestamp"]), _source_ms(row["last_trade_time"])
    # REST can publish a current response timestamp for an untouched book, including
    # after close. Require an actual recent trade as corroboration for its freshness.
    if any(not 0 <= received - t <= QUOTE_MAX_AGE for t in (quote_ms, traded)):
        return {"reason": "stale_option_quote"}
    bid, ask = row["depth"]["buy"][0], row["depth"]["sell"][0]
    if (not all(_positive(x) for x in (bid["price"], ask["price"], bid["quantity"], ask["quantity"]))
            or bid["price"] > ask["price"]
            or not all(float(x["quantity"]).is_integer() for x in (bid, ask))):
        return {"reason": "invalid_option_book"}
    return dict(contract, bid=bid["price"], ask=ask["price"], bid_qty=int(bid["quantity"]),
                ask_qty=int(ask["quantity"]), quote_ms=min(quote_ms, traded), received_ms=received,
                provider_ms=quote_ms, last_trade_ms=traded, quote_source="upstox_full_quote")


def _stream_quote(tick, contract, now):
    if not tick or tick.get("instrument_key") != contract["instrument_key"]:
        return None
    frame, receipt = tick.get("received_ts"), tick.get("ingest_ts")
    if (not all(_positive(v) and 0 <= now - v <= QUOTE_MAX_AGE for v in (frame, receipt))
            or frame > receipt):
        return None
    bid, ask = tick.get("best_bid_price"), tick.get("best_ask_price")
    bq, aq = tick.get("best_bid_quantity"), tick.get("best_ask_quantity")
    if (not all(_positive(v) for v in (bid, ask, bq, aq)) or bid > ask
            or not all(float(v).is_integer() for v in (bq, aq))):
        return None
    return dict(contract, bid=bid, ask=ask, bid_qty=int(bq), ask_qty=int(aq),
                quote_ms=frame, received_ms=receipt, quote_source="upstox_stream")


_broker_retry_after = 0.0


async def _broker(path, keys):
    params = {"instrument_key": ",".join(sorted(keys))}
    if path.endswith("/ohlc"):
        params["interval"] = "I1"
    return await _market_get(f"{path}?{urlencode(params)}")


async def _market_get(path):
    # Existing readers keep their own scheduling and retry policy. Only the
    # low-priority observer checks this signal before making a request.
    with upstox_client.priority_market_read():
        return await _priority_get(path)


async def _priority_get(path):
    global _broker_retry_after
    if time.monotonic() < _broker_retry_after:
        raise RuntimeError("shadow provider cooldown")
    # Historical consumers retry a 429; this forward-only reader skips the observation.
    url = f"{upstox_client._base_url()}{path}"
    token = await upstox_client.get_token()
    if not token:
        raise RuntimeError("Upstox market data disconnected")
    async with httpx.AsyncClient(timeout=3.5) as client:
        response = await asyncio.wait_for(
            client.get(url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"}), 4.0)
    if response.status_code == 429:
        _broker_retry_after = time.monotonic() + 60
        upstox_client.note_market_limit(60)
    response.raise_for_status()
    return response.json()


class ShadowMarket:
    """One shared instance per worker. DB reads can replay only captured observations."""
    def __init__(self, db, *, clock=_clock, tick_lookup=None):
        self.db = db
        self.clock = clock
        self.tick_lookup = tick_lookup
        self._day = None
        self._members = {}
        self._masters = {}
        self._retry = {}
        self._quotes = {}
        self._last_slot = {}
        self._rec_lock = asyncio.Lock()
        self._master_lock = {s: asyncio.Lock() for s in VENUES}
        self._quote_lock = asyncio.Lock()
        self._rest_times = deque()

    def _roll(self, day):
        if self._day != day:
            self._day = day
            for mapping in (self._members, self._masters, self._retry, self._quotes, self._last_slot):
                mapping.clear()

    async def _observe_members(self, symbol, day):
        if symbol in self._members or self.clock() < self._retry.get(symbol, 0):
            return
        self._retry[symbol] = self.clock() + 60_000
        identity = f"{day}:{symbol}"
        col = self.db.shadow_index_membership
        doc = await col.find_one({"_id": identity})
        if not doc:
            try:
                values = await _membership(symbol, day)
                stamp = self.clock()
                if _local(stamp).date().isoformat() != day:
                    return
                doc = dict(_id=identity, session_date=day, symbol=symbol, observed_ms=stamp, **values)
                await col.update_one({"_id": identity}, {"$setOnInsert": doc}, upsert=True)
                doc = await col.find_one({"_id": identity})
            except Exception as exc:
                log.warning("Shadow %s membership unavailable (%s)", symbol, type(exc).__name__)
                return
        if doc and len(set(doc["keys"])) == SIZES[symbol]:
            self._members[symbol] = doc

    async def record(self, now_ms):
        if self._rec_lock.locked():
            return
        async with self._rec_lock:
            day = _local(now_ms).date().isoformat()
            if (day != _local(self.clock()).date().isoformat()
                    or not (_regular(now_ms, SPOT) or _regular(now_ms // MINUTE * MINUTE - 1, SPOT))):
                return
            self._roll(day)
            await asyncio.gather(*(self._observe_members(s, day) for s in VENUES))
            end = now_ms // BUCKET * BUCKET
            if not _regular(end - BUCKET, SPOT) or self.clock() - end >= BREADTH_CAPTURE_MS:
                await asyncio.gather(*(self._master(s, day) for s in VENUES), return_exceptions=True)
                return
            targets = {s: m for s, m in self._members.items() if self._last_slot.get(s) != end}
            if not targets or now_ms < self._retry.get("basket", 0):
                return
            self._retry["basket"] = now_ms + 12_000
            keys = {k for m in targets.values() for k in m["keys"]}
            try:
                payload = await _broker("/v3/market-quote/ohlc", keys)
                received = self.clock()
                if not end <= received < end + BREADTH_CAPTURE_MS:
                    return
                bars = _closed_bars(payload, keys, end - MINUTE)
                for s, members in targets.items():
                    basket = {k: bars[k] for k in members["keys"] if k in bars}
                    # Retry a low-coverage batch before freezing its last available observation.
                    if len(basket) < .95 * SIZES[s] and received < end + 40_000:
                        continue
                    identity = f"{day}:{s}:{end}"
                    doc = dict(_id=identity, session_date=day, symbol=s, through_ms=end,
                               observed_ms=received, membership_id=members["_id"], bars=basket,
                               source="upstox_prev_ohlc_I1")
                    await self.db.shadow_constituent_closes.update_one(
                        {"_id": identity}, {"$setOnInsert": doc}, upsert=True)
                    self._last_slot[s] = end
            except Exception as exc:
                log.warning("Shadow basket observation unavailable (%s)", type(exc).__name__)

    async def breadth(self, symbol, session_date, through_ms):
        day = str(session_date)
        empty = dict(coverage=0.0, up=None, down=None, reason="aligned_breadth_unavailable")
        if (symbol not in SIZES or through_ms % BUCKET or self.clock() < through_ms
                or _local(through_ms).date().isoformat() != day
                or not _regular(through_ms - 2 * BUCKET, SPOT) or not _regular(through_ms - 1, SPOT)):
            return empty
        identity = f"{day}:{symbol}"
        prior, latest, membership = await asyncio.gather(
            *(self.db.shadow_constituent_closes.find_one({"_id": f"{identity}:{end}"})
              for end in (through_ms - BUCKET, through_ms)),
            self.db.shadow_index_membership.find_one({"_id": identity}))
        if not membership:
            return dict(empty, reason="dated_membership_unavailable")
        if not prior:
            return dict(empty, reason="prior_constituent_bucket_unavailable")
        if len(prior.get("bars", {})) < .95 * SIZES[symbol] and not latest:
            # The immutable prior sample already caps paired coverage below the gate.
            return dict(empty, reason="insufficient_prior_constituent_coverage")
        if not latest:
            return empty
        for row, end in ((prior, through_ms - BUCKET), (latest, through_ms)):
            if (row.get("membership_id") != identity or row.get("through_ms") != end
                      or not end <= row["observed_ms"] < end + BREADTH_CAPTURE_MS
                    or not membership["observed_ms"] <= row["observed_ms"] <= self.clock()):
                return empty
        keys = [k for k in membership["keys"] if k in prior["bars"] and k in latest["bars"]]
        count = len(keys)
        coverage = count / SIZES[symbol]
        if coverage < .95:
            return dict(empty, coverage=coverage, reason="insufficient_constituent_coverage",
                        observed_ms=latest["observed_ms"], through_ms=through_ms)
        changes = [latest["bars"][k]["close"] - prior["bars"][k]["close"] for k in keys]
        return dict(up=sum(v > 0 for v in changes) / count, down=sum(v < 0 for v in changes) / count,
                    coverage=coverage, reason=None, count=count, expected=SIZES[symbol],
                    through_ms=through_ms, observed_ms=latest["observed_ms"],
                    membership_observed_ms=membership["observed_ms"], sources=membership["sources"])

    async def _master(self, symbol, day):
        async with self._master_lock[symbol]:
            if symbol in self._masters:
                return self._masters[symbol]
            tag = "master:" + symbol
            if self.clock() < self._retry.get(tag, 0):
                return {}
            self._retry[tag] = self.clock() + MINUTE
            response = await _public(MASTER.format(VENUES[symbol]))
            published = parsedate_to_datetime(response.headers["last-modified"])
            published_ms = int(published.timestamp() * 1000)
            received = self.clock()
            if (published.astimezone(IST).date().isoformat() != day or received < published_ms
                    or _local(received).date().isoformat() != day):
                return {}
            book = await asyncio.to_thread(_contracts, response.content, symbol, day)
            for contract in book.values():
                contract.update(master_published_ms=published_ms, master_observed_ms=received)
            self._masters[symbol] = book
            return book

    def _active_day(self, now):
        current = self.clock()
        if not (0 <= current - now < QUOTE_MAX_AGE and _regular(now, OPTIONS) and _regular(current, OPTIONS)):
            return None
        day = _local(current).date().isoformat()
        self._roll(day)
        return day

    def _cached_quote(self, contract, now):
        key = contract["instrument_key"]
        if self.tick_lookup:
            try:
                streamed = _stream_quote(self.tick_lookup(key), contract, now)
                if streamed:
                    return streamed
            except Exception:
                pass
        cached = self._quotes.get(key)
        if cached and 0 <= now - cached[0] < 2_000:
            return cached[1]
        return None

    async def _contract_quotes(self, contracts):
        async with self._quote_lock:
            now = self.clock()
            results = {}
            pending = []
            for key, contract in contracts.items():
                cached = self._cached_quote(contract, now)
                if cached is None:
                    pending.append(key)
                else:
                    results[key] = cached
            if not pending:
                return results
            while self._rest_times and self._rest_times[0] <= now - MINUTE:
                self._rest_times.popleft()
            if len(self._rest_times) >= 40:
                results.update((k, {"reason": "shadow_quote_budget_reached"}) for k in pending)
                return results
            self._rest_times.append(now)
            try:
                rows = _quote_rows(await _broker("/v2/market-quote/quotes", pending))
            except Exception:
                rows = None
            received = self.clock()
            for key in pending:
                try:
                    result = (_book_quote(rows.get(key), contracts[key], received)
                              if rows is not None else {"reason": "quote_feed_unavailable"})
                except (KeyError, IndexError, TypeError, ValueError, OverflowError):
                    result = {"reason": "invalid_option_book"}
                self._quotes[key] = received, result
                results[key] = result
            return results

    async def _quote(self, contract):
        key = contract["instrument_key"]
        return (await self._contract_quotes({key: contract}))[key]

    async def quotes(self, contract_keys, now_ms):
        """Read both venues' exact contracts; all REST misses share one request."""
        keys = set(contract_keys)
        results = {k: {"reason": "invalid_quote_session_or_key"} for k in keys}
        day = self._active_day(now_ms)
        if not day or not keys:
            return results
        groups = {}
        for symbol, venue in VENUES.items():
            group = [k for k in keys if isinstance(k, str) and k.startswith(venue + "_FO|")]
            if group:
                groups[symbol] = group
        books = await asyncio.gather(*(self._master(symbol, day) for symbol in groups), return_exceptions=True)
        contracts = {}
        for keys_in_book, book in zip(groups.values(), books):
            for key in keys_in_book:
                if isinstance(book, BaseException):
                    results[key] = {"reason": "contract_master_unavailable"}
                elif key not in book:
                    results[key] = {"reason": "exact_contract_unavailable"}
                else:
                    contracts[key] = book[key]
        if contracts:
            quotes = await self._contract_quotes(contracts)
            received = self.clock()
            in_session = _regular(received, OPTIONS)
            for key, result in quotes.items():
                if not in_session:
                    result = {"reason": "option_session_closed"}
                elif not result.get("reason") and not 0 <= received - result["quote_ms"] <= QUOTE_MAX_AGE:
                    result = {"reason": "stale_option_quote"}
                results[key] = result
        return results

    async def quote(self, contract_key, now_ms):
        return (await self.quotes((contract_key,), now_ms))[contract_key]

    async def option(self, symbol, side, spot, now_ms, *, target_expiry=None):
        day = self._active_day(now_ms)
        if not day or symbol not in VENUES:
            return {"reason": "invalid_option_session_or_symbol"}
        try:
            book = await self._master(symbol, day)
            if not book:
                return {"reason": "contract_master_unavailable"}
            contract, reason = _select(book, side, spot, day, target_expiry=target_expiry)
            if reason:
                return {"reason": reason}
            key = contract["instrument_key"]
            stamp = (now_ms // MINUTE - 1) * MINUTE
            evidence = {"previous_bar_ms": stamp}

            def unavailable(reason):
                return dict(contract, **evidence, reason=reason)

            if not _regular(stamp, OPTIONS):
                return unavailable("previous_closed_option_bar_missing")
            quote, payload = await asyncio.gather(self._quote(contract), _broker("/v3/market-quote/ohlc", [key]))
            received = self.clock()
            if quote.get("reason"):
                return unavailable(quote["reason"])
            deadline = min(now_ms + QUOTE_MAX_AGE, quote["quote_ms"] + QUOTE_MAX_AGE,
                           (now_ms // MINUTE + 1) * MINUTE - 1)
            if (not _regular(received, OPTIONS) or received // MINUTE != now_ms // MINUTE
                    or received > deadline):
                return unavailable("decision_inputs_arrived_late")
            bar = _closed_bars(payload, {key}, stamp).get(key)
            if bar:
                evidence["previous_bar_source"] = "upstox_ohlc"
            elif received < deadline:
                evidence["previous_bar_fallback"] = True
                path = f"/v3/historical-candle/intraday/{encode_key(key, safe='')}/minutes/1"
                try:
                    payload = await asyncio.wait_for(_market_get(path), (deadline - received) / 1000)
                    bar = _intraday_bar(payload, stamp)
                except (asyncio.TimeoutError, httpx.HTTPError, RuntimeError, ValueError):
                    pass
                received = self.clock()
                if received > deadline:
                    return unavailable("decision_inputs_arrived_late")
                if bar:
                    evidence["previous_bar_source"] = "upstox_intraday"
            if not bar:
                return unavailable("previous_closed_option_bar_missing")
            return dict(quote, expiry_rollover=contract["expiry_rollover"], front_expiry=contract["front_expiry"],
                        **evidence, previous_low=bar["low"], inputs_received_ms=received)
        except Exception:
            return {"reason": "option_inputs_unavailable"}
