"""Read-only projection over a verified live_view. No new signals, fills or persisted state."""

from .config import MINUTE, OPEN, REFERENCE
from .market_regime import master_view as _regime
from .diagnostics import category
from .local_fields import MODE, NAMES
from .policy import PRIORITY, WINDOWS
from .preopen_study import DAILY_CASH, valid_variant
from .terms import paise, stamp


def _lane(row):
    return row["strategy"], row["mode"], row.get("variant")


def _issue(s, view, event, minute, status):
    name, mode, variant = _lane(event)
    when = event["decision_ms"]
    ready = view.get("readiness") or {}
    if not status or status["decision_ms"] != when or status["reason"] != event["reason"]:
        return "UNVERIFIED_OBSERVATION"
    if category(status["reason"]) in ("restricted", "no_setup"):
        return status["reason"]
    if (event.get("details") or {}).get("recovered_history"):
        return "RECOVERED_HISTORY"
    if any(g["strategy"] == name and g["mode"] == mode and when <= g["decision_ms"] <= view["as_of_ms"]
           for g in view.get("view_gaps", ())):
        return "OBSERVATION_GAP"
    if name not in WINDOWS or not WINDOWS[name][0] <= minute < WINDOWS[name][1]:
        return "WINDOW_BLOCKED"
    if mode not in ("strict", MODE) or (mode == MODE and not ready.get("local")):
        return "UNAVAILABLE_MODE"
    if variant and (mode != MODE or not valid_variant(name, variant, s.symbol)):
        return "INVALID_STUDY_VARIANT"
    if mode == MODE and not variant and name not in NAMES:
        return "UNAVAILABLE_MODE"
    if not all(paise(event.get(k)) for k in ("premium", "spot", "strike")):
        return "MISSING_PRICE"
    if name == "S5":
        # Its strict journal already proved the crossing, gap filter and price band.
        # The shared observer references the same ID. Never count it as a second vote.
        pins = [p for p in view["events"] if p["kind"] == "setup" and p["strategy"] == name
                and p["contract_key"] == event["contract_key"] and p["side"] == event["side"]
                and p["reason"] == "REFERENCE_FROZEN" and s.at(REFERENCE) <= p["decision_ms"] < s.at(REFERENCE + 1)]
        base = paise((event.get("details") or {}).get("base"))
        if (len(pins) != 1 or pins[0].get("strike") != event["strike"] or not base
                or base != paise(pins[0].get("premium"))
                or 2 * paise(event["premium"]) < 3 * base):
            return "MISSING_S5_REFERENCE"
        return None
    known = stamp(ready.get("master_known_ms"))
    if ready.get("master_expiry") != event["expiry"] or not s.at(0) <= known <= when:
        return "UNPROVEN_MASTER"
    if name in ("S3", "S4"):
        return None if event["expiry"] == s.day else "NOT_EXPIRY_DAY"
    if ready.get("master") != "PREOPEN" or known > s.at(OPEN):
        return "UNPROVEN_MASTER"
    if minute % 5 or 720 <= minute < 810:
        return "WINDOW_BLOCKED"
    if name == "S2" and not ready.get("preopen_cycle" if variant else "cycle"):
        return "ANCHOR_INCOMPLETE"
    if name == "S6" and not ready.get("daily_cash" if variant == DAILY_CASH else "fixed_cash" if variant else "basket"):
        return "MISSING_BASKET"
    return None


def route(s, view, *, bars=None):
    """Choose at most one same-side observation from this minute's complete consensus."""
    cutoff = view["as_of_ms"]
    minute = (cutoff - s.at(0)) // MINUTE
    start = s.at(minute)
    blocked = {}
    result = dict(observation_only=True, minute=minute, decision_ms=None, signal_id=None,
                  strategy=None, side=None, regime=dict(state="UNKNOWN"))

    def finish(reason):
        rows = [dict(strategy=name, mode=mode, reason=code, **({"variant": variant} if variant else {}))
                for (name, mode, variant), code in sorted(blocked.items(), key=lambda pair: str(pair[0]))]
        return dict(result, reason=reason, blocked=rows)

    if view.get("status") != "ENABLED" or view.get("symbol") != s.symbol or view.get("session") != s.day:
        return finish("WRONG_LIVE_SCOPE")
    statuses = {_lane(r): r for r in view["decisions"] if start <= r["decision_ms"] <= cutoff}
    for lane, status in statuses.items():
        reason = status["reason"]
        if reason in ("CURRENT_EXPIRY_CONFLICT", "PINNED_EXPIRY_CHANGED"):
            return finish(reason)
        if category(reason) == "data_gaps":
            blocked[lane] = reason
    groups = [d for d in view["master_decisions"] if d["minute"] == minute and d["decision_ms"] <= cutoff]
    clock = groups[0]["decision_ms"] if len(groups) == 1 else cutoff
    regime = result["regime"] = _regime(s, bars, minute, clock)
    if len(groups) != 1:
        return finish("NO_CURRENT_OBSERVATION")
    group, = groups
    result["decision_ms"] = group["decision_ms"]
    if group.get("pending"):
        return finish("AWAITING_CONSENSUS")
    if group["side"] not in ("CE", "PE") or group["reason"] == "SIDE_CONFLICT":
        return finish("SIDE_CONFLICT")
    events = [e for e in view["events"] if e["kind"] == "signal" and start <= e["decision_ms"] <= cutoff]
    if not events or sorted(e["id"] for e in events) != sorted(group["signal_ids"]):
        return finish("INCOMPLETE_CONSENSUS")
    eligible, strikes = [], {}
    for event in events:
        if event["side"] != group["side"] or "SIDE_CONFLICT" in (event["reason"], event.get("arbitration")):
            return finish("SIDE_CONFLICT")
        if (event["id"] != event.get("signal_id") or event["symbol"] != s.symbol or event["session"] != s.day
                or event["expiry"] != view["expiry"] or event["expiry"] < s.day
                or event["contract_key"] != event["instrument_key"] + "|" + event["expiry"]
                or not event["instrument_key"].startswith(s.study.segment + "|")):
            return finish("WRONG_LIVE_SCOPE")
        if strikes.setdefault(event["contract_key"], event.get("strike")) != event.get("strike"):
            return finish("CONTRACT_CONFLICT")
        lane = _lane(event)
        issue = blocked.get(lane) or _issue(s, view, event, minute, statuses.get(lane))
        if issue:
            blocked[lane] = issue
        else:
            eligible.append(event)
    if not eligible:
        return finish("INSUFFICIENT_INPUTS")
    # Fixed preference among independently confirmed, same-side signals only.
    # Missing context preserves the existing replay priority. No P&L feedback.
    trend = {"TREND_UP": "CE", "TREND_DOWN": "PE"}.get(regime["state"])
    preferred = ("S1", "S2", "S5") if trend == group["side"] else ()
    winner = min(eligible, key=lambda e: (e["strategy"] not in preferred, PRIORITY.index(e["strategy"]),
                                          e["mode"] != "strict", e["contract_key"], e["id"]))
    result.update(signal_id=winner["id"], strategy=winner["strategy"], side=winner["side"])
    return finish("OBSERVATION_ONLY")
