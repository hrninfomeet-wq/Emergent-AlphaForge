"""Recover one failed post-open S5 read from sealed, independently captured I1 receipts.

No API calls, retries, subscriptions, journal repair or changes to the original batch.
Keep the two option legs together. A tick, chart close or another minute can never
supply either option. The recovery decision remains reproducible after cache expiry.
"""
from __future__ import annotations

import asyncio

from . import config, evidence, future_windows
from .config import END, GRACE_MS, MINUTE, REFERENCE, SIDES
from .terms import MissingEvidence, paise, require, stamp

TRANSIENT = frozenset({"RATE_LIMITED", "MARKET_BUSY", "BUDGET_EXHAUSTED", "OHLC_TIMEOUT"})
VERSION = "s5-sealed-pair-v1"


def enabled():
    return future_windows.enabled() and config.capturing() and config.pair_only()


def eligible(s, minute, terms, batch):
    """No replacement of a partial, disputed, malformed or unsealed primary."""
    keys = {t["contract_key"] for t in terms}
    issues = batch["coverage"]["issues"]
    if not (REFERENCE < minute < END and len(keys) == len(terms) == 2
            and set(batch.get("pinned_keys", ())) == keys == set(issues)
            and len(set(issues.values())) == 1 and set(issues.values()) <= TRANSIENT
            and {t["side"] for t in terms} == set(SIDES)
            and type(batch.get("dte")) is int
            and all((t["expiry"], t["dte"]) == (batch.get("expiry"), batch["dte"]) for t in terms)
            and not batch["rows"] and batch["coverage"]["received"] == 0
            and batch.get("expected_bar_ms") == s.at(minute-1)
            and batch.get("deadline_ms") == s.at(minute)+GRACE_MS):
        return False
    attempts = batch.get("attempts", [])
    wanted = {t["instrument_key"] for t in terms}
    if batch.get("batch_index"):
        wanted.add(s.index_key)
    return bool(len(attempts) == 1 and attempts[0].get("error") == next(iter(issues.values()))
                and set(attempts[0].get("keys", [])) == wanted
                and not attempts[0].get("accepted"))


def _match(s, terms, book, minute):
    require(book and book["symbol"] == s.symbol and book["session"] == s.day
            and s.at(0) <= stamp(book["known_ms"]) <= s.at(minute-1), "NO_DATED_MASTER")
    wanted = {t["instrument_key"]: t for t in terms}
    listed = [t for t in book["terms"] if t["instrument_key"] in wanted]
    require(len(wanted) == len(listed) == len({t["instrument_key"] for t in listed}) == 2,
            "PINNED_TERM_CHANGED")
    ticks = {}
    for t in listed:
        pin = wanted[t["instrument_key"]]
        key = t["contract_key"]
        require(pin["contract_key"] == key == t["instrument_key"]+"|"+book["expiry"]
                and t["instrument_key"].startswith(s.study.segment + "|")
                and pin["expiry"] == t["expiry"] == book["expiry"] >= s.day
                and pin["side"] == t["side"] and pin["lot_size"] == t["lot_size"]
                and paise(pin["strike"]) == t["strike_paise"] > 0
                and type(t["tick_paise"]) is int and t["tick_paise"] > 0, "PINNED_TERM_CHANGED")
        ticks[key] = t["tick_paise"]
    return ticks


def _check_bar(bar, key, end, tick, source, seal, ws):
    require(bar.get("key") == key and bar.get("end_ms") == end and bar.get("final") is True,
            "WRONG_OPTION_MINUTE")
    seen = stamp(bar["received_ms"])
    if ws:
        require(bar["source"] == source and end <= stamp(bar["frame_ms"]) <= seen <= seal,
                "INVALID_STREAM_CLOCK")
    else:
        require(end <= seen == seal, "INVALID_SHARED_CLOCK")
    o, high, low, close = (bar[k] for k in ("open", "high", "low", "close"))
    require(all(isinstance(x, int) and not isinstance(x, bool) and 0 < x < 10**12
                for x in (o, high, low, close, bar["volume"]))
            and low <= min(o, close) <= max(o, close) <= high
            and all(x % tick == 0 for x in (o, high, low, close)), "INVALID_TRADED_BAR")


