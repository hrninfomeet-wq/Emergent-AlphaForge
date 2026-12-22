"""Matched one-lot paper replay. Run with PYTHONPATH=backend and a premium_sample cache.

Default compares development only. --oos requires one frozen --profile and adds
sequential validation/test months plus a full 80bp-per-side stress replay.
Day regimes are retrospective descriptions and never enter either strategy.
"""
import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from app import premium_chart as baseline
from app.nse_calendar import is_trading_day
from app.session_spec import session_spec
from scripts.research.premium_sample import TEST, VALIDATION, opening

COUNT = 346
PROFILES = ("balanced", "strict", "guarded")


def regime(record, start):
    if record["expiry"] == record["date"]:
        return "expiry"
    spot = record["spot"][:COUNT]
    if baseline._prefix(spot, start, option=False) != COUNT:
        return "unknown"
    span = max(x["high"] for x in spot) - min(x["low"] for x in spot)
    move = abs(spot[-1]["close"] - spot[0]["open"])
    return "trending" if span and 2 * move >= span else "choppy"


def previous_day(day):
    day -= timedelta(days=1)
    while not is_trading_day(day.isoformat()):
        day -= timedelta(days=1)
    return day.isoformat()


def cash_check(row):
    """Independently check the dated option charges and one-lot cash subtraction."""
    buy, sell, fees, net = (Decimal(str(row[k])) for k in ("entry", "exit", "fees", "net"))
    rate = Decimal(".0003553" if row["symbol"] == "NIFTY" else ".000325")
    stt = Decimal(".001" if row["day"] < "2026-04-01" else ".0015")
    cost = row["lot"] * (sell * stt + buy * Decimal(".00003") +
                         (buy + sell) * Decimal("1.18") * (rate + Decimal(".000001")))
    if fees != cost.quantize(Decimal(".01")) or net != (sell - buy) * row["lot"] - fees:
        raise ValueError(f"Cash mismatch for {row['contract']} {row['day']}")


def replay(source, profiles, oos):
    from app.premium_flow import evaluate_flow

    seen = set()
    levels = {}
    with gzip.open(source, "rt") as stream:
        for line in stream:
            r = json.loads(line)
            day = r["date"]
            period = "test" if day >= TEST else "validation" if day >= VALIDATION else "development"
            if period != r["period"]:
                raise ValueError(f"Period mismatch on {day}")
            if not oos and period != "development":
                continue
            symbol, side = r["symbol"], r["side"]
            key = symbol, day, side
            if key in seen or day > r["expiry"]:
                raise ValueError(f"Duplicate or expired sample {key}")
            seen.add(key)
            stamp = date.fromisoformat(day)
            start = opening(stamp) // 1000
            previous = levels.get((symbol, previous_day(stamp)))
            spot = r["spot"]
            # Standard premium_sample tapes end early. Never treat 15:00 as the close.
            if (len(spot) == session_spec(day).expected_candles and len(spot) > COUNT and
                    baseline._prefix(spot, start, option=False) == len(spot)):
                levels[symbol, day] = max(b["high"] for b in spot), min(b["low"] for b in spot)
            args = (r["bars"][:COUNT], spot[:COUNT], start, COUNT, symbol, side, r["lot"], r["contract"])
            metadata = {k: r[k] for k in ("period", "symbol", "side", "strike", "expiry", "lot", "contract")}
            metadata.update(day=day, regime=regime(r, start), previous=previous)
            for spread in ((.004, .008) if oos else (.004,)):
                for model in ("baseline", *profiles):
                    if model == "baseline":
                        status, result = baseline.evaluate(*args, spread=spread)
                    else:
                        status, result = evaluate_flow(*args, spread=spread, expiry=r["expiry"],
                                                       vix=r["vix"][:COUNT], strike=r["strike"],
                                                       previous=previous, profile=model, square=COUNT - 1)
                    row = dict(result or {})
                    row.update(metadata, model=model, spread=spread, status=status)
                    if status == "closed":
                        cash_check(row)
                    yield row


