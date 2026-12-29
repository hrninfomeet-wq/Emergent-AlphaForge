"""Cash exercise for long paper index options that actually survive to expiry."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from app.live_friction import FrictionConfig
from app.option_costs import cost_config_for_exchange, round_trip_charges
from app.paper_trading import option_terms
from app.session_spec import IST
from app.settlement import SEGMENTS, applies, book, cutoff_ms, positive, settlement_value
from app.signal_lifecycle import exit_linked_signal


async def recover_terms(db, trade):
    """Recover a pre-upgrade OPEN trade only through its original linked signal.

    Never resolve historical contracts by a recycled exchange token. If the
    original signal is gone, a frozen friction expiry can still block a sale
    but cannot establish the strike or authorize a cash credit.
    """
    if (trade.get("option_contract") or not trade.get("signal_id")
            or trade.get("instrument") not in SEGMENTS or not trade.get("instrument_key")):
        return
    signal = await db.signals.find_one({"id": trade["signal_id"]}, {"_id": 0})
    if not signal:
        return
    c = signal.get("option_contract") or {}
    terms = option_terms(signal)
    expiry = terms["expiry_date"]
    if (c.get("instrument_key") != trade["instrument_key"]
            or (trade.get("trading_symbol") and c.get("trading_symbol") != trade["trading_symbol"])
            or signal.get("paper_trade_id") not in (None, "", trade["id"])
            or terms["underlying"] != trade["instrument"]
            or terms["side"] not in ("CE", "PE") or terms["side"] != trade.get("direction")
            or not positive(terms["strike"]) or not applies(terms["underlying"], expiry)
            or (trade.get("friction") or {}).get("expiry_iso") not in (None, "", expiry)):
        return
    await db.paper_trades.update_one({"id": trade["id"], "status": "OPEN",
                                      "option_contract": {"$exists": False}},
                                     {"$set": {"option_contract": terms}})
    trade["option_contract"] = terms


def expired_reference(trade, at_ms):
    terms = trade.get("option_contract") or {}
    symbol = terms.get("underlying") or trade.get("instrument")
    expiry = terms.get("expiry_date") or (trade.get("friction") or {}).get("expiry_iso")
    if not applies(symbol, expiry) or at_ms < cutoff_ms(expiry):
        return None
    return book.reference(symbol, expiry, at_ms)


def cash_close(trade, reference, at_ms):
    """No sell order, sell slippage or exit brokerage. Preserve the last premium."""
    terms = trade.get("option_contract") or {}
    symbol, expiry = terms.get("underlying"), terms.get("expiry_date")
    if (not applies(symbol, expiry) or reference.get("symbol") != symbol or reference.get("expiry") != expiry
            or reference["status"] != "final" or not cutoff_ms(expiry) <= reference["available_at_ms"] <= at_ms
            or trade.get("status") != "OPEN"):
        raise ValueError("Unconfirmed or out-of-scope settlement")
    cash = settlement_value(reference, terms.get("strike"), terms.get("side"))
    qty = trade.get("quantity")
    if cash is None or not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0 or not positive(trade.get("entry_price")):
        raise ValueError("Incomplete expiry contract")
    entry = trade["entry_price"]
    raw = trade.get("raw_entry_price", entry)
    friction = FrictionConfig.from_dict(trade.get("friction"))
    cfg = friction.costs if friction.enabled else cost_config_for_exchange("BFO" if symbol == "SENSEX" else "NFO")
    # Finance Act 2026, s.98 table 4(b). ITM exercise tax applies to the
    # intrinsic amount. Existing buy fee schedule applies once to the entry.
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
    await recover_terms(db, trade)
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
        await db.paper_trades.update_one(query, {"$set": {"settlement": reference,
                                                         "unrealized_pnl": None,
                                                         "settlement_error": "unverified_terms"}})
        return {"id": trade["id"], "skipped": "settlement_terms_unverified"}
    closed.pop("settlement_error", None)
    result = await db.paper_trades.replace_one(query, closed)
    if not result.matched_count:
        return {"id": trade["id"], "skipped": "already_closed"}
    await exit_linked_signal(db, trade.get("signal_id"), reason="expiry_settlement",
                             trade_id=trade["id"], realized_pnl=closed["realized_pnl"])
    return {"id": trade["id"], "exit_price": closed["exit_price"], "reason": "expiry_settlement",
            "exit_price_source": closed["exit_price_source"], "realized_pnl": closed["realized_pnl"]}
