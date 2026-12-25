"""Locked comparison, S3 controlled pullback. Research only, read-only and aggregate output.

Study both indices on the same 218 dated symbol-expiries as the frozen pullback
study, checking 11:00 through 13:30 IST inclusive. A uses aligned five-minute
cuts, B uses every completed minute. All other rules stay fixed. Require parity
at every shared cut. Keep the same 25-minute window, classification at m-10,
paired ATM at m-15 and premium confirmation through m. Score the first qualified
setup even if unpriced. Model the next full minute open, original dated charges,
stops, ten-minute cap, one and two adverse ticks per side and one minute delay.

Primary input is the original index version available by each close plus ten
seconds. Show revised candles separately for sensitivity, matching archived
control digests. Both are hypothetical option OHLC models. Count timely option
minutes and real decision books independently. Missing earlier windows and
unpriced outcomes are unknown, never cash, on matched dates. Compare as-of
first opportunities by side, strike and minute, including new and displaced
setups. Use the original split (September 2026), best-trade, best-month and
October exclusion, paired ISO-week bootstrap and fixed seed. No calibration,
parameter search, promotion or changes to production rules.

Separate fixed-origin comparison (--anchored). Keep the original trend, ATM
pin, pullback, opposite close and resumption open. Allow only 1–5 completed
resumption minutes, using the prefix VWAP through the true decision minute.
Both legs still need 15 complete traded bars, any pre-pin bars serving only
that quality check. No search over start times, widths or thresholds.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
import os
from pathlib import Path
from statistics import median

import numpy as np
from pymongo import MongoClient

from app.option_engine import market_regime, simulation
from app.option_engine.config import GRACE_MS, OPEN, SIDES, Session
from app.option_engine.s3_spot import verify_regime
from app.option_engine.strategies import expiry, s3_compression as base, s3_early, s3_morning, s3_pullback as rule
from app.option_engine.terms import MissingEvidence, require
from scripts import astra_s3_reversals as study
from scripts.astra_s3_morning import SPLIT, bar
from scripts.astra_s3_pullback import original

CONTROL = "5m"
ROLLING = "1m"
CUTS = range(base.FIRST, base.LAST+1)
# Digests from docs/astra/s3-pullback-20261225.md, revised diagnostic only.
SIGNALS = "9e965055f429f86c1d2cb182e94062c37b986d461945e312a8313899577a621a"
PRICES = "2db9e831efde3191068cb104c64d63f8a73778d30a32376a37ffac6e83aa023e"


def pattern(s, m, rows, clock):
    """Same windows as s3_pullback.pattern, permitting off-grid close times."""
    require(s.regular and m in CUTS and clock == s.at(m)+GRACE_MS, "INVALID_PULLBACK_CUT")
    s3_morning._window(s, m, rows, s.index_key, 25)
    require(all(r.get("symbol", s.symbol) == s.symbol and r.get("session", s.day) == s.day
                for r in rows), "INVALID_SPOT_INPUT")
    trend = market_regime.classify(s, rows[:15], m-10, s.at(m-10)+GRACE_MS)
    require(trend["structure"] != "UNKNOWN", trend["reason"])
    if trend["structure"] != "HELD_BREAK":
        return None
    up = trend["break_direction"] == "UP"
    level = trend["reference_high_paise" if up else "reference_low_paise"]
    edge = max(r["high"] for r in rows[15:20]) if up else min(r["low"] for r in rows[15:20])
    closes = [r["close"] for r in rows]
    if up:
        ok = min(closes[15:]) >= level and closes[19] < closes[14] and closes[24] > edge
    else:
        ok = max(closes[15:]) <= level and closes[19] > closes[14] and closes[24] < edge
    if not ok:
        return None
    context = market_regime.classify(s, rows[-15:], m, clock)
    require(context["structure"] != "UNKNOWN", context["reason"])
    return dict(version=rule.VERSION, family=rule.FAMILY, side="CE" if up else "PE",
                level_paise=level, pullback_edge_paise=edge, trend=trend, context=context)


def pin(s, m, anchor, terms, known):
    require(s.regular and m in CUTS, "WINDOW_BLOCKED")
    s3_morning._window(s, m-15, [anchor], s.index_key, 1)
    _, ladder = expiry._master(s, dict(terms=terms, master_ms=known, universe_complete=True), s.at(m-15))
    strikes = sorted({strike for _, strike in ladder})
    require(strikes[0] <= anchor["close"] <= strikes[-1], "OUTSIDE_LADDER")
    atm = min(strikes, key=lambda strike: abs(strike-anchor["close"]))
    require(all((side, atm) in ladder for side in SIDES), "MISSING_ATM")
    return {side: ladder[side, atm] for side in SIDES}


def attempt(fn, *args):
    try:
        return fn(*args), None
    except MissingEvidence as exc:
        return None, str(exc)


def confirm(s, m, setup, pair, paths, model=rule):
    # Option tape is indexed by bar start. Minute m has not closed at this decision.
    series = {key: [bar(s, i+1, key, paths[key][i]) for i in range(m-15, m) if i in paths[key]]
              for key in (t["contract_key"] for t in pair.values())}
    return model.confirm(s, m, setup, pair, series)


def normalized(outcome):
    """At aligned cuts, only the research labels may differ."""
    obj, error = outcome
    if obj is None:
        return None, error
    tags = ("version", "family", "aligned_minute", "resumption_minutes")
    return {k:v for k,v in obj.items() if k not in tags}, error


def check_prices(s, event, path):
    """Independently tie base, two-tick and delayed amounts to dated opens."""
    for wait, score in enumerate((event, event["delayed"])):
        if score["state"] != "PRICED":
            continue
        first, last = score["first"], score["last"]
        require(first == event["minute"]+1+wait and first < last <= first+base.HORIZON,
                "NONCAUSAL_PATH")
        lot, tick = event["lot_size"], event["tick_paise"]
        buy, sell = path[first][0], path[last][0]
        require(score["entry"] == buy+tick and score["exit"] == sell-tick, "ENTRY_EXIT_DRIFT")
        for ticks, suffix in ((1, ""), (2, "_stress")):
            fees = simulation.charges(s.symbol, {"brokerage": 20}, buy+tick*ticks,
                                      sell-tick*ticks, lot, s.at(last))
            require(score["net"+suffix] == (sell-buy-2*tick*ticks)*lot-fees, "PRICING_DRIFT")


def replay(db, folder, s, candles, terms, paths, *, anchored=False):
    arms = {k: dict(event=None, gaps=Counter(), counts=Counter(), valid=0) for k in (CONTROL, ROLLING)}
    for m in CUTS:
        end = s3_early.aligned(m) if anchored else m
        rows = [candles[i] for i in range(end-24, m+1) if i in candles]
        args = s, m, rows, s.at(m)+GRACE_MS
        setup, error = attempt(s3_early.pattern if anchored else pattern, *args)
        aligned = m in study.CUTS
        if aligned:
            reference = attempt(rule.pattern, *args)
            require(normalized((setup, error)) == normalized(reference), "ALIGNED_PATTERN_DRIFT")
        pending = []
        for name, arm in arms.items():
            if name == CONTROL and not aligned:
                continue
            arm["valid"] += int(error is None)
            if arm["event"] is None:
                if error:
                    arm["gaps"]["SPOT_"+error] += 1
                elif setup:
                    pending.append(arm)
        if not pending:
            continue
        args = s, end, rows[9], terms, s.at(OPEN)
        pair, reason = attempt(base.pin if anchored else pin, *args)
        if aligned and not anchored:
            require((pair, reason) == attempt(base.pin, *args), "ALIGNED_ATM_DRIFT")
        try:
            if reason:
                raise MissingEvidence(reason)
            for t in pair.values():
                key = t["contract_key"]
                if key not in paths:
                    meta = dict(t, expiry=s.day, strike=t["strike_paise"]/100)
                    paths[key] = study.price.series(db, folder, meta, s)
            result = attempt(confirm, s, m, setup, pair, paths, s3_early if anchored else rule)
        except MissingEvidence as exc:
            result = None, str(exc)
        else:
            if anchored and aligned:
                control = attempt(confirm, s, m, reference[0], pair, paths)
                require(normalized(result) == normalized(control), "ALIGNED_PREMIUM_DRIFT")
        candidate, reason = result
        if reason:
            for arm in pending:
                arm["counts" if reason in study.VETOES else "gaps"][reason] += 1
            continue
        # Only now allow the scoring adapter to see subsequent bars.
        spot = {end-24+i: tuple(row[k] for k in ("open", "high", "low", "close")) for i,row in enumerate(rows)}
        event = study.price_event(db, s, m, spot, pair, candidate, paths, len(rows))
        check_prices(s, event, paths[candidate["contract_key"]])
        for arm in pending:
            arm["event"] = event
    return dict(day=s.day, symbol=s.symbol, arms=arms)


def summarize(days, name):
    arms = [d["arms"][name] for d in days]
    events = [a["event"] for a in arms if a["event"]]
    priced = [e for e in events if e["state"] == "PRICED"]
    delay = [e for e in priced if e["delayed"]["state"] == "PRICED"]
    monthly = Counter()
    for e in priced:
        monthly[e["day"][:7]] += e["net"]
    total = sum(monthly.values())
    return dict(**study.price.summary(events), valid_windows=sum(a["valid"] for a in arms),
                scheduled=len(days)*len(study.CUTS if name == CONTROL else CUTS),
                gaps=sum(bool(a["gaps"]) for a in arms), gap_counts=sum((a["gaps"] for a in arms), Counter()),
                delayed=len(delay), delayed_base=sum(e["net"] for e in delay),
                delayed_net=sum(e["delayed"]["net"] for e in delay),
                ex_best=total-max((e["net"] for e in priced), default=0),
                ex_best_month=total-max(monthly.values(), default=0), ex_oct=total-monthly["2026-10"],
                clean=study.price.summary([a["event"] for a in arms if a["event"] and not a["gaps"]]),
                timely_legs=sum(e["warehouse_timely"] for e in events),
                timely_pairs=sum(e["warehouse_timely"] == 30 for e in events),
                books=sum("PAIR_OBSERVED" in e["books"].values() for e in events))


def timing(days):
    counts, leads, same, within = Counter(), [], [], []
    for d in days:
        old, new = [d["arms"][name]["event"] for name in (CONTROL, ROLLING)]
        if not old:
            counts["new_only" if new else "neither"] += 1
        elif not new:
            counts["lost_date"] += 1
        elif old["minute"] == new["minute"]:
            require(old == new, "SAME_CUT_DIVERGED")
            counts["same"] += 1
        else:
            lead = old["minute"] - new["minute"]
            require(lead > 0, "ROLLING_LATER")
            leads.append(lead)
            if old["contract_key"] == new["contract_key"]:
                counts["earlier_same_contract"] += 1
                same.append(lead)
                if s3_early.aligned(new["minute"]) == old["minute"]:
                    within.append(lead)
            else:
                counts["changed_strike" if old["side"] == new["side"] else "changed_side"] += 1
    require(sum(counts.values()) == len(days) and not counts["lost_date"], "MISSING_SESSION")
    return dict(counts=counts, earlier=len(leads), median_minutes=median(leads) if leads else None,
                same_contract_within_block=len(within), within_minutes=Counter(within),
                same_contract_median=median(same) if same else None)


def matched(days, bootstrap):
    weeks = defaultdict(lambda: [0,0,0])
    differences = Counter()
    common = []
    for d in days:
        a, b = [study.comparable(d["arms"][name]) for name in (CONTROL, ROLLING)]
        if a is None or b is None:
            continue
        common.append(d)
        category, = timing([d])["counts"]
        differences[category] += b-a
        w = weeks[date.fromisoformat(d["day"]).isocalendar()[:2]]
        w[0] += 1
        w[1] += a
        w[2] += b
    panel = dict(sessions=len(common), weeks=len(weeks), timing=timing(common), differences=differences)
    for name in (CONTROL, ROLLING):
        info = summarize(common, name)
        panel[name] = {k: info[k] for k in ("priced","net","net_stress","delayed","delayed_net")}
    require(sum(differences.values()) == panel[ROLLING]["net"]-panel[CONTROL]["net"], "ATTRIBUTION_DRIFT")
    if bootstrap and weeks:
        blocks = np.array([weeks[k] for k in sorted(weeks)], dtype=np.int64)
        rng = np.random.default_rng(20261225)
        sample = blocks[rng.integers(len(blocks),size=(10000,len(blocks)))].sum(axis=1)
        for key, value in (("minute_vs_cash", sample[:,2]), ("minute_vs_control", sample[:,2]-sample[:,1])):
            panel[key] = np.quantile(value/sample[:,0], [0.00625,0.99375]).round(2).tolist()
    return panel


def verify_control(days):
    events = [d["arms"][CONTROL]["event"] for d in days if d["arms"][CONTROL]["event"]]
    lines = [f"{e['day']},{e['symbol']},{e['minute']},{e['contract_key']}" for e in events]
    priced = [f"{line},{e['net']},{e['net_stress']}" for line, e in zip(lines,events) if e["state"] == "PRICED"]
    for rows, expected in ((lines, SIGNALS), (priced, PRICES)):
        require(hashlib.sha256("\n".join(rows).encode()).hexdigest() == expected, "CONTROL_DRIFT")


def report(days):
    samples = defaultdict(list)
    for d in days:
        period = "earlier" if d["day"] < SPLIT else "later"
        for name in ("all", d["symbol"], period, d["symbol"]+"/"+period):
            samples[name].append(d)
    return {k: dict(sessions=len(v), timing=timing(v), matched=matched(v, k=="all"),
                    **{name:summarize(v, name) for name in (CONTROL, ROLLING)})
            for k,v in samples.items()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("history", type=Path)
    p.add_argument("compression", type=Path)
    p.add_argument("--anchored", action="store_true", help="Test fixed five-minute origins and prefix premiums")
    args = p.parse_args()
    verify_regime()
    ledger = args.compression.read_bytes()
    require(hashlib.sha256(ledger).hexdigest() == study.LEDGER_SHA, "BASELINE_DRIFT")
    dates = sorted((r["day"], r["symbol"]) for r in json.loads((args.history/"expiry/summary.json").read_bytes()))
    require(len(set(dates)) == len(dates) == 218 and dates == sorted(
        (r["day"], r["symbol"]) for r in json.loads(ledger)), "SESSION_DRIFT")
    sealed, revised = [], []
    folder = args.history/"evaluation"
    with MongoClient(os.environ["MONGO_URL"], retryWrites=False, serverSelectionTimeoutMS=3000) as client:
        db = client[os.environ["DB_NAME"]]
        for day, symbol in dates:
            s = Session(symbol, day)
            require(s.regular, "IRREGULAR_SESSION")
            terms = list(study.market.ladder(db, s, folder).values())
            paths = {}
            sealed.append(replay(db, folder, s, original(db, s), terms, paths, anchored=args.anchored))
            rows = study.market.rows(db, s, s.symbol, args.history)
            candles = {m: bar(s, m, s.index_key, row) for m, row in rows.items()}
            revised.append(replay(db, folder, s, candles, terms, paths, anchored=args.anchored))
    verify_control(revised)
    print(json.dumps(dict(first=dates[0][0], last=dates[-1][0], units="paise", split=SPLIT,
                          study="anchored" if args.anchored else "rolling",
                          original_index=report(sealed), revised_diagnostic=report(revised)),
                     sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
