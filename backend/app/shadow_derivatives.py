"""Decision-time observations only. No derivative field changes a paper plan."""

import math

from app.instruments import AUX_INSTRUMENT_KEYS

VERSION = "index-derivatives-observation-v1"
FIELDS = ("iv", "delta", "gamma", "theta", "vega")


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def fresh_tick(lookup, key, stamp):
    tick = lookup(key) if lookup and key else None
    if (
        not tick
        or tick.get("instrument_key") != key
        or not all(number(tick.get(k)) and 0 <= stamp - tick[k] <= 5000 for k in ("ingest_ts", "received_ts"))
        or tick["received_ts"] > tick["ingest_ts"]
    ):
        return {}
    return tick


def option_values(values, key, source, observed):
    out = {f: values.get(f) if number(values.get(f)) else None for f in FIELDS}
    present = sum(v is not None for v in out.values())
    return dict(
        out,
        instrument_key=key,
        status="ready" if present == len(FIELDS) else "partial" if present else "unavailable",
        source=source,
        observed_ms=observed,
    )


async def observe(db, lookup, symbol, quote, stamp):
    key = quote.get("instrument_key")
    vix_tick = fresh_tick(lookup, AUX_INSTRUMENT_KEYS["INDIAVIX"], stamp)
    price = vix_tick.get("last_price")
    has_vix = (
        number(price) and price > 0 and number(vix_tick.get("ts")) and 0 <= stamp - vix_tick["ts"] <= 5000
    )
    vix = dict(
        status="ready" if has_vix else "unavailable",
        value=price if has_vix else None,
        source=vix_tick.get("source") if has_vix else None,
        observed_ms=vix_tick.get("ingest_ts") if has_vix else None,
    )
    tick = fresh_tick(lookup, key, stamp)
    option = option_values(
        {**(tick.get("option_greeks") or {}), "iv": tick.get("implied_volatility")},
        key,
        tick.get("source"),
        tick.get("ingest_ts"),
    )
    if (
        option["status"] == "unavailable"
        and key
        and quote.get("side") in ("CE", "PE")
        and quote.get("expiry")
    ):
        side = quote["side"].lower()
        row = await db.chain_snapshots.find_one(
            {
                "instrument": symbol,
                "expiry_date": quote["expiry"],
                "requested_expiry_date": quote["expiry"],
                "ts": {"$gte": stamp - 150_000, "$lte": stamp},
                "captured_at_ms": {"$gte": stamp - 90_000, "$lte": stamp},
                "received_at_ms": {"$gte": stamp - 90_000, "$lte": stamp},
                "$expr": {"$lte": ["$captured_at_ms", "$received_at_ms"]},
                f"strikes.{side}.instrument_key": key,
            },
            {"strikes": {"$elemMatch": {f"{side}.instrument_key": key}}, "source": 1, "received_at_ms": 1},
            sort=[("ts", -1)],
        )
        if row and row.get("strikes"):
            option = option_values(row["strikes"][0][side], key, row.get("source"), row["received_at_ms"])
    return {"version": VERSION, "as_of_ms": stamp, "vix": vix, "option": option}


def unavailable(key, stamp):
    return {
        "version": VERSION,
        "as_of_ms": stamp,
        "vix": dict(status="unavailable", value=None, source=None, observed_ms=None),
        "option": option_values({}, key, None, None),
    }
