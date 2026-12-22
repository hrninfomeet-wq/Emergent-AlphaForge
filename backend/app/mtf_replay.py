"""Read-only, bar-causal comparison for the two MTF research triggers."""

import asyncio
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from app.instruments import contract_identity_key
from app.option_costs import cost_config_for_exchange
from app.option_flow import IST
from app.session_spec import SESSION_OPEN_MIN, session_spec
from app.shadow_journal import DAY_LOSS, ENTRY_CUTOFF, MINUTE, OPEN_RISK, SQUARE, charges, finite, make_plan, tick_price
from app.shadow_market import _select

MAX_DAYS = 31
HALF_SPREAD = 0.004
ASSUMED_TICK = 0.05
OHLC = ("open", "high", "low", "close")
OBSERVED_FIELDS = (
    "id", "signal_ms", "trigger_timeframe", "session", "side", "status",
    "contract", "fill_price", "filled_ms", "exit_price", "exit_ms", "exit_reason",
    "net_rupees", "blocker", "decision_ms", "entry_limit", "stop", "target",
)


def _start(day):
    return int(datetime.combine(day, time(), IST).timestamp() * 1000)


def _bar(row):
    return row is not None and all(finite(row.get(k)) and row[k] > 0 for k in OHLC) and (
        row["low"] <= min(row["open"], row["close"]) <= max(row["open"], row["close"]) <= row["high"]
    )


def _traded(row):
    return _bar(row) and finite(row.get("volume")) and row["volume"] > 0


def _invalid(candidate, spot):
    return spot <= candidate["invalid_spot"] if candidate["side"] == "CE" else spot >= candidate["invalid_spot"]


def _book(raw_price, tick, *, buy):
    return tick_price(raw_price * (1 + HALF_SPREAD if buy else 1 - HALF_SPREAD), tick, up=buy)


def _walk(symbol, day, midnight, candidate, selection, options, spot, day_net):
    decision = candidate["signal_ms"]
    strike, expiry, qty = selection["strike"], selection["expiry"], selection["lot_size"]
    tick = selection["tick_size"]
    identity = selection["contract_key"]
    result = {
        "session_date": day, "decision_ts_ms": decision, "arm_ms": candidate.get("arm_ms"),
        "side": candidate["side"],
        "entry_spot": candidate["entry_spot"], "invalid_spot": candidate["invalid_spot"],
        "target_spot": candidate["target_spot"], "contract_key": identity,
        "instrument_key": selection["instrument_key"], "strike": strike, "expiry": expiry,
        "lot_size": qty, "expiry_rollover": selection["expiry_rollover"],
        "contract_first_seen_ms": selection.get("known_ms"),
        "tick_size": tick, "tick_size_assumed": selection.get("tick_size_assumed", True),
    }
    previous = options.get(decision - MINUTE)
    if not _traded(previous):
        return dict(result, status="unavailable", reason="prior_option_minute_unavailable")
    if (previous.get("bar_end_ts") or decision) > decision:
        return dict(result, status="unavailable", reason="prior_option_minute_not_closed")
    quote = {
        **selection, "ask": _book(previous["close"], tick, buy=True),
        "bid": _book(previous["close"], tick, buy=False), "previous_low": previous["low"],
        "quote_ms": decision, "received_ms": decision, "bid_qty": qty, "ask_qty": qty,
    }
    plan, blocker = make_plan(candidate, quote, decision, day, symbol)
    if blocker:
        return dict(result, status="no_fill", reason=blocker)
    result.update(entry_limit=plan["entry_limit"], stop=plan["stop"], risk_inr=plan["risk_rupees"])
    if day_net - plan["risk_rupees"] < -DAY_LOSS:
        return dict(result, status="no_fill", reason="daily_risk_limit")
    if decision + MINUTE > midnight + ENTRY_CUTOFF * MINUTE:
        return dict(result, status="no_fill", reason="entry_cutoff")
    entry_bar = options.get(decision)
    spot_bar = spot.get(decision)
    if not _traded(entry_bar) or not _bar(spot_bar):
        return dict(result, status="unavailable", reason="next_tradable_minute_unavailable")
    raw_entry = entry_bar["open"]
    entry = _book(raw_entry, tick, buy=True)
    stop = plan["stop"]
    if _book(raw_entry, tick, buy=False) <= stop:
        return dict(result, status="no_fill", reason="invalidation_at_entry")
    if entry > plan["entry_limit"]:
        return dict(result, status="no_fill", reason="entry_open_above_limit")
    target = tick_price(entry + 1.5 * (entry - stop), tick)
    result.update(entry_ts_ms=decision, entry_premium=entry, raw_entry_premium=raw_entry, target=target)
    square = midnight + SQUARE * MINUTE
    pending_invalidation = False
    for stamp in range(decision, square + MINUTE, MINUTE):
        row = options.get(stamp)
        index = spot.get(stamp)
        if not _traded(row) or (stamp < square and not _bar(index)):
            return dict(result, status="unresolved", reason="missing_minute_after_entry", unresolved_ts_ms=stamp)
        opening_bid = _book(row["open"], tick, buy=False)
        at_open = True
        if stamp == square or pending_invalidation:
            raw_exit, fill = row["open"], opening_bid
            reason = "time_exit" if stamp == square else "index_invalidation"
        elif opening_bid <= stop:
            raw_exit, fill, reason = row["open"], opening_bid, "premium_stop"
        elif opening_bid >= target:
            raw_exit, fill, reason = row["open"], opening_bid, "premium_target"
        elif _book(row["low"], tick, buy=False) <= stop:
            raw_exit, fill, reason = stop / (1 - HALF_SPREAD), stop, "premium_stop"
            at_open = False
        elif _book(row["high"], tick, buy=False) >= target:
            raw_exit, fill, reason = target / (1 - HALF_SPREAD), target, "premium_target"
            at_open = False
        else:
            pending_invalidation = _invalid(candidate, index["close"])
            continue
        # Inside-bar exits are labelled at the close boundary. The fill minute
        # is a candle bucket and its precise tick time is unknown.
        exit_time = stamp if at_open else stamp + MINUTE
        fees = charges(symbol, entry, fill, qty, exit_time)
        return dict(
            result, status="closed", reason=reason, exit_ts_ms=exit_time, exit_minute_ms=stamp,
            exit_premium=fill, raw_exit_premium=round(raw_exit, 6),
            charges_inr=fees, spread_inr=round((entry - raw_entry + raw_exit - fill) * qty, 2),
            net_pnl_inr=round((fill - entry) * qty - fees, 2),
        )
    raise AssertionError("square-off minute was not processed")


