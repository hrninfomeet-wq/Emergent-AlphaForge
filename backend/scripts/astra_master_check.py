"""One read-only ASTRA heartbeat. Run inside the backend with python -B - [--session YYYY-MM-DD].

The default is today's regular session until segment close, then the next
regular date. Save individual JSON samples before the session cache expires.
No broker, account, order, configuration or database writes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from tempfile import NamedTemporaryFile

from pymongo import MongoClient

from app.nse_calendar import is_trading_day
from app.option_engine import config
from app.option_engine.config import GRACE_MS, IST, MINUTE, OPEN, REFERENCE, SHARED_JOURNAL, STUDIES, Session
from app.option_engine.diagnostics import category
from app.option_engine.local_fields import MODE
from app.option_engine.market import BOOKS, discard_after
from app.option_engine import flow_shadow, latency, market_inputs
from app.option_engine.observer import STOP, identity
from app.option_engine.policy import ARMS, WINDOWS
from app.option_engine.strategies.expiry import FILTER
from app.session_spec import OPTIONS, session_spec


def regular(day):
    return is_trading_day(day) and Session("NIFTY", day).regular and session_spec(day, OPTIONS).close_min >= STOP


def next_session(now):
    local = now.astimezone(IST)
    for offset in range(32):
        day = (local.date() + timedelta(days=offset)).isoformat()
        if regular(day) and (offset or local.hour * 60 + local.minute < session_spec(day, OPTIONS).close_min):
            return day
    raise ValueError("no regular session")


def hm(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"


def get(path):
    # Loopback app projections only. Never forward response bodies or exception text.
    conn = HTTPConnection("127.0.0.1", 8001, timeout=4)
    try:
        conn.request("GET", "/api/" + path, headers={"Cache-Control": "no-store"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("projection unavailable")
        payload = json.loads(response.read(4_000_000))
        if not isinstance(payload, dict):
            raise ValueError("invalid projection")
        return payload
    finally:
        conn.close()


def select(obj, *fields):
    return {k: obj[k] for k in fields if k in obj}


def feed_now():
    result = {}
    for path, fields in (
        ("upstox/status", ("connected", "expired")),
        ("upstox/stream/status", ("running", "connected", "mode", "last_tick_age_s", "instrument_count")),
        ("live-feed/health", ("state", "roller_running", "candles_fresh")),
    ):
        try:
            result[path] = select(get(path), *fields)
        except Exception:
            result[path] = {"unavailable": True}
    return result


def expiry_window(db, s, minute):
    """Only the fixed VIX filter and latest due cut. Missing cache is not a failed rule."""
    from app.option_engine.expiry_data import VIX, latest
    from app.option_engine.quote_window import _key as window_key

    windows = {}
    cuts = [FILTER]
    if minute >= WINDOWS["S3"][0]:
        cuts.append(min(STOP - 1, minute))
    for m in cuts:
        cutoff = s.at(m) + (0 if m == FILTER else GRACE_MS)
        doc = db[BOOKS].find_one({"_id": window_key(s, cutoff), "symbol": s.symbol, "session": s.day,
                                  "expiry": s.day, "cutoff": cutoff}, {"keys": 1, "ticks": 1}, max_time_ms=1500)
        if not doc:
            windows[hm(m)] = {"cached": False}
            continue
        ticks = latest(doc["ticks"], set(doc["keys"]), cutoff)
        terms = [v for k, v in ticks.items() if k.startswith(s.study.segment + "|")
                 and v.get("contract_key") == k + "|" + s.day]
        depth = sum(0 < (v.get("best_bid_price") or 0) <= (v.get("best_ask_price") or 0) for v in terms)
        windows[hm(m)] = dict(cached=True, vix=VIX in ticks, spot=s.index_key in ticks,
                              options=len(terms), two_sided=depth)
    return windows


def projection(s, kind):
    data = get(f"option-engine/lab/{kind}?symbol={s.symbol}&session={s.day}")
    if data.get("symbol") != s.symbol or data.get("session") != s.day:
        raise ValueError("wrong session")
    return data


def opening(s, expiry):
    cov = projection(s, "coverage")
    if cov.get("expiry") != expiry or not expiry:
        raise ValueError("wrong expiry")
    rows = cov.get("opening") or []
    valid = [r for r in rows if r.get("reason") == "VALID" and r.get("bar_ms") == s.at(REFERENCE - 1)
             and r.get("deadline_ms") == s.at(REFERENCE) + GRACE_MS
             and s.at(REFERENCE) <= (r.get("received_ms") or 0) <= s.at(REFERENCE) + GRACE_MS
             and r.get("contract_key", "").endswith("|" + expiry)]
    return dict(frozen=len(rows), valid_open=len({r["contract_key"] for r in valid}),
                opening_sides=dict(Counter(r["side"] for r in valid)),
                **select(cov, "slots", "complete", "expected", "valid", "issues", "recovered", "status"))


def calls(s, view, expiry):
    updates = view.get("tick_updates", {})
    receipts = []
    for event in view.get("events", []):
        if event["kind"] != "signal":
            continue
        if not (expiry and event["expiry"] == expiry and event["symbol"] == s.symbol
                and event["session"] == s.day and event["id"] == event["signal_id"]
                and event["contract_key"] == event["instrument_key"] + "|" + expiry):
            raise ValueError("bad receipt")
        tick = updates.get(event["id"], {})
        record = select(event, "strategy", "mode", "side", "decision_ms", "variant")
        if tick.get("contract_key") == event["contract_key"] and tick.get("signal_id") == event["id"]:
            record["bids"] = select(tick, "samples", "status", "gaps", "active", "through_ms", "gap_reason")
        else:
            record["bids"] = {"status": "UNAVAILABLE"}
        receipts.append(record)
    return receipts


def readiness_summary(status):
    """Retain pre-open failures and retry clocks, excluding raw receipts and provider details."""
    def numbers(obj, *fields):
        return {k: v for k, v in select(obj, *fields).items() if type(v) is int and 0 <= v < 2**53}

    result = select(status, "master", "preopen_cycle", "fixed_cash", "daily_cash", "cycle", "basket",
                    "local", "subscribed", "oi_pairs", "s2_quote_limit_exceeded")
    daily = status.get("daily")
    if isinstance(daily, dict):
        codes = select(daily, "status", "master", "upstox", "cycle", "basket", "s2_reserve")
        summary = {k: v for k, v in codes.items()
                   if isinstance(v, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", v)}
        summary.update(numbers(daily, "checked_ms", "master_failed_ms", "next_retry_ms", "prior_sessions",
                               "cycle_keys", "missing_histories", "member_count"))
        reserve = daily.get("s2_reserve")
        if isinstance(reserve, dict):
            summary["s2_reserve"] = numbers(reserve, "selected", "usable", "deferred")
        result["daily"] = summary
    return result


def shadow_summary(events, samples, now):
    """Compare immutable producer IDs once. Browser paints and daily reruns are not new cases."""
    by_id = {r["_id"]: r for r in samples}
    totals = Counter()
    lanes = {"premium": Counter(), "book": Counter()}
    signals, missing = [], []
    matched = complete = missing_depth = 0
    for e in events:
        key = e["event_id"]
        totals[e["kind"]] += 1
        row = by_id.pop(key, None)
        status = None
        if row and (not row.get("observation_only") or any(
                row.get(k) != e.get(k) for k in ("contract", "decision_ms", "strategy", "mode", "kind"))):
            row, status = None, "MISMATCH"
        elif not row:
            status = "PENDING" if now - e["available_ms"] < 30_000 else "MISSING"
        if row:
            matched += 1
            no_depth = row["book"]["state"] == "OBSERVED" and row["book"].get("depth") is None
            missing_depth += no_depth
            complete += all(row[lane]["state"] == "OBSERVED" for lane in lanes)
        elif status != "PENDING":
            missing.append(key)
        for lane in lanes:
            lanes[lane][row[lane]["state"] if row else status] += 1
        if e["kind"] == "signal":
            signal = select(e, "event_id", "decision_ms", "strategy", "mode", "contract")
            signal.update(select(row, "premium", "book", "measured_ms") if row else {"state": status})
            signals.append(signal)
    state = ("NO_CANDIDATES" if not totals else "COMPLETE" if complete == sum(totals.values()) and not missing_depth
             else "PARTIAL" if matched else "NO_SAMPLES" if missing else "PENDING")
    return dict(state=state, candidates=dict(totals), matched=matched, both_observed=complete,
                premium=dict(lanes["premium"]), book=dict(lanes["book"]), missing_depth=missing_depth,
                signals=signals,
                missing=len(missing), missing_ids=missing[:20], unmatched_samples=len(by_id))


def shadow_check(db, s, now):
    scope = dict(session=s.day, symbol=s.symbol)
    query = flow_shadow.candidates(s.day, symbol=s.symbol, available_ms={"$lte": now})
    events = db[latency.COLLECTION].find(query).max_time_ms(1500)
    rows = db[flow_shadow.COLLECTION].find(dict(scope, measured_ms={"$lte": now})).max_time_ms(1500)
    return shadow_summary(events, rows, now)


def checkpoint(db, s, now):
    ms = int(now.timestamp() * 1000)
    # Leave time for the delayed S5 and shared observer commits before declaring any hole.
    minute = (ms - s.at(0) - 30_000) // MINUTE
    future = ms < s.at(0)
    errors = []
    view = {}
    result = {"symbol": s.symbol, "errors": errors}
    try:
        result["flow_shadow"] = shadow_check(db, s, ms) if ms >= s.at(OPEN) else {"state": "PENDING"}
    except Exception:
        errors.append("FLOW_SHADOW_UNAVAILABLE")
        result["flow_shadow"] = {"state": "UNAVAILABLE"}
    if not future:
        try:
            view = projection(s, "signals")
            if view.get("status") != "ENABLED":
                errors.append("LIVE_VIEW_DISABLED")
        except Exception:
            errors.append("LIVE_VIEW_UNAVAILABLE")
    expiry = view.get("expiry")
    result["view"] = view.get("status", "PENDING" if future else "UNAVAILABLE")
    result["readiness"] = readiness_summary(view.get("readiness") or {})
    result["view_gaps"] = len(view.get("view_gaps") or [])
    try:
        proof = support(db, s, minute, expiry, ms) if not future else {"state": "PENDING"}
        result["support"] = proof
        if proof["state"] == "MASTER_MISMATCH":
            errors.append("MASTER_MISMATCH")
            expiry = None
        else:
            expiry = expiry or proof.get("expiry")
    except Exception:
        errors.append("SUPPORT_UNAVAILABLE")
    result["expiry"] = expiry
    expected = {e["id"] for e in view.get("events", []) if e.get("kind") == "signal"}
    tracked = {r["event_id"] for r in result["flow_shadow"].get("signals", [])}
    result["flow_shadow"]["visible_signals_without_producer"] = sorted(expected - tracked)
    if expected - tracked and result["flow_shadow"]["state"] != "UNAVAILABLE":
        result["flow_shadow"]["state"] = "PARTIAL"
    result["option_close"] = hm(session_spec(s.day, OPTIONS, index_expiry=expiry).close_min) if expiry else None
    result["strategies"] = strategies(s, view, expiry, minute)
    result["strict_summary"] = {k: v["strict"]["state"] for k, v in result["strategies"].items()}
    result["master"] = None
    if "master_decisions" in view:
        choices = view["master_decisions"]
        result["master"] = dict(groups=len(choices), pending=sum(d["pending"] for d in choices),
                                reasons=dict(Counter(d["reason"] for d in choices)))
        if view.get("master"):
            result["routing"] = select(view["master"], "minute", "strategy", "reason", "regime", "blocked")
    if minute >= REFERENCE:
        for key, reader in (("journals", lambda: journals(db, s, minute)),
                            ("s5", lambda: opening(s, expiry)),
                            ("receipts", lambda: calls(s, view, expiry))):
            try:
                result[key] = reader()
            except Exception:
                errors.append(key.upper() + "_UNAVAILABLE")
    if (expiry == s.day and minute >= FILTER and
            result.get("support", {}).get("state") == "AVAILABLE"):
        try:
            result["expiry_windows"] = expiry_window(db, s, minute)
        except Exception:
            errors.append("EXPIRY_WINDOWS_UNAVAILABLE")
    return result


def report(db, day, now):
    local = now.astimezone(IST)
    s = Session("NIFTY", day)
    ms = int(local.timestamp() * 1000)
    close = session_spec(day, OPTIONS).close_min
    phase = ("PENDING" if ms < s.at(0) else "PREOPEN" if ms < s.at(OPEN)
             else "OPEN" if ms < s.at(close) else "CLOSED")
    result = dict(session=day, checked_ist=local.isoformat(timespec="seconds"), phase=phase,
                  segment_close=hm(close), feed=feed_now(), symbols={})
    flags = ("enabled", "capturing", "shared_enabled", "live_view", "local_enabled", "preopen_study",
             "daily_enabled", "expiry_books", "market_inputs", "tick_watch_enabled")
    result["flags"] = {k: getattr(config, k)() for k in flags}
    try:
        from app.option_engine import future_windows
        result["flags"]["adaptive_inputs"] = future_windows.enabled()
    except ImportError:
        result["flags"]["adaptive_inputs"] = None
    for symbol in STUDIES:
        try:
            result["symbols"][symbol] = checkpoint(db, Session(symbol, day), local)
        except Exception:
            result["symbols"][symbol] = {"symbol": symbol, "errors": ["CHECKPOINT_FAILED"]}
    return result


def save(folder, result):
    """Immutable timestamped samples preserve early coverage across cache pruning."""
    folder.mkdir(parents=True, exist_ok=True)
    common = {k: v for k, v in result.items() if k != "symbols"}
    stamp = result["checked_ist"].replace(":", "")
    for symbol, checkpoint_row in result["symbols"].items():
        target = folder / f"{result['session']}-{symbol}-{stamp}.json"
        with NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8", delete=False) as out:
            json.dump(dict(common, **checkpoint_row), out, separators=(",", ":"), allow_nan=False)
        os.replace(out.name, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    now = datetime.now(IST)
    try:
        day = args.session or next_session(now)
        if not regular(day):
            raise ValueError("not regular")
    except (TypeError, ValueError):
        print(json.dumps({"error": "INVALID_OR_NONREGULAR_SESSION"}))
        return 2
    try:
        with MongoClient(os.environ["MONGO_URL"], connect=False, serverSelectionTimeoutMS=1800,
                         connectTimeoutMS=2000, socketTimeoutMS=3500, retryWrites=False) as client:
            result = report(client[os.environ["DB_NAME"]], day, now)
        if args.output_dir:
            save(args.output_dir, result)
        print(json.dumps(result, separators=(",", ":"), allow_nan=False))
    except Exception:
        print(json.dumps({"error": "CHECKPOINT_UNAVAILABLE"}))
        return 1
    return 0


def classify(s, name, rows, expiry, minute):
    """Counts come from the app's verified journal projection, including standalone S5."""
    start = {"S1": 570, "S5": REFERENCE}.get(name, WINDOWS[name][0])
    reasons, totals = Counter(), Counter()
    for row in rows:
        reasons.update(row["reasons"])
        totals["signals"] += row["signals"]
    for reason in ("WINDOW_BLOCKED", "AWAITING_5M", "S5_COMPLETE", "OBSERVATION_WINDOW_CLOSED"):
        reasons.pop(reason, None)
    for reason, count in reasons.items():
        if reason in ("WATCHING", "PAIR_WARMUP", "REFERENCE_FROZEN", "PAIR_PINNED", "ARMED"):
            kind = "watch"
        elif reason in ("S5_OBSERVER_DISABLED", "DISABLED"):
            kind = "disabled"
        elif reason == "NOT_EXPIRY_DAY":
            kind = "ineligible"
        else:
            kind = category(reason)
        totals[kind] += count
    if name in ("S3", "S4") and expiry and expiry > s.day:
        state = "NOT_ELIGIBLE"
    elif totals["signals"]:
        state = "SIGNAL_RECORDED"
    elif totals["disabled"]:
        state = "DISABLED"
    elif totals["data_gaps"]:
        state = "INPUT_GAPS"
    elif totals["no_setup"]:
        state = "NO_SETUP"
    elif totals["restricted"]:
        state = "RULE_BLOCKED"
    elif totals["watch"]:
        state = "WATCH"
    elif totals["other"] or totals["ineligible"]:
        state = "UNCLASSIFIED"
    elif minute < start:
        state = "PENDING"
    else:
        state = "NO_RECEIPT"
    return dict(state=state, first_check=hm(start), counts=dict(totals), reasons=dict(reasons),
                variants=sorted({r["variant"] for r in rows if r.get("variant")}))


