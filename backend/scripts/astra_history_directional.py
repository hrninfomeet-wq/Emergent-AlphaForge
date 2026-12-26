"""Offline ASTRA S1/S2/S6 setup replay using market data, never an order or alert.

Run with PYTHONPATH=backend and --root <directory containing support/>. Each
support/<symbol or ISIN>/YYYY-MM-DD.json has day, instrument_key, expiry and
Upstox 1m candles. --resume requires the same input files and warehouse snapshot.
Outputs are historical research proxies, not strict ASTRA receipts or fills.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from functools import lru_cache
import json
from pathlib import Path

from pymongo import MongoClient

from app.instruments import canonical_instrument_key
from app.nse_calendar import trading_days_in_range
from app.option_engine import daily_cash, daily_cycle, preopen_study, snapshot_rank
from app.option_engine.config import GRACE_MS, MINUTE, OPEN, SIDES, STUDIES, Session
from app.option_engine.local_fields import MODE, numeric
from app.option_engine.policy import WINDOWS
from app.option_engine.strategies import directional
from app.option_engine.terms import MissingEvidence, paise, require, stamp
from app.session_spec import OPTIONS, SPOT, session_spec

ARMS = ("S1", "S2", "S6")
CASH = tuple(daily_cash.DEFAULT_ISINS.values())
LABEL = "historical_setup_proxy_v1"
ASSUMPTIONS = [
    "Research setup replay only. No proof of timely live availability, eligibility for orders, fills or returns.",
    "Actual closed OHLCV, simulated minute receipts at close, five-minute futures windows and decisions at close +10 seconds.",
    "Use the dated warehouse ladder as a pre-open proxy, including listings learned afterwards. Assume a five-paise option tick.",
    "Use REST chain observations to proxy local delta and OI. Older snapshots with no receipt use capture plus one second.",
    "Require two prior publications for a field. The simulated connection represents a contiguous REST sample run, not observed WS continuity.",
    "Use the fixed five NSE cash names for both indices. Membership and corporate action checks are hypothetical on earlier dates.",
    "Use prior completed sessions available now for S2. ATM selection uses the prior spot close. No bridging missing chain wings.",
    "Setup windows exclude the master noon block. No live arbitration, execution, portfolio or market impact is simulated.",
]
RULES = {"PAIR_WARMUP", "NO_EXPANSION", "NO_DIRECTIONAL_CONFIRMATION", "ALREADY_CONFIRMED",
         "DELTA_OUT_OF_BAND", "OPENING_GAP", "ARMED", "WAIT_SNAPBACK", "ARM_EXPIRED",
         "ARM_INVALIDATED", "AMBIGUOUS_BREAK", "NO_DIVERGENCE", "SIX_BAR_WARMUP",
         "FIRST_CYCLE_MORNING", "VOLUME_WARMUP", "FUTURE_UNALIGNED", "NO_RECLAIM",
         "OUTSIDE_TOP_THREE", "WEAK_VOLUME", "WEAK_CANDLE", "INSUFFICIENT_OI_DROP"}
SETUPS = {"EXPANSION_SETUP", "SQUEEZE_SETUP", "FAILED_BREAK_SETUP"}


def cuts(arm):
    start, stop = WINDOWS[arm]
    return [m for m in range(570 if arm == "S1" else start, stop, 5) if not 720 <= m < 810]


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


@lru_cache(maxsize=1)
def warehouse(uri, name):
    return MongoClient(uri, serverSelectionTimeoutMS=5000, retryWrites=False)[name]


def timestamp(ts):
    when = datetime.fromisoformat(ts)
    require(when.tzinfo is not None and not when.second and not when.microsecond, "BAD_SUPPORT_TIMESTAMP")
    return int(when.timestamp() * 1000)


def closed_prefix(s, key, rows, *, future=False):
    """Keep an uninterrupted prefix only. Never advance later data into a gap."""
    prefix = []
    expected = s.at(OPEN)
    for start, o, h, low, c, v in sorted(rows):
        if start < s.at(OPEN):
            continue
        if start != expected:
            if start < expected:
                raise MissingEvidence("DUPLICATE_MINUTE")
            break
        expected += MINUTE
        o, h, low, c = map(paise, (o, h, low, c))
        if not (0 < low <= min(o, c) <= max(o, c) <= h and type(v) in (float, int) and
                0 <= v < 10**12 and int(v) == v):
            break
        row = dict(key=key, open=o, high=h, low=low, close=c, volume=int(v),
                   final=True, end_ms=expected, received_ms=expected)
        if future:
            boundary = s.at(OPEN + (len(prefix) // 5 + 1) * 5)
            row.update(source="upstox-future-window-v1", requested_ms=boundary,
                       received_ms=boundary, window_ms=boundary)
        prefix.append(row)
    return prefix


def support(root, s, name):
    path = root / "support" / name / (s.day + ".json")
    future = name == s.symbol
    require(path.is_file(), "NO_FUTURE" if future else "NO_CASH_FILE")
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    require(raw.get("day") == s.day and raw.get("candles"), "MISSING_SUPPORT_ROWS")
    token = raw["instrument_key"]
    if future:
        expiry = raw["expiry"]
        require(expiry >= s.day and token.startswith(s.study.segment + "|"), "INVALID_FUTURE")
        key = token + "|" + expiry
    else:
        require(token == "NSE_EQ|" + name, "INVALID_CASH")
        key = token
    rows = [(timestamp(c[0]), *c[1:6]) for c in raw["candles"]]
    require(all(s.at(0) <= r[0] < s.at(1440) for r in rows), "WRONG_SUPPORT_DAY")
    return key, closed_prefix(s, key, rows, future=future)


def minute_tuple(r):
    return (r["ts"], r["open"], r["high"], r["low"], r["close"], r.get("volume", 0))


def prior_close(db, s):
    days = trading_days_in_range((date.fromisoformat(s.day) - timedelta(days=15)).isoformat(), s.day)
    day = days[-2]
    start = Session(s.symbol, day).at(session_spec(day, SPOT).close_min - 1)
    r = db.candles_1m.find_one({"instrument": s.symbol, "ts": start})
    return paise(r["close"]) if r else None


def ladder(db, s, expiry):
    terms = []
    rows = db.option_contracts.find(dict(underlying=s.symbol, expiry_date=expiry))
    for r in rows:
        token = canonical_instrument_key(r["instrument_key"])
        require(r["instrument_key"] in (token, token + "|" + expiry,
                token + "|" + date.fromisoformat(expiry).strftime("%d-%m-%Y")), "TOKEN_EXPIRY_MISMATCH")
        key = token + "|" + expiry
        if not r.get("contract_key"):
            continue  # older undated token records cannot attest active listings
        require(r["contract_key"] == key and r["strike"] == int(r["strike"]) and
                r["side"] in SIDES and r["lot_size"] > 0, "BAD_TERMS")
        terms.append(dict(symbol=s.symbol, instrument_key=token, contract_key=key, expiry=expiry,
                          side=r["side"], strike=int(r["strike"]), strike_paise=paise(r["strike"]),
                          lot_size=r["lot_size"], tick_paise=5))
    require(terms, "NO_TERMS")
    strikes = sorted({t["strike"] for t in terms})
    return dict(terms=terms, expiry=expiry, listed_wings_v1=directional.listed_wings(terms),
                listed_grid_v1=list(directional.strike_grid(strikes)))


@lru_cache(maxsize=6)
def extra(root, symbol, day, wide=False):
    files = (root / "options" / f"{symbol}-{day}.json",
             root / "directional" / "supplement" / f"{symbol}-{day}.json")
    if wide:
        files += (root / "directional" / "supplement-wide" / f"{symbol}-{day}.json",)
    return [json.loads(p.read_text(encoding="utf-8-sig")) for p in files if p.exists()]


def option_series(db, s, term, root, wide=False):
    key = term["contract_key"]
    query = dict(instrument_key=term["instrument_key"], expiry_date=term["expiry"], ts={"$gte": s.at(OPEN), "$lt": s.at(960)})
    data = []
    for r in db.options_1m.find(query):
        require(r.get("contract_key") == key and r["instrument_key"] == term["instrument_key"] and r["expiry_date"] == term["expiry"]
                and r["underlying"] == s.symbol and r["side"] == term["side"] and
                r["strike"] == term["strike"] and r["bar_end_ts"] == r["ts"] + MINUTE, "BAD_OPTION_ID")
        data.append(minute_tuple(r))
    by_start = {r[0]: r for r in data}
    require(len(by_start) == len(data), "DUPLICATE_OPTION")
    for mapping in extra(root, s.symbol, s.day, wide):
        for row in mapping.get(key, []):
            start = timestamp(row[0])
            require(s.at(0) <= start < s.at(1440), "WRONG_OPTION_DAY")
            value = (start, *row[1:6])
            require(by_start.setdefault(start, value) == value, "OPTION_CONFLICT")
    return closed_prefix(s, key, by_start.values())


def wide_terms(book, prior):
    """Predeclared 13 strikes per side, independent of the test session's price path."""
    strikes = sorted({t["strike"] for t in book["terms"]})
    step = book["listed_grid_v1"][0]
    atm = min(strikes, key=lambda k: (abs(k * 100 - prior), k))
    selected = [t for t in book["terms"] if abs(t["strike"] - atm) <= 6 * step]
    require(len(selected) == 26, "INCOMPLETE_WIDE_LADDER")
    return selected


