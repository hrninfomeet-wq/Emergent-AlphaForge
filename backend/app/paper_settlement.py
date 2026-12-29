"""Cash exercise for long paper index options that actually survive to expiry."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from app.live_friction import FrictionConfig
from app.option_costs import cost_config_for_exchange, round_trip_charges
from app.session_spec import IST
from app.settlement import applies, book, cutoff_ms, positive, settlement_value
from app.signal_lifecycle import exit_linked_signal


def expired_reference(trade, at_ms):
    terms = trade.get("option_contract") or {}
    symbol, expiry = terms.get("underlying"), terms.get("expiry_date")
    if not applies(symbol, expiry) or at_ms < cutoff_ms(expiry):
        return None
    return book.reference(symbol, expiry, at_ms)


def cash_close(trade, reference, at_ms):
    """No sell order, sell slippage or exit brokerage. Preserve the last premium."""
    terms = trade["option_contract"]
    symbol, expiry = terms["underlying"], terms["expiry_date"]
    if (reference.get("symbol") != symbol or reference.get("expiry") != expiry
            or reference["status"] != "final" or not cutoff_ms(expiry) <= reference["available_at_ms"] <= at_ms
            or trade.get("status") != "OPEN"):
        raise ValueError("Unconfirmed or out-of-scope settlement")
    cash = settlement_value(reference, terms.get("strike"), terms.get("side"))
    qty = trade.get("quantity")
    if cash is None or type(qty) is not int or qty <= 0 or not positive(trade.get("entry_price")):
        raise ValueError("Incomplete expiry contract")
    entry = trade["entry_price"]
    raw = trade.get("raw_entry_price", entry)
    friction = FrictionConfig.from_dict(trade.get("friction"))
    cfg = friction.costs if friction.enabled else cost_config_for_exchange("BFO" if symbol == "SENSEX" else "NFO")
    # Finance Act 2026, s.98 table 4(b). ITM exercise tax applies to the
    # intrinsic amount. Existing buy fee schedule applies once to the entry.
    from dataclasses import replace
    charges = round_trip_charges(entry_premium=entry, exit_premium=0, quantity=qty,
                                 cfg=replace(cfg, brokerage_per_order=cfg.brokerage_per_order / 2),
                                 exit_ts=expiry)
    value = Decimal(str(cash)) * qty
    stt = value * Decimal("0.0015")
    def rupees(n):
        return float(n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    charges["stt"] = rupees(stt)
    charges["total_charges"] = rupees(Decimal(str(charges["total_charges"])) + stt)
    cost = Decimal(str(charges["total_charges"]))
    before = value - Decimal(str(entry)) * qty
    gross = value - Decimal(str(raw)) * qty
    realized = rupees(before - cost if friction.enabled and cfg.enabled else before)
    closed_at = datetime.fromtimestamp(at_ms / 1000, IST).isoformat()
    return dict(trade, status="CLOSED", settlement=reference, exit_reason="expiry_settlement",
                exit_price_source="index_settlement", exit_price_stale=False, exit_price=cash,
                exit_value=rupees(value), raw_exit_price=None, exit_slippage_pts=0, exit_spread_pts=0,
                realized_pnl=realized, gross_realized_pnl=rupees(gross), unrealized_pnl=0,
                net_realized_pnl=rupees(before - cost), total_charges=charges["total_charges"],
                friction_cost=rupees(gross - Decimal(str(realized))), charges=charges,
                closed_at=closed_at, updated_at=closed_at, events=[*trade.get("events", []),
                    dict(type="SETTLEMENT", at=closed_at, price=cash, realized_pnl=realized,
                         reason="expiry_settlement")])


async def resolve_expired_trade(db, trade, at_ms):
    """Returns None only if normal premium processing still applies."""
    reference = expired_reference(trade, at_ms)
    if reference is None:
        return None
    query = {"id": trade["id"], "status": "OPEN"}
    if reference["status"] != "final":
        if trade.get("settlement") != reference:
            await db.paper_trades.update_one(query, {"$set": {"settlement": reference,
                                                              "unrealized_pnl": None}})
        return {"id": trade["id"], "skipped": "settlement_pending"}
    try:
        closed = cash_close(trade, reference, at_ms)
    except ValueError:
        return {"id": trade["id"], "skipped": "settlement_terms_unverified"}
    result = await db.paper_trades.replace_one(query, closed)
    if not result.matched_count:
        return {"id": trade["id"], "skipped": "already_closed"}
    await exit_linked_signal(db, trade.get("signal_id"), reason="expiry_settlement",
                             trade_id=trade["id"], realized_pnl=closed["realized_pnl"])
    return {"id": trade["id"], "exit_price": closed["exit_price"], "reason": "expiry_settlement",
            "exit_price_source": closed["exit_price_source"], "realized_pnl": closed["realized_pnl"]}