def strategies(s, view, expiry, minute):
    rows = view.get("diagnostics", {}).get("rows", [])
    results = {}
    for name in ARMS:
        results[name] = {}
        for mode in ("strict", MODE):
            if mode == MODE and name in ("S3", "S5"):
                continue
            subset = [r for r in rows if r["strategy"] == name and r["mode"] == mode]
            results[name][mode] = classify(s, name, subset, expiry, minute)
    return results


def continuity(expected, present):
    missing = sorted(set(expected) - present)
    return dict(valid=len(set(expected) & present), missing=len(missing),
                first_missing=hm(missing[0]) if missing else None,
                continuous_prefix=(missing[0] - expected.start if missing else len(expected)))


def journals(db, s, minute):
    expected = range(REFERENCE, min(STOP, minute + 1))
    result = {}
    for local in (False, True):
        projection = {"steps.result.minute": 1, "steps.result.evidence": 1}
        doc = db[SHARED_JOURNAL].find_one({"_id": identity(s, local=local)}, projection, max_time_ms=2200)
        rows = [step["result"] for step in (doc or {}).get("steps", [])]
        seen = {row["minute"] for row in rows}
        lane = dict(expected=len(expected), duplicates=len(rows) - len(seen), **continuity(expected, seen))
        if local:
            fields = [row["evidence"] for row in rows if row.get("evidence")]
            lane["fields"] = dict(samples=len(fields), interrupted=sum(not v.get("continuous") for v in fields))
            if fields:
                lane["fields"].update(select(fields[-1], "listed", "subscribed", "oi_seen", "oi_pairs",
                                              "delta_seen", "oi_changed", "delta_changed", "as_of_ms"))
        result[MODE if local else "strict"] = lane
    single = db[config.COLLECTION].find_one(
        {"_id": s.key}, {"steps.packet.minute": 1, "steps.packet.capture": 1,
                         "steps.packet.error": 1}, max_time_ms=1800)
    attempts, recovered, skipped = Counter(), Counter(), Counter()
    for step in (single or {}).get("steps", []):
        packet = step["packet"]
        if not REFERENCE < packet["minute"] <= minute:
            continue
        cap = packet.get("capture", {})
        if cap.get("failed"):
            issues = set(cap["issues"].values())
            attempts[next(iter(issues)) if len(issues) == 1 else "MULTIPLE"] += 1
            if cap.get("recovery") and not packet.get("error"):
                recovered[cap["recovery"]["source"]] += 1
            else:
                skipped[cap.get("recovery_skip") or packet.get("error") or "NO_RECOVERY"] += 1
    result["s5_continuity"] = dict(primary_failures=dict(attempts), recovered=dict(recovered),
                                   skipped=dict(skipped))
    return result