def cycle(db, s, book, previous, prior, known, root, sensitivity=None):
    days = trading_days_in_range((date.fromisoformat(previous) + timedelta(days=1)).isoformat(), s.day)
    require(prior and days and days[-1] == s.day, "ANCHOR_INCOMPLETE")
    selected = daily_cycle._select(s, book, prior)
    wide = sensitivity is not None
    if wide:
        selected = wide_terms(book, prior)
        sensitivity.update(prior_paise=prior, selected=len(selected), missing={})
    history = {}
    for day in days[:-1]:
        earlier = Session(s.symbol, day)
        close = session_spec(day, OPTIONS, index_expiry=book["expiry"]).close_min
        history[day] = {}
        for term in selected:
            key = term["contract_key"]
            try:
                rows = option_series(db, earlier, term, root, wide)
                minutes = [[r["end_ms"] - MINUTE, r["open"], r["high"], r["low"], r["close"], r["volume"]]
                           for r in rows if r["end_ms"] <= earlier.at(close)]
                info = dict(minutes=minutes, downloaded_ms=known)
                history[day][key] = preopen_study._summarize(earlier, book["expiry"], info, known)
            except MissingEvidence as error:
                if not wide:
                    raise
                sensitivity["missing"].setdefault(key, {})[day] = str(error)
    if wide:
        # Stress only. Requiring a complete 26-leg preload would block the day
        # if any new leg is sparse. Keep only whole, complete histories.
        for group in history.values():
            for key in sensitivity["missing"]:
                group.pop(key, None)
        sensitivity["usable"] = len(selected) - len(sensitivity["missing"])
    return dict(expiry=book["expiry"], previous_expiry=previous, known_ms=known, anchor=days[0],
                history=history, variant=preopen_study.CYCLE, provenance={"published_ms": known, "received_ms": known})


