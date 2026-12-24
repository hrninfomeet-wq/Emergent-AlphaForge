"""Offline expiry diagnostics. Uses real dated bars and a **modelled** book.
Never import from a live worker. No journal, account, broker or database writes.
"""
import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from pymongo import MongoClient

from app.option_engine.config import IST, OPEN, Session
from app.option_engine.strategies import expiry as engine
from app.option_engine.terms import MissingEvidence, paise, require
from app.session_spec import OPTIONS, session_spec


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, allow_nan=False, sort_keys=True, indent=1), encoding="utf8")
    tmp.replace(path)


def rows(db, s, name, root):
    start, stop = s.at(OPEN), s.at(900)
    docs = db.candles_1m.find({"instrument": name, "ts": {"$gte": start, "$lt": stop}},
                              {"ts": 1, "open": 1, "high": 1, "low": 1, "close": 1})
    values = {r["ts"]: [r[f] for f in ("open", "high", "low", "close")] for r in docs}
    path = root / "support" / name / (s.day + ".json")
    if name == "INDIAVIX" and path.exists():
        data = json.loads(path.read_text())
        require(name == "INDIAVIX" and data["instrument_key"] == "NSE_INDEX|India VIX"
                and data["day"] == s.day, "WRONG_VIX")
        for r in data["candles"]:
            ts = int(datetime.fromisoformat(r[0]).timestamp()*1000)
            if start <= ts < stop:
                values.setdefault(ts, r[1:5])
    result = {}
    for minute in range(OPEN + 1, 901):
        r = values.get(s.at(minute - 1))
        if r:
            o, h, l, c = map(paise, r)
            if 0 < l <= min(o, c) <= max(o, c) <= h:
                result[minute] = o, h, l, c
    return result


def opening(s, spot, vix):
    require(all(t in spot for t in range(OPEN+1, 841)), "SPOT_HISTORY_GAP")
    require(835 in vix and 840 in vix, "VIX_HISTORY_GAP")
    bars = [spot[m] for m in range(OPEN+1, 836)]
    return dict(open_paise=bars[0][0], high_paise=max(b[1] for b in bars),
                low_paise=min(b[2] for b in bars), close_paise=bars[-1][3],
                pre_close_paise=spot[840][3], minutes=len(bars), complete=True,
                start_ms=s.at(OPEN), end_ms=s.at(835), received_ms=s.at(835),
                pre_end_ms=s.at(840), pre_received_ms=s.at(840),
                vix_bps=vix[835][3], vix_ms=s.at(835))


def dated(s, key):
    parts = key.split("|")
    require(len(parts) in (2, 3) and parts[0] == s.study.segment and parts[1].isdigit()
            and (len(parts) == 2 or parts[2] in (s.day, datetime.fromisoformat(s.day).strftime("%d-%m-%Y"))),
            "WRONG_CONTRACT_DATE")
    return "|".join(parts[:2])


def ladder(db, s, root):
    terms, pins = {}, {}
    docs = list(db.option_contracts.find({"underlying": s.symbol, "expiry_date": s.day}))
    more = root / "options" / f"{s.symbol}-{s.day}.terms.json"
    if more.exists():
        docs.extend(json.loads(more.read_text()))
    for r in docs:
        require(r["underlying"] == s.symbol and r["expiry_date"] == s.day, "WRONG_UNDERLYING")
        token = dated(s, r["instrument_key"])
        cid = token + "|" + s.day
        strike, side = paise(r["strike"]), r["side"]
        t = dict(contract_key=cid, instrument_key=token, side=side, strike_paise=strike,
                 lot_size=r["lot_size"], tick_paise=5)
        require(terms.setdefault(cid, t) == t and pins.setdefault((strike, side), cid) == cid,
                "AMBIGUOUS_CONTRACT")
    return terms


