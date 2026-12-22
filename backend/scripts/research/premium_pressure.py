"""Replay a fixed flat-gamma pressure hypothesis against receipt-timed Flow plans."""
from __future__ import annotations

import argparse
import asyncio
import json
from bisect import bisect_right
from collections import Counter
from datetime import date, timezone
from decimal import Decimal
from pathlib import Path

from app.chart_premium_flow import SYMBOLS, FlowSource, find_plans, saved_option
from app.db import get_db
from app.instruments import contract_identity_key
from app.premium_chain import number
from app.premium_chart import _prefix
from app.premium_flow import FIRST, LAST, SQUARE, settle, trigger
from scripts.research.premium_sample import opening

DAYS = ("2026-11-27", "2026-11-30", "2026-12-03", "2026-12-07")
SIDES = ("CE", "PE")
SPREADS = (.004, .008)
MINUTE = 60_000
COUNT = SQUARE + 1
PRICE_FIELDS = ("decision_ms", "entry", "stop", "target1", "target2", "id", "horizon", "reason", "selection")
ARCHIVE_FIELDS = (*PRICE_FIELDS, "status", "net", "fees", "contract", "entry_ms", "exit", "exit_ms",
                  "limit", "exit_reason", "target1_hit")


def pressure_evidence(book, stamp, leader):
    """Assess the exact leader using its three latest eligible chain receipts."""
    n = bisect_right(book.times, stamp)
    snapshots = book.rows[n - 3:n] if n >= 3 else []
    if not snapshots or snapshots[-1]["received_at_ms"] != leader["received_ms"]:
        return None
    side = leader["option_type"]
    if side not in SIDES or any(s["expiry_date"] != leader["expiry"] for s in snapshots):
        return None
    a, b, c = snapshots
    if stamp - c["captured_at_ms"] > 90_000 or any(
        not 30_000 <= y["captured_at_ms"] - x["captured_at_ms"] <= 90_000 for x, y in ((a, b), (b, c))
    ):
        return None
    legs = []
    for snapshot in snapshots:
        matches = [row.get(side.lower()) for row in snapshot["strikes"] if row.get("strike") == leader["strike"]]
        if len(matches) != 1 or not matches[0] or matches[0].get("instrument_key") != leader["instrument_key"]:
            return None
        legs.append(matches[0])
    first, prior, current = legs
    gammas = [leg.get("gamma") for leg in legs]
    if not all(number(g) and g > 0 and g == gammas[0] for g in gammas):
        return None
    fields = ("oi", "ltp", "volume", "delta")
    if not all(number(leg.get(k)) for leg in (prior, current) for k in fields):
        return None
    if any(leg["oi"] <= 0 or leg["ltp"] <= 0 or leg["volume"] < 0 for leg in (prior, current)):
        return None
    previous_spot, current_spot = (Decimal(str(s["spot"])) for s in (b, c))
    previous_ltp, current_ltp = (Decimal(str(leg["ltp"])) for leg in (prior, current))
    spot_move = (current_spot - previous_spot) * (1 if side == "CE" else -1)
    gain = current_ltp - previous_ltp
    minimum_gain = max(Decimal(".01") * previous_ltp, abs(Decimal(str(current["delta"]))) * spot_move)
    if not (spot_move > 0 and current["oi"] < prior["oi"] and gain > minimum_gain
            and current["volume"] > prior["volume"] and abs(current["delta"]) > abs(prior["delta"])):
        return None
    return dict(receipt_ms=[s["received_at_ms"] for s in snapshots],
                capture_ms=[s["captured_at_ms"] for s in snapshots], gamma=gammas,
                spot=[b["spot"], c["spot"]], directional_spot_gain=float(spot_move),
                premium_gain=float(gain), minimum_premium_gain=float(minimum_gain),
                previous={k: prior[k] for k in fields}, current={k: current[k] for k in fields})


def pick_plans(flow, pressure):
    """Choose the first plan per side, preserving Flow priority on an equal clock."""
    result = {}
    for row in sorted([*flow, *pressure], key=lambda r: r["decision_ms"]):
        result.setdefault(row["contract"]["option_type"], row)
    return list(result.values())