def basket(s, keys, known):
    return dict(keys=keys, variant=preopen_study.DAILY_CASH, symbol=s.symbol, session=s.day,
                version=LABEL, membership_observed_ms=known, actions_checked_ms=known,
                published_ms=known, received_ms=known, known_ms=known)


def chain_rows(db, s, expiry, *, through=880):
    # Fetch the last completed source minute ahead of each five-minute boundary,
    # and the opening minute for comparison. No use of a later quote in the same minute.
    slots = [s.at(m - 1) for m in range(560, through+1, 5)]
    query = dict(instrument=s.symbol, session_date=s.day, expiry_date=expiry, requested_expiry_date=expiry,
                 source=snapshot_rank.CHAIN_SOURCE, underlying_key=s.index_key, ts={"$in": slots})
    fields = {"captured_at_ms": 1, "received_at_ms": 1, "ts": 1, "strikes.strike": 1}
    for side in ("ce", "pe"):
        fields.update({f"strikes.{side}.{k}": 1 for k in ("instrument_key", "delta", "oi")})
    return db.chain_snapshots.find(query, fields).sort("ts", 1)


def snapshots(s, expiry, docs):
    """Replay REST measurements as sampled fields with explicit proxy provenance."""
    first, out, previous = {}, {}, None
    for doc in docs:
        end = doc["ts"] + MINUTE
        minute = (end - s.at(0)) // MINUTE
        capture = doc["captured_at_ms"]
        seen = doc.get("received_at_ms") or capture + 1000
        if not (s.at(minute) == end and doc["ts"] <= capture <= seen <= end):
            continue
        if previous != minute - 5:
            first = {}
        previous = minute
        current = {}
        legs, quotes = [], {"delta": {}, "oi": {}}
        for row in doc["strikes"]:
            for side in SIDES:
                leg = row.get(side.lower())
                if not leg or not leg.get("instrument_key"):
                    continue
                key = leg["instrument_key"] + "|" + expiry
                oi = leg.get("oi")
                legs.append(dict(contract_key=key, side=side, strike_paise=paise(row["strike"]),
                                 oi=int(oi) if type(oi) in (float, int) and 0 <= oi < 2**53 and int(oi) == oi else None))
                for field in quotes:
                    value = numeric(field, leg.get(field))
                    if value is None:
                        continue
                    start = current[key, field] = first.get((key, field), seen)
                    if seen > start:
                        quotes[field][key] = dict(field=field, contract_key=key, timestamp_source=MODE,
                            connection=LABEL, stream_connected_ms=s.at(OPEN), first_ms=start, seen_ms=seen,
                            frame_ms=capture, feed_continuous=True, value=value, proxy="upstox_rest_v2",
                            strike_paise=paise(row["strike"]), side=side)
        first = current
        rank = dict(snapshot_rank._scope(s, expiry, end, end), schema=snapshot_rank.SCHEMA,
                    end_ms=end, legs=legs, captured_at_ms=capture, received_at_ms=seen,
                    strike_count=len(doc["strikes"]))
        out[minute] = dict(quotes, rank=rank, inferred_receipt=not doc.get("received_at_ms"))
    return out