def source_counts(s, rows, expected, keys, ws):
    """Source-level availability only. Do not splice independent bars into a trading series."""
    valid = {name: set() for name in keys}
    flat_future = set()
    seen, gaps, all_ok = set(), Counter(), set()
    for doc in rows:
        m = doc["minute"]
        end = s.at(m)
        sealed = doc.get("sealed_ms" if ws else "received_ms", 0)
        requested = end if ws else doc.get("requested_ms", 0)
        key_fn = market_inputs._ws_key if ws else market_inputs._key
        if (m not in expected or not end <= requested <= sealed <= end + GRACE_MS
                or doc.get("_id") != key_fn(s, m) or not s.at(0) <= doc.get("master_ms", 0) <= end - MINUTE):
            gaps["INVALID_CUT"] += 1
            continue
        seen.add(m)
        for name, key in keys.items():
            bars = doc.get("bars", {})
            quiet = name == "future" and key not in bars and isinstance(doc.get("quiet_future"), dict)
            bar = doc["quiet_future"] if quiet else bars.get(key, {})
            if not key:
                gaps["NO_IDENTITY"] += 1
            elif (bar.get("key") == key and bar.get("end_ms") == end and bar.get("final") is True
                  and ((bar.get("source") == market_inputs.WS_SOURCE
                        and end <= bar.get("frame_ms", 0) <= bar.get("received_ms", 0) <= sealed)
                       if ws else bar.get("received_ms") == sealed)
                  and all(type(bar.get(f)) is int and 0 < bar[f] < 10**12 for f in ("open", "high", "low", "close"))
                  and bar["low"] <= min(bar["open"], bar["close"]) <= max(bar["open"], bar["close"]) <= bar["high"]
                  and (name == "spot" or type(bar.get("volume")) is int and (
                      (bar["volume"] == 0 and bar["high"] == bar["low"]) if quiet
                      else 0 < bar["volume"] < 10**12))):
                if quiet:
                    # Observed no trades. Local continuity still needs the preceding close.
                    flat_future.add(m)
                else:
                    valid[name].add(m)
            else:
                gaps[doc.get("gaps", {}).get(key, "NO_VALID_BAR")] += 1
        if all(m in v for v in valid.values()):
            all_ok.add(m)
    return dict(expected=len(expected), documents=continuity(expected, seen), gaps=dict(gaps),
                explicit_flat_future=len(flat_future),
                all_support=continuity(expected, all_ok),
                inputs={name: continuity(expected, values) for name, values in valid.items()})


