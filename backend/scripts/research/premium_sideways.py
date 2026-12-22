"""Fixed-ATM research only. Compare actual next-eligible decisions and one range hypothesis.

The matched sample has no receipt-timed option chain. Never infer live Flow
ranking, scalp frequency, or order fills from this comparison.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from app import premium_chart as chart, premium_flow as flow
from scripts.research.premium_compare import COUNT, cash_check, replay, summarize
from scripts.research.premium_sample import opening


def outside_opening_range(spot, side):
    """At least three of five closes including the last beyond the 15m range."""
    if len(spot) < 20:
        return False
    if side == "CE":
        edge = max(b["high"] for b in spot[:15])
        beyond = [b["close"] > edge for b in spot[-5:]]
    else:
        edge = min(b["low"] for b in spot[:15])
        beyond = [b["close"] < edge for b in spot[-5:]]
    return beyond[-1] and sum(beyond) >= 3


def alternatives(sample, guarded):
    with gzip.open(sample, "rt", encoding="utf8") as stream:
        for r in map(json.loads, stream):
            symbol, day, side, lot = r["symbol"], r["date"], r["side"], r["lot"]
            start = opening(date.fromisoformat(day)) // 1000
            bars, spot = r["bars"][:COUNT], r["spot"][:COUNT]
            bars = bars[:chart._prefix(bars, start, option=True)]
            spot = spot[:chart._prefix(spot, start, option=False)]
            first = {}
            for i, raw in chart.pullbacks(bars, spot, side, lot, r["contract"]):
                plan = flow.guarded_pullback(raw, bars, spot, i, side, r["contract"], None)
                if plan is None:
                    continue
                first.setdefault("guarded", plan)
                prefix = spot[:i+1]
                passed = flow.chop_test(prefix, side)["allow"]
                if passed:
                    first.setdefault("flow_chop", plan)
                if passed or outside_opening_range(prefix, side):
                    first.setdefault("range_trial", plan)
                if len(first) == 3:
                    break
            for spread in (.004, .008):
                control = guarded[symbol, day, side, spread]
                if control.get("decision_ms") != first.get("guarded", {}).get("decision_ms"):
                    raise ValueError(f"Guarded replay diverged for {symbol} {day} {side}")
                for model in ("flow_chop", "range_trial"):
                    status = "filtered" if first else control["status"]
                    outcome = None
                    if model in first:
                        status, outcome = flow.settle(first[model], bars, start, COUNT, symbol, lot, spread, COUNT-1)
                    if model == "flow_chop":
                        # Independently verify that the production evaluator scans past rejections.
                        check = flow.evaluate_flow(bars, spot, start, COUNT, symbol, side, lot, r["contract"],
                                                   expiry=r["expiry"], strike=r["strike"], square=COUNT-1,
                                                   spread=spread, strict_chop=True)
                        if check != (status, outcome):
                            raise ValueError(f"Strict replay diverged for {symbol} {day} {side}")
                    row = {k: control[k] for k in ("period", "symbol", "day", "side", "lot", "regime", "contract")}
                    row.update(outcome or {}, model=model, status=status, spread=spread)
                    if status == "closed":
                        cash_check(row)
                    yield row


def paired(control, trial):
    daily = defaultdict(int)
    replaced = []
    dropped = 0
    for row in trial:
        base = control[row["symbol"], row["day"], row["side"], row["spread"]]
        daily[row["day"]] += round(row.get("net", 0) * 100) - round(base.get("net", 0) * 100)
        if base.get("decision_ms") and base["decision_ms"] != row.get("decision_ms"):
            dropped += 1
            if row.get("decision_ms"):
                replaced.append(row)
    values = np.array([daily[k] for k in sorted(daily)])
    # Resample consecutive trading days together, retaining both indices and zero-fill days.
    rng = np.random.default_rng(1412)
    starts = rng.integers(0, len(values), size=(20000, (len(values) + 4) // 5))
    ix = ((starts[:, :, None] + np.arange(5)) % len(values)).reshape(20000, -1)[:, :len(values)]
    totals = values[ix].sum(axis=1) / 100
    return dict(delta_inr=round(float(values.sum()) / 100, 2),
                paired_block5_p025_p975=np.quantile(totals, [.025, .975]).round(2).tolist(),
                rejected_first=dropped, later_attempts=len(replaced), later_closed=summarize(replaced)["trades"],
                later_net=summarize(replaced)["net"])


def compare(sample):
    rows = list(replay(sample, ("guarded",), oos=True))
    guarded = {(r["symbol"], r["day"], r["side"], r["spread"]): r for r in rows if r["model"] == "guarded"}
    rows.extend(alternatives(sample, guarded))
    panels = {}
    for spread in (.004, .008):
        for model in ("baseline", "guarded", "flow_chop", "range_trial"):
            selected = [r for r in rows if r["spread"] == spread and r["model"] == model]
            held = [r for r in selected if r["period"] != "development"]
            panel = {p: summarize([r for r in selected if r["period"] == p])
                     for p in ("development", "validation", "test")}
            panel["combined"] = summarize(held)
            panel["without_november"] = summarize([r for r in held if not r["day"].startswith("2026-11")])
            for field, groups in [("symbol", ("NIFTY", "SENSEX")), ("regime", ("trending", "choppy", "expiry", "unknown"))]:
                for group in groups:
                    panel[group] = summarize([r for r in held if r[field] == group])
            if model in ("flow_chop", "range_trial"):
                panel["vs_guarded"] = paired(guarded, held)
            panels[f"{model}_{round(spread*10000)}bp"] = panel
    return dict(sample_sha256=hashlib.sha256(sample.read_bytes()).hexdigest(),
                basis="Fixed 09:30 ATM option bars. Prior splits already examined. No ranked chain or quote fills.",
                panels=panels)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    result = compare(args.sample)
    args.report.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf8")
    for name, panel in result["panels"].items():
        print(name, [(k, panel[k]["net"]) for k in ("development", "validation", "test", "combined")],
              panel.get("vs_guarded", {}))