def candidate(s, m, arm, state, terms, bars, chain):
    key = state["candidate"]["contract_key"]
    t = terms[key]
    return dict(strategy=arm, symbol=s.symbol, day=s.day, expiry=t["expiry"],
                decision_ms=s.at(m) + GRACE_MS, instrument_key=t["instrument_key"],
                contract_key=key, side=t["side"], strike=t["strike"], lot_size=t["lot_size"],
                tick_paise=t["tick_paise"], premium_paise=bars[key][-1]["close"],
                structural_stop_paise=state.get("structural_stop_paise", 0),
                thesis=state["thesis"], entry_reason=state["reason"],
                stop_paise=state["candidate"]["stop_paise"], mode=LABEL,
                inferred_chain_time=chain.get("inferred_receipt") if arm != "S6" else None)


def record(result, arm, minute, reason):
    dest = result["arms"][arm]
    dest["reasons"][reason] += 1
    dest["first"].setdefault(reason, minute)
    if reason in RULES | SETUPS:
        dest["evaluated"] += 1
        if reason not in {"PAIR_WARMUP", "SIX_BAR_WARMUP", "FIRST_CYCLE_MORNING", "VOLUME_WARMUP"}:
            dest["past_warmup"] += 1
    else:
        dest["missing_or_rejected"] += 1


def replay(args):
    root, uri, db_name, symbol, day, resume, wide = args
    output = root / "directional" / ("wide" if wide else "") / f"{symbol}-{day}.json"
    if resume and output.is_file():
        return json.loads(output.read_text())
    db = warehouse(uri, db_name)
    s = Session(symbol, day)
    result = dict(symbol=symbol, day=day, mode=LABEL, candidates=[],
                  arms={arm: dict(evaluated=0, past_warmup=0, missing_or_rejected=0,
                                  reasons=Counter(), first={}) for arm in ARMS})
    try:
        if not s.regular:
            result["excluded"] = "NOT_REGULAR"
        else:
            replay_day(root, db, s, result, wide)
    except MissingEvidence as exc:
        if any(r["reasons"] for r in result["arms"].values()):
            raise
        result["blocked"] = str(exc)
        for arm in ARMS:
            for minute in cuts(arm):
                record(result, arm, minute, str(exc))
    for arm, row in result["arms"].items():
        assert sum(row["reasons"].values()) == (len(cuts(arm)) if s.regular else 0)
    save(output, result)
    return result