def support(db, s, minute, expiry, now_ms):
    deadline = discard_after(s, expiry or s.day)
    result = {"discard_after_ist": deadline.astimezone(IST).isoformat()}
    if now_ms >= int(deadline.timestamp() * 1000):
        return dict(result, state="TTL_ELAPSED")
    scope = {"symbol": s.symbol, "session": s.day}
    book = db[BOOKS].find_one(dict(scope, _id=f"market-v1:{s.symbol}:{s.day}"),
                              {"future.contract_key": 1, "expiry": 1, "known_ms": 1}, max_time_ms=1500)
    if not book:
        return dict(result, state="PENDING" if minute < OPEN else "NO_MASTER")
    if not (book["expiry"] >= s.day and expiry in (None, book["expiry"])
            and s.at(0) <= book["known_ms"] <= now_ms):
        return dict(result, state="MASTER_MISMATCH")
    scope["expiry"] = book["expiry"]
    manifest = db.astra_directional_manifest.find_one(
        dict(scope, _id=f"{s.symbol}:{s.day}", schema="astra-manifest-v1",
             known_ms={"$gte": s.at(0), "$lte": min(s.at(OPEN), now_ms)}),
        {"basket.keys": 1, "cycle.keys": 1, "cycle.preopen_sha256": 1,
         "cycle.acquisition.missing_histories": 1}, max_time_ms=1500) or {}
    cycle = manifest.get("cycle") or {}
    if cycle.get("preopen_sha256"):
        from app.option_engine import s2_reserve
        extra = db[BOOKS].find_one({"_id": s2_reserve._id(s, cycle), "payload.expiry": book["expiry"],
                                    "payload.known_ms": {"$gte": s.at(0), "$lt": min(s.at(OPEN), now_ms + 1)}},
                                   {"status": 1}, max_time_ms=1500)
        result["s2_prior"] = dict(
            core_missing=len(cycle.get("acquisition", {}).get("missing_histories", {})),
            reserve=(extra or {}).get("status"))
    cash = (manifest.get("basket") or {}).get("keys", [])
    keys = {"spot": s.index_key, "future": (book.get("future") or {}).get("contract_key")}
    for i in range(5):
        keys[f"cash{i+1}"] = cash[i] if len(set(cash)) == len(cash) == 5 else None
    result.update(state="AVAILABLE", expiry=book["expiry"], preopen=book["known_ms"] <= s.at(OPEN),
                  front_future=bool(keys["future"]), cash_count=len(set(cash)),
                  cycle_count=len(set((manifest.get("cycle") or {}).get("keys", []))))
    expected = range(OPEN + 1, min(STOP, minute + 1))
    if expected:
        fields = {"minute": 1, "sealed_ms": 1, "received_ms": 1, "requested_ms": 1,
                  "master_ms": 1, "quiet_future": 1}
        for key in keys.values():
            if key:
                fields["bars." + key] = fields["gaps." + key] = 1
        sources = [(market_inputs.SOURCE, market_inputs._key, False)]
        if hasattr(market_inputs, "WS_SOURCE"):
            sources.append((market_inputs.WS_SOURCE, market_inputs._ws_key, True))
        else:
            result["ws"] = "UNSUPPORTED_BUILD"
        for source, key_fn, ws in sources:
            query = dict(scope, source=source, master_ms=book["known_ms"],
                         _id={"$gte": key_fn(s, expected.start), "$lte": key_fn(s, expected[-1])})
            rows = db[BOOKS].find(query, fields, max_time_ms=2500).limit(len(expected))
            result[source] = source_counts(s, rows, expected, keys, ws)
        if minute >= REFERENCE and keys["future"]:
            try:
                from app.option_engine import future_windows
            except ImportError:
                return result
            query = dict(scope, source=future_windows.SOURCE, future_key=keys["future"], master_ms=book["known_ms"],
                         _id={"$gte": future_windows._id(s, REFERENCE), "$lte": future_windows._id(s, expected[-1])})
            docs = list(db[BOOKS].find(query, {"bars.volume": 1}, max_time_ms=1500).limit(len(expected) // 5))
            result[future_windows.SOURCE] = dict(saved_windows=len(docs), quiet_minutes=sum(
                bar.get("volume") == 0 for doc in docs for bar in doc.get("bars", [])))
            from app.option_engine import snapshot_rank
            if hasattr(snapshot_rank, "QUOTE_SCHEMA"):
                rank = dict(scope, master_ms=book["known_ms"], _id={"$regex": "^" + snapshot_rank.QUOTE_SCHEMA + ":"})
                saved = list(db[BOOKS].find(rank, {"status": 1, "route": 1}, max_time_ms=1500).limit(80))
                result["full_quote_rank"] = dict(Counter(doc.get("status", "UNKNOWN")
                                                         for doc in saved if not doc.get("route")))
                result["expiry_chain_rank"] = dict(Counter(doc.get("status", "UNKNOWN")
                                                           for doc in saved if doc.get("route") == "expiry_chain"))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
