"""Offline S3 attribution. No optimization, order path, or new market-data requests.

Run with ASTRA history directory and frozen compression days.json. Prints a compact
aggregate report only. The two decisions have no access to their own outcomes.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction
from itertools import groupby
import json
from pathlib import Path
from statistics import mean, median

import numpy as np
from pymongo import MongoClient

from app.option_engine.config import GRACE_MS, Session
from app.option_engine.strategies import s3_compression as rule, s3_morning
from app.option_engine.terms import MissingEvidence, require
from scripts import astra_history_expiry as market, astra_history_price as price
from scripts.astra_s3_morning import SPLIT, bar

LOOKBACK = 26
POLICIES = ("baseline", "direction", "rolling")


def direction(s, minute, side, prior):
    """Six five-minute changes ending at the ATM pin, before the setup starts."""
    require(s.regular and rule.FIRST <= minute <= rule.LAST and minute % 5 == 0
            and side in ("CE", "PE"), "INVALID_DECISION")
    s3_morning._window(s, minute-15, prior, s.index_key, 31)
    moves = [prior[i]["close"] - prior[i-5]["close"] for i in range(5, 31, 5)]
    signed = sum(moves) * (1 if side == "CE" else -1)
    return signed > 0 and signed*signed > sum(x*x for x in moves)


def rolling(prior):
    """Each item is the net fraction of premium after two ticks each way."""
    if len(prior) < LOOKBACK:
        return False
    sample = prior[-LOOKBACK:]
    return sum(sample) - max(sample) > 0


def walk_forward(events):
    """Freeze prior outcomes once per day, including observed setups skipped by both policies."""
    history, seen = [], set()
    for day, batch in groupby(events, key=lambda x: x["day"]):
        require(date.fromisoformat(day).isoformat() == day and
                (not history or history[-1][0] < day), "INVALID_CHRONOLOGY")
        rows = list(batch)
        values = [v for _, v in history[-LOOKBACK:]]
        use = rolling(values)
        for event in rows:
            key = day, event["symbol"]
            require(key not in seen, "DUPLICATE_SETUP")
            seen.add(key)
            yield event, use, len(values) == LOOKBACK
        for event in sorted(rows, key=lambda x: x["symbol"]):
            require(event["state"] == "PRICED" and event["entry"] > 0 and event["lot_size"] > 0,
                    "UNPRICED_HISTORY")
            cost = (event["entry"] + event["tick_paise"]) * event["lot_size"]
            history.append((day, Fraction(event["net_stress"], cost)))


def components(e, chosen, opposite):
    """Split the purchased leg's raw move into half the sum and half the difference.

    Opens are from the same candle minute, not simultaneous option quotes.
    This accounting identity cannot isolate theta, IV or a causal price driver.
    """
    i, j = e["first"], e["last"]
    if i not in opposite or j not in opposite:
        return None
    a = chosen[j][0] - chosen[i][0]
    b = opposite[j][0] - opposite[i][0]
    lot = e["lot_size"]
    common, relative = (a+b)*lot/2, (a-b)*lot/2
    cost = e["fees"] + 2 * lot * e["tick_paise"]
    require(common+relative-cost == e["net"], "ATTRIBUTION_MISMATCH")
    return dict(common=common, relative=relative, costs=cost, net=e["net"])


def evaluate(db, base, days):
    require(len({(d["day"], d["symbol"]) for d in days}) == len(days), "DUPLICATE_SESSION")
    events = []
    for d in days:
        if d["event"]:
            e = d["event"]
            require(e["day"] == d["day"] == e["expiry"] and e["symbol"] == d["symbol"],
                    "WRONG_SESSION")
            events.append(dict(e, complete=not d["counts"].get("MISSING_BARS")))
    for e, use, ready in walk_forward(events):
        s, m = Session(e["symbol"], e["day"]), e["minute"]
        require(e["decision_ms"] == s.at(m)+GRACE_MS and e["first"] == m+1
                and e["strategy"] == "S3", "WRONG_CLOCK")
        spot = market.rows(db, s, s.symbol, base)
        prior = [bar(s, i, s.index_key, spot[i]) for i in range(m-45, m-14) if i in spot]
        try:
            aligned = direction(s, m, e["side"], prior)
            missing = False
        except MissingEvidence as exc:
            if str(exc) != "MISSING_BARS":
                raise
            aligned, missing = False, True
        # From here down all fields are for attribution or evaluation only.
        path = price.series(db, base / "evaluation", e, s)
        keys = set(e["pair_keys"])
        require(len(keys) == 2 and e["contract_key"] in keys, "INVALID_PAIR")
        mate = (keys - {e["contract_key"]}).pop()
        other = dict(e, contract_key=mate, instrument_key=mate.rsplit("|", 1)[0],
                     side="PE" if e["side"] == "CE" else "CE")
        opposite = price.series(db, base / "evaluation", other, s)
        simulated = price.outcome(e, s, path, rule.HORIZON)
        require(all(e[k] == v for k, v in simulated.items()), "OUTCOME_DRIFT")
        sign = 1 if e["side"] == "CE" else -1
        start = e["first"]
        def move(h):
            # Index keys are candle END minutes. The option series uses START minutes.
            return 10000 * sign * (spot[start+h+1][0]/spot[start+1][0] - 1)

        require(all(i in spot for i in (m-15, m, start+1, start+6, start+11)), "SPOT_GAP")
        vix = market.rows(db, s, "INDIAVIX", base).get(m)
        yield dict(e, baseline=True, direction=aligned, rolling=use, warm=ready, gap=missing,
                   parts=components(e, path, opposite),
                   vix=vix[3]/100 if vix else None,
                   pre=10000 * sign * (spot[m][3]/spot[m-15][3] - 1),
                   spot5=move(5), spot10=move(10),
                   option10=100*(path[start+10][0]/path[start][0] - 1) if start+10 in path else None)


def cohort(rows):
    """Money in paise. The unadjusted gross backs out fees and both adverse ticks."""
    if not rows:
        return {"count": 0}
    nets = [r["net"] for r in rows]
    wins = [v for v in nets if v > 0]
    losses = [v for v in nets if v <= 0]
    vix = [r["vix"] for r in rows if r["vix"] is not None]
    options = [r["option10"] for r in rows if r["option10"] is not None]
    paired = [r["parts"] for r in rows if r["parts"] is not None]
    return dict(count=len(rows), wins=len(wins), net=sum(nets), median=median(nets),
                paired_count=len(paired),
                decomposition={k: sum(p[k] for p in paired) for k in ("common", "relative", "costs", "net")},
                mean_win=mean(wins) if wins else None, mean_loss=mean(losses) if losses else None,
                gross=sum(r["net"]+r["fees"]+2*r["tick_paise"]*r["lot_size"] for r in rows),
                mean_return_pct=mean(100*r["net"]/(r["entry"]*r["lot_size"]) for r in rows),
                stops=sum(r["reason"] == "STOP" for r in rows),
                vix=mean(vix) if vix else None, vix_count=len(vix),
                pre15_bp=mean(r["pre"] for r in rows),
                spot5_bp=mean(r["spot5"] for r in rows), positive5=sum(r["spot5"] > 0 for r in rows),
                spot10_bp=mean(r["spot10"] for r in rows), positive10=sum(r["spot10"] > 0 for r in rows),
                option10_pct=mean(options) if options else None, option_count=len(options))


def weekly_intervals(rows, policy, draws=10000):
    """Resample whole calendar weeks. Keep both indices together. Skips earn zero.

    Descriptive uncertainty conditional on observed decisions. This does not
    refit or recompute the control on shuffled trade histories.
    """
    if not rows:
        return {}
    weeks = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        w = weeks[date.fromisoformat(r["day"]).isocalendar()[:2]]
        w[0] += 1
        w[1] += r["net"]
        w[2] += r["net"] if r[policy] else 0
    values = np.asarray(list(weeks.values()), dtype=np.int64)
    rng = np.random.default_rng(20261224)
    result = values[rng.integers(len(values), size=(draws, len(values)))].sum(axis=1)
    def band(sums):
        return np.quantile(sums/result[:, 0], [0.025, 0.975]).round(2).tolist()
    return dict(weeks=len(weeks), vs_cash=band(result[:, 2]),
                vs_baseline=band(result[:, 2]-result[:, 1]))


def replay_without(rows, excluded):
    """Sensitivity only. Omitted setups cannot switch subsequent decisions on or off."""
    kept = [r for r in rows if not excluded(r)]
    recomputed = [dict(r, rolling=use, warm=ready) for r, use, ready in walk_forward(kept)]
    return totals(recomputed, "rolling")


def totals(rows, key):
    active = [r for r in rows if r[key]]
    net = sum(r["net"] for r in active)
    monthly = Counter()
    for r in active:
        monthly[r["day"][:7]] += r["net"]
    delayed = [r for r in active if r["delayed"]["state"] == "PRICED"]
    return dict(opportunities=len(rows), admitted=len(active), wins=sum(r["net"] > 0 for r in active),
                net=net, stress=sum(r["net_stress"] for r in active),
                net_ex_best_month=net-max(monthly.values(), default=0),
                net_ex_oct=sum(r["net"] for r in active if r["day"][:7] != "2026-10"),
                delta=net-sum(r["net"] for r in rows),
                delayed_n=len(delayed), delayed_base=sum(r["net"] for r in delayed),
                delayed=sum(r["delayed"]["net"] for r in delayed),
                eligible_books=sum("PAIR_OBSERVED" in r["books"].values() for r in active))


def report(days, rows):
    require(len(rows) == sum(d["event"] is not None for d in days), "MISSING_OUTCOMES")
    early = [r for r in rows if r["day"] < SPLIT]
    later = [r for r in rows if r["day"] >= SPLIT]
    october = [r for r in later if r["day"].startswith("2026-10")]
    samples = {"all": rows, "earlier": early, "later": later, "october": october,
               "other_recent": [r for r in later if r not in october],
               "october_puts": [r for r in october if r["side"] == "PE"],
               "remaining_recent": [r for r in later if r not in october or r["side"] != "PE"],
               "complete_early": [r for r in early if r["complete"]],
               "warm": [r for r in rows if r["warm"]]}
    for name in ("all", "earlier", "later"):
        for sub in ("NIFTY", "SENSEX", "CE", "PE"):
            samples[name+"/"+sub] = [r for r in samples[name] if sub in (r["symbol"], r["side"])]
    def by_period(label):
        result = defaultdict(list)
        for r in rows:
            result[label(date.fromisoformat(r["day"]))].append(r)
        return {period: {p: totals(group, p) for p in POLICIES} for period, group in result.items()}
    coverage = {}
    for name, subset in (("earlier", [d for d in days if d["day"] < SPLIT]),
                         ("later", [d for d in days if d["day"] >= SPLIT])):
        gaps = [d for d in subset if d["counts"].get("MISSING_BARS")]
        coverage[name] = dict(sessions=len(subset), incomplete=len(gaps),
                              windows=sum(d["counts"]["MISSING_BARS"] for d in gaps),
                              later_setup_after_gap=sum(bool(d["event"]) for d in gaps))
    omitted = {month: replay_without(rows, lambda r: r["day"][:7] == month)
               for month in sorted({r["day"][:7] for r in rows})}
    switches = [(r["day"], r["rolling"]) for i, r in enumerate(rows)
                if i and r["rolling"] != rows[i-1]["rolling"]]
    return dict(units="paise, percent or bp as indicated", split=SPLIT, coverage=coverage,
                rolling_switches=switches, omit_month_and_replay=omitted,
                omit_oct_puts_and_replay=replay_without(
                    rows, lambda r: r["day"][:7] == "2026-10" and r["side"] == "PE"),
                omit_gaps_and_replay=replay_without(rows, lambda r: not r["complete"]),
                prior_gaps=sum(r["gap"] for r in rows),
                attribution={k: cohort(v) for k,v in samples.items()},
                scores={k: {p: totals(v,p) for p in POLICIES} for k,v in samples.items()},
                intervals={k: {p: weekly_intervals(samples[k],p) for p in POLICIES}
                           for k in ("all", "earlier", "later", "warm")},
                monthly=by_period(lambda d: d.isoformat()[:7]),
                quarterly=by_period(lambda d: f"{d.year}-Q{(d.month-1)//3+1}"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("days", type=Path)
    args = parser.parse_args()
    days = json.loads(args.days.read_bytes())
    with MongoClient("mongodb://127.0.0.1:27017", retryWrites=False,
                     serverSelectionTimeoutMS=3000) as client:
        rows = list(evaluate(client.alphaforge, args.history, days))
    print(json.dumps(report(days, rows), allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