def option_rows(db, s, terms, root):
    """Use only expiry-session data. Resolve reused exchange tokens by dated strike and side."""
    lo, hi = s.at(839), s.at(920)
    quotes = {}
    fields = ("open", "high", "low", "close")
    def add(t, ts, prices, vol, oi):
        if not lo <= ts < hi:
            return
        minute, remainder = divmod(ts-s.at(0), 60000)
        require(not remainder, "MISALIGNED_OPTION")
        key = minute + 1, t["contract_key"]
        row = (*map(paise, prices), vol, oi)
        if quotes.setdefault(key, row) != row:
            quotes[key] = None  # ambiguous inputs cannot be used
    tokens = [t["instrument_key"] for t in terms.values()]
    suffix = datetime.fromisoformat(s.day).strftime("%d-%m-%Y")
    cursor = db.options_1m.find(
        {"instrument_key": {"$in": tokens + [t+"|"+suffix for t in tokens]},
         "underlying": s.symbol, "expiry_date": s.day, "ts": {"$gte": lo, "$lt": hi}},
        {f: 1 for f in (*fields, "instrument_key", "contract_key", "ts", "side", "strike", "volume", "oi")})
    for r in cursor:
        cid = dated(s, r["instrument_key"]) + "|" + s.day
        t = terms[cid]
        require((r["side"], paise(r["strike"])) == (t["side"], t["strike_paise"])
                and r.get("contract_key", cid) == cid, "WAREHOUSE_IDENTITY_MISMATCH")
        add(t, r["ts"], [r[k] for k in fields], r.get("volume"), r.get("oi"))
    path = root / "options" / f"{s.symbol}-{s.day}.json"
    if path.exists():
        for cid, series in json.loads(path.read_text()).items():
            require(cid in terms, "SUPPLEMENT_IDENTITY_MISMATCH")
            for r in series:
                ts = datetime.fromisoformat(r[0])
                require(ts.date().isoformat() == s.day and ts.utcoffset() == IST.utcoffset(None),
                        "SUPPLEMENT_DATE_MISMATCH")
                add(terms[cid], int(ts.timestamp()*1000), r[1:5], r[5], r[6])
    result = {}
    for (m, cid), r in quotes.items():
        if r:
            result.setdefault(m, {})[cid] = r
    return result


def proxy_frame(s, m, spot, vix, opening_row, terms, prices, ticks):
    """Simulated same-close clocks, one lot depth and spread. No true tick/field timing implied."""
    require(m in spot and m in vix, "INDEX_OR_VIX_GAP")
    end = s.at(m)
    frame = dict(symbol=s.symbol, session=s.day, expiry=s.day, variant="close",
                 received_ms=end, end_ms=end, opening=opening_row, spot_ms=end,
                 spot_paise=spot[m][3], vix_ms=end, vix_bps=vix[m][3], universe_complete=True,
                 master_ms=s.at(OPEN), terms=list(terms.values()), books={}, bars={},
                 expiry_ms=s.at(session_spec(s.day, OPTIONS, index_expiry=s.day).close_min))
    for cid, (o, h, low, c, vol, oi) in prices.get(m, {}).items():
        t = terms[cid]
        if not (0 < low <= min(o, c) <= max(o, c) <= h and vol and vol > 0 and int(vol) == vol):
            continue
        frame["bars"][cid] = dict(start_ms=end-60000, end_ms=end, received_ms=end, final=True,
                                 open_paise=o, high_paise=h, low_paise=low, close_paise=c, volume=int(vol))
        delta = ticks*t["tick_paise"]
        frame["books"][cid] = dict(bid_paise=c-delta, ask_paise=c+delta, bid_qty=t["lot_size"],
                                   ask_qty=t["lot_size"], received_ms=end, quote_ms=end,
                                   oi=int(oi) if oi and oi>0 and int(oi)==oi else None, oi_ms=end)
    return frame