def replay_day(root, db, s, result, wide=False, *, cycle_builder=cycle, arms=ARMS, through=880):
    symbol, day = s.symbol, s.day
    expiries = sorted(db.option_contracts.distinct("expiry_date", dict(underlying=symbol)))
    expiry = next((d for d in expiries if d >= day), None)
    previous = max((d for d in expiries if d < day), default=None)
    require(expiry and previous, "NO_DATED_EXPIRY")
    fid, future = support(root, s, symbol)
    token, fut_exp = fid.rsplit("|", 1)
    months = sorted(set(d[:7] for d in expiries if d[:7] in {day[:7], fut_exp[:7]}))
    monthly = [max(d for d in expiries if d.startswith(month)) for month in months]
    require(fut_exp == min((d for d in monthly if d >= day), default=None), "WRONG_MONTHLY_FUTURE")
    result.update(expiry=expiry, future=fid, future_prefix=len(future))
    book = ladder(db, s, expiry)
    terms = {t["contract_key"]: t for t in book["terms"]}
    grid = book["listed_grid_v1"]
    strikes = sorted({t["strike"] for t in terms.values()})
    known = s.at(OPEN)
    cash = {}
    fault = {}
    try:
        for isin in CASH:
            key, data = support(root, s, isin)
            cash[key] = data
    except MissingEvidence as exc:
        fault["S6"] = str(exc)
    previous_close = prior_close(db, s)
    q = dict(instrument=symbol, ts={"$gte": known, "$lt": s.at(900)})
    spot = closed_prefix(s, s.index_key, (minute_tuple(r) for r in db.candles_1m.find(q)))
    chains = snapshots(s, expiry, chain_rows(db, s, expiry, through=through)) if set(arms) != {"S6"} else {}
    result.update(spot_prefix=len(spot), cash_prefix={k: len(v) for k, v in cash.items()},
                  listed=len(terms), chain_samples=len(chains),
                  inferred_receipts=sum(c["inferred_receipt"] for c in chains.values()))
    if "S2" in arms:
        try:
            require(chains, "MISSING_REST_CHAIN")
            anchor = cycle_builder(db, s, book, previous, previous_close, known, root,
                                   result.setdefault("sensitivity", {}) if wide else None)
        except MissingEvidence as exc:
            fault["S2"] = str(exc)
    result["input_gates"] = fault
    if "S1" in arms and not chains:
        fault["S1"] = "MISSING_REST_CHAIN"
    common = dict(schema=directional.SCHEMA, symbol=symbol, session=day, master_ms=known,
                  chain_complete=True, strike_step=grid[0], volume_mode="minute_delta", **book,
                  future=dict(symbol=symbol, contract_key=fid, instrument_key=token,
                              expiry=fut_exp, front=True))
    cash_proof = basket(s, list(cash), known)
    states = {arm: {} for arm in ARMS}
    options = {}
    for m in range(570, min(through, 880)+1, 5):
        active = [arm for arm in arms if m in cuts(arm)]
        if not active:
            continue
        n = m - OPEN
        chain = chains.get(m, {})
        lag = chains.get(m - 15, {})
        day_failure = None
        if len(spot) < n:
            day_failure = "MISSING_SPOT_PREFIX"
        elif len(future) < n:
            day_failure = "MISSING_FUTURE_PREFIX"
        elif not 100 * grid[1] <= spot[n-1]["close"] <= 100 * grid[2]:
            day_failure = "OUTSIDE_LADDER"
        if not day_failure:
            atm = min(strikes, key=lambda k: (abs(k * 100 - spot[n-1]["close"]), k))
            armed = (states["S6"].get("arm") or {}).get("strike")
            bars = {fid: future[:n], s.index_key: spot[:n]}
            needed = {k: t for k, t in terms.items() if abs(t["strike"] - atm) <= 2 * grid[0] or t["strike"] == armed}
            for key, term in needed.items():
                if key not in options:
                    options[key] = option_series(db, s, term, root)
                bars[key] = options[key][:n]
        for arm in active:
            try:
                require(not day_failure, day_failure)
                require(arm not in fault, fault.get(arm))
                frame = dict(common, bars=bars, end_ms=s.at(m), received_ms=s.at(m) + GRACE_MS)
                if arm == "S6":
                    require(all(len(v) >= n for v in cash.values()), "MISSING_CASH_PREFIX")
                    frame.update(basket=cash_proof, bars={**bars, **{k: v[:n] for k, v in cash.items()}})
                elif arm == "S1":
                    delta = {k: val for k, val in chain.get("delta", {}).items()
                             if k in needed and val["side"] == terms[k]["side"]
                             and val["strike_paise"] == terms[k]["strike_paise"]}
                    require(delta, "MISSING_CHAIN_DELTA")
                    require(previous_close or m >= 615, "MISSING_PRIOR_CLOSE")
                    frame.update(prior_close=previous_close, terms=[
                        dict(t, local_delta=delta[k]) if k in delta else t for k, t in terms.items()])
                else:
                    require(chain.get("oi") and lag.get("oi"), "MISSING_CHAIN_OI_PAIR")
                    rank = chain["rank"]
                    snapshot_rank.values(s, expiry, s.at(m), frame["received_ms"], book["terms"], rank)
                    prior = {k: r for k, r in lag["oi"].items() if k in terms and
                             r["side"] == terms[k]["side"] and r["strike_paise"] == terms[k]["strike_paise"]}
                    frame.update(cycle=anchor, oi=dict(current=chain["oi"], prior=prior, ranking=rank))
                state = directional.evaluate(arm, s, m, expiry, frame, states[arm], local=True)
                states[arm] = state
                reason = state["reason"]
                if state.get("candidate"):
                    result["candidates"].append(candidate(s, m, arm, state, terms, bars, chain))
            except MissingEvidence as exc:
                reason = str(exc)
                states[arm] = {}
            record(result, arm, m, reason)