def normalize(s, minute, terms, book, doc, ws):
    from . import market_inputs as mi

    end = s.at(minute)
    ticks = _match(s, terms, book, minute)
    source = mi.WS_SOURCE if ws else mi.SOURCE
    rid = mi._ws_key(s, minute) if ws else mi._key(s, minute)
    seal = stamp(doc.get("sealed_ms" if ws else "received_ms"))
    require(doc["_id"] == rid and doc["symbol"] == s.symbol and doc["session"] == s.day
            and doc["source"] == source and doc["minute"] == minute and doc["expiry"] == book["expiry"]
            and doc["master_ms"] == book["known_ms"] and end <= seal <= end+GRACE_MS
            and (ws or end <= stamp(doc["requested_ms"]) <= seal), "INVALID_PAIR_RECEIPT")
    require(not any(doc["gaps"].get(k) in {"CONFLICTING_STREAM_MINUTE", "DUPLICATE_TOKEN"}
                    for k in ticks), "CONFLICTING_SHARED_PAIR")
    require(not set(ticks).intersection(doc["gaps"]) and ticks.keys() <= doc["bars"].keys(),
            "INCOMPLETE_SHARED_PAIR")
    legs = []
    for key, tick in sorted(ticks.items()):
        row = doc["bars"][key]
        _check_bar(row, key, end, tick, source, seal, ws)
        legs.append(dict(contract_key=key, ts=end-MINUTE, received_ms=row["received_ms"],
                         source=source, close_paise=row["close"], tick_paise=tick, volume=row["volume"],
                         open_paise=row["open"], high_paise=row["high"], low_paise=row["low"],
                         **({"frame_ms": row["frame_ms"]} if ws else {})))
    proof = dict(version=VERSION, source=source, id=rid, master_ms=book["known_ms"], sealed_ms=seal)
    if not ws:
        proof["requested_ms"] = doc["requested_ms"]
    return legs, proof


def verify(s, packet, terms):
    """Pure verification on journal reduction and every subsequent replay."""
    from . import market_inputs as mi

    m = packet["minute"]
    end, cut = s.at(m), s.at(m)+GRACE_MS
    cap = packet["capture"]
    proof = cap["recovery"]
    ws = proof["source"] == mi.WS_SOURCE
    keys = {t["contract_key"] for t in terms}
    require(REFERENCE < m < END and proof["version"] == VERSION and packet["source"] == "shortlist"
            and cap["id"] == f"{s.key}:{m}" and cap["requested"] == cap["failed"] == len(keys) == 2
            and cap["received"] == 0 and set(cap["issues"]) == keys
            and set(cap["issues"].values()) == {proof["cause"]} and proof["cause"] in TRANSIENT
            and end <= stamp(cap["sealed_ms"]) <= cut
            and s.at(0) <= stamp(proof["master_ms"]) <= end-MINUTE
            and proof["id"] == (mi._ws_key(s, m) if ws else mi._key(s, m))
            and end <= stamp(proof["sealed_ms"]) <= cut
            and (ws or proof["source"] == mi.SOURCE and end <= stamp(proof["requested_ms"]) <= proof["sealed_ms"])
            and packet["spot"]["source"] == "upstox_ws_v3", "INVALID_RECOVERY")
    for leg in packet["bars"]:
        tick = leg["tick_paise"]
        require(leg["source"] == proof["source"] and type(tick) is int and tick > 0, "INVALID_RECOVERY")
        row = dict(leg, key=leg["contract_key"], end_ms=leg["ts"]+MINUTE, final=True,
                   **{k: leg[k+"_paise"] for k in ("open", "high", "low", "close")})
        _check_bar(row, row["key"], end, tick, proof["source"], proof["sealed_ms"], ws)


async def recover(db, s, minute, terms, packet):
    from . import market_inputs as mi
    from .market import BOOKS

    end = s.at(minute)
    spot, book, rest, stream = await asyncio.gather(
        db.candles_1m.find_one({"instrument": s.symbol, "ts": end-MINUTE}),
        db[BOOKS].find_one({"_id": f"market-v1:{s.symbol}:{s.day}"}),
        db[BOOKS].find_one({"_id": mi._key(s, minute)}),
        db[BOOKS].find_one({"_id": mi._ws_key(s, minute)}),
    )
    index = evidence.index_bar(s, spot, end-MINUTE, end+GRACE_MS)
    require(index["source"] == "upstox_ws_v3", "UNVERIFIED_SPOT_SOURCE")
    options = []
    for doc, ws in ((rest, False), (stream, True)):
        if not doc:
            continue
        try:
            options.append(normalize(s, minute, terms, book, doc, ws))
        except MissingEvidence as exc:
            if str(exc) != "INCOMPLETE_SHARED_PAIR":
                raise
    require(options, "NO_SEALED_PAIR")
    bars, proof = options[0]
    for doc in (rest, stream):
        if not doc:
            continue
        for leg in bars:
            # Even one contradictory leg in an otherwise partial receipt is a veto.
            row = doc["bars"].get(leg["contract_key"])
            if row:
                require(row["volume"] == leg["volume"] and all(
                    row[k] == leg[k+"_paise"] for k in ("open", "high", "low", "close")),
                    "CONFLICTING_SHARED_PAIR")
    capture = packet["capture"]
    proof["cause"] = next(iter(capture["issues"].values()))
    revised = dict(packet, spot=index, bars=bars, capture=dict(capture, recovery=proof),
                   coverage=dict(spot="VALID", options=dict(expected=2, valid=2, issues={})))
    from .features import checked_bars
    checked_bars(s, revised, terms)
    return revised
