"""Paired S2 comparison using only existing inputs. No provider calls or writes to MongoDB."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
import json
from pathlib import Path

from app.option_engine import daily_cycle, daily_history, preopen_study as study, s2_reserve
from app.option_engine.config import Session
from app.option_engine.terms import MissingEvidence, require
from scripts import astra_history_directional as base, astra_history_price as price


def extend(db, s, book, previous, prior, known, root, sensitivity, stats):
    days = base.trading_days_in_range((date.fromisoformat(previous)+timedelta(days=1)).isoformat(), s.day)
    if not prior or len(days) < 2:
        return base.cycle(db, s, book, previous, prior, known, root)
    core = daily_cycle._select(s, book, prior)
    primary = [t["contract_key"] for t in core]
    terms = core + s2_reserve.select(s, book, prior, primary)
    sessions = daily_history._sessions(s, book["expiry"], days)
    anchor = dict(expiry=book["expiry"], previous_expiry=previous, known_ms=known, anchor=days[0],
                  history={d: {} for d in days[:-1]}, variant=study.CYCLE,
                  provenance=dict(published_ms=known, received_ms=known))
    accepted = []
    for i, t in enumerate(terms):
        if len(primary) == i and not accepted:
            raise MissingEvidence("INCOMPLETE_PRIOR_SESSION")
        key = t["contract_key"]
        stats["attempted"] += 1
        identity = daily_history._identity(s, book, [t])[key]
        frozen = {}
        try:
            for day, slots in sessions.items():
                # Use the same live checks for absent or zero warehouse volume. An
                # after-close supplement is hypothetical availability, never a WS receipt.
                earlier = Session(s.symbol, day)
                rows = base.option_series(db, earlier, t, root, wide=True)
                minutes = [[r["end_ms"] - base.MINUTE, r["open"], r["high"], r["low"],
                            r["close"], r["volume"]] for r in rows if r["end_ms"] - base.MINUTE in slots]
                if any(not row[5] for row in minutes):
                    raw = [m[key] for m in base.extra(root, s.symbol, day, True) if key in m]
                    require(raw, "ZERO_VOLUME_UNVERIFIED")
                    known_rows = {r[0]: r for r in minutes}
                    verified = daily_history._provider(
                        {"status": "success", "data": {"candles": raw[0]}}, identity, set(slots), known_rows)
                    require(len(verified) == len(slots), "INCOMPLETE_PRIOR_SESSION")
                frozen[day] = study._summarize(earlier, book["expiry"],
                                               dict(minutes=minutes, downloaded_ms=known), known)
        except MissingEvidence as exc:
            stats[str(exc)] += 1
            continue
        accepted.append(key)
        for day, rows in frozen.items():
            anchor["history"][day][key] = rows
    stats["accepted"] += len(accepted)
    anchor["provenance"]["keys"] = primary
    # The replay clock is already exactly OPEN. Reserve and core are both assumed
    # available at this single simulated boundary. No live receipt is invented.
    return anchor


def job(args):
    root, f = args
    original = json.loads(f.read_text(encoding="utf8"))
    if original.get("excluded"):
        return None
    s = Session(original["symbol"], original["day"])
    before = original["arms"]["S2"]
    out = dict(symbol=s.symbol, day=s.day, baseline=before, revised=before,
               old=[r for r in original["candidates"] if r["strategy"] == "S2"])
    out["signals"] = out["old"]
    if not original.get("chain_samples") or original.get("input_gates", {}).get("S2") not in (
            None, "INCOMPLETE_PRIOR_SESSION", "EMPTY_PRIOR_SESSION", "OPTION_CONFLICT"):
        return out
    db = base.warehouse("mongodb://127.0.0.1:27017", "alphaforge")
    stats = Counter()
    result = dict(arms={"S2": dict(evaluated=0, past_warmup=0, missing_or_rejected=0,
                                   reasons=Counter(), first={})}, candidates=[])
    base.replay_day(root, db, s, result, cycle_builder=lambda *a: extend(*a, stats), arms=("S2",))
    after = result["arms"]["S2"]
    assert sum(after["reasons"].values()) == sum(before["reasons"].values())
    out.update(revised=after, signals=result["candidates"], reserve=stats)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    files = sorted((args.root/"directional").glob("*-20??-??-??.json"), reverse=True)
    with ProcessPoolExecutor(max_workers=2) as pool:
        rows = [r for r in pool.map(job, [(args.root, f) for f in files]) if r]
    db = base.warehouse("mongodb://127.0.0.1:27017", "alphaforge")
    summary = dict(assumptions=[*base.ASSUMPTIONS,
        "The comparison reuses the original directional study's baseline session files.",
        "New prior history assumes successful pre-open acquisition within available time and budget.",
        "Ten core contracts plus up to sixteen reserve contracts. Every leg needs its complete cycle.",
        "Simulated entry, exit, fees and net amounts are in paise. No broker fills."], groups={})
    for sym in base.STUDIES:
        items = [r for r in rows if r["symbol"] == sym]
        require(items and len(items) == len({r["day"] for r in items}), "INVALID_BASELINE_SESSIONS")
        stats = Counter()
        for r in items:
            stats.update(r.get("reserve", {}))
        group = summary["groups"][sym] = dict(days=len(items), reserve=stats)
        for name, events in (("baseline","old"), ("revised","signals")):
            reasons = Counter()
            signals = []
            for r in items:
                reasons.update(r[name]["reasons"])
                for e in r[events]:
                    s = Session(sym, r["day"])
                    signals.append(dict(e, **price.outcome(e, s, price.series(db, args.root, e, s))))
            group[name] = dict(past_warmup=sum(r[name]["past_warmup"] for r in items),
                               days_warm=sum(r[name]["past_warmup"] > 0 for r in items),
                               reasons=reasons, signals=signals)
            assert sum(reasons.values()) == len(items) * len(base.cuts("S2"))
            assert all(e.get("net") is None or e["net"] == (e["exit"] - e["entry"]) * e["lot_size"]
                       - e["fees"] for e in signals)
        print(sym, group, flush=True)
    base.save(args.output/"comparison.json", summary)
    base.save(args.output/"sessions.json", rows)


if __name__ == "__main__":
    main()