def _metrics(trades):
    closed = sorted(
        (t for t in trades if t["status"] == "closed"),
        key=lambda t: (t["exit_ts_ms"], t["decision_ts_ms"]),
    )
    net = peak = drawdown = 0.0
    for trade in closed:
        net += trade["net_pnl_inr"]
        peak = max(peak, net)
        drawdown = max(drawdown, peak - net)
    def count(status):
        return sum(t["status"] == status for t in trades)
    return {
        "signals": len(trades), "fills": len(closed) + count("unresolved"),
        "closed": len(closed), "no_fills": count("no_fill"),
        "unavailable": count("unavailable"), "unresolved": count("unresolved"),
        "wins": sum(t["net_pnl_inr"] > 0 for t in closed),
        "net_pnl_inr": round(net, 2) if closed else None,
        "charges_inr": round(sum(t["charges_inr"] for t in closed), 2) if closed else None,
        "spread_inr": round(sum(t["spread_inr"] for t in closed), 2) if closed else None,
        "max_drawdown_inr": round(drawdown, 2) if closed else None,
    }


def _groups(trades, name):
    grouped = defaultdict(list)
    for trade in trades:
        grouped[trade.get(name)].append(trade)
    return {str(key): _metrics(group) for key, group in grouped.items()}


def _known_ms(term):
    stamp = term.get("first_seen_at")
    if not isinstance(stamp, datetime):
        return None
    return int((stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).timestamp() * 1000)


