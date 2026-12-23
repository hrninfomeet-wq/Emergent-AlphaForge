"""Compact, dated evidence for P1. Only existing local data, after the observer commits."""

from __future__ import annotations

import asyncio
import math

from . import evidence, expiry_data, features
from .config import GRACE_MS, SIDES
from .shadow import DEFAULT
from .simulation import quote
from .strategies import directional, expiry
from .terms import MissingEvidence, paise, require, stamp


def metrics(s, minute, front, frame, opening, ticks, *, local):
    cut = directional._Cut(s, minute, front, frame, local=local)
    members = directional.basket_keys(cut)
    features.within_opening_gap(s, opening)
    base = paise(opening["prior_close"])
    change = paise(opening["open"]) - base
    gap = ((abs(change) * 10000 + base - 1) // base) * (1 if change >= 0 else -1)
    strike, anchor = directional.pinned_straddle(cut)
    pair = [cut.term(strike, side)["contract_key"] for side in SIDES]
    call, put = (series[-1] for series in cut.pair(strike))
    cash = [cut.series(key)[-1] for key in members]
    spot = cut.spot[-1]
    vix = ticks.get(expiry_data.VIX)
    require(vix and cut.cut - 5000 <= stamp(vix.get("ts")) <= stamp(vix.get("received_ts"))
            <= stamp(vix.get("ingest_ts")) <= cut.cut, "STALE_VIX")
    future = frame["future"]
    row = dict(symbol=s.symbol, session=s.day, expiry=front, minute=minute, received_ms=cut.cut,
               vix_bps=expiry_data._vix(vix), vix_ms=stamp(vix["ts"]), gap_bps=gap,
               range_bps=(10000 * (spot["high"] - spot["low"]) + spot["open"] - 1) // spot["open"],
               members=len(cash), above=sum(b["close"] > b["vwap"] for b in cash),
               basket=[frame["basket"]["version"], *sorted(members)],
               pair=",".join(pair), anchor=anchor, pair_paise=call["close"] + put["close"],
               reference_paise=math.floor(call["vwap"] + put["vwap"]),
               future_key=cut.fid, future_close=cut.future[-1]["close"])
    if frame["basket"].get("variant"):
        row["basket_variant"] = frame["basket"]["variant"]
    if len(cut.future) >= 6:
        reference = sum(x["volume"] for x in cut.future[-6:-1])
        row["future_volume_bps"] = 50000 * cut.future[-1]["volume"] // reference
    future_tick = ticks.get(future["instrument_key"], {})
    oi = expiry_data._quantity(future_tick.get("open_interest"))
    when = stamp(future_tick.get("oi_ms"))
    if (oi and future_tick.get("contract_key") == cut.fid
            and cut.end - 5000 <= when <= stamp(future_tick.get("ingest_ts")) <= cut.cut):
        row.update(oi=oi, oi_ms=when)
    return row


async def _ticks(db, keys, at):
    if not keys:
        return {}
    window = {"$gte": at - 5000, "$lte": at}
    query = dict(instrument_key={"$in": sorted(keys)}, source="upstox_ws_v3", ingest_ts=window, ts=window)
    rows = await db.ticks.find(query, expiry_data.FIELDS).to_list(length=513)
    require(len(rows) <= 512, "SHADOW_TICK_OVERFLOW")
    return expiry_data.latest(rows, keys, at)


def _expiry(s, raw, inputs, out):
    minute, now = raw["minute"], raw["decision_ms"]
    if raw["expiry"] != s.day or minute < expiry.START:
        return
    for name in expiry.STOP:
        frame = inputs.get(name)
        if not isinstance(frame, dict):
            continue
        cut = stamp(frame.get("received_ms"))
        if (frame.get("symbol") != s.symbol or frame.get("session") != s.day
                or frame.get("expiry") != s.day or frame.get("end_ms") != s.at(minute)
                or not s.at(minute) <= cut <= min(now, s.at(minute) + GRACE_MS)):
            continue
        if minute == expiry.START:
            try:
                # The two strategies share a feed, but apply different pre-move limits.
                opening = expiry._opening(s, name, frame["opening"], cut)
            except (ValueError, KeyError, TypeError):
                continue
            out.setdefault("opening", {})[name] = opening
        vix = dict(ts=stamp(frame.get("vix_ms")), bps=frame.get("vix_bps"), received_ms=cut)
        if out.setdefault("expiry_vix", vix) != vix:
            out.pop("expiry_vix")
            out["expiry_sources"] = []
            return
        out.setdefault("expiry_sources", []).append(name)


async def collect(db, s, book, raw, inputs, frame, *, local):
    minute, front = raw["minute"], raw["expiry"]
    at = s.at(minute) + GRACE_MS
    out = dict(liquidity={})
    _expiry(s, raw, inputs, out)
    if not book or book.get("expiry") != front or book.get("session") != s.day or book.get("symbol") != s.symbol:
        return dict(out, issue="CURRENT_MASTER_UNAVAILABLE")
    terms = {t["contract_key"]: t for t in book["terms"]}
    candidates = [terms[o["contract_key"]] for o in raw["signals"] if o["contract_key"] in terms]
    keys = {t["instrument_key"] for t in candidates}
    if minute % 5 == 0 and isinstance(frame, dict):
        keys.update((expiry_data.VIX, frame["future"]["instrument_key"]))
    ticks = await _ticks(db, keys, at)
    if minute % 5 == 0:
        if isinstance(frame, dict):
            try:
                opening = await evidence.opening_context(db, s)
                out["market"] = await asyncio.to_thread(
                    metrics, s, minute, front, frame, opening, ticks, local=local
                )
            except MissingEvidence as exc:
                out["issue"] = str(exc)
            except (KeyError, AttributeError, TypeError, IndexError, ArithmeticError, ValueError):
                out["issue"] = "INVALID_REGIME"
        else:
            out["issue"] = frame if isinstance(frame, str) else "MISSING_REGIME"
    books = expiry_data._books(candidates, ticks)
    for offer in raw["signals"]:
        key = offer["contract_key"]
        term = terms.get(key)
        if not term or term["side"] != offer["side"] or term["expiry"] != front:
            continue
        # Expiry candidates already carry a sealed book. Never price off a later tick.
        original = inputs.get(offer["strategy"])
        item = original.get("books", {}).get(key) if isinstance(original, dict) else None
        item = item or books.get(key)
        if quote(item, term, at, DEFAULT) and item["ask_qty"] >= term["lot_size"]:
            out["liquidity"][offer["signal_id"]] = None
            out.setdefault("books", {})[key] = item
    return out
