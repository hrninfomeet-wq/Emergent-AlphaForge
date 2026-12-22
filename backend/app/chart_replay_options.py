"""Read-only as-of views of archived Option Signals paper receipts."""

from app.instruments import INSTRUMENT_KEYS


_SYMBOLS = {INSTRUMENT_KEYS[symbol]: symbol for symbol in ("NIFTY", "SENSEX")}
_DECISION_FIELDS = (
    "id", "symbol", "kind", "research_only", "side", "setup", "session", "decision_ms",
    "entry_spot", "invalid_spot", "target_spot", "entry_limit", "stop", "risk_rupees",
    "quantity", "expires_ms",
)
_INITIAL = {"pending", "blocked", "research"}
_NEXT = {"pending": {"filled", "expired"}, "filled": {"closed", "unresolved"}}
_CONTRACT = ("instrument_key", "side", "expiry", "strike", "lot_size")
_PROJECTION = dict.fromkeys((*_DECISION_FIELDS, "blocker", "signal_ms", "events", "filled_ms",
                            "fill_price", "target", "exit_ms", "exit_price", "net_rupees", "charges",
                            *(f"contract.{field}" for field in _CONTRACT)), 1)
_MAX_RECEIPTS = 1000


def _select(row, fields):
    return {field: row[field] for field in fields if field in row}


def _as_of(row, first_ms, cutoff_ms):
    decision = row.get("decision_ms")
    events = row.get("events")
    if (not isinstance(decision, int) or not first_ms <= decision <= cutoff_ms
            or not isinstance(row.get("id"), str) or not row["id"]
            or not isinstance(events, list) or not events):
        return None

    initial = events[0]
    if not isinstance(initial, dict) or initial.get("at_ms") != decision or initial.get("status") not in _INITIAL:
        return None

    plan = {**_select(row, _DECISION_FIELDS), "status": initial["status"], "updated_ms": decision,
            "events": [_select(initial, ("status", "at_ms"))]}
    if plan["status"] == "blocked" and isinstance(row.get("blocker"), str):
        plan["blocker"] = row["blocker"]
    if isinstance(row.get("contract"), dict):
        plan["contract"] = _select(row["contract"], _CONTRACT)
    signal = row.get("signal_ms")
    if isinstance(signal, int) and 0 < signal <= decision:
        plan["signal_ms"] = signal

    for event in events[1:]:
        if not isinstance(event, dict):
            break
        at_ms, status = event.get("at_ms"), event.get("status")
        if (not isinstance(at_ms, int) or not plan["updated_ms"] <= at_ms <= cutoff_ms
                or status not in _NEXT.get(plan["status"], ())):
            break
        if status == "filled":
            if at_ms != row.get("filled_ms"):
                break
            # The archive replaces the initial premium target on fill.
            plan.update(_select(row, ("filled_ms", "fill_price", "target")))
        if status in ("closed", "unresolved"):
            if at_ms != row.get("exit_ms"):
                break
            plan["exit_ms"] = at_ms
        if status == "closed":
            plan.update(_select(row, ("exit_price", "net_rupees", "charges")))
        safe_event = _select(event, ("status", "at_ms"))
        if isinstance(event.get("reason"), str):
            safe_event["reason"] = plan["exit_reason"] = event["reason"]
        plan["events"].append(safe_event)
        plan.update(status=status, updated_ms=at_ms)
    return plan


async def replay_option_signals(db, instrument: dict, from_time: int, cursor_end: int) -> list[dict]:
    """Return paper receipts in the visible range; input times are UTC seconds."""
    symbol = _SYMBOLS.get(instrument.get("instrument_key")) if instrument.get("kind") == "index" else None
    if symbol is None or not 0 < from_time <= cursor_end:
        return []
    first_ms, cutoff_ms = from_time * 1000, cursor_end * 1000
    rows = await db.chart_option_plans.find(
        {"symbol": symbol, "decision_ms": {"$gte": first_ms, "$lte": cutoff_ms}}, {"_id": 0, **_PROJECTION},
    ).sort("decision_ms", -1).limit(_MAX_RECEIPTS).to_list(_MAX_RECEIPTS)
    return [plan for row in rows if row.get("symbol") == symbol and (plan := _as_of(row, first_ms, cutoff_ms))]
