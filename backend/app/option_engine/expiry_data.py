"""Read the shared warehouse once per expiry cut for S3 and S4.

The tick archive replaces rows with the same last-trade time. It can supply a
current book, never proof of an uninterrupted bid hold. Use S3's close variant.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_CEILING

from pymongo.errors import PyMongoError

from app.instruments import AUX_INSTRUMENT_KEYS
from app.session_spec import OPTIONS, session_spec
from . import field_clocks, recovery_inputs
from .config import GRACE_MS, MINUTE, OPEN
from .strategies.expiry import FILTER, MAX_TERMS, START, STOP
from .terms import MissingEvidence, paise, require, stamp

VIX = AUX_INSTRUMENT_KEYS["INDIAVIX"]
FIELDS = {
    k: 1
    for k in (
        "instrument_key",
        "source",
        "initial_snapshot",
        "ts",
        "received_ts",
        "ingest_ts",
        "last_price",
        "contract_key",
        "expiry_date",
        "best_bid_price",
        "best_ask_price",
        "best_bid_quantity",
        "best_ask_quantity",
        "open_interest",
        "oi_ms",
        "inferred_clock",
        "incomplete_depth",
    )
}


async def _ticks(cut, keys, now):
    """Newest received observation per token. Reject ties and old provider frames."""
    from .quote_window import cached

    observed, watched = await cached(cut, keys, now)
    keys = keys - watched
    if not keys:
        return observed
    window = {"$gte": now - 5000, "$lte": now}
    query = {
        "instrument_key": {"$in": sorted(keys)},
        "source": "upstox_ws_v3",
        "ts": window,
        "ingest_ts": window,
    }
    rows = await cut.db.ticks.find(query, FIELDS).to_list(length=MAX_TERMS + 1)
    require(len(rows) <= MAX_TERMS, "EXPIRY_TICK_OVERFLOW")
    return {**observed, **latest(rows, keys, now)}


def latest(rows, keys, now):
    latest, receipts, provider = {}, {}, {}
    for row in rows:
        token = row["instrument_key"]
        local = stamp(row.get("ingest_ts"))
        if token not in keys or not now - 5000 <= local <= now:
            continue
        quote = stamp(row.get("received_ts"))
        provider[token] = max(quote, provider.get(token, 0))
        if local < receipts.get(token, 0):
            continue
        # If the latest row is invalid, an earlier book is not a substitute.
        latest.pop(token, None)
        if local == receipts.get(token):
            continue
        receipts[token] = local
        if (
            row.get("source") == "upstox_ws_v3"
            and row.get("initial_snapshot") is False
            and not row.get("inferred_clock")
            and now - 5000 <= stamp(row.get("ts")) <= quote <= local
        ):
            latest[token] = row
    # An out-of-order last arrival cannot replace a newer market observation.
    return {k: r for k, r in latest.items() if stamp(r["received_ts"]) == provider[k]}


def _vix(row):
    value = row.get("last_price") if row else None
    require(isinstance(value, (float, int)) and not isinstance(value, bool) and 0 < value < 1000, "STALE_VIX")
    # Fractional basis points must never round down across the VIX ceiling.
    return int((Decimal(str(value)) * 100).to_integral_value(rounding=ROUND_CEILING))


def _quantity(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 10**12:
        if int(value) == value:
            return int(value)
    return None


def _books(terms, ticks):
    books = {}
    for term in terms:
        key = term["contract_key"]
        tick = ticks.get(term["instrument_key"])
        if (
            not tick
            or tick.get("incomplete_depth")
            or tick.get("contract_key", key) != key
            or tick.get("expiry_date", term["expiry"]) != term["expiry"]
        ):
            continue
        # Neither the quote clock nor the local receipt proves an OI update.
        # A separate, timed OI pair can supplement this after the book is pinned.
        books[key] = dict(
            contract_key=key,
            quote_ms=stamp(tick["received_ts"]),
            received_ms=stamp(tick["ingest_ts"]),
            bid_paise=paise(tick.get("best_bid_price")),
            ask_paise=paise(tick.get("best_ask_price")),
            bid_qty=_quantity(tick.get("best_bid_quantity")),
            ask_qty=_quantity(tick.get("best_ask_quantity")),
            oi=_quantity(tick.get("open_interest")),
            oi_ms=stamp(tick.get("oi_ms")) or None,
        )
    return books


async def _supplement_oi(cut, frame, pair):
    """S4 only. Never refresh a quote, mix providers across a pair or change S3."""
    _, supplied = await field_clocks.read(cut, cut.end)
    keys = {t["contract_key"] for t in pair.values()}
    books = frame["books"]
    if not supplied or len(keys) != 2 or not keys <= books.keys():
        return frame
    native = {
        key
        for key in keys
        if books[key]["oi"]
        and cut.now - 4 * MINUTE <= stamp(books[key]["oi_ms"]) <= books[key]["received_ms"]
    }
    conflicts = {key for key in native & supplied.keys() if books[key]["oi"] != supplied[key]["value"]}
    if conflicts:
        # Keep observing the premium history. The existing UNVERIFIED_OI gate
        # blocks this cut and the journal records the conflicting evidence.
        changed = {
            k: dict(books[k], oi_ms=None, native_oi_ms=books[k]["oi_ms"], conflicting_oi=supplied[k])
            for k in conflicts
        }
    elif native == keys or not keys <= supplied.keys():
        return frame
    else:
        changed = {
            k: dict(
                books[k],
                oi=supplied[k]["value"],
                oi_ms=supplied[k]["updated_ms"],
                oi_source=supplied[k]["source"],
                oi_received_ms=supplied[k]["received_ms"],
            )
            for k in keys
        }
    return dict(frame, books={**books, **changed})


async def _opening(cut):
    s, end = cut.s, cut.s.at(FILTER)
    rows = await cut.spot_bars()
    require(len(rows) == START - OPEN, "INCOMPLETE_OPENING")
    label = None
    if recovery_inputs.eligible(cut) and any("history_request_ms" in row for row in rows):
        # History must already be known before the 13:55 filter. Its closing
        # minute, VIX and the 14:00 quotes still need actual timely receipts.
        label = recovery_inputs.summary(s, cut.master_ms, {s.index_key: rows}, end)
    for i, row in enumerate(rows, 1):
        when = s.at(OPEN + i)
        require(
            row["key"] == s.index_key
            and row["end_ms"] == when
            and row["final"] is True
            and when <= stamp(row["received_ms"])
            and (label and "history_request_ms" in row or stamp(row["received_ms"]) <= when + GRACE_MS),
            "INCOMPLETE_OPENING",
        )
    morning = rows[: FILTER - OPEN]
    tick = (await _ticks(cut, {VIX}, end)).get(VIX)
    return dict(
        start_ms=s.at(OPEN),
        end_ms=end,
        minutes=len(morning),
        complete=True,
        received_ms=morning[-1]["received_ms"],
        open_paise=morning[0]["open"],
        high_paise=max(r["high"] for r in morning),
        low_paise=min(r["low"] for r in morning),
        close_paise=morning[-1]["close"],
        pre_end_ms=cut.end,
        pre_close_paise=rows[-1]["close"],
        pre_received_ms=rows[-1]["received_ms"],
        vix_bps=_vix(tick),
        vix_ms=tick["ts"],
        **({"recovery": label} if label else {}),
    )


async def _frame(cut, pinned):
    s = cut.s
    require(
        2 <= len(cut.terms) <= MAX_TERMS and s.at(0) <= stamp(cut.master_ms) <= cut.end,
        "INCOMPLETE_EXPIRY_MASTER",
    )
    require(all(_quantity(t.get("tick_paise")) for t in cut.terms), "UNKNOWN_TICK_SIZE")
    tokens = {t["instrument_key"] for t in cut.terms}
    require(len(tokens) == len(cut.terms), "AMBIGUOUS_DATED_TERM")
    ticks = await _ticks(cut, tokens | {s.index_key, VIX}, cut.now)
    spot, vix = ticks.get(s.index_key), ticks.get(VIX)
    require(spot and paise(spot.get("last_price")), "STALE_SPOT")
    frame = dict(
        symbol=s.symbol,
        session=s.day,
        expiry=cut.expiry,
        variant="close",
        end_ms=cut.end,
        received_ms=cut.now,
        spot_ms=spot["ts"],
        spot_paise=paise(spot["last_price"]),
        vix_bps=_vix(vix),
        vix_ms=vix["ts"],
        terms=cut.terms,
        master_ms=cut.master_ms,
        universe_complete=True,
        books=_books(cut.terms, ticks),
        bars={},
        expiry_ms=s.at(session_spec(s.day, OPTIONS, index_expiry=cut.expiry).close_min),
    )
    if cut.minute == START:
        frame["opening"] = await _opening(cut)
    else:
        by_key = await cut.option_bars(sorted(pinned), start=cut.minute - 1)
        for key, rows in by_key.items():
            if key not in pinned or len(rows) != 1 or rows[0]["key"] != key:
                continue
            bar = rows[0]
            frame["bars"][key] = dict(
                contract_key=key,
                start_ms=bar["end_ms"] - MINUTE,
                end_ms=bar["end_ms"],
                received_ms=bar["received_ms"],
                final=bar["final"],
                volume=bar["volume"],
                **{f"{k}_paise": bar[k] for k in ("open", "high", "low", "close")},
            )
    return frame


async def frames(cut, states):
    """Both reducers share one immutable market view and maintain independent pins."""
    results, active, pinned = {}, [], set()
    for name, stop in STOP.items():
        prior = states.get(name, {})
        if not START <= cut.minute < stop:
            results[name] = "WINDOW_BLOCKED"
        elif cut.expiry != cut.s.day or not cut.s.regular:
            results[name] = "NOT_EXPIRY_DAY"
        elif cut.minute != START and (not prior.get("pair") or prior.get("minute") != cut.minute - 1):
            results[name] = "EXPIRY_SEQUENCE_GAP"
        else:
            active.append(name)
            pinned.update(t["contract_key"] for t in prior.get("pair", {}).values())
    if active:
        try:
            frame = await _frame(cut, pinned)
        except MissingEvidence as exc:
            frame = str(exc)
        except (PyMongoError, TimeoutError, OSError):
            frame = "EXPIRY_READ_UNAVAILABLE"
        except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError, IndexError):
            frame = "INVALID_EXPIRY_EVIDENCE"
        results.update(dict.fromkeys(active, frame))
        if "S4" in active and isinstance(frame, dict) and getattr(cut, "local", None) is not None:
            label = (frame.get("opening") or states.get("S4", {}).get("opening") or {}).get("recovery")
            if label:
                frame = dict(frame, recovery=label)
                results["S4"] = frame
            policy = cut.local["expiry"].get("summary", {}).get("timing_policy")
            if policy:
                # The shared S3/strict frame is immutable. Only this local copy may use the allowance.
                frame = dict(frame, timing_policy=policy)
                results["S4"] = frame
        if "S4" in active and cut.minute > START and isinstance(frame, dict):
            pair = states["S4"]["pair"]
            if getattr(cut, "local", None) is not None:
                rows = cut.local["expiry"].get("oi", {})
                results["S4"] = dict(frame, local_oi={
                    t["contract_key"]: rows.get(t["contract_key"]) for t in pair.values()
                })
            else:
                results["S4"] = await _supplement_oi(cut, frame, pair)
    return results
