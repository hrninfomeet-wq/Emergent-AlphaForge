"""Preregistered paired higher-timeframe paper filter on the baseline's exact fills."""

from collections import defaultdict
from math import isfinite

from app.forward_validation import POLICY
from app.shadow_evidence import CONTROL, MODEL_WINDOW, SETUP, _interval, build_evidence

VERSION = "index-htf-filter-v1"
TRENDS = (SETUP, "price_only_resumption", "opening_range_hold")
REVERSALS = ("sweep_retest", "sensex_mean_reversion")


def qualify(context, candidate):
    def result(decision, reason):
        return {"version": VERSION, "decision": decision, "reason": reason}

    if context.get("room_status") not in ("known", "no_level_ahead"):
        return result("unknown", "Daily or hourly levels or index risk unavailable.")
    levels = [candidate.get(key) for key in ("entry_spot", "invalid_spot", "target_spot")]
    if any(not isinstance(v, (int, float)) or not isfinite(v) or v <= 0 for v in levels):
        return result("unknown", "The index entry, stop or target is unavailable.")
    entry, stop, target = levels
    if (target-entry) * (entry-stop) <= 0:
        return result("unknown", "The index entry, stop and target do not define directional risk.")
    needed = abs((target-entry) / (entry-stop))
    if context["room_status"] == "known" and context["room_r"] < needed:
        return result("skip", "A higher-timeframe level lies before the index target.")
    if candidate["setup"] in TRENDS:
        alignment = context.get("alignment")
        if alignment == "unknown" or not alignment:
            return result("unknown", "Waiting for both directional readings.")
        if alignment != "aligned":
            return result("skip", "The daily and hourly trends do not both support this direction.")
    elif candidate["setup"] in REVERSALS:
        if context.get("anchor_r") is None or context["anchor_r"] > 1:
            return result("skip", "No reversal level within the planned index stop distance.")
    else:
        return result("unknown", "Setup has no registered higher-timeframe rule.")
    return result("take", "The registered higher-timeframe conditions are met.")


def _drawdown(rows, keep):
    equity = peak = maximum = 0
    for row in sorted(rows, key=lambda r: (r.get("exit_ms") or r["decision_ms"], r["decision_ms"])):
        equity += (row.get("net_rupees") or 0) if keep(row) else 0
        peak = max(peak, equity)
        maximum = max(maximum, peak - equity)
    return round(maximum, 2)


def compare(rows, complete_days, as_of):
    days = sorted({d for d in complete_days if d < as_of})[-MODEL_WINDOW:]
    forward = days[80:]
    groups = defaultdict(list)
    kept = []
    dates = set(days)
    for r in rows:
        verdict = r.get("challenger", {})
        if r["session"] not in dates or verdict.get("version") != VERSION:
            continue
        groups[r["setup"]].append(r)
        if verdict["decision"] == "take" and (
            r["setup"] == CONTROL or r.get("baseline_probability", {}).get("eligible")
        ):
            kept.append({**r, "policy_version": VERSION})
    model = build_evidence(kept, days, as_of, version=VERSION)
    summary = {}
    for setup, group in groups.items():
        settled = [
            r
            for r in group
            if r["status"] == "expired"
            or (
                r["status"] == "closed"
                and isinstance(r.get("net_rupees"), (int, float))
                and isfinite(r["net_rupees"])
            )
        ]
        has = lambda r: r["challenger"]["decision"] != "unknown"
        retains = lambda r: r["challenger"]["decision"] != "skip"
        value = lambda r: r.get("net_rupees") or 0
        count = len(settled)
        fills = [r for r in settled if r["status"] == "closed"]
        skipped = [r for r in settled if not retains(r)]
        forward_dates = set(forward)
        fwd = [r for r in settled if r["session"] in forward_dates]
        fwd_all = [r for r in group if r["session"] in forward_dates]

        def bounds(sample, dates):
            return (
                _interval(sample, dates, lambda r: 0 if retains(r) else -value(r))
                if sample and len(dates) >= 2 * POLICY["block_length"]
                else None
            )

        interval = bounds(settled, days)
        test_interval = bounds(fwd, forward)
        alert_rows = [r for r in fwd_all if r.get("baseline_probability", {}).get("eligible")]
        alert_settled = [r for r in fwd if r.get("baseline_probability", {}).get("eligible")]
        alert_interval = bounds(alert_settled, forward)
        # Release requires a separate, successful model and a paired forward advantage.
        eligible = bool(
            setup == SETUP
            and model["eligible"]
            and alert_interval
            and alert_interval[0] > 0
            and len({r["session"] for r in alert_rows}) >= POLICY["min_forward_sessions"]
            and sum(r["status"] == "closed" for r in alert_settled) >= POLICY["min_forward_trades"]
            and len(alert_settled) >= POLICY["min_option_coverage"] * len(alert_rows)
            and sum(has(r) for r in alert_rows) >= POLICY["min_option_coverage"] * len(alert_rows)
            and all(r["status"] != "unresolved" for r in alert_rows)
        )
        summary[setup] = dict(
            opportunities=len(group),
            known_context=sum(map(has, group)),
            settled=count,
            filled=len(fills),
            kept=sum(r["challenger"]["decision"] == "take" for r in group),
            skipped=sum(not retains(r) for r in group),
            unknown=sum(not has(r) for r in group),
            baseline_net_per_opportunity=round(sum(map(value, settled)) / count, 2) if count else None,
            challenger_net_per_opportunity=(
                round(sum(value(r) for r in settled if retains(r)) / count, 2) if count else None
            ),
            baseline_fill_rate=len(fills) / count if count else None,
            challenger_fill_rate=sum(retains(r) for r in fills) / count if count else None,
            missed_winners=sum(value(r) > 0 for r in skipped),
            avoided_losses=sum(value(r) < 0 for r in skipped),
            baseline_drawdown_rupees=_drawdown(settled, lambda r: True) if count else None,
            challenger_drawdown_rupees=_drawdown(settled, retains) if count else None,
            eligible=eligible,
            paired_interval=interval,
            forward_paired_interval=test_interval,
            complete_sessions=len(days),
            eligible_alerts_forward=len(alert_rows),
            alert_uplift_interval=alert_interval,
        )
    return {"version": VERSION, "as_of": as_of, "by_setup": summary}, model
