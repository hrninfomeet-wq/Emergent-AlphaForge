"""Walk-forward spot regime reference and paired paper outcome accounting."""

from collections import defaultdict
from datetime import datetime
from math import fsum, isfinite
from statistics import median

from app.candle_versions import asof_candle
from app.option_flow import IST
from app.session_spec import SESSION_OPEN_MIN

VERSION = "mtf-efficiency-v1"
WINDOW = 15
REFERENCE_SESSIONS = 20
MIN_REFERENCES = 10


def path_efficiency(closes):
    if len(closes) != WINDOW + 1:
        return None
    path = fsum(abs(current - previous) for previous, current in zip(closes, closes[1:]))
    return (closes[-1] - closes[0]) / path if path else None


def build_reference(raw, cutoff_ms):
    from app.mtf_resumption import MINUTE, session_bounds

    days = defaultdict(dict)
    for row in raw:
        bar = asof_candle(row, cutoff_ms, allow_legacy=True)
        if bar and isinstance(bar.get("close"), (int, float)) and isfinite(bar["close"]) and bar["close"] > 0:
            stamp = bar["ts"]
            day = datetime.fromtimestamp(stamp / 1000, IST).date().isoformat()
            days[day][stamp] = bar["close"]

    complete = {}
    for day in sorted(days, reverse=True):
        _, start, end, spec = session_bounds(day)
        expected = range(start, end, MINUTE)
        if spec.open_min != SESSION_OPEN_MIN or not expected or any(stamp not in days[day] for stamp in expected):
            continue
        complete[day] = [days[day][stamp] for stamp in expected]
        if len(complete) == REFERENCE_SESSIONS:
            break

    slots = defaultdict(list)
    for prices in complete.values():
        for i in range(WINDOW, len(prices)):
            result = path_efficiency(prices[i - WINDOW:i + 1])
            if result is not None:
                slots[str(i + 1)].append(abs(result))
    return {
        "days": sorted(complete),
        "slots": {slot: {"median": median(samples), "observations": len(samples)}
                  for slot, samples in slots.items() if len(samples) >= MIN_REFERENCES},
    }


def verdict(reference, close_slot, efficiency, side):
    basis = (reference or {}).get("slots", {}).get(str(close_slot))
    signed = None if efficiency is None else efficiency if side == "CE" else -efficiency
    decision = "unavailable" if basis is None or signed is None else (
        "retain" if signed >= basis["median"] else "skip"
    )
    return {"version": VERSION, "decision": decision, "signed_efficiency": signed,
            "reference": basis["median"] if basis else None,
            "observations": basis["observations"] if basis else 0}


def compare_outcomes(rows):
    """Pair the same settled paper opportunities; a skipped trade contributes zero."""
    groups = defaultdict(list)
    for row in rows:
        route = "same_day" if row.get("target_expiry") == row["session"] else (
            "rollover" if row.get("features", {}).get("expiry_rollover") else "ordinary"
        )
        groups[(row["trigger_timeframe"], route)].append(row)
    results = []
    for (trigger, route), cohort in sorted(groups.items()):
        pairs = []
        for row in cohort:
            choice = row["adaptive_filter"]["decision"]
            if choice not in ("retain", "skip"):
                continue
            net = 0.0 if row["status"] == "expired" else row.get("net_rupees")
            if row["status"] in ("closed", "expired") and isinstance(net, (float, int)) and isfinite(net):
                pairs.append((row, choice, net))
        results.append({
            "trigger": trigger, "expiry_route": route, "opportunities": len(cohort),
            "paired": len(pairs), "closed": sum(row["status"] == "closed" for row, _, _ in pairs),
            "sessions": len({row["session"] for row, _, _ in pairs}),
            "baseline_net": round(fsum(net for _, _, net in pairs), 2) if pairs else None,
            "filter_net": round(fsum(net for _, choice, net in pairs if choice == "retain"), 2) if pairs else None,
        })
    return results