def summarize(rows):
    groups = {}
    events = []
    for symbol in STUDIES:
        for arm in ARMS:
            days = [r for r in rows if r["symbol"] == symbol and "excluded" not in r]
            if not days:
                continue
            reasons = Counter()
            for r in days:
                reasons.update(r["arms"][arm]["reasons"])
            setups = [e for r in days for e in r["candidates"] if e["strategy"] == arm]
            events.extend(setups)
            groups[f"{symbol}/{arm}"] = dict(
                regular_days=len(days), scheduled=sum(reasons.values()),
                days_evaluated=sum(r["arms"][arm]["evaluated"] > 0 for r in days),
                evaluated=sum(r["arms"][arm]["evaluated"] for r in days),
                days_past_warmup=sum(r["arms"][arm]["past_warmup"] > 0 for r in days),
                past_warmup=sum(r["arms"][arm]["past_warmup"] for r in days),
                candidates=len(setups), reasons=dict(reasons.most_common()))
    return dict(mode=LABEL, assumptions=ASSUMPTIONS, groups=groups), sorted(events, key=lambda e: e["decision_ms"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--start", default="2026-09-01")
    parser.add_argument("--end", default="2026-12-24")
    parser.add_argument("--symbol", choices=STUDIES)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--wide", action="store_true",
                        help="Separate S2 sensitivity. Freeze prior ATM +/-6, admit only complete leg histories.")
    parser.add_argument("--uri", default="mongodb://127.0.0.1:27017")
    parser.add_argument("--db", default="alphaforge")
    args = parser.parse_args()
    folder = args.root / "directional" / ("wide" if args.wide else "")
    folder.mkdir(parents=True, exist_ok=True)
    dates = trading_days_in_range(args.start, args.end)
    jobs = [(args.root, args.uri, args.db, s, day, args.resume, args.wide) for day in reversed(dates)
            for s in ([args.symbol] if args.symbol else STUDIES)]
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(replay, jobs):
            rows.append(row)
            print(row["symbol"], row["day"], row.get("blocked", "ok"), len(row["candidates"]), flush=True)
    report, events = summarize(rows)
    if args.wide:
        report["sensitivity"] = "S2 only, fixed prior ATM +/-6, omit incomplete histories. Not a live configuration."
        report["groups"] = {k: v for k, v in report["groups"].items() if k.endswith("/S2")}
        events = [e for e in events if e["strategy"] == "S2"]
        for event in events:
            event["mode"] += "_wide"
    save(folder / "summary.json", report)
    save(folder / "candidates.json", events)


if __name__ == "__main__":
    main()