def hold_original_pair(s, m, frame, prior):
    """Sensitivity only. Preserve the original pair at the four S3 rescan boundaries."""
    if m not in (850, 860, 870, 880):
        return engine.evaluate("S3", s, m, s.day, frame, prior)
    end = s.at(m)
    require(prior["minute"] == m-1 and frame["received_ms"] == end, "EXPIRY_SEQUENCE_GAP")
    history = {}
    for side, term in prior["pair"].items():
        bar = frame["bars"].get(term["contract_key"])
        history[side] = engine._observe(term, bar, end, end, prior["history"][side])
    state = dict(name="S3", scope=s.key, minute=m, variant="close", opening=prior["opening"],
                 pair=prior["pair"], history=history)
    try:
        require(frame["vix_bps"] <= 1550, "VIX_VETO")
        for term in state["pair"].values():
            engine._book(term, frame["books"].get(term["contract_key"]), end)
        return engine._s3(s, frame, prior, state)
    except MissingEvidence as exc:
        return dict(state, reason=str(exc))


def run_arm(s, arm, op, spot, vix, terms, prices, ticks, *, hold=False):
    last, seen, signals, reasons = {}, set(), [], Counter()
    resets = warm = longest = 0
    terminal = None
    for m in range(engine.START, engine.STOP[arm]):
        try:
            frame = proxy_frame(s, m, spot, vix, op, terms, prices, ticks)
            if hold:
                assert arm == "S3"
                current = hold_original_pair(s, m, frame, last)
            else:
                current = engine.evaluate(arm, s, m, s.day, frame, last)
        except MissingEvidence as exc:
            current = dict(reason=str(exc))
        reasons[current["reason"]] += 1
        if "pair" not in current:
            terminal = dict(minute=m, reason=current["reason"])
            break  # later sequence errors descend from this loss
        if last and last["pair"] != current["pair"]:
            resets += 1
        n = min((len(h.get("bars", [])) for h in current["history"].values()), default=0)
        longest = max(longest, n)
        warm += int(all(h.get("prior_volume") for h in current["history"].values()))
        last = current
        signal = last.get("candidate")
        if signal and signal["side"] not in seen:
            seen.add(signal["side"])
            t = terms[signal["contract_key"]]
            signals.append(dict(strategy=arm, symbol=s.symbol, day=s.day, expiry=s.day, decision_ms=s.at(m),
                                strike=t["strike_paise"]/100, lot_size=t["lot_size"], tick_paise=t["tick_paise"],
                                instrument_key=t["instrument_key"], premium_paise=prices[m][t["contract_key"]][3],
                                model_ticks=ticks, reason=current["reason"],
                                structural_stop_paise=last.get("swing_stop_paise", 0), **signal))
    return dict(reasons=dict(reasons), terminal=terminal, resets=resets, longest=min(20, longest),
                warm_minutes=warm, signals=signals)


def study(db, s, root):
    row = dict(symbol=s.symbol, day=s.day, model="candle_proxy", arms={})
    require(s.regular, "NONREGULAR")
    spot = rows(db, s, s.symbol, root)
    vix = rows(db, s, "INDIAVIX", root)
    op = opening(s, spot, vix)
    row.update(range_bps=round((op["high_paise"]-op["low_paise"])*10000/op["open_paise"], 4),
               vix_bps=op["vix_bps"], pre_vix_bps=vix[840][3])
    for arm in engine.STOP:
        try:
            engine._opening(s, arm, op, s.at(840))
            require(vix[840][3] <= 1550, "VIX_VETO")
            row["arms"][arm] = dict(filter="PASS")
        except MissingEvidence as exc:
            row["arms"][arm] = dict(filter=str(exc))
    if any(r["filter"] == "PASS" for r in row["arms"].values()):
        try:
            terms = ladder(db, s, root)
            prices = option_rows(db, s, terms, root)
            row.update(terms=len(terms), contracts_at_cut=len(prices.get(840, {})))
            for arm, record in row["arms"].items():
                if record["filter"] != "PASS":
                    continue
                for ticks in (1, 2):
                    record[str(ticks)] = run_arm(s, arm, op, spot, vix, terms, prices, ticks)
                if arm == "S3":
                    record["hold_pair"] = run_arm(s, arm, op, spot, vix, terms, prices, 1, hold=True)
        except MissingEvidence as exc:
            row["data_error"] = str(exc)
    return row


