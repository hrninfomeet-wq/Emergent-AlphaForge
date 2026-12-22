"""Read-only chronological comparison of legacy and index-specific SMC setups.

Run from the repository root with PYTHONPATH=backend and pass --output for JSON.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from pymongo import MongoClient

from app import mtf_replay as premium
from app.chart_analysis import research_strategies
from app.chart_price_strategies import evaluate_price_strategy
from app.instruments import contract_identity_key
from app.mtf_resumption import session_bounds
from app.option_flow import IST
from app.session_spec import SESSION_OPEN_MIN
from app.shadow_journal import DAY_LOSS, ENTRY_CUTOFF, MINUTE, SQUARE, charges, make_plan, tick_price
from app.shadow_market import _select

START = date(2026, 8, 3)
HOLDOUT = date(2026, 11, 1)
END = date(2026, 12, 2)
BASELINE = "smc_liquidity_sweep_fvg"
RULES = {
    "NIFTY": ("NSE_INDEX|Nifty 50", "nifty_trend_retest"),
    "SENSEX": ("BSE_INDEX|SENSEX", "sensex_sweep_reclaim"),
}


def spot_sessions(db, symbol):
    rows = db.candles_1m.find(
        {"instrument": symbol, "repair_pending_ms": None,
         "ts": {"$gte": premium._start(START - timedelta(days=10)),
                "$lt": premium._start(END + timedelta(days=1))}},
        {"_id": 0, "ts": 1, "bar_history": 1, "bar_status": 1, **dict.fromkeys(premium.OHLC, 1)},
    ).sort("ts", 1)
    tapes = defaultdict(dict)
    versions = Counter()
    for row in rows:
        stamp = row["ts"]
        day = datetime.fromtimestamp(stamp / 1000, IST).date()
        _, opening, end, spec = session_bounds(str(day))
        if spec.open_min != SESSION_OPEN_MIN or not spec.expected_candles or not opening <= stamp < end:
            continue
        original = next((v for v in row.get("bar_history", ()) if v.get("bar_status") == "final"
                         and premium._bar(v)), row)
        if premium._bar(original) and original.get("bar_status") in (None, "final"):
            tapes[day][stamp] = {"ts": stamp, **{key: original[key] for key in premium.OHLC}}
            if day >= START:
                versions["earliest_retained_final" if original is not row else
                         "stored_final" if row.get("bar_status") else "legacy"] += 1
    return tapes, versions


def option_terms(db, symbol):
    terms = db.option_contracts.find(
        {"underlying": symbol, "expiry_date": {"$gte": str(START)},
         "first_seen_at": {"$lt": datetime.fromtimestamp(premium._start(END + timedelta(days=1)) / 1000, timezone.utc)}},
        {"_id": 0, **dict.fromkeys(("expiry_date", "instrument_key", "side", "strike",
                                   "first_seen_at", "lot_size", "tick_size"), 1)},
    )
    return [
        {**row, "expiry": row["expiry_date"], "known_ms": premium._known_ms(row),
         "contract_key": contract_identity_key(row["instrument_key"], row["expiry_date"]),
         "tick_size": row.get("tick_size") or premium.ASSUMED_TICK,
         "tick_size_assumed": not row.get("tick_size")}
        for row in terms if row.get("instrument_key") and premium._known_ms(row) is not None
        and premium.finite(row.get("strike")) and row.get("side") in ("CE", "PE")
    ]


def option_tape(db, symbol, term, midnight):
    rows = db.options_1m.find(
        {"underlying": symbol, "expiry_date": term["expiry"], "strike": term["strike"], "side": term["side"],
         "ts": {"$gte": midnight, "$lte": midnight + SQUARE * MINUTE}},
        {"_id": 0, **dict.fromkeys(("ts", "bar_end_ts", "instrument_key", "volume", *premium.OHLC), 1)},
    )
    tape = {}
    for row in rows:
        if contract_identity_key(row.get("instrument_key"), term["expiry"]) == term["contract_key"]:
            stamp = row["ts"]
            tape[stamp] = None if stamp in tape else row
    return tape


def price_trade(symbol, day, signal, result, term, option, spot, day_net, *, friction_veto=False):
    stamp = result["decision_ts_ms"]
    tick, qty = term["tick_size"], int(term["lot_size"])
    result.update(contract_key=term["contract_key"], expiry=term["expiry"], lot_size=qty,
                  contract_first_seen_ms=term["known_ms"], tick_size_assumed=term["tick_size_assumed"])
    previous = option.get(stamp - MINUTE)
    if not premium._traded(previous) or (previous.get("bar_end_ts") or stamp) > stamp:
        return dict(result, status="unavailable", reason="prior_option_minute_unavailable")
    quote = {
        **term, "ask": premium._book(previous["close"], tick, buy=True),
        "bid": premium._book(previous["close"], tick, buy=False), "previous_low": previous["low"],
        "quote_ms": stamp, "received_ms": stamp, "ask_qty": qty, "bid_qty": qty,
    }
    plan, reason = make_plan({"side": signal["direction"]}, quote, stamp, str(day), symbol)
    if reason:
        return dict(result, status="no_fill", reason=reason)
    result["risk_inr"] = plan["risk_rupees"]
    if friction_veto:
        cap, target = plan["entry_limit"], plan["target"]
        spread = (quote["ask"] - previous["close"] + target / (1 - premium.HALF_SPREAD) - target) * qty
        friction = charges(symbol, cap, target, qty, stamp) + spread
        if friction > 0.25 * (target - cap) * qty:
            return dict(result, status="no_fill", reason="premium_friction_veto")
    if day_net - plan["risk_rupees"] < -DAY_LOSS:
        return dict(result, status="no_fill", reason="daily_risk_limit")

    # A full minute separates the signal close boundary and the modeled entry.
    entry_time = stamp + MINUTE
    option_entry = option.get(entry_time)
    if not premium._traded(option_entry) or not premium._bar(spot.get(stamp)) or not premium._bar(spot.get(entry_time)):
        return dict(result, status="unavailable", reason="delayed_entry_minute_unavailable")
    sign = 1 if signal["direction"] == "CE" else -1

    def spot_barrier(bar):
        adverse = bar["low"] if sign > 0 else bar["high"]
        favorable = bar["high"] if sign > 0 else bar["low"]
        if sign * (adverse - signal["stop"]) <= 0:
            return "spot_stop"
        if sign * (favorable - signal["target"]) >= 0:
            return "spot_target"
        return None

    if spot_barrier(spot[stamp]):
        return dict(result, status="no_fill", reason="spot_barrier_before_delayed_entry")
    delayed_spot_open = spot[entry_time]["open"]
    if sign * (delayed_spot_open - signal["stop"]) <= 0 or sign * (delayed_spot_open - signal["target"]) >= 0:
        return dict(result, status="no_fill", reason="spot_barrier_at_delayed_open")
    raw_entry = option_entry["open"]
    entry = premium._book(raw_entry, tick, buy=True)
    stop = plan["stop"]
    if premium._book(raw_entry, tick, buy=False) <= stop:
        return dict(result, status="no_fill", reason="premium_invalidation_at_entry")
    if entry > plan["entry_limit"]:
        return dict(result, status="no_fill", reason="delayed_open_above_limit")
    target = tick_price(entry + 1.5 * (entry - stop), tick)
    expiry = min(stamp + (signal.get("time_stop_minutes") or 25) * MINUTE,
                 premium._start(day) + SQUARE * MINUTE)
    result.update(entry_ts_ms=entry_time, raw_entry_premium=raw_entry, entry_premium=entry)
    pending_spot_exit = None
    for minute in range(entry_time, expiry + MINUTE, MINUTE):
        row, index = option.get(minute), spot.get(minute)
        if not premium._traded(row):
            return dict(result, status="unresolved", reason="missing_option_minute_after_entry")
        opening = premium._book(row["open"], tick, buy=False)
        exit_time, raw_exit, fill = minute, row["open"], opening
        if pending_spot_exit or minute == expiry:
            reason = pending_spot_exit or "time_exit"
        elif opening <= stop:
            reason = "premium_stop"
        elif opening >= target:
            reason = "premium_target"
        elif premium._book(row["low"], tick, buy=False) <= stop:
            reason, fill = "premium_stop", stop
            raw_exit = stop / (1 - premium.HALF_SPREAD)
            exit_time = minute + MINUTE
        elif not premium._bar(index):
            return dict(result, status="unresolved", reason="missing_spot_minute_after_entry")
        elif (pending_spot_exit := spot_barrier(index)) == "spot_stop":
            # The completed spot bar does not give an intrabar event timestamp.
            # An overlapping premium target cannot establish a prior favorable exit.
            continue
        elif premium._book(row["high"], tick, buy=False) >= target:
            reason, fill = "premium_target", target
            raw_exit = target / (1 - premium.HALF_SPREAD)
            exit_time = minute + MINUTE
        else:
            continue
        fees = charges(symbol, entry, fill, qty, exit_time)
        return dict(result, status="closed", reason=reason, exit_ts_ms=exit_time, exit_premium=fill,
                    raw_exit_premium=raw_exit, charges_inr=fees,
                    spread_inr=round((entry - raw_entry + raw_exit - fill) * qty, 2),
                    net_pnl_inr=round((fill - entry) * qty - fees, 2))
    raise AssertionError("The exit minute must be processed.")


def eligible_day(day):
    _, opening, end, spec = session_bounds(str(day))
    return spec.open_min == SESSION_OPEN_MIN and spec.expected_candles and end > opening


def summarize(rows):
    stressed = [
        dict(row, net_pnl_inr=round(row["net_pnl_inr"] - 0.002 * row["lot_size"] *
                                   (row["raw_entry_premium"] + row["raw_exit_premium"]), 2))
        if row["status"] == "closed" else row for row in rows
    ]
    metrics = premium._metrics(rows)
    stressed_metrics = premium._metrics(stressed)
    closed = [row for row in rows if row["status"] == "closed"]
    assert metrics["signals"] == sum(metrics[k] for k in ("closed", "no_fills", "unavailable", "unresolved"))
    if closed:
        assert Decimal(str(metrics["net_pnl_inr"])) == sum(Decimal(str(row["net_pnl_inr"])) for row in closed)
        assert all(row["decision_ts_ms"] < row["entry_ts_ms"] <= row["exit_ts_ms"] for row in closed)
    return {
        **metrics, "closed_sessions": len({row["session_date"] for row in closed}),
        "default_tick_closes": sum(row["tick_size_assumed"] for row in closed),
        "reasons": dict(Counter(row["reason"] for row in rows)),
        "stress_additional_0_20pct_each_side": {
            "net_pnl_inr": stressed_metrics["net_pnl_inr"],
            "max_drawdown_inr": stressed_metrics["max_drawdown_inr"],
        },
    }


def evaluate(db, symbol, key, challenger):
    tapes, versions = spot_sessions(db, symbol)
    terms = option_terms(db, symbol)
    veto_rule = challenger + "_friction_veto"
    results = {BASELINE: [], challenger: [], veto_rule: []}
    coverage = {"complete": Counter(), "partial_or_missing": [], "spot_versions": versions,
                "dated_contract_terms": len(terms)}
    for day in (START + timedelta(days=i) for i in range((END - START).days + 1)):
        if not eligible_day(day):
            continue
        midnight, opening, end, _ = session_bounds(str(day))
        spot = tapes.get(day, {})
        if set(spot) != set(range(opening, end, MINUTE)):
            coverage["partial_or_missing"].append(str(day))
            continue
        coverage["complete"]["holdout" if day >= HOLDOUT else "development"] += 1
        bars = [{"time": int(stamp // 1000), **{k: row[k] for k in premium.OHLC}} for stamp, row in spot.items()]
        preceding = sorted(d for d, tape in tapes.items() if d < day and tape)
        warmup = []
        if preceding:
            # Match chart warm-up across session boundaries while pricing only this session.
            prior = tapes[preceding[-1]]
            warmup = [{"time": int(stamp // 1000), **{k: row[k] for k in premium.OHLC}}
                      for stamp, row in prior.items()]
        legacy = research_strategies(warmup + bars, {"kind": "index", "instrument_key": key},
                                     [BASELINE], opening // 1000)[0]
        proposed = evaluate_price_strategy(symbol, challenger, bars, opening // 1000)
        cache = {}
        strategies = [(BASELINE, legacy), (challenger, proposed)]
        if day < HOLDOUT:
            strategies.append((veto_rule, proposed))
        for strategy, evaluated in strategies:
            day_net, busy_until = 0, 0
            for signal in sorted(evaluated["signals"], key=lambda item: item["time"]):
                decision = signal["time"] * 1000 + MINUTE
                if decision + MINUTE >= midnight + ENTRY_CUTOFF * MINUTE:
                    continue
                result = {"session_date": str(day), "decision_ts_ms": decision, "side": signal["direction"]}
                if decision < busy_until:
                    trade = dict(result, status="no_fill", reason="position_active_or_unknown")
                else:
                    known = {row["contract_key"]: row for row in terms
                             if row["expiry"] >= str(day) and row["known_ms"] <= decision}
                    term, reason = _select(known, signal["direction"], signal["entry"], str(day))
                    if (term is None or not premium.finite(term.get("lot_size"))
                            or term["lot_size"] <= 0 or not float(term["lot_size"]).is_integer()):
                        trade = dict(result, status="unavailable", reason=reason or "contract_lot_unknown")
                    else:
                        if term["contract_key"] not in cache:
                            cache[term["contract_key"]] = option_tape(db, symbol, term, midnight)
                        trade = price_trade(symbol, day, signal, result, term, cache[term["contract_key"]],
                                            spot, day_net, friction_veto=strategy == veto_rule)
                results[strategy].append(trade)
                if trade["status"] == "closed":
                    day_net += trade["net_pnl_inr"]
                    busy_until = trade["exit_ts_ms"]
                elif trade["status"] == "unresolved":
                    busy_until = end
    veto = summarize(results[veto_rule])
    base = summarize([row for row in results[challenger] if row["session_date"] < str(HOLDOUT)])
    stressed = veto["stress_additional_0_20pct_each_side"]["net_pnl_inr"]
    base_stressed = base["stress_additional_0_20pct_each_side"]["net_pnl_inr"]
    criteria = {
        "minimum_20_closed": veto["closed"] >= 20,
        "positive_net": (veto["net_pnl_inr"] or 0) > 0,
        "positive_stressed_net": (stressed or 0) > 0,
        "higher_stressed_net_than_original": stressed is not None and base_stressed is not None and stressed > base_stressed,
    }
    return {
        "coverage": coverage,
        "strategies": {
            rule: {"development": summarize([row for row in rows if row["session_date"] < str(HOLDOUT)]),
                   "holdout": summarize([row for row in rows if row["session_date"] >= str(HOLDOUT)])}
            for rule, rows in results.items() if rule != veto_rule
        },
        "development_only_friction_veto": {
            "original_rule": challenger, "original": base, "veto": veto,
            "criteria": criteria, "passes_forward_trial_gate": all(criteria.values()),
        },
    }, results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--trades", type=Path, help="Optional per-opportunity JSONL export.")
    args = parser.parse_args()
    with MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=5000) as client:
        outputs = {symbol: evaluate(client.alphaforge, symbol, key, rule) for symbol, (key, rule) in RULES.items()}
    results = {symbol: summary for symbol, (summary, _) in outputs.items()}
    if args.trades:
        with args.trades.open("w", encoding="utf-8") as target:
            for symbol, (_, strategies) in outputs.items():
                for strategy, rows in strategies.items():
                    for row in rows:
                        target.write(json.dumps(dict(row, symbol=symbol, strategy=strategy)) + "\n")
    report = {
        "period": {"development": [str(START), str(HOLDOUT - timedelta(days=1))],
                   "holdout": [str(HOLDOUT), str(END)]},
        "method": {
            "spot": "Complete regular 1m sessions. Earliest retained final revision where present, otherwise stored valid bar.",
            "signal": "Legacy chart plugin defaults with preceding-session warm-up; frozen index-specific chart challengers.",
            "contract": "Nearest future ATM exact token and expiry, warehouse terms first seen by decision, one lot.",
            "entry": "Research-only delayed-order convention. Evaluate the original quote cap at the next full-minute open after signal close, independent of the live paper order expiry. A spot barrier before entry or a spot opening gap beyond it cancels the model entry.",
            "exit": "Premium gap prices then stop-first ambiguous bars. Completed spot barrier exits at next option open; spot stop beats an overlapping intrabar premium target. 25-minute fallback for legacy. Square off 15:00 IST.",
            "costs": "0.40% per side tick-rounded spread and dated fees. Stress adds 0.20% per side to preserved fills.",
            "eligibility": "Shared quote/spread/risk/entry cutoff guards per lane; unobserved or unresolved premium rows excluded from realized P&L.",
            "development_only_tuning": "Prespecified veto rejects when dated cap-to-target fees plus modeled entry ask and exit bid spread exceed 25% of planned one-lot gross premium reward. Replays daily and open-position accounting. The gate requires 20 closes or more, positive net and stressed net, and improved stressed net. Holdout not used for the veto.",
            "limitations": "Historical quote depth, publication latency, exact intrabar execution and forward outcomes unverified.",
        },
        "indices": results,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