def plan_from_flow(row):
    out = {k: row[k] for k in PRICE_FIELDS}
    return dict(out, contract=row["contract"], entry=row["limit"], status="pending",
                entry_ms=row["decision_ms"] - MINUTE, target1_hit=False,
                exit=None, exit_ms=None, exit_reason=None, source="flow")


def price_plans(plans, tapes, start, symbol, spread):
    rows = []
    for plan in plans:
        contract = plan["contract"]
        identity = contract_identity_key(contract["instrument_key"], contract["expiry"])
        bars = tapes[identity]
        status, row = settle(plan, bars, start, COUNT, symbol, contract["lot_size"], spread, SQUARE)
        rows.append(dict(row, status=status, limit=plan["entry"]))
    return rows


def summarize(rows):
    closed = [row for row in rows if row["status"] == "closed"]
    return dict(attempts=len(rows), statuses=dict(Counter(row["status"] for row in rows)),
                net=sum(round(row["net"] * 100) for row in closed) / 100 if closed else None)


def check_archive(rows, expected, fields):
    actual = {row["id"]: row for row in rows}
    known = {row["id"]: row for row in expected}
    if (len(actual) != len(rows) or len(known) != len(expected) or actual.keys() != known.keys()
            or any(actual[plan_id].get(k) != record.get(k) for plan_id, record in known.items() for k in fields)):
        raise ValueError(f"Archived plan mismatch: current {list(actual)} versus archived {list(known)}")


async def decision_bar_clocks(db, symbol, contract, decision):
    stamp = decision - MINUTE
    option = dict(underlying=symbol, expiry_date=contract["expiry"], strike=contract["strike"],
                  side=contract["option_type"], ts=stamp)
    def as_ms(document):
        value = (document or {}).get("first_ingested_at")
        return int(value.replace(tzinfo=value.tzinfo or timezone.utc).timestamp() * 1000) if value else None
    index_doc, option_doc = await asyncio.gather(
        db.candles_1m.find_one(dict(instrument=symbol, ts=stamp), {"available_ms": 1}),
        db.options_1m.find_one(option, {"first_ingested_at": 1}),
    )
    spot, premium = (index_doc or {}).get("available_ms"), as_ms(option_doc)
    return dict(spot_available_ms=spot, option_first_ingested_ms=premium,
                stored_by_decision=all(at is not None and at <= decision for at in (spot, premium)),
                stored_before_fill_check=all(at is not None and at < decision + MINUTE for at in (spot, premium)))