def summarize(rows):
    sessions = {r["day"] for r in rows}
    closed = [r for r in rows if r["status"] == "closed"]
    by_time = defaultdict(int)
    by_day = defaultdict(int)
    wins, losses = [], []
    for row in closed:
        value = round(row["net"] * 100)
        by_time[row["exit_ms"]] += value
        by_day[row["day"]] += value
        if value > 0:
            wins.append(value)
        elif value < 0:
            losses.append(value)
    # Same-minute exits settle together. Row ordering cannot change the drawdown.
    equity = peak = dd = 0
    for timestamp in sorted(by_time):
        equity += by_time[timestamp]
        peak = max(peak, equity)
        dd = max(dd, peak - equity)
    n = len(closed)
    return dict(contracts=len(rows), sessions=len(sessions), active_days=len(by_day),
                statuses=dict(Counter(r["status"] for r in rows)), trades=n,
                wins=len(wins), losses=len(losses), net=equity / 100,
                fees=sum(round(r["fees"] * 100) for r in closed) / 100,
                expectancy=round(equity / (100 * n), 2) if n else None,
                profit_factor=round(sum(wins) / -sum(losses), 4) if losses else None,
                win_pct=round(100 * len(wins) / n, 2) if n else None,
                avg_win=round(sum(wins) / (100 * len(wins)), 2) if wins else None,
                avg_loss=round(sum(losses) / (100 * len(losses)), 2) if losses else None,
                drawdown=dd / 100, trades_per_day=round(n / len(sessions), 5) if sessions else None,
                net_ex_best_day=(equity - max(by_day.values(), default=0)) / 100)


def breakdown(rows):
    results = {"all": summarize(rows)}
    for symbol in ("NIFTY", "SENSEX"):
        subset = [r for r in rows if r["symbol"] == symbol]
        results[symbol] = summarize(subset)
        for name in ("trending", "choppy", "expiry", "unknown"):
            results[f"{symbol}_{name}"] = summarize([r for r in subset if r["regime"] == name])
    return results


def report(rows):
    groups = defaultdict(list)
    for row in rows:
        tag = f"{row['model']}_{round(row['spread'] * 10000)}bp"
        groups[tag, row["period"]].append(row)
        if row["period"] != "development":
            groups[tag, "oos"].append(row)
            groups[tag, row["day"][:7]].append(row)
    results = defaultdict(dict)
    for (tag, period), group in sorted(groups.items()):
        results[tag][period] = breakdown(group)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument("--profile", choices=PROFILES)
    parser.add_argument("--oos", action="store_true")
    parser.add_argument("--rejected-is", type=Path, help="Prior development-only report from this sample and code")
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--trades", required=True, type=Path)
    args = parser.parse_args()
    if args.oos and not args.profile:
        parser.error("Freeze one --profile before --oos")
    from app import option_costs, premium_flow
    hashes = {path.name: hashlib.sha256(path.read_text(encoding="utf8").encode()).hexdigest()
              for path in (Path(baseline.__file__), Path(premium_flow.__file__), Path(option_costs.__file__),
                           Path(__file__))}
    hashes["sample_gzip"] = hashlib.sha256(args.sample.read_bytes()).hexdigest()
    payload = {"sha256": hashes}
    if args.rejected_is:
        initial = json.loads(args.rejected_is.read_text(encoding="utf8"))
        if not args.oos or initial["sha256"] != hashes or any(
                set(v) != {"development"} for v in initial["results"].values()):
            parser.error("--rejected-is requires --oos and matching development data and code")
        payload["rejected_development"] = {
            tag: sections["development"] for tag, sections in initial["results"].items()
            if tag not in ("baseline_40bp", f"{args.profile}_40bp")}
    profiles = (args.profile,) if args.profile else PROFILES
    rows = list(replay(args.sample, profiles, args.oos))
    if not rows:
        parser.error("No matching sample")
    results = report(rows)
    if args.rejected_is:
        for tag in ("baseline_40bp", f"{args.profile}_40bp"):
            if results[tag]["development"] != initial["results"][tag]["development"]:
                parser.error("Development replay changed")
    payload["results"] = results
    args.trades.write_text("".join(json.dumps(r, allow_nan=False) + "\n" for r in rows), encoding="utf8")
    # Keep one metric set per line so changes to an individual split remain reviewable.
    output = json.dumps(payload, allow_nan=False, separators=(",", ":"))
    args.report.write_text(output.replace('{"contracts":', '\n{"contracts":') + "\n", encoding="utf8")
    for model, sections in results.items():
        for period in ("development", "validation", "test", "oos"):
            if period in sections:
                print(model, period, json.dumps(sections[period]["all"]))


if __name__ == "__main__":
    main()
