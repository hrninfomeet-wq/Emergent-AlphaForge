"""Post-pin S5 resilience. Local read-only research, no live writes or order path.

Compare the archived one-minute proxy with the same reducer exposed to one
observed dropped-batch schedule. The mask is a sensitivity, not an estimate of
future feed reliability. Quote checks never impute exchange or receipt clocks.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path

from pymongo import MongoClient

from app.option_engine import expiry_data, market_inputs, observer, policy, simulation, tick_levels
from app.option_engine.config import COLLECTION, END, GRACE_MS, MINUTE, REFERENCE, SHARED_JOURNAL, STUDIES, Session
from app.option_engine.evidence import index_bar, option_bar
from app.option_engine.strategies.s5 import advance
from app.option_engine.terms import MissingEvidence, paise, require, stamp
from scripts import astra_history_s5 as history
from scripts.astra_history_recorded import corroboration


def quote_result(rows, term, cutoff):
    """Latest qualifying book at decision, then observable ask within the price cap.

    Never carry forward an older valid book over a newer invalid book. Require
    sufficient visible quantity for the same dated lot at both timestamps.
    """
    cfg = policy.settings()
    key = term["instrument_key"]
    lot, tick = term["lot_size"], term["tick_paise"]
    slip = cfg["slippage_ticks"] * tick

    def book(now):
        observed = expiry_data.latest([r for r in rows if r["ingest_ts"] <= now], {key}, now).get(key)
        q = tick_levels.book_for(term, observed) if observed else None
        q = simulation.quote(q, term, now, cfg)
        if q and min(q["ask_qty"], q["bid_qty"]) >= lot:
            return q

    initial = book(cutoff)
    if not initial:
        return "NO_DECISION_BOOK"
    limit = initial["ask_paise"] + slip + 2*tick
    seen = False
    for now in sorted({r["ingest_ts"] for r in rows if cutoff < r["ingest_ts"] <= cutoff+3000}):
        q = book(now)
        if q and q["received_ms"] == now and q["quote_ms"] >= cutoff+cfg["delay_ms"]:
            seen = True
            if q["ask_paise"] + slip <= limit:
                return "OFFER_IN_LIMIT"
    return "ABOVE_LIMIT" if seen else "NO_DELAYED_BOOK"


def archive(db, term, cutoff):
    if cutoff is None:
        return {"ticks": "NO_CONSENSUS", "tick_archive": "NO_CONSENSUS"}
    interval = {"$gte": cutoff-5000, "$lte": cutoff+3000}
    query = dict(source="upstox_ws_v3", instrument_key=term["instrument_key"],
                 ts=interval, ingest_ts=interval)
    result = {}
    for collection in ("ticks", "tick_archive"):
        rows = list(db[collection].find(query).limit(4097))
        require(len(rows) <= 4096, "OVERFLOW")
        result[collection] = quote_result(rows, term, cutoff)
    return result


def spec(key, side, strike, lot):
    token, expiry = key.rsplit("|", 1)
    return dict(instrument_key=token, expiry=expiry, contract_key=key, side=side,
                strike=strike, lot_size=lot, tick_paise=history.TICK)


def fallback_audit(db, s, lost, pins):
    """Could the point-in-time warehouse alone replace the dropped bundle?"""
    times = [s.at(m-1) for m in lost if REFERENCE < m < END]
    spot = {r["ts"]: r for r in db.candles_1m.find({"instrument": s.symbol, "ts": {"$in": times}})}
    legs = defaultdict(list)
    for t in pins.values():
        key = t["instrument_key"]
        expiry = date.fromisoformat(t["expiry"]).strftime("%d-%m-%Y")
        query = {"instrument_key": {"$in": [key, key+"|"+expiry]},
                 "expiry_date": t["expiry"], "underlying": s.symbol, "ts": {"$in": times}}
        for r in db.options_1m.find(query).hint([("instrument_key", 1), ("ts", 1)]):
            legs[key, r["ts"]].append(dict(r, instrument_key=key))
    available = Counter()
    for ts in times:
        when = ts + MINUTE + GRACE_MS
        try:
            index_bar(s, spot.get(ts), ts, when)
            valid = True
        except MissingEvidence:
            valid = False
        count = 0
        for t in pins.values():
            rows = legs[t["instrument_key"], ts]
            if len(rows) == 1:
                try:
                    option_bar(s, t, rows[0], ts, when)
                    count += 1
                except MissingEvidence:
                    pass
        available[f"spot_{int(valid)}_legs_{count}"] += 1
    return dict(available)


def retained_pair(s, minute, row, pins):
    """Historical overlap only. A retained cycle document does not prove live visibility."""
    end = s.at(minute)
    receipt = stamp(row.get("received_ms"))
    if not (set(pins) == {"CE", "PE"} and row.get("_id") == market_inputs._key(s, minute, archive=True)
            and row.get("symbol") == s.symbol and row.get("session") == s.day
            and row.get("minute") == minute and row.get("source") == market_inputs.SOURCE
            and s.at(0) <= stamp(row.get("master_ms")) <= end
            <= stamp(row.get("requested_ms")) <= receipt <= end+GRACE_MS):
        return False
    for side, pin in pins.items():
        key = pin["contract_key"]
        bar = row.get("bars", {}).get(key) or {}
        o, high, low, c = (stamp(bar.get(k)) for k in ("open", "high", "low", "close"))
        if not (row.get("expiry") == pin["expiry"] and key == pin["instrument_key"]+"|"+pin["expiry"]
                and row.get("identities", {}).get(key) == [side, paise(pin["strike"])]
                and key not in row.get("gaps", {}) and bar.get("key") == key
                and bar.get("end_ms") == end and bar.get("received_ms") == receipt
                and bar.get("final") is True and stamp(bar.get("volume")) > 0
                and 0 < low <= min(o, c) <= max(o, c) <= high
                and all(v % history.TICK == 0 for v in (o, high, low, c))):
            return False
    return True


def cache_opportunities(db, s, failures, pins):
    keys = [market_inputs._key(s, m, archive=True) for m in failures]
    counts, lags = Counter(), []
    rows = list(db[market_inputs.BOOKS].find({"_id": {"$in": keys}}))
    for row in rows:
        m = row.get("minute")
        if m in failures and retained_pair(s, m, row, pins):
            counts[failures[m]] += 1
            lags.append(row["received_ms"] - s.at(m))
    return dict(retained_rows=len(rows), paired_by_capture_error=dict(counts),
                min_lag_ms=min(lags, default=None), max_lag_ms=max(lags, default=None))


def recorded(db, s):
    journal = db[COLLECTION].find_one({"_id": s.key})
    require(journal, "MISSING_S5_JOURNAL")
    lanes = [db[SHARED_JOURNAL].find_one({"_id": observer.identity(s, local=flag)},
             {"steps.result.minute": 1, "steps.result.decision_ms": 1}) for flag in (False, True)]
    lost, triggers, causes = {}, [], Counter()
    state = None
    for row in journal["steps"]:
        packet = row["packet"]
        state, events = advance(s, state, packet)
        require(events == row["events"], "S5_JOURNAL_DIVERGENCE")
        if packet.get("error"):
            reasons = set(packet.get("capture", {}).get("issues", {}).values())
            reason = ",".join(sorted(reasons)) if reasons else packet["error"]
            lost[packet["minute"]] = reason
            causes[reason] += 1
        for event in events:
            if event["kind"] == "signal":
                pin = state["pins"][event["side"]]
                term = spec(pin["contract_key"], pin["side"], pin["strike"], pin["lot_size"])
                cutoff = corroboration(event, *lanes)
                triggers.append(dict(id=event["id"], cutoff=archive(db, term, cutoff),
                                     own_clock=archive(db, term, event["decision_ms"])))
    return dict(signals=triggers, errors=dict(causes), packets=len(journal["steps"]),
                warehouse=fallback_audit(db, s, lost, state["pins"]),
                cycle_cache=cache_opportunities(db, s, lost, state["pins"])), set(lost)


def post_pin(s, terms, data, spot, blocked):
    """Apply the unchanged S5 reducer after the already tested opening selection."""
    pins = {}
    for key, t in terms.items():
        anchor = data[key][REFERENCE-1][0]["close_paise"]
        require(s.study.band[0] <= anchor <= s.study.band[1], "WRONG_REFERENCE")
        pins[t["side"]] = dict(t, base_paise=anchor, opening_id=f"{s.key}:{REFERENCE}:{t['side']}:opening",
                               above=False, used=False)
    require(set(pins) == {"CE", "PE"}, "PAIR_INCOMPLETE")
    state = dict(last=REFERENCE, source=history.MODE, done=False, pins=pins)
    rows = []
    for m in range(REFERENCE+1, END):
        packet = history.reference(s, m, spot, data, terms)
        if m in blocked:
            packet = dict(minute=m, decision_ms=s.at(m)+GRACE_MS, error="OBSERVED_BATCH_DROP")
        state, events = advance(s, state, packet)
        signals = [e for e in events if e["kind"] == "signal"]
        require(len(signals) <= 1, "CONFLICTING_SIGNALS")
        for event in signals:
            key = event["evidence"]["contract_key"]
            path = {k: v[1] for k, v in data[key].items()}
            outcome = history.price(s, m, path, terms[key]["lot_size"], 1)
            rows.append(dict(id=event["id"], key=key, premium=event["premium"], outcome=outcome))
        if state["done"]:
            break
    return rows


def replay(db, day, listing, folder, mask):
    s = Session(day["symbol"], day["day"])
    terms = history.terms_for(s, listing)
    extra = history.supplement(s, terms, folder)
    pair = {k: terms[k] for k in day["pins"].values()}
    data = history.Minutes(db, s, terms, extra).load(pair, REFERENCE-1, history.EXIT)
    spot = {(r["ts"]-s.at(0))//MINUTE: r["close"] for r in db.candles_1m.find(
        {"instrument": s.symbol, "ts": {"$gte": s.at(REFERENCE), "$lt": s.at(END)}}, {"ts": 1, "close": 1})}
    clean = post_pin(s, pair, data, spot, set())
    reference = [dict(id=r["id"], key=r["key"], premium=r["premium"], outcome=r["base_cost"])
                 for r in day["signals"]]
    require(clean == reference, "BASELINE_DRIFT")
    masked = post_pin(s, pair, data, spot, mask)
    alternate = {r["key"]: r for r in masked}
    rows = []
    for trade in day["signals"]:
        k = trade["key"]
        path = {m: entry[1] for m, entry in data[k].items()}
        term = dict(pair[k], tick_paise=history.TICK)
        later = history.price(s, trade["minute"]+1, path, trade["lot"], 1)
        row = dict(day=s.day, dte=day["dte"], base=trade["base_cost"], stress=trade["dynamic_stress"],
                   late=later, mask=alternate.pop(k, None), id=trade["id"],
                   quotes=archive(db, term, s.at(trade["minute"])+GRACE_MS))
        rows.append(row)
    require(not alternate, "UNEXPECTED_MASK_ONLY_CROSSING")
    return rows


def stats(rows):
    by_day = defaultdict(int)
    amounts = []
    for day, outcome in rows:
        if outcome and outcome["state"] == "PRICED":
            value = outcome["net_paise"]
            amounts.append(value)
            by_day[day] += value
    return dict(triggers=sum(bool(outcome) for _, outcome in rows), priced=len(amounts),
                wins=sum(v > 0 for v in amounts), net_inr=sum(amounts)/100,
                without_best_session_inr=(sum(amounts)-max(by_day.values()))/100 if by_day else None)


def summarize(rows):
    groups = {label: stats([(r["day"], r[label]) for r in rows]) for label in ("base", "late", "stress")}
    groups["drop_schedule"] = stats([(r["day"], (r["mask"] or {}).get("outcome")) for r in rows])
    groups["same_trigger"] = sum((r["mask"] or {}).get("id") == r["id"] for r in rows)
    groups["books"] = {k: dict(Counter(r["quotes"][k] for r in rows)) for k in ("ticks", "tick_archive")}
    return groups


def study(db, root, symbol):
    recorded_days = {}
    recorded_days["2026-12-23"], _ = recorded(db, Session(symbol, "2026-12-23"))
    recorded_days["2026-12-24"], mask = recorded(db, Session(symbol, "2026-12-24"))
    require(REFERENCE not in mask and mask, "INVALID_POST_PIN_MASK")
    listing = list(db.option_contracts.find({"underlying": symbol, "expiry_date": {
        "$gte": "2026-09-01", "$lte": "2027-01-14"}}))
    folder = root/"evaluation"/"options"
    for f in folder.glob(f"{symbol}-*.terms.json"):
        for term in json.loads(f.read_text(encoding="utf-8-sig")):
            term.setdefault("underlying_key", Session(symbol, term["expiry_date"]).index_key)
            listing.append(term)
    rows = []
    days = [json.loads(p.read_text()) for p in sorted((root/"evaluation"/"s5").glob(f"{symbol}-20??-??-??.json"))]
    pinned = [d for d in days if "pins" in d]
    for day in pinned:
        rows.extend(replay(db, day, listing, folder, mask))
    require(len(rows) == sum(len(d["signals"]) for d in days), "UNCHECKED_TRIGGERS")
    groups = {"all": summarize(rows)}
    for dte in sorted({r["dte"] for r in rows}):
        groups[f"DTE{dte}"] = summarize([r for r in rows if r["dte"] == dte])
    for label, dec in [("Sep_Nov", False), ("Dec", True)]:
        groups[label] = summarize([r for r in rows if (r["day"] >= "2026-12-01") == dec])
    masked_ids = [r["mask"]["id"] for r in rows if r["mask"] and r["day"] == "2026-12-24"]
    return dict(sessions=len(days), pinned=len(pinned), groups=groups, recorded=recorded_days,
                masked_ids=masked_ids,
                same_as_recorded=masked_ids == [r["id"] for r in recorded_days["2026-12-24"]["signals"]],
                proxy_offers=[r["id"] for r in rows if "OFFER_IN_LIMIT" in r["quotes"].values()])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("history", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False, serverSelectionTimeoutMS=3000) as client:
        for symbol in STUDIES:
            result = study(client.alphaforge, args.history, symbol)
            history.write(args.output/f"{symbol}.json", dict(
                assumptions=["Conditional on historical pinned pairs. Not a fill or live portfolio.",
                             "Warehouse checks use candles_1m and options_1m only. Cycle cache overlap is descriptive.",
                             "Absent cache rows may have expired. A stored pair does not establish live visibility.",
                             "late adds one minute of entry delay. stress recomputes the full path with two ticks.",
                             "drop_schedule reuses the 24 Dec failed batch minutes on every studied day.",
                             "Books at proxy close plus 10 seconds are independent from recorded shared cutoffs."],
                **result))
            print(symbol, result["groups"]["all"], flush=True)


if __name__ == "__main__":
    main()