async def audit_pressure(db, symbol, day, source, expected):
    start = opening(date.fromisoformat(day)) // 1000
    inputs = await source.read(db, None, symbol, day, start, COUNT, False, None)
    spot, book, vix, previous = inputs
    original, _, baseline_missing, series, _ = await find_plans(
        db, None, symbol, start, COUNT, None, False, inputs, None
    )
    check_archive(original, expected, ARCHIVE_FIELDS)
    flow = [plan_from_flow(row) for row in original]
    spot = spot[:_prefix(spot, start, option=False)]
    vix = vix[:_prefix(vix, start, option=False)]
    tapes = {contract_identity_key(p["contract"]["instrument_key"], p["contract"]["expiry"]): series[p["id"]]
             for p in flow}
    contracts = {contract_identity_key(p["contract"]["instrument_key"], p["contract"]["expiry"]): p["contract"]
                 for p in flow}
    pressure = []
    audit = []
    counts = Counter()
    for index in range(FIRST, min(COUNT, LAST + 1)):
        decision = (start + (index + 1) * 60) * 1000
        for side in SIDES:
            ranks = book.ranked(decision, side)
            if not ranks:
                counts["no_ranked_leader"] += 1
                continue
            counts["ranked_leader"] += 1
            leader = ranks[0]
            counts["gamma_burst"] += int(leader["burst"])
            counts["zero_gamma_acceleration"] += int(leader["gamma_acceleration"] == 0)
            evidence = pressure_evidence(book, decision, leader)
            if evidence is None:
                continue
            identity = contract_identity_key(leader["instrument_key"], leader["expiry"])
            evidence.update(decision_ms=decision, contract_key=identity, side=side, strike=leader["strike"])
            audit.append(evidence)
            if identity not in contracts:
                contract, tape = await saved_option(db, symbol, leader, start, COUNT)
                contracts[identity] = contract
                tapes[identity] = tape[:_prefix(tape, start, option=True)]
            contract, bars = contracts[identity], tapes[identity]
            if not contract:
                evidence["status"] = "missing_dated_lot"
            elif leader["depth"] < contract["lot_size"]:
                evidence["status"] = "insufficient_depth"
            elif min(len(spot), len(bars)) <= index:
                evidence.update(status="missing_decision_bars",
                                spot_prefix=len(spot), option_prefix=len(bars))
            else:
                signal = trigger(bars[:index+1], spot[:index+1], index, symbol, side, contract["lot_size"], identity,
                                 expiry=leader["expiry"], vix=vix[:index+1], previous=previous,
                                 flow=dict(leader, burst=False), profile="strict")
                if signal:
                    signal.update(contract=contract, source="pressure", pressure=evidence)
                    pressure.append(signal)
                    evidence["status"] = "qualified"
                else:
                    evidence["status"] = "strict_trigger_rejected"
            counts[evidence["status"]] += 1
    chosen = pick_plans(flow, pressure)
    for plan in [*flow, *pressure]:
        plan["decision_bar_clocks"] = await decision_bar_clocks(db, symbol, plan["contract"], plan["decision_ms"])
    original_by_side = {r["contract"]["option_type"]: r["id"] for r in flow}
    changed = {r["contract"]["option_type"]: dict(original=original_by_side.get(r["contract"]["option_type"]),
                                                 pressure=r["id"])
               for r in chosen if r["source"] == "pressure"}
    results = {}
    for spread in SPREADS:
        baseline = price_plans(flow, tapes, start, symbol, spread)
        addition = price_plans(chosen, tapes, start, symbol, spread)
        if spread == SPREADS[0]:
            check_archive(baseline, expected, ARCHIVE_FIELDS)
        results[str(spread)] = dict(original=baseline, with_pressure=addition)
    return dict(day=day, symbol=symbol, chain_receipts=len(book.rows),
                first_receipt_ms=book.times[0] if book.times else None,
                last_receipt_ms=book.times[-1] if book.times else None,
                spot_prefix=len(spot), vix_prefix=len(vix), prior_range=previous,
                baseline_missing=baseline_missing, counts=dict(counts), pressure_screen=audit,
                option_tape_coverage={identity: dict(valid_minutes=len(bars),
                    first_missing_ms=(start + 60 * len(bars)) * 1000 if len(bars) < COUNT else None)
                    for identity, bars in tapes.items()},
                pressure_plans=pressure, replacements_or_additions=changed, results=results)


async def run(db, archived):
    known = {(s["day"], s["symbol"]): s["signals"] for s in archived["sessions"] if s["day"] in DAYS}
    if len(known) != len(DAYS) * len(SYMBOLS) or sum(map(len, known.values())) != 5:
        raise ValueError("Expected eight regular index sessions and five archived plans")
    source = FlowSource()
    sessions = [await audit_pressure(db, symbol, day, source, known[day, symbol])
                for day in DAYS for symbol in SYMBOLS.values()]
    aggregate = {str(spread): {arm: summarize([row for s in sessions for row in s["results"][str(spread)][arm]])
                               for arm in ("original", "with_pressure")} for spread in SPREADS}
    return dict(basis="Historical bar reconstruction using receipt-timed chains. No prospective fills.",
                archived_plans_verified=5, aggregate=aggregate, sessions=sessions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--archive", type=Path, default=Path("docs/chart-terminal/premium-flow-chain.json"))
    args = parser.parse_args()
    archived = json.loads(args.archive.read_text(encoding="utf-8"))
    payload = asyncio.run(run(get_db(), archived))
    args.report.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(payload["aggregate"]))


if __name__ == "__main__":
    main()
