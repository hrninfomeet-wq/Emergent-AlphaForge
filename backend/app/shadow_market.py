"""Only the market read helpers required by the independent S5 recorder (b47e0c0)."""
import asyncio
import math
import time
from urllib.parse import urlencode

import httpx

from app import upstox_client

BAR_FIELDS = ("open", "high", "low", "close", "volume")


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
