"""Read-only pre-open sources. No login, order client, historical writes or separate feed."""

from __future__ import annotations

import asyncio
import csv
import gzip
import io
import re
from email.utils import parsedate_to_datetime
from urllib.parse import quote

from . import market
from .budget import admission
from .config import IST, daily_enabled
from .terms import MissingEvidence, require


def _equities(blob, venue):
    """Read only unique equity listings from the same CSV schema used by the options master."""
    result = {}
    prefix = venue + "_EQ|"
    with gzip.open(io.BytesIO(blob), "rt", encoding="utf-8-sig", newline="") as stream:
        for i, row in enumerate(csv.DictReader(stream)):
            require(i < 500_000, "OVERSIZE_CASH_MASTER")
            if row["exchange"] != venue + "_EQ" or row["instrument_type"] != "EQUITY":
                continue
            key = row["instrument_key"]
            require(key.startswith(prefix), "INVALID_CASH_LISTING")
            isin = key[len(prefix):]
            require(isin not in result, "AMBIGUOUS_CASH_LISTING")
            result[isin] = row["tradingsymbol"]
    return result


async def connection():
    """Return a status code only. The local token metadata never leaves the broker adapter."""
    from app.upstox_client import get_connection_status

    try:
        state = await asyncio.wait_for(get_connection_status(), 2)
        if state.get("connected") is True and state.get("expired") is False:
            return "SESSION_PRESENT"
        return "AUTH_REQUIRED"
    except Exception:
        return "AUTH_UNAVAILABLE"


class Reader:
    """A single preparation pass shares cash lists and action responses across the two indices."""

    def __init__(self, db, day, deadline, clock, auth, sleep=asyncio.sleep):
        self.db, self.day, self.deadline, self.clock = db, day, deadline, clock
        self.auth, self.sleep = auth, sleep
        self._cached = {}
        self._locks = {}

    def _remaining(self):
        remaining = (self.deadline - self.clock()) / 1000
        require(daily_enabled() and remaining > 0, "PREP_CUTOFF")
        return min(remaining, 9)

    async def _get(self, path):
        from app.upstox_client import MarketRateLimit, _authenticated_get, _base_url

        require(self.auth == "SESSION_PRESENT", self.auth)
        deadline = min(self.deadline, self.clock() + 14_000)
        async with admission(self.db, deadline, self.clock, self.sleep, allowed=daily_enabled) as (_, left):
            require(self.auth == "SESSION_PRESENT", self.auth)
            timeout = min(left, self._remaining())
            try:
                return await asyncio.wait_for(_authenticated_get(_base_url() + path, retry_429=False), timeout)
            except MarketRateLimit:
                raise  # admission records the cooldown for every ASTRA reader.
            except RuntimeError as exc:
                if str(exc).startswith(("Upstox token expired", "Upstox not connected")):
                    self.auth = "AUTH_REQUIRED"
                    raise MissingEvidence(self.auth) from None
                raise MissingEvidence("PROVIDER_UNAVAILABLE") from None

    async def expiries(self, s):
        return await self._get("/v2/expired-instruments/expiries?instrument_key=" + quote(s.index_key, safe=""))

    async def history(self, token, first, last):
        return await self._get(f"/v3/historical-candle/{quote(token, safe='')}/minutes/1/{last}/{first}")

    async def membership(self, s):
        timeout = self._remaining()
        return await asyncio.wait_for(market._membership(s.symbol, s.day), timeout)

    async def equities(self, venue):
        require(venue in ("NSE", "BSE"), "INVALID_CASH_VENUE")
        async with self._locks.setdefault(venue, asyncio.Lock()):
            if venue not in self._cached:
                timeout = self._remaining()
                response = await asyncio.wait_for(market._public(market.MASTER.format(venue)), timeout)
                published = parsedate_to_datetime(response.headers["last-modified"])
                require(published.tzinfo is not None and published.astimezone(IST).date().isoformat() == self.day
                        and int(published.timestamp() * 1000) <= self.clock(), "STALE_CASH_MASTER")
                self._cached[venue] = await asyncio.to_thread(_equities, response.content, venue)
            return self._cached[venue]

    async def actions(self, isin):
        require(re.fullmatch(r"IN[A-Z0-9]{9}[0-9]", isin), "INVALID_CASH_LISTING")
        async with self._locks.setdefault(isin, asyncio.Lock()):
            if isin not in self._cached:
                self._cached[isin] = await self._get(f"/v2/fundamentals/{isin}/corporate-actions")
            return self._cached[isin]