def archived(db, s, minute, keys):
    """Keep the two retained tick sources independent. Require real provider and ingestion clocks."""
    from app.option_engine import expiry_data
    end = s.at(minute) + (0 if minute == 835 else 10000)
    times = {"$gte": end-5000, "$lte": end}
    where = dict(instrument_key={"$in": sorted(keys)}, source="upstox_ws_v3",
                 ts=times, ingest_ts=times)
    for collection in ("ticks", "tick_archive"):
        ticks = list(db[collection].find(where, expiry_data.FIELDS))
        yield collection, expiry_data.latest(ticks, keys, end)


def quote_audit(db, s, root, row):
    """Necessary evidence only. A tick hit alone never proves a valid historical trade."""
    from app.option_engine import expiry_data
    vix = expiry_data.VIX
    first = {name: vix in ticks for name, ticks in archived(db, s, 835, {vix})}
    result = dict(filter_vix=first, opening={}, candidates=[])
    if not any(first.values()):
        return result
    terms = ladder(db, s, root)
    keys = {t["instrument_key"] for t in terms.values()} | {vix, s.index_key}
    for name, ticks in archived(db, s, 840, keys):
        tab = dict(spot=s.index_key in ticks, vix=vix in ticks)
        result["opening"][name] = tab
        if not (first[name] and tab["spot"] and tab["vix"]):
            continue
        books = expiry_data._books([dict(t, expiry=s.day) for t in terms.values()], ticks)
        frame = dict(books=books, spot_paise=paise(ticks[s.index_key]["last_price"]))
        for arm in engine.STOP:
            try:
                pair = engine._scan(arm, s, frame, terms, s.at(840)+10000)
                tab[arm] = [p["contract_key"] for p in pair.values()]
            except MissingEvidence as exc:
                tab[arm] = str(exc)
    return result


def inspect_ticks(db, folder, root, results, signals):
    checks = {}
    for r in results:
        s = Session(r["symbol"], r["day"])
        checks[s.key] = quote_audit(db, s, root, r)
    from app.option_engine import expiry_data
    for e in signals:
        s = Session(e["symbol"], e["day"])
        m = (e["decision_ms"]-s.at(0))//60000
        t = dict(e, expiry=s.day)
        key = e["contract_key"]
        item = dict(contract=key, minute=m)
        for source, ticks in archived(db, s, m, {e["instrument_key"]}):
            book = expiry_data._books([t], ticks).get(key)
            try:
                engine._book(t, book, s.at(m)+10000)
                item[source] = dict(bid=book["bid_paise"], ask=book["ask_paise"],
                                    oi_ms=book.get("oi_ms"))
            except MissingEvidence as exc:
                item[source] = str(exc)
        checks[s.key]["candidates"].append(item)
    write(folder/"archived.json", checks)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--first", default="2024-11-25")
    p.add_argument("--last", default="2026-12-24")
    p.add_argument("--ticks", action="store_true", help="audit retained quote evidence separately")
    p.add_argument("--resume", action="store_true", help="reuse dated files for the same code and inputs")
    args = p.parse_args()
    folder = args.root / "expiry"
    folder.mkdir(parents=True, exist_ok=True)
    db = MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3000).alphaforge
    results, signals = [], []
    for symbol in ("NIFTY", "SENSEX"):
        dates = db.option_contracts.distinct("expiry_date", {"underlying": symbol,
            "expiry_date": {"$gte": args.first, "$lte": args.last}})
        for day in sorted(dates, reverse=True):
            path = folder / f"{symbol}-{day}.json"
            if args.resume and path.exists():
                row = json.loads(path.read_text())
            else:
                try:
                    row = study(db, Session(symbol, day), args.root)
                except MissingEvidence as exc:
                    row = dict(symbol=symbol, day=day, data_error=str(exc), arms={})
                write(path, row)
            results.append(row)
            for record in row["arms"].values():
                signals.extend(record.get("1", {}).get("signals", []))
            if len(results) % 10 == 0:
                print(symbol, day, len(results), len(signals), flush=True)
    write(folder/"summary.json", results)
    write(folder/"candidates.json", signals)
    if args.ticks:
        inspect_ticks(db, folder, args.root, results, signals)
    print(len(results), "expiries", Counter(s["strategy"] for s in signals))


if __name__ == "__main__":
    main()