async def replay(db, symbol, start, end):
    from app.mtf_resumption import SETUPS, SETUP_VERSION, evaluate_resumptions, study_expiry, target_expiry

    if not 0 <= (end - start).days < MAX_DAYS:
        raise ValueError("The replay date range exceeds its bound.")
    warmup = date.fromordinal(max(1, start.toordinal() - 30))
    upper = _start(end + timedelta(days=1))
    span = {"$gte": _start(warmup), "$lt": upper}
    projection = {k: 1 for k in ("ts", *OHLC, "bar_history", "bar_status", "repair_pending_ms", "available_ms")}
    raw = await db.candles_1m.find(
        {"instrument": symbol, "ts": span, "repair_pending_ms": None}, {"_id": 0, **projection},
    ).sort("ts", 1).max_time_ms(5000).to_list(length=24_000)
    sessions = defaultdict(dict)
    versions = defaultdict(lambda: defaultdict(int))
    for row in raw:
        stamp = row["ts"]
        local = datetime.fromtimestamp(stamp / 1000, IST)
        day = local.date()
        spec = session_spec(day)
        minute = local.hour * 60 + local.minute
        if spec.expected_candles and spec.open_min <= minute < min(spec.cas_start_min or spec.close_min, spec.close_min):
            original = next((v for v in (row.get("bar_history") or ()) if v.get("bar_status") == "final" and _bar(v)), row)
            if _bar(original) and original.get("bar_status") in (None, "final"):
                sessions[day][stamp] = {k: original[k] for k in OHLC} | {"ts": stamp}
                source = "prior_final" if original is not row else "latest_final" if row.get("bar_status") else "legacy"
                versions[day][source] += 1
                if finite(original.get("available_ms")) and original["available_ms"] <= stamp + MINUTE:
                    versions[day]["available_at_close"] += 1

    observed = await db.chart_option_plans.find(
        {"symbol": symbol, "session": {"$gte": str(start), "$lte": str(end)}, "setup": {"$in": list(SETUPS)}},
        {"_id": 0, **dict.fromkeys(OBSERVED_FIELDS, 1)},
    ).sort([("session", 1), ("signal_ms", 1), ("id", 1)]).max_time_ms(5000).to_list(length=2001)
    if len(observed) > 2000:
        raise ValueError("The observed journal cohort exceeded the replay bound.")

    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    frozen_inputs = await db.chart_option_resumption_inputs.find(
        {"_id": {"$in": [f"{SETUP_VERSION}:{symbol}:{day}" for day in days]}},
        {"_id": 0, "session": 1, "rows": 1, "history": 1, "through_ms": 1},
    ).max_time_ms(5000).to_list(length=len(days))
    frozen_by_day = {doc["session"]: doc for doc in frozen_inputs}
    studies = []
    coverage = {"sessions": 0, "evaluated_sessions": 0, "expected_sessions": 0, "spot_bars": 0,
                "missing_spot_sessions": [], "missing_spot_bars": 0, "partial_spot_sessions": [],
                "special_sessions_excluded": [],
                "unavailable_sessions": {}, "frozen_prefix_through_ms": {}, "spot_bar_versions": dict.fromkeys(
                    ("prior_final", "latest_final", "legacy", "available_at_close"), 0)}
    for day in days:
        spec = session_spec(day)
        if not spec.expected_candles:
            continue
        if spec.open_min != SESSION_OPEN_MIN:
            coverage["special_sessions_excluded"].append(str(day))
            continue
        coverage["expected_sessions"] += 1
        spot = dict(sessions.get(day, {}))
        prior = [list(bars.values()) for key, bars in sorted(sessions.items()) if key < day]
        frozen = frozen_by_day.get(str(day))
        if frozen and frozen.get("rows"):
            # Rebuild the worker's tape even after later corrections or a warehouse reimport.
            spot.update((r["ts"], r) for r in frozen["rows"])
            prior = frozen["history"]
            coverage["frozen_prefix_through_ms"][str(day)] = frozen["through_ms"] + MINUTE
        expected = (spec.cas_start_min or spec.close_min) - spec.open_min
        coverage["spot_bars"] += len(spot or {})
        for source, count in versions[day].items():
            coverage["spot_bar_versions"][source] += count
        coverage["missing_spot_bars"] += expected - len(spot or {})
        if not spot:
            coverage["missing_spot_sessions"].append(str(day))
            continue
        coverage["sessions"] += 1
        prefix = []
        first = _start(day) + spec.open_min * MINUTE
        for stamp in range(first, first + expected * MINUTE, MINUTE):
            if stamp not in spot:
                break
            prefix.append(spot[stamp])
        if len(prefix) != expected:
            coverage["partial_spot_sessions"].append(str(day))
        studies.append((day, spot, prefix, prior))

    def evaluate_studies():
        return [(day, spot, evaluate_resumptions(symbol, prefix, prior)) for day, spot, prefix, prior in studies]

    decisions = await asyncio.to_thread(evaluate_studies)
    # A known exchange term is required as of the decision even though the
    # retrieved premium series and modeled fills are retrospective.
    terms = await db.option_contracts.find(
        {"underlying": symbol, "expiry_date": {"$gte": str(start), "$lte": str(end + timedelta(days=14))},
         "first_seen_at": {"$lt": datetime.fromtimestamp(upper / 1000, timezone.utc)}},
        {"_id": 0, **dict.fromkeys(("instrument_key", "expiry_date", "strike", "side", "lot_size",
                                  "tick_size", "first_seen_at"), 1)},
    ).max_time_ms(5000).to_list(length=25_001) if any(d[2].get("candidates") for d in decisions) else []
    if len(terms) > 25_000:
        raise ValueError("The replay contract universe exceeded its bound.")
    contracts = []
    for term in terms:
        seen = _known_ms(term)
        key = term.get("instrument_key") or ""
        if seen is None or not key or not finite(term.get("strike")) or term.get("side") not in ("CE", "PE"):
            continue
        contracts.append({
            **term, "expiry": term["expiry_date"], "known_ms": seen,
            "contract_key": contract_identity_key(key, term["expiry_date"]),
            "tick_size": term.get("tick_size") or ASSUMED_TICK,
            "tick_size_assumed": not term.get("tick_size"),
        })

    arms = {"1m": [], "5m": []}
    for day, spot, evaluation in decisions:
        iso, midnight = str(day), _start(day)
        if evaluation.get("status") == "waiting":
            coverage["unavailable_sessions"][iso] = evaluation.get("reason")
        else:
            coverage["evaluated_sessions"] += 1
        cache = {}
        arm_state = {}
        for candidate in sorted(evaluation.get("candidates", []), key=lambda c: (c["signal_ms"], c["side"])):
            arm = candidate["trigger_timeframe"]
            stamp = candidate["signal_ms"]
            if stamp >= midnight + ENTRY_CUTOFF * MINUTE:
                continue
            day_net, busy_until = arm_state.get(arm, (0.0, 0))
            base = {"session_date": iso, "decision_ts_ms": stamp, "arm_ms": candidate["arm_ms"],
                    "side": candidate["side"]}
            if stamp < busy_until:
                trade = dict(base, status="no_fill", reason="arm_position_active_or_unknown")
            else:
                known = {t["contract_key"]: t for t in contracts if t["expiry"] >= iso and t["known_ms"] <= stamp}
                contract, reason = _select(known, candidate["side"], candidate["entry_spot"], iso,
                                           target_expiry=target_expiry(symbol, iso, candidate))
                if (contract is None or not finite(contract.get("lot_size")) or contract["lot_size"] <= 0
                        or not float(contract["lot_size"]).is_integer()):
                    trade = dict(base, status="unavailable", reason=reason or "contract_lot_unknown")
                else:
                    identity = contract["contract_key"]
                    if identity not in cache:
                        rows = await db.options_1m.find(
                            {"underlying": symbol, "expiry_date": contract["expiry"], "strike": contract["strike"],
                             "side": contract["side"], "ts": {"$gte": midnight, "$lte": midnight + SQUARE * MINUTE}},
                            {"_id": 0, **dict.fromkeys(("ts", "bar_end_ts", "instrument_key", "volume", *OHLC), 1)},
                        ).max_time_ms(5000).to_list(length=800)
                        cache[identity] = {}
                        for row in rows:
                            if contract_identity_key(row.get("instrument_key"), contract["expiry"]) == identity:
                                ts = row["ts"]
                                cache[identity][ts] = None if ts in cache[identity] else row
                    trade = _walk(symbol, iso, midnight, candidate, contract, cache[identity], spot, day_net)
            arms[arm].append(trade)
            if trade["status"] == "closed":
                arm_state[arm] = (day_net + trade["net_pnl_inr"], trade["exit_ts_ms"])
            elif trade["status"] == "unresolved":
                arm_state[arm] = (day_net, upper)

    return {
        "symbol": symbol, "start": str(start), "end": str(end),
        "status": "ok" if coverage["evaluated_sessions"] else "unavailable",
        "methodology": {
            "setup_version": SETUP_VERSION, "data_source": "Warehouse one-minute OHLCV and dated contract metadata",
            "fill_model": "One lot at next minute open within decision limit, adverse modeled spread, stop first on ambiguous premium bars, index close invalidation exits at next open, bar gaps unresolved",
            "price_availability": "Uses the paper worker’s frozen spot prefix and prior sessions where recorded. Elsewhere uses the earliest retained finalized revision. Historical quote receipt, bid/ask and depth are unverified.",
            "spread_pct": 2 * HALF_SPREAD * 100, "risk_per_trade_inr": OPEN_RISK,
            "day_loss_limit_inr": DAY_LOSS, "entry_cutoff_ist": "14:50", "square_off_ist": "15:00",
            "tick_size_assumption_inr": ASSUMED_TICK,
            "risk_scope": "One open position per index and arm; realized P&L excludes unresolved outcomes",
            "same_day_expiry_sessions": [str(day) for day in days if study_expiry(symbol, str(day))],
            "cost_schedule": cost_config_for_exchange("NFO" if symbol == "NIFTY" else "BFO").to_dict(),
        },
        "coverage": coverage, "observed": observed,
        "arms": {arm: {"metrics": _metrics(rows), "trades": rows,
                       "groups": {"by_side": _groups(rows, "side"), "by_day": _groups(rows, "session_date"),
                                  "by_expiry_rollover": _groups([r for r in rows if "expiry_rollover" in r], "expiry_rollover")}}
                 for arm, rows in arms.items()},
    }
