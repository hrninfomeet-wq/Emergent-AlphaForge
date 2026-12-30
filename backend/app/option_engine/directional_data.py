"""Read-only S1/S2/S6 inputs from one sealed five-minute market boundary."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from pymongo.errors import PyMongoError

from app.candle_versions import asof_candle
from app.chain_snapshot import CHAIN_SOURCE
from app.nse_calendar import trading_days_in_range
from app.session_spec import OPTIONS, session_spec

from . import field_clocks, preopen_study as study, recovery_inputs, s2_reserve, snapshot_rank
from .config import GRACE_MS, MINUTE, OPEN, SIDES, Session, preopen_study
from .evidence import opening_context, option_bar
from .strategies.directional import SCHEMA, listed_wings, strike_grid
from .terms import MissingEvidence, paise, require, stamp

NAMES = ("S1", "S2", "S6")
BAD_INPUT = (KeyError, TypeError, ValueError, ArithmeticError, AttributeError, IndexError)
READ_ERROR = (PyMongoError, TimeoutError, OSError)


def _integer(value):
    """Warehouse volumes and whole strikes may arrive as floats."""
    if isinstance(value, (float, int)) and not isinstance(value, bool) and 0 < value < 10**12:
        return int(value) if int(value) == value else 0
    return 0


def front_future(s, future):
    future = future or {}
    token = future.get("instrument_key", "")
    require(
        future.get("symbol") == s.symbol
        and future.get("front") is True
        and token.startswith(s.study.segment + "|")
        and token.isascii()
        and token.split("|", 1)[1].isdigit()
        and future.get("expiry", "") >= s.day
        and future.get("contract_key") == token + "|" + future["expiry"],
        "MISSING_FRONT_FUTURE",
    )
    return future


def _support(cut):
    s, ctx = cut.s, cut.context
    require(
        isinstance(ctx, dict)
        and (ctx.get("symbol"), ctx.get("session"), ctx.get("expiry")) == (s.symbol, s.day, cut.expiry)
        and 0 < stamp(ctx.get("known_ms")) <= s.at(OPEN),
        "MISSING_PREOPEN_CONTEXT",
    )
    future = front_future(s, ctx.get("future"))
    basket = ctx.get("basket")
    if isinstance(basket, dict):
        keys = basket.get("keys")
        if (basket.get("variant") in study.CASH_VARIANTS and getattr(cut, "local", None) is not None
                and preopen_study() and basket.get("symbol") == s.symbol and basket.get("session") == s.day
                and 0 < stamp(basket.get("known_ms")) <= stamp(ctx["known_ms"])):
            study.fixed_keys(s, basket)
            return future, basket
        if (
            basket.get("symbol") == s.symbol
            and basket.get("session") == s.day
            and basket.get("adjusted") is True
            and basket.get("version")
            and 0 < stamp(basket.get("known_ms")) <= stamp(ctx["known_ms"])
            and isinstance(keys, list)
            and len(keys) == 5
            and all(isinstance(k, str) and k.startswith(s.study.segment[:3] + "_EQ|") for k in keys)
            and len(set(keys)) == 5
        ):
            return future, basket
    return future, None


def _minute(key, end, row, received):
    return dict(
        key=key,
        end_ms=end,
        received_ms=received,
        final=True,
        volume=_integer(row.get("volume")),
        **{field: paise(row.get(field)) for field in ("open", "high", "low", "close")},
    )


async def _support_bars(cut, keys):
    """One indexed read for the dated front future and optional cash constituents."""
    from .market_inputs import MinuteSeries

    series = await MinuteSeries.read(cut, keys)
    keys = series.missing
    if not keys:
        return series.complete()
    start = cut.s.at(OPEN)
    query = {"instrument": {"$in": keys}, "ts": {"$gte": start, "$lt": cut.end}}
    limit = len(keys) * (cut.minute - OPEN)
    docs = await cut.db.candles_1m.find(query).sort("ts", 1).to_list(length=limit + 1)
    require(len(docs) <= limit, "AMBIGUOUS_SUPPORT_BARS")
    for doc in docs:
        key = doc["instrument"]
        ts = stamp(doc.get("ts"))
        if not series.uncovered(key, ts):
            continue
        end = ts + MINUTE
        deadline = min(end + GRACE_MS, cut.now)
        bar = asof_candle(doc, deadline)
        # A later revision's volume metadata cannot describe a prior version.
        mode = cut.context.get("volume_mode")
        if 0 < stamp(doc.get("available_ms")) <= deadline:
            mode = doc.get("volume_mode", mode)
        if (
            not bar
            or bar.get("instrument") != key
            or stamp(bar.get("ts")) != end - MINUTE
            or stamp(bar.get("available_ms")) < end
            or stamp(doc.get("bar_end_ts", end)) != end
            or stamp(bar.get("bar_end_ms", end)) != end
            or mode != "minute_delta"
        ):
            continue
        candidate = _minute(key, end, bar, stamp(bar["available_ms"]))
        if (candidate["volume"] and 0 < candidate["low"] <= min(candidate["open"], candidate["close"])
                <= max(candidate["open"], candidate["close"]) <= candidate["high"]):
            series.add(candidate)
    observed = series.complete()
    observed.update(await recovery_inputs.warm(cut, [k for k in keys if k not in observed]))
    return observed


def _dated_legs(cut, doc, end, terms):
    """An HTTP request/receipt timestamp cannot date an OI or delta update."""
    received = stamp(doc.get("received_at_ms"))
    captured = stamp(doc.get("captured_at_ms"))
    require(
        doc.get("instrument") == cut.s.symbol
        and doc.get("underlying_key") == cut.s.index_key
        and doc.get("source") == CHAIN_SOURCE
        and doc.get("session_date") == cut.s.day
        and doc.get("expiry_date") == doc.get("requested_expiry_date") == cut.expiry
        and end - 4 * MINUTE <= captured <= received <= min(end + GRACE_MS, cut.now)
        and received - captured <= GRACE_MS
        and 0 < doc.get("strike_count") == len(doc["strikes"]) <= len(terms),
        "INVALID_DIRECTIONAL_CHAIN",
    )
    by_token = {t["instrument_key"]: t for t in terms}
    seen, deltas, oi = set(), {}, {}
    for pair in doc["strikes"]:
        for side in SIDES:
            leg = pair.get(side.lower())
            if not leg:
                continue
            term = by_token.get(leg["instrument_key"])
            require(
                term
                and term["strike"] == pair["strike"]
                and term["side"] == side
                and term["contract_key"] not in seen,
                "CHAIN_IDENTITY_MISMATCH",
            )
            key = term["contract_key"]
            seen.add(key)
            updated = stamp(leg.get("oi_updated_ms"))
            value = _integer(leg.get("oi"))
            if value and end - 4 * MINUTE <= updated <= min(end, received):
                oi[key] = dict(contract_key=key, updated_ms=updated, received_ms=received, value=value)
            updated = stamp(leg.get("delta_ms"))
            raw = leg.get("delta")
            if (
                isinstance(raw, (int, float))
                and not isinstance(raw, bool)
                and -1 <= raw <= 1
                and end - MINUTE <= updated <= min(end, received)
            ):
                bps = Decimal(str(raw)) * 10_000
                if bps == int(bps):
                    deltas[key] = dict(delta_ms=updated, delta_received_ms=received, delta_bps=int(bps))
    return deltas, oi


def _check_fields(native, supplied, field, reason):
    # Never assign another provider's clock to a native value. Disagreeing
    # timed values block their own family even when either alone is usable.
    require(all(native[k][field] == supplied[k][field] for k in native.keys() & supplied.keys()), reason)


async def _paired_oi(cut, terms, current, supplied):
    require(current or supplied, "MISSING_TIMED_OI")
    _check_fields(current, supplied, "value", "CONFLICTING_TIMED_OI")
    end = cut.end - 15 * MINUTE
    query = dict(
        instrument=cut.s.symbol,
        underlying_key=cut.s.index_key,
        session_date=cut.s.day,
        expiry_date=cut.expiry,
        requested_expiry_date=cut.expiry,
        source=CHAIN_SOURCE,
        captured_at_ms={"$gte": end - 4 * MINUTE, "$lte": end + GRACE_MS},
        received_at_ms={"$lte": end + GRACE_MS},
    )
    doc = await cut.db.chain_snapshots.find_one(query, sort=[("received_at_ms", -1), ("_id", -1)])
    prior = _dated_legs(cut, doc, end, terms)[1] if doc else {}
    _, earlier = await field_clocks.read(cut, end)
    _check_fields(prior, earlier, "value", "CONFLICTING_TIMED_OI")
    # Current OI, its ranking and the 15-minute comparison stay on one
    # provider. An absent leg still fails the evaluator's full ranking gate.
    covers_both = current.keys() <= supplied.keys() and prior.keys() <= earlier.keys()
    richer = len(supplied) > len(current) or len(earlier) > len(prior)
    if supplied and earlier and (not current or not prior or (covers_both and richer)):
        return dict(current=supplied, prior=earlier)
    require(doc or earlier, "MISSING_PRIOR_OI")
    require(prior, "MISSING_TIMED_PRIOR_OI")
    require(current, "OI_SOURCE_MISMATCH")
    return dict(current=current, prior=prior)


async def _history(cut, terms):
    """Keep a fixed, bounded history manifest even when intraday ATM moves."""
    from .market_inputs import prefixes

    cycle = cut.context.get("cycle") or {}
    require(
        cycle.get("expiry") == cut.expiry
        and 0 < stamp(cycle.get("known_ms")) <= stamp(cut.context["known_ms"]),
        "ANCHOR_INCOMPLETE",
    )
    prior = date.fromisoformat(cycle["previous_expiry"])
    require(0 < (date.fromisoformat(cut.s.day) - prior).days <= 14, "ANCHOR_INCOMPLETE")
    days = trading_days_in_range((prior + timedelta(days=1)).isoformat(), cut.s.day)
    require(
        days and days[0] == cycle.get("anchor") and days[-1] == cut.s.day and len(days) <= 9,
        "ANCHOR_INCOMPLETE",
    )
    history = {}
    result = dict(
        expiry=cut.expiry,
        previous_expiry=prior.isoformat(),
        known_ms=stamp(cycle["known_ms"]),
        anchor=days[0],
        history=history,
    )
    if cycle.get("schema"):
        result["provenance"] = {k: cycle.get(k) for k in
                                ("schema", "source", "version", "published_ms", "received_ms", "keys")}
    local_cycle = (cycle.get("variant") == study.CYCLE and getattr(cut, "local", None) is not None
                   and preopen_study())
    require(cycle.get("variant") != study.CYCLE or cycle.get("version") != study.DAILY_CYCLE_VERSION
            or local_cycle, "MISSING_STRICT_CYCLE")
    if len(days) == 1 and not local_cycle:
        return result
    keys = cycle.get("keys")
    lookup = {t["contract_key"]: t for t in terms}
    require(
        isinstance(keys, list)
        and 0 < len(keys) <= 10
        and len(set(keys)) == len(keys)
        and all(key in lookup for key in keys),
        "MISSING_CYCLE_KEYS",
    )
    if local_cycle:
        frozen = cycle.get("frozen")
        expected = set(keys)
        if cycle.get("source") == "daily-cycle" and cycle.get("version") == study.DAILY_CYCLE_VERSION:
            omitted = set(cycle.get("acquisition", {}).get("missing_histories", {}))
            require(omitted < expected, "ANCHOR_INCOMPLETE")
            expected -= omitted
        require(isinstance(frozen, dict) and sorted(frozen) == days[:-1]
                and all(set(series) == expected for series in frozen.values()), "ANCHOR_INCOMPLETE")
        core = dict(result, history=frozen, variant=study.CYCLE, preopen_sha256=cycle["preopen_sha256"])
        try:
            return await s2_reserve.extend(cut, cycle, core)
        except BAD_INPUT + READ_ERROR:
            # An optional reserve cannot invalidate the independently checked original.
            # Calls outside that original still fail the exact-key check in _reclaim.
            return dict(core, reserve_unavailable=True)
    for day in days[:-1]:
        s = Session(cut.s.symbol, day)
        spec = session_spec(day, OPTIONS, index_expiry=cut.expiry)
        require(
            spec.open_min == OPEN
            and spec.expected_candles == spec.close_min - OPEN
            and spec.expected_candles % 5 == 0,
            "ANCHOR_INCOMPLETE",
        )
        close = spec.close_min
        observed = await prefixes(cut, keys, previous=s, close=close)
        if len(observed) == len(keys):
            history[day] = observed
            continue
        query = {"contract_key": {"$in": keys}, "ts": {"$gte": s.at(OPEN), "$lt": s.at(close)}}
        limit = len(keys) * (close - OPEN)
        rows = await cut.db.options_1m.find(query).sort("ts", 1).to_list(length=limit + 1)
        require(len(rows) == limit, "ANCHOR_INCOMPLETE")
        history[day] = {key: [] for key in keys}
        for row in rows:
            key = row["contract_key"]
            dst = history[day][key]
            start = s.at(OPEN + len(dst))
            receipt = option_bar(s, lookup[key], row, start, start + MINUTE + GRACE_MS)
            dst.append(_minute(key, start + MINUTE, row, receipt["received_ms"]))
    return result


async def _frames(cut, states):
    s = cut.s
    if recovery_inputs.eligible(cut) and s.at(OPEN) < stamp(cut.master_ms) < cut.end:
        # A late dated catalogue can support a future S1 cut. It cannot create
        # a pre-open basket or fix the earlier cycle history for S2 or S6.
        future, basket = front_future(s, cut.context.get("future")), None
    else:
        require(0 < stamp(cut.master_ms) <= s.at(OPEN), "UNPROVEN_MASTER")
        future, basket = _support(cut)
    terms = [dict(t, strike=_integer(t["strike"])) for t in cut.terms]
    require(terms and all(t["strike"] and _integer(t["tick_paise"]) for t in terms), "MISSING_DATED_TERMS")
    strikes = sorted({t["strike"] for t in terms})
    step, lower, upper = strike_grid(strikes)
    wings = listed_wings(terms)
    require(wings == getattr(cut, "listed_wings", []), "INCOMPLETE_LADDER")
    fid = future["contract_key"]
    members = basket["keys"] if basket else []
    support = await _support_bars(cut, [fid, *members])
    require(fid in support, "MISSING_FUTURES_PREFIX")
    spot = await cut.spot_bars()
    require(100 * lower <= spot[-1]["close"] <= 100 * upper, "OUTSIDE_LADDER")
    atm = min(strikes, key=lambda k: (abs(100 * k - spot[-1]["close"]), k))
    # S1 repins beyond two strike intervals. S6 can hold an earlier arm.
    armed = ((states.get("S6") or {}).get("arm") or {}).get("strike")
    needed = [t["contract_key"] for t in terms if abs(t["strike"] - atm) <= 2 * step or t["strike"] == armed]
    bars = await cut.option_bars(needed)
    common = dict(
        schema=SCHEMA,
        symbol=s.symbol,
        session=s.day,
        expiry=cut.expiry,
        future=future,
        end_ms=cut.end,
        received_ms=cut.now,
        master_ms=cut.master_ms,
        chain_complete=True,
        terms=terms,
        strike_step=step,
        listed_grid_v1=[step, lower, upper],
        volume_mode="minute_delta",
        bars={**bars, s.index_key: spot, fid: support[fid]},
    )
    if wings:
        common["listed_wings_v1"] = wings
    result = {"S6": "MISSING_DATED_BASKET"}
    if basket:
        result["S6"] = (
            dict(common, basket=basket, bars={**common["bars"], **support})
            if all(k in support for k in members)
            else "MISSING_MEMBER_PREFIX"
        )
    local = getattr(cut, "local", None)
    if local is not None:
        # Only ATM and one listed ITM leg are eligible. Preserve the exact decimal delta.
        sample = local["current"]
        deltas = {k: dict(local_delta=row) for k, row in sample.get("delta", {}).items() if k in needed}
        result["S1"] = "MISSING_LOCAL_DELTA"
    else:
        additional, supplied = await field_clocks.read(cut, cut.end)
        try:
            deltas, current = _dated_legs(cut, await cut.chain(), cut.end, terms)
        except BAD_INPUT + READ_ERROR as exc:
            reason = str(exc) if isinstance(exc, MissingEvidence) else "INVALID_DIRECTIONAL_CHAIN"
            if reason != "NO_DATED_CHAIN" or not (additional or supplied):
                return dict(result, S1=reason, S2=reason)
            deltas, current = {}, {}
        result["S1"] = "MISSING_TIMED_DELTA"
        try:
            _check_fields(deltas, additional, "delta_bps", "CONFLICTING_TIMED_DELTA")
            deltas = {**additional, **deltas}
        except MissingEvidence as exc:
            result["S1"], deltas = str(exc), {}
    if deltas:
        try:
            prior_close = paise((await opening_context(cut.db, s))["prior_close"])
        except BAD_INPUT + READ_ERROR:
            prior_close = None
        enriched = [dict(t, **deltas.get(t["contract_key"], {})) for t in terms]
        result["S1"] = (
            dict(common, terms=enriched, prior_close=prior_close)
            if prior_close or cut.minute >= 615
            else "OPEN_OR_PRIOR_CLOSE_MISSING"
        )
    try:
        if local is not None:
            require(cut.master_ms <= s.at(OPEN), "MISSING_PREOPEN_CONTEXT")
            oi = dict(current=sample.get("oi"), prior=local["prior"].get("oi"))
            require(oi["current"], "MISSING_LOCAL_OI")
            require(oi["prior"], "MISSING_PRIOR_LOCAL_OI")
        else:
            oi = await _paired_oi(cut, terms, current, supplied)
        cycle = await _history(cut, terms)
        if cycle.get("variant") == study.CYCLE:
            oi["ranking"] = await snapshot_rank.read(cut, terms)
        result["S2"] = dict(common, cycle=cycle, oi=oi)
    except BAD_INPUT + READ_ERROR as exc:
        result["S2"] = str(exc) if isinstance(exc, MissingEvidence) else "INVALID_CYCLE_OR_OI"
    if recovery_inputs.eligible(cut):
        for frame in result.values():
            if isinstance(frame, dict):
                label = recovery_inputs.summary(s, cut.master_ms, frame["bars"], cut.end)
                if label:
                    frame["recovery"] = label
    return result


async def frames(cut, states):
    """Return strategy frames or explicit gates. Never subscribe, fetch from a broker, or fill a gap."""
    try:
        return await _frames(cut, states)
    except MissingEvidence as exc:
        return dict.fromkeys(NAMES, str(exc))
    except READ_ERROR:
        return dict.fromkeys(NAMES, "DIRECTIONAL_READ_UNAVAILABLE")
    except BAD_INPUT:
        return dict.fromkeys(NAMES, "INVALID_DIRECTIONAL_EVIDENCE")
