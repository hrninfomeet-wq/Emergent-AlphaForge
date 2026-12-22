"""Classify settled paper outcomes and freeze loss filters before a later session."""

from collections import Counter
from math import isfinite

from app.shadow_evidence import SETUP, VERSION, _interval


def review(plan, update):
    state = update.get("status")
    if state == "expired":
        return {"outcome": "unfilled", "reason": update["exit_reason"], "false_positive": None}
    if state == "unresolved":
        return {"outcome": "unknown", "reason": update["exit_reason"], "false_positive": None}
    if state != "closed":
        return None
    pnl = update["net_rupees"]
    gross = (update["exit_price"] - plan["fill_price"]) * plan["quantity"]
    reason = "Costs exceeded the gross gain" if pnl < 0 <= gross else update["exit_reason"]
    return {
        "outcome": "win" if pnl > 0 else "loss" if pnl < 0 else "flat",
        "reason": reason,
        "net_rupees": pnl,
        "gross_rupees": round(gross, 2),
        "false_positive": (pnl <= 0) if plan.get("probability", {}).get("eligible") else None,
    }


def context(plan):
    return (plan.get("side"), plan.get("regime"))


def feedback_profile(rows, as_of):
    """Learn from all shadow fills, including suppressed alerts. No intraday parameter mutation."""
    rows = [
        r
        for r in rows
        if r.get("policy_version") == VERSION
        and r.get("session", "") < as_of
        and r.get("setup") == SETUP
        and r.get("status") == "closed"
        and isfinite(r["net_rupees"])
    ]
    days = sorted({r["session"] for r in rows})[-40:]
    rows = [r for r in rows if r["session"] in days]
    reasons = Counter(
        r.get("review", {}).get("reason") or r.get("exit_reason") or "Unknown"
        for r in rows
        if r["net_rupees"] <= 0
    )
    filters = []
    for side, regime in sorted({context(r) for r in rows if all(context(r))}):
        sample = [r for r in rows if context(r) == (side, regime)]
        dates = sorted({r["session"] for r in sample})
        if len(sample) < 20 or len(dates) < 8:
            continue
        interval = _interval(sample, dates, lambda r: r["net_rupees"])
        if interval and interval[1] < 0:
            filters.append(
                {
                    "side": side,
                    "regime": regime,
                    "samples": len(sample),
                    "sessions": len(dates),
                    "mean_net_interval": interval,
                }
            )
    return {
        "as_of": as_of,
        "samples": len(rows),
        "sessions": len(days),
        "losses": sum(r["net_rupees"] < 0 for r in rows),
        "false_positives": sum(r.get("review", {}).get("false_positive") is True for r in rows),
        "loss_reasons": dict(reasons),
        "filters": filters,
        "filter": "restrict" if filters else "observe",
        "reason": (
            "Loss filter active for listed trade contexts."
            if filters
            else (
                "Collecting settled paper outcomes."
                if not rows
                else "No loss filter met its evidence threshold."
            )
        ),
    }


def apply_feedback(probability, plan, profile):
    if (
        profile
        and profile["as_of"] == plan["session"]
        and any(context(plan) == (f["side"], f["regime"]) for f in profile["filters"])
    ):
        return {
            **probability,
            "eligible": False,
            "profit_if_filled": None,
            "fill_rate": None,
            "reason": "Prior paper outcomes suppressed alerts for this side and regime.",
            "feedback_filtered": True,
        }
    return probability
