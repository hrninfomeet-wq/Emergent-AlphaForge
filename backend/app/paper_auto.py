"""Automatic paper trading on confirmed deployment signals.

User requirement (2026-06-10): a deployment generating live signals should also
paper-trade each confirmed signal automatically (configurable lots, default 1)
WITHOUT manual approval, so the signal's real outcome is auditable. The manual
Pending-Approval flow stays for deployments that don't opt in.

Honored only for deployments with mode == "paper" AND risk.auto_paper truthy.
Existing deployments (created before this slice) have no auto_paper field and
keep the approve-to-trade behavior unchanged.

Entry-price correctness: a paper trade's instrument_key is the OPTION contract,
and all later marks / square-off use option premium ticks — so the entry price
MUST be option premium, never the spot index level. (The original approval flow
filled entry from signal.entry_price, which is the spot close — that bug is
fixed by routing both paths through resolve_option_entry_price.) Resolution
order: live WS tick for the contract → latest options_1m candle close within
the freshness window → refuse to create the trade and journal
`paper_trade_error` on the signal. A refused trade is honest; a spot-priced
option trade poisons every forward metric downstream.

Exit levels — two complementary mechanisms, mirroring the backtest engines:

1. PREMIUM levels on trade.risk (LONG-premium semantics: target above entry,
   stop below). Sources, in order: the strategy's `risk_hints.target_pct` /
   `stop_pct` (% of entry premium — note that NO builtin strategy currently
   sets these), then the deployment-level `risk.auto_paper_target_pct` /
   `auto_paper_stop_pct` fallback. None set → no premium levels.
2. SPOT-MIRROR levels on trade.spot_exit — the builtin strategies define their
   exits as SPOT INDEX POINTS (`risk_hints.spot_target_pts` / `spot_stop_pts`),
   which is exactly what the backtest's `spot_exit` mode simulates: the option
   position closes when the UNDERLYING hits the spot level. The marker watches
   the live spot tick and closes the option at its current premium when a spot
   level is hit (direction-aware: CE targets above entry spot, PE below).

Either mechanism may fire first; the 15:00 IST square-off remains the backstop
when neither is configured.

mark_open_deployment_trades() is the minute-cadence marker: it marks every OPEN
paper trade against the latest live option tick (premium stop/target via the
existing mark_trade_to_market), then evaluates spot-mirror levels against the
live spot tick, transitioning the linked signal to EXITED on close. It runs
for ALL open trades regardless of the parent deployment's status — an open
position stays risk-managed even when its deployment is paused, matching the
square-off's existing behavior. Without the marker, exits would only ever fire
on manual marks.

Concurrency: trade creation is guarded by an atomic claim on the signal
(claim_signal_for_paper_trade) so the evaluator hook and the manual approve
route can never both open a trade for the same signal; the marker's writes are
conditional on status=OPEN so a concurrent manual close is never clobbered.
A claim with no resulting trade (process crash in the tiny window between
claim and insert) blocks later auto/approve trade creation for that signal —
visible as `paper_trade_claim` on the signal doc for audit.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.instruments import INSTRUMENT_KEYS
from app.paper_settlement import expired_reference, recover_terms
from app.session_spec import CAS_REVISED_ISO, index_contract_closed
from app.paper_trading import close_trade, mark_trade_to_market, paper_trade_from_signal, _iso_to_ms
from app.signal_lifecycle import SignalStateError, exit_linked_signal, transition_signal

log = logging.getLogger(__name__)

# How fresh an options_1m candle must be to serve as an entry-price fallback.
ENTRY_CANDLE_MAX_AGE_MINUTES = 5
# A live tick older than this is not booked as a fill by the minute marker — a
# minutes-old premium shouldn't auto-close a trade at a price that isn't trading.
MARK_TICK_MAX_AGE_SECONDS = 120

TickLookup = Callable[[str], Optional[Dict[str, Any]]]


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _tick_market_snapshot(tick: Dict[str, Any], *, now_ms: int) -> Dict[str, Any]:
    """Bounded, decision-time market evidence safe to persist on a trade."""
    age_ref = tick.get("received_ts") or tick.get("ts")
    age_ms = None
    if age_ref is not None:
        try:
            age_ms = now_ms - int(age_ref)
        except (TypeError, ValueError):
            age_ms = None
    fields = (
        "ts", "received_ts", "source", "mode", "last_price",
        "last_trade_quantity", "best_bid_price", "best_bid_quantity",
        "best_ask_price", "best_ask_quantity", "market_depth",
        "open_interest", "implied_volatility", "option_greeks",
        "volume_traded_today", "total_buy_quantity", "total_sell_quantity",
    )
    out = {field: tick.get(field) for field in fields if tick.get(field) is not None}
    out["age_ms"] = age_ms
    out["timestamp_verified"] = (
        age_ms is not None and 0 <= age_ms <= MARK_TICK_MAX_AGE_SECONDS * 1000
    )
    out["point_in_time_surface_complete"] = bool(
        out["timestamp_verified"]
        and str(out.get("mode") or "").lower() in {"full", "full_d30"}
        and _positive_float(out.get("best_bid_price")) is not None
        and _positive_float(out.get("best_ask_price")) is not None
    )
    return out


def _positive_float(value: Any) -> Optional[float]:
    try:
        parsed = float(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


async def resolve_option_entry_quote(
    db: Any,
    instrument_key: str,
    *,
    latest_tick_lookup: Optional[TickLookup] = None,
    max_candle_age_minutes: int = ENTRY_CANDLE_MAX_AGE_MINUTES,
    now_utc: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """Best option premium plus its point-in-time provenance."""
    if not instrument_key:
        return None
    now = now_utc or _now_utc()
    now_ms = int(now.timestamp() * 1000)
    if latest_tick_lookup is not None:
        tick = latest_tick_lookup(instrument_key)
        if tick and tick.get("last_price") not in (None, ""):
            price = _positive_float(tick.get("last_price"))
            if price is not None:
                market_data = _tick_market_snapshot(tick, now_ms=now_ms)
                # A manager-resident tick without a timestamp remains usable for
                # backward compatibility but is explicitly ineligible as
                # point-in-time promotion evidence.
                if market_data.get("timestamp_verified") or market_data.get("age_ms") is None:
                    return {
                        "price": price, "source": "live_tick",
                        "market_data": market_data,
                    }
    cutoff_ms = int((now - timedelta(minutes=int(max_candle_age_minutes))).timestamp() * 1000)
    cursor = (
        db.options_1m
        .find({"instrument_key": instrument_key, "ts": {"$gte": cutoff_ms, "$lte": now_ms - 60_000}}, {"_id": 0, "ts": 1, "close": 1})
        .sort("ts", -1)
        .limit(1)
    )
    rows = await cursor.to_list(length=1)
    if rows and rows[0].get("close") not in (None, ""):
        try:
            price = float(rows[0]["close"])
            if price > 0:
                return {
                    "price": price,
                    "source": "stored_candle",
                    "market_data": {
                        "ts": rows[0].get("ts"),
                        "source": "options_1m",
                        "timestamp_verified": False,
                        "point_in_time_surface_complete": False,
                    },
                }
        except (TypeError, ValueError):
            pass
    return None


async def resolve_option_entry_price(
    db: Any,
    instrument_key: str,
    *,
    latest_tick_lookup: Optional[TickLookup] = None,
    max_candle_age_minutes: int = ENTRY_CANDLE_MAX_AGE_MINUTES,
    now_utc: Optional[datetime] = None,
) -> Optional[float]:
    """Backward-compatible price-only facade over the provenance-aware resolver."""
    quote = await resolve_option_entry_quote(
        db, instrument_key, latest_tick_lookup=latest_tick_lookup,
        max_candle_age_minutes=max_candle_age_minutes, now_utc=now_utc,
    )
    return float(quote["price"]) if quote else None


def _attach_execution_surface_evidence(
    opened: Dict[str, Any], closed: Dict[str, Any], exit_market: Dict[str, Any]
) -> None:
    """Price a one-lot paper round trip at observed top-of-book touch."""
    entry_market = opened.get("entry_market_data") or {}
    quantity = int(opened.get("quantity") or 0)
    entry_ask = _positive_float(entry_market.get("best_ask_price"))
    exit_bid = _positive_float(exit_market.get("best_bid_price"))
    try:
        entry_qty = int(entry_market.get("best_ask_quantity") or 0)
        exit_qty = int(exit_market.get("best_bid_quantity") or 0)
    except (TypeError, ValueError):
        entry_qty = exit_qty = 0
    complete = bool(
        quantity > 0
        and entry_market.get("point_in_time_surface_complete")
        and exit_market.get("point_in_time_surface_complete")
        and entry_ask is not None and exit_bid is not None
        and entry_qty >= quantity and exit_qty >= quantity
    )
    evidence = {
        "point_in_time_surface_complete": complete,
        "quantity": quantity,
        "entry_best_ask": entry_ask,
        "entry_ask_quantity": entry_qty,
        "exit_best_bid": exit_bid,
        "exit_bid_quantity": exit_qty,
        "entry_received_ts": entry_market.get("received_ts"),
        "exit_received_ts": exit_market.get("received_ts"),
    }
    if complete:
        from app.option_costs import CostConfig, round_trip_charges
        charges = round_trip_charges(
            entry_premium=entry_ask, exit_premium=exit_bid,
            quantity=quantity, cfg=CostConfig(enabled=True),
            exit_ts=closed.get("closed_at"),
        )
        touch_pnl = round((exit_bid - entry_ask) * quantity - charges["total_charges"], 2)
        closed["execution_realized_pnl"] = touch_pnl
        evidence["round_trip_charges"] = charges["total_charges"]
        evidence["execution_realized_pnl"] = touch_pnl
    closed["execution_evidence"] = evidence


def compute_auto_risk_levels(
    entry_price: float,
    risk_hints: Optional[Dict[str, Any]],
    deployment_risk: Optional[Dict[str, Any]],
) -> Tuple[Optional[float], Optional[float]]:
    """(stop_price, target_price) for a LONG option position.

    The strategy's own hints (signal.risk_hints.target_pct / stop_pct, % of
    entry premium) win over the deployment-level fallbacks — the
    shared-decision-engine rule: the strategy that fired the signal defines its
    exit. Deployment fallbacks support premium POINTS (auto_paper_target_pts /
    auto_paper_stop_pts) and percent (auto_paper_target_pct / auto_paper_stop_pct);
    points take precedence over percent, matching the backtest's
    `_resolve_option_levels` rule. Missing on all sides → None (the spot-mirror
    exits and the 15:00 IST square-off remain the backstops).
    """
    from app.execution_policy import resolve_premium_levels

    hints = risk_hints or {}
    dep = deployment_risk or {}

    def _num(value: Any) -> Optional[float]:
        try:
            if value in (None, ""):
                return None
            p = float(value)
            return p if p > 0 else None
        except (TypeError, ValueError):
            return None

    # Source precedence per leg: strategy hint (pct) > deployment pts >
    # deployment pct. The chosen source's value is then resolved through the
    # SAME level math as the backtest (execution_policy), with the live
    # floor (Rs 0.05 exchange tick) and 2dp storage rounding.
    target_kwargs: Dict[str, Any] = {}
    if _num(hints.get("target_pct")) is not None:
        target_kwargs["target_pct"] = hints.get("target_pct")
    elif _num(dep.get("auto_paper_target_pts")) is not None:
        target_kwargs["target_pts"] = dep.get("auto_paper_target_pts")
    elif _num(dep.get("auto_paper_target_pct")) is not None:
        target_kwargs["target_pct"] = dep.get("auto_paper_target_pct")

    stop_kwargs: Dict[str, Any] = {}
    if _num(hints.get("stop_pct")) is not None:
        stop_kwargs["stop_pct"] = hints.get("stop_pct")
    elif _num(dep.get("auto_paper_stop_pts")) is not None:
        stop_kwargs["stop_pts"] = dep.get("auto_paper_stop_pts")
    elif _num(dep.get("auto_paper_stop_pct")) is not None:
        stop_kwargs["stop_pct"] = dep.get("auto_paper_stop_pct")

    _stop_unused, target = resolve_premium_levels(
        entry_price, **target_kwargs, stop_floor=0.05, ndigits=2,
    ) if target_kwargs else (None, None)
    stop, _target_unused = resolve_premium_levels(
        entry_price, **stop_kwargs, stop_floor=0.05, ndigits=2,
    ) if stop_kwargs else (None, None)

    return stop, target


def compute_spot_exit_levels(signal_doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Spot-mirror exit levels from the strategy's spot-point hints — the live
    equivalent of the backtest's `spot_exit` mode. Direction-aware for a LONG
    option: a CE profits when spot RISES (target above entry spot, stop below);
    a PE profits when spot FALLS (target below, stop above). Returns None when
    the strategy provided no spot hints or the spot tick key is unknown."""
    hints = signal_doc.get("risk_hints") or {}

    def _pts(value: Any) -> Optional[float]:
        try:
            if value in (None, ""):
                return None
            p = float(value)
            return p if p > 0 else None
        except (TypeError, ValueError):
            return None

    target_pts = _pts(hints.get("spot_target_pts"))
    stop_pts = _pts(hints.get("spot_stop_pts"))
    if target_pts is None and stop_pts is None:
        return None
    try:
        entry_spot = float(signal_doc.get("entry_price") or 0.0)
    except (TypeError, ValueError):
        return None
    if entry_spot <= 0:
        return None
    direction = str(signal_doc.get("direction") or "").upper()
    if direction not in ("CE", "PE"):
        return None
    instrument = str(signal_doc.get("instrument") or "").upper()
    spot_key = INSTRUMENT_KEYS.get(instrument)
    if not spot_key:
        return None
    from app.execution_policy import spot_mirror_levels
    levels = spot_mirror_levels(direction, entry_spot, target_pts=target_pts, stop_pts=stop_pts)
    return {
        "instrument": instrument,
        "instrument_key": spot_key,
        "direction": direction,
        "entry_spot": round(entry_spot, 2),
        "spot_target": levels["spot_target"],
        "spot_stop": levels["spot_stop"],
    }


def spot_exit_reason(spot_exit: Dict[str, Any], spot_price: float) -> Optional[str]:
    """Has the underlying hit a spot-mirror level? Direction-aware.

    Delegates to the shared execution policy, which routes through the SAME
    `intrabar_exit` the backtest uses (tick = degenerate bar) — including the
    pessimistic stop-first rule the old inline check got backwards."""
    from app.execution_policy import spot_mirror_exit_reason
    return spot_mirror_exit_reason(
        str(spot_exit.get("direction") or ""),
        spot_price,
        spot_target=spot_exit.get("spot_target"),
        spot_stop=spot_exit.get("spot_stop"),
    )


def auto_paper_enabled(deployment: Dict[str, Any]) -> bool:
    """Auto paper trading applies only to paper-mode deployments that opted in."""
    if str(deployment.get("mode") or "").lower() != "paper":
        return False
    return bool((deployment.get("risk") or {}).get("auto_paper"))


async def claim_signal_for_paper_trade(db: Any, signal_id: str, source: str) -> bool:
    """Atomically claim the right to create THE paper trade for a signal.

    Both writers (the evaluator's auto-paper hook and the manual approve route)
    must win this claim before inserting a trade, which closes the TOCTOU race
    where each passes its own in-memory paper_trade_id check before the other's
    write lands. The filter requires the signal to still be CONFIRMED with no
    trade and no prior claim; Mongo's single-document update is atomic.
    """
    res = await db.signals.update_one(
        {
            "id": signal_id,
            "state": "CONFIRMED",
            "paper_trade_id": {"$exists": False},
            "paper_trade_claim": {"$exists": False},
        },
        {"$set": {"paper_trade_claim": {
            "source": source,
            "at": datetime.now(timezone.utc).isoformat(),
        }}},
    )
    return int(getattr(res, "matched_count", 0) or 0) == 1


async def release_paper_trade_claim(db: Any, signal_id: str) -> None:
    """Release a claim after a journaled (non-crash) failure so the signal can
    be retried by either path."""
    await db.signals.update_one({"id": signal_id}, {"$unset": {"paper_trade_claim": ""}})


def resolve_deployment_lots(
    risk_cfg: Dict[str, Any],
    fill_entry: float,
    contract: Dict[str, Any],
    stop_price: Optional[float],
) -> Tuple[int, Dict[str, Any]]:
    """Lots for a live auto-paper trade, replaying the source run's pinned sizing
    policy (deployment.risk.sizing). Falls back to deployment.risk.default_lots
    when no policy was pinned (legacy deployments). Returns (lots, audit) where
    audit carries sizing_mode and, for premium_at_risk, the per-unit risk fields.

    lot_size always comes from the live contract; only the lot COUNT is sized — so
    SENSEX/BANKNIFTY (different lot_size) adapt automatically while rupee risk is
    held constant, exactly as the backtest does.
    """
    from app.portfolio import SizingConfig, size_position

    lot_size = max(1, int((contract or {}).get("lot_size") or 1))
    # Explicit per-deployment override (Paper page caps editor) wins over the
    # pinned sizing replay — live-parity "lots per signal".
    override = (risk_cfg or {}).get("lots_override")
    if override is not None:
        try:
            n = int(override)
        except (TypeError, ValueError):
            n = 0
        if n >= 1:
            return n, {"sizing_mode": "lots_override"}
    pin = (risk_cfg or {}).get("sizing") or {}
    sizing_config = pin.get("sizing_config")
    if isinstance(sizing_config, dict):
        cfg = SizingConfig.from_dict(sizing_config)
        if cfg.enabled:
            sized = size_position(
                entry_premium=float(fill_entry), lot_size=lot_size,
                stop_level=stop_price, cfg=cfg,
            )
            return int(sized["lots"]), {
                "sizing_mode": sized.get("sizing_mode"),
                "risk_per_unit": sized.get("risk_per_unit"),
                "risk_amount": sized.get("risk_amount"),
                "risk_exceeded": sized.get("risk_exceeded"),
            }
        return max(1, int(pin.get("lots") or 1)), {"sizing_mode": "fixed_lots"}
    if pin:
        # Pin present but sizing_config malformed/absent (only possible via DB
        # corruption — the deriver always co-writes both). Honour the pin's own
        # lot count rather than silently dropping to the deployment default.
        return max(1, int(pin.get("lots") or 1)), {"sizing_mode": "fixed_lots"}
    return max(1, int((risk_cfg or {}).get("default_lots") or 1)), {"sizing_mode": "fixed_lots_legacy"}


def resolve_entry_economics(
    signal_doc: Dict[str, Any],
    deployment: Dict[str, Any],
    entry_price: float,
) -> Dict[str, Any]:
    """Friction-adjusted entry fill, premium exit levels, and sized lots — the
    entry economics shared by the capital gate and the trade builder, computed
    ONCE so the gate can never disagree with the booked trade."""
    risk_cfg = deployment.get("risk") or {}

    # Live execution-realism (app.live_friction): when the deployment opted in
    # (risk.friction.enabled), slip the ENTRY (BUY) BEFORE levels are computed —
    # exactly as the backtest does — so the forward fill, and the stop/target
    # measured off it, match the simulation. The moneyness + expiry travel with
    # the trade so the exit fill uses the same slippage bucket / expiry-tail rule.
    # Disabled (the default) → the raw premium is the fill, unchanged behavior.
    from app.live_friction import FrictionConfig, apply_entry_friction
    friction = FrictionConfig.from_dict(risk_cfg.get("friction"))
    policy = deployment.get("option_policy") or {}
    mlist = policy.get("moneyness") or ["atm"]
    friction.moneyness = str(mlist[0] if isinstance(mlist, list) and mlist else "atm").lower()
    contract = signal_doc.get("option_contract") or {}
    friction.expiry_iso = str(contract.get("expiry_date") or "") or None

    raw_entry = float(entry_price)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    entry_fill = apply_entry_friction(raw_entry, friction, ts_ms=now_ms)
    fill_entry = entry_fill["price"]

    stop_price, target_price = compute_auto_risk_levels(
        fill_entry, signal_doc.get("risk_hints"), risk_cfg,
    )
    lots, sizing_audit = resolve_deployment_lots(risk_cfg, fill_entry, contract, stop_price)
    return {
        "friction": friction,
        "entry_fill": entry_fill,
        "raw_entry": raw_entry,
        "fill_entry": fill_entry,
        "stop_price": stop_price,
        "target_price": target_price,
        "lots": lots,
        # Same clamp paper_trade_from_signal applies — premium × quantity is the
        # rupee outlay the capital gate checks.
        "lot_size": max(1, int((contract or {}).get("lot_size") or 1)),
        "sizing_audit": sizing_audit,
    }


def build_auto_trade(
    signal_doc: Dict[str, Any],
    deployment: Dict[str, Any],
    entry_price: float,
    economics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Construct the paper-trade doc shared by the auto and approve paths:
    premium entry, lots from deployment risk, premium stop/target from hints →
    deployment pct fallback, and spot-mirror levels from the strategy's spot
    hints. The caller stamps deployment_id / source before insert. Pass the
    precomputed ``economics`` when the capital gate already resolved them."""
    econ = economics or resolve_entry_economics(signal_doc, deployment, entry_price)
    friction = econ["friction"]
    entry_fill = econ["entry_fill"]
    raw_entry = econ["raw_entry"]
    fill_entry = econ["fill_entry"]
    stop_price, target_price = econ["stop_price"], econ["target_price"]
    lots, sizing_audit = econ["lots"], econ["sizing_audit"]
    trade = paper_trade_from_signal(
        signal_doc,
        lots=lots,
        entry_price=fill_entry,
        raw_entry_price=raw_entry,
        stop_price=stop_price,
        target_price=target_price,
        friction=friction.to_dict() if friction.enabled else None,
    )
    if friction.enabled:
        trade["entry_slippage_pts"] = entry_fill["slippage_pts"]
        trade["entry_spread_pts"] = round(entry_fill["spread_pts"], 4)
    for _k, _v in sizing_audit.items():
        if _v is not None:
            trade[_k] = _v
    spot_exit = compute_spot_exit_levels(signal_doc)
    if spot_exit:
        trade["spot_exit"] = spot_exit
    # Store risk_hints on the trade so the live marker can honour the strategy's
    # time_stop_minutes (and any future strategy-defined exits) without querying
    # the signal doc at mark time.
    if signal_doc.get("risk_hints"):
        trade["risk_hints"] = signal_doc["risk_hints"]
    # Carry the premium-momentum leg identity (pce/ppe/lce/lpe, both-mode only)
    # so the paper exit marker can arm the opposite-side lazy leg when a PRIMARY
    # leg stops out — the paper equivalent of the live guard-close arming hook.
    # Absent for every non-premium-momentum / first_to_trigger signal (inert).
    _pm_leg = (signal_doc.get("premium_momentum") or {}).get("leg")
    if _pm_leg:
        trade["pm_leg"] = _pm_leg
    # Seed the running-max at entry so the live trail ratchet has a starting peak.
    # Carry the exit_controls overlay so the live marker can ratchet the stop
    # without querying the deployment doc at mark time.
    trade["running_max_premium"] = float(fill_entry)
    ec = (deployment.get("risk") or {}).get("exit_controls")
    if ec:
        trade["exit_controls"] = ec
    return trade


async def auto_paper_trade_for_signal(
    db: Any,
    deployment: Dict[str, Any],
    signal_doc: Dict[str, Any],
    *,
    latest_tick_lookup: Optional[TickLookup] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Create a paper trade for a clean CONFIRMED signal without manual approval.

    Side effects on success: inserts into paper_trades, advances the signal
    CONFIRMED → TRIGGERED → ACTIVE with an auto_paper audit snapshot, stamps
    signal.paper_trade_id, and replaces the signal doc. On a journaled failure
    (no premium available) only signal.paper_trade_error is set.

    Returns {created, trade_id?, entry_price?, error?, reason?}.
    """
    signal_id = str(signal_doc.get("id") or "")
    if not auto_paper_enabled(deployment):
        return {"created": False, "reason": "auto_paper_disabled"}
    if str(signal_doc.get("state") or "").upper() != "CONFIRMED":
        return {"created": False, "reason": f"signal_not_confirmed ({signal_doc.get('state')})"}
    if signal_doc.get("blocked"):
        return {"created": False, "reason": "signal_blocked"}
    if signal_doc.get("paper_trade_id"):
        return {"created": False, "reason": "paper_trade_already_exists",
                "trade_id": signal_doc.get("paper_trade_id")}

    from app.deployment_kill_switch import check_soft_daily_governor
    gov = await check_soft_daily_governor(db, deployment)
    if gov.get("halt"):
        return {"created": False, "reason": f"daily_cap:{gov.get('reason')}"}

    # Live-parity cap: max concurrent OPEN positions for this deployment.
    max_concurrent = (deployment.get("risk") or {}).get("max_concurrent")
    if max_concurrent is not None:
        try:
            cap = int(max_concurrent)
        except (TypeError, ValueError):
            cap = 0
        if cap >= 1:
            open_count = await db.paper_trades.count_documents(
                {"deployment_id": str(deployment.get("id") or ""), "status": "OPEN"}
            )
            if open_count >= cap:
                return {"created": False,
                        "reason": f"max_concurrent:{open_count}/{cap}"}

    contract = signal_doc.get("option_contract") or {}
    instrument_key = str(contract.get("instrument_key") or "")
    if not instrument_key:
        signals = getattr(db, "signals", None)
        if signals is not None:
            await signals.update_one(
                {"id": signal_id},
                {"$set": {
                    "paper_trade_error": "no_option_contract",
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }},
            )
        return {"created": False, "reason": "no_option_contract"}

    expiry = str(contract.get("expiry_date") or "")
    def contract_closed():
        return expiry >= CAS_REVISED_ISO and index_contract_closed(
            int((now_utc or _now_utc()).timestamp() * 1000), expiry)

    if contract_closed():
        return {"created": False, "reason": "index_contract_closed"}

    # Atomic claim BEFORE any trade-creating work — closes the race with the
    # manual approve route (and a concurrent skip/mark-blocked, whose state
    # change makes this claim fail).
    if not await claim_signal_for_paper_trade(db, signal_id, "auto_paper"):
        return {"created": False, "reason": "signal_claimed_elsewhere"}

    entry_quote = await resolve_option_entry_quote(
        db, instrument_key,
        latest_tick_lookup=latest_tick_lookup,
        now_utc=now_utc,
    )
    if contract_closed():
        await release_paper_trade_claim(db, signal_id)
        return {"created": False, "reason": "index_contract_closed"}
    if entry_quote is None:
        error = ("option_entry_price_unavailable "
                 f"(no live tick or options_1m candle within {ENTRY_CANDLE_MAX_AGE_MINUTES}m for {instrument_key})")
        await release_paper_trade_claim(db, signal_id)
        await db.signals.update_one(
            {"id": signal_id},
            {"$set": {"paper_trade_error": error,
                      "updated_at": datetime.now(timezone.utc).isoformat()}},
        )
        log.warning("auto-paper skipped for signal %s: %s", signal_id, error)
        return {"created": False, "error": error}
    entry_price = float(entry_quote["price"])

    # Honest capital constraint (paper account realism): the trade's premium
    # outlay must fit the deployment's configured capital (and the opt-in
    # account-wide ceiling). Runs AFTER premium resolution because the outlay
    # needs the actual fill; the claim is released so the skip is retryable,
    # and the reason is journaled on the signal — never a silent drop.
    econ = resolve_entry_economics(signal_doc, deployment, entry_price)
    from app.paper_capital import check_capital_gate
    gate = await check_capital_gate(
        db, deployment,
        new_exposure=float(econ["fill_entry"]) * econ["lots"] * econ["lot_size"],
        now=now_utc,
    )
    if not gate.get("allowed", True):
        reason = str(gate.get("reason") or "capital_gate")
        await release_paper_trade_claim(db, signal_id)
        await db.signals.update_one(
            {"id": signal_id},
            {"$set": {"paper_trade_skip": reason,
                      "updated_at": datetime.now(timezone.utc).isoformat()}},
        )
        log.info("auto-paper capital gate skipped signal %s: %s", signal_id, reason)
        return {"created": False, "reason": reason,
                "capital_gate": {k: gate.get(k) for k in
                                 ("scope", "basis", "capital", "committed",
                                  "available", "need")}}

    trade = build_auto_trade(signal_doc, deployment, entry_price, economics=econ)
    trade["deployment_id"] = str(deployment.get("id") or "")
    trade["source"] = "paper_auto_on_signal"
    trade["auto_created"] = True
    trade["entry_price_source"] = entry_quote.get("source")
    trade["entry_market_data"] = entry_quote.get("market_data") or {}
    trade["capital_gate_evidence"] = list(gate.get("checks") or [])
    if contract_closed():  # The capital gate can cross the exchange cutoff.
        await release_paper_trade_claim(db, signal_id)
        return {"created": False, "reason": "index_contract_closed"}
    await db.paper_trades.insert_one(trade)

    # The booked entry is the friction-adjusted fill when the deployment opted
    # into live realism, else the raw resolved premium (identical to entry_price).
    booked_entry = float(trade.get("entry_price") or entry_price)

    snapshot = {"auto_paper": {
        "trade_id": trade["id"],
        "entry_price": booked_entry,
        "raw_entry_price": float(trade.get("raw_entry_price") or entry_price),
        "lots": trade.get("lots"),
        "sizing_mode": trade.get("sizing_mode"),
        "risk_per_unit": trade.get("risk_per_unit"),
        "risk_amount": trade.get("risk_amount"),
        "risk_exceeded": trade.get("risk_exceeded"),
        "stop_price": (trade.get("risk") or {}).get("stop_price"),
        "target_price": (trade.get("risk") or {}).get("target_price"),
        "spot_exit": trade.get("spot_exit"),
        "friction_enabled": bool(trade.get("friction")),
        "at": datetime.now(timezone.utc).isoformat(),
    }}
    try:
        updated = transition_signal(signal_doc, "TRIGGERED", reason="auto_paper_on_signal", snapshot=snapshot)
        updated = transition_signal(updated, "ACTIVE", reason="auto_paper_trade_open", snapshot=snapshot)
    except SignalStateError as exc:
        # The trade exists; keep the signal as-is but record the link + anomaly.
        log.warning("auto-paper state transition failed for signal %s: %s", signal_id, exc)
        updated = dict(signal_doc)
        updated["paper_trade_state_error"] = str(exc)[:240]
    updated["paper_trade_id"] = trade["id"]
    updated["auto_paper"] = snapshot["auto_paper"]
    # The in-memory doc predates the claim write — mirror it so the full-doc
    # replace doesn't silently drop the audit marker.
    updated["paper_trade_claim"] = {"source": "auto_paper",
                                    "at": snapshot["auto_paper"]["at"]}
    await db.signals.replace_one({"id": signal_id}, updated, upsert=False)

    log.info("auto-paper trade %s opened for signal %s (%s @ %.2f x %s lots)",
             trade["id"], signal_id, trade.get("trading_symbol") or instrument_key,
             booked_entry, trade.get("lots"))
    return {"created": True, "trade_id": trade["id"], "entry_price": booked_entry,
            "raw_entry_price": float(trade.get("raw_entry_price") or entry_price),
            "friction_enabled": bool(trade.get("friction")),
            "stop_price": (trade.get("risk") or {}).get("stop_price"),
            "target_price": (trade.get("risk") or {}).get("target_price"),
            "spot_exit": trade.get("spot_exit")}


async def _maybe_arm_paper_lazy_leg(db: Any, trade: Dict[str, Any]) -> None:
    """Paper equivalent of ``runtime._live_guard_on_close``'s lazy arming.

    When a PRIMARY premium-momentum PAPER leg (pce/ppe) closes on its stop, arm
    the opposite-side one-shot lazy leg so the (mode-agnostic) session engine
    ``evaluate_premium_momentum_bar`` picks it up on a later bar exactly as it
    does live. This is the ONLY piece of the Phase-5B lazy contingency that was
    live-only — arming rode the live guard-close hook, which paper never reaches
    (no broker order / no live guard). The pickup, entry, latch and exits are all
    already mode-agnostic. The arming GATE is the SHARED ``lazy_arm_side``
    predicate (single source of truth vs. the live rail); paper classifies its
    own stop reason (``stop_hit`` → PAPER_STOP_CLASS_REASONS).

    Best-effort: never raises into the exit marker. No-op for every
    non-premium-momentum / first_to_trigger / non-stop close (``pm_leg`` absent).
    """
    try:
        leg = str(trade.get("pm_leg") or "")
        if leg not in ("pce", "ppe"):
            return
        dep_id = str(trade.get("deployment_id") or "")
        if not dep_id:
            return
        dep = await db.strategy_deployments.find_one({"id": dep_id})
        from app.strategies.base import get_registry
        from app.strategy_deployments import (
            effective_premium_params, is_premium_native_deployment,
        )
        # Capability, not identity — see the live guard-close hook in runtime.py.
        _strat = get_registry().get(str((dep or {}).get("strategy_id") or ""))
        if not dep or not is_premium_native_deployment(dep, _strat):
            return
        from app.premium_momentum_live import lazy_arm_side, PAPER_STOP_CLASS_REASONS
        _params = effective_premium_params(dep)
        _now_ist = _now_utc() + timedelta(hours=5, minutes=30)
        _reason = str(trade.get("exit_reason") or "").lower()
        side = lazy_arm_side(
            leg, is_stop_class=_reason in PAPER_STOP_CLASS_REASONS,
            params=_params, now_hhmm=_now_ist.strftime("%H:%M"))
        if not side:
            return
        from app.premium_lock_store import set_lazy_armed
        armed = await set_lazy_armed(
            db.premium_locks, deployment_id=dep_id,
            session_date=_now_ist.strftime("%Y-%m-%d"), side=side,
            parent_reason=_reason)
        if armed:
            log.info("premium 5B (paper): lazy %s armed for deployment %s "
                     "(primary %s closed: %s)", side, dep_id, leg, _reason)
    except Exception as exc:  # never break the exit marker
        log.warning("paper lazy-arm skipped for trade %s: %s",
                    trade.get("id"), exc)


def _clock_exit_fill(trade: Dict[str, Any], option_price: Optional[float]):
    """Price a CLOCK-driven exit: ``(price, source, stale)`` or ``None``.

    A time condition being MET is exactly as definite as a spot level being HIT —
    the price is only how the exit is BOOKED, never whether it fired. The
    spot-mirror branch already encodes this ("booked ... but flagged stale so the
    journal shows it is an estimate, not a fill"); the clock branches were gated on
    a fresh tick instead, so a feed hiccup at 14:30 made paper ride to the 15:00
    EOD sweep on a strategy live squares at 14:30. Paper then measured a different
    strategy from the one being deployed, which defeats the whole point of paper.

    Returns None when NO usable premium exists, so the caller leaves the trade open
    for the EOD sweep rather than booking a fabricated zero — recording a total
    loss that never happened would be worse than exiting a minute late.
    """
    if option_price is not None:
        return float(option_price), "live_tick", False
    for key in ("last_price", "entry_price"):
        try:
            candidate = float(trade.get(key) or 0.0)
        except (TypeError, ValueError):
            continue
        if candidate > 0.0:
            return candidate, "last_mark", True
    return None


async def mark_open_deployment_trades(
    db: Any,
    *,
    latest_tick_lookup: Optional[TickLookup] = None,
    at: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Mark every OPEN paper trade to the latest live option tick and let
    mark_trade_to_market auto-close on stop/target. Trades without a live tick
    are left untouched (no stale-price closes). Linked signals transition
    ACTIVE → EXITED when a trade auto-closes. Returns per-trade summaries."""
    if latest_tick_lookup is None:
        return []

    now_ms = int(_now_utc().timestamp() * 1000)

    def _tick_quote(key: str) -> Optional[Dict[str, Any]]:
        """Latest tick price for a key, but ONLY when fresh — a tick older than
        MARK_TICK_MAX_AGE_SECONDS is treated as absent so the marker never books a
        fill (or fires a stop/target) on a minutes-old premium. Ticks with no
        timestamp (tests / legacy) are treated as current."""
        if not key:
            return None
        tick = latest_tick_lookup(key)
        if not tick or tick.get("last_price") in (None, ""):
            return None
        try:
            price = float(tick["last_price"])
        except (TypeError, ValueError):
            return None
        if price <= 0:
            return None
        age_ref = tick.get("received_ts") or tick.get("ts")
        if age_ref is not None:
            try:
                if not 0 <= now_ms - int(age_ref) <= MARK_TICK_MAX_AGE_SECONDS * 1000:
                    return None
            except (TypeError, ValueError):
                pass
        market_data = _tick_market_snapshot(tick, now_ms=now_ms)
        return {"price": price, "market_data": market_data}

    def _tick_price(key: str) -> Optional[float]:
        quote = _tick_quote(key)
        return float(quote["price"]) if quote else None

    async def _exit_linked_signal(trade_doc: Dict[str, Any]) -> None:
        # The shared helper (signal_lifecycle.exit_linked_signal) — the same one
        # the square-off sweep and every live close use — so a signal write that
        # fails can no longer skip the lazy-leg arm that follows this call.
        await exit_linked_signal(
            db, trade_doc.get("signal_id"),
            reason=f"paper_trade_auto_closed ({trade_doc.get('exit_reason')})",
            trade_id=trade_doc.get("id"),
            realized_pnl=trade_doc.get("realized_pnl"))

    cursor = db.paper_trades.find({"status": "OPEN"}, {"_id": 0})
    open_trades = await cursor.to_list(length=None)
    summaries: List[Dict[str, Any]] = []
    for trade in open_trades:
        try:
            await recover_terms(db, trade)
            if expired_reference(trade, now_ms):
                continue  # the settlement worker owns this expiry, even while awaiting the file
            option_quote = _tick_quote(str(trade.get("instrument_key") or ""))
            option_price = float(option_quote["price"]) if option_quote else None
            updated = trade
            wrote = False

            # 0. Trail/breakeven ratchet: raise the stored stop from the PRIOR running-max
            #    premium (look-ahead parity with the sim), then advance the max after (below).
            ec_raw = trade.get("exit_controls")
            if ec_raw and option_price is not None:
                from app.exit_controls import ExitControlsConfig, effective_premium_stop
                ec_cfg = ExitControlsConfig.from_dict(ec_raw)
                if ec_cfg.enabled:
                    rmax_prev = float(trade.get("running_max_premium") or trade.get("entry_price") or 0.0)
                    base_stop = (trade.get("risk") or {}).get("stop_price")
                    eff = effective_premium_stop(entry=float(trade.get("entry_price") or 0.0),
                                                 running_max=rmax_prev, base_stop=base_stop, cfg=ec_cfg)
                    if eff is not None and (base_stop is None or eff > float(base_stop)):
                        trade.setdefault("risk", {})["stop_price"] = round(float(eff), 2)
                        # trade["risk"]["stop_price"] is mutated in place; mark_trade_to_market below reads it off the same object.
                        wrote = True

            # 1. Premium mark + premium stop/target via the existing machinery.
            #    option_price is None when there is no FRESH option tick, so a
            #    stop/target can only fire on a current premium (staleness bound).
            if option_price is not None:
                updated = mark_trade_to_market(
                    trade, last_price=option_price, at=at, auto_close_on_risk=True)
                wrote = True
                if str(updated.get("status") or "").upper() == "CLOSED":
                    updated["exit_price_source"] = "live_tick"
                    updated["exit_price_stale"] = False

            # 2a. Per-deployment exit time (`risk_hints.square_at_ist`, stamped
            #     by the evaluator from a premium-native strategy's `exit_time`).
            #     LIVE has always honoured this via live_position_guard; PAPER
            #     read it nowhere, so a config promising "square at 14:30" squared
            #     at 14:30 live and rode to the 15:00 EOD sweep on paper. A user
            #     validating on paper would measure a different strategy from the
            #     one they later deploy.
            #
            #     Fails OPEN on an unparseable value: squaring a real position
            #     because a string could not be parsed would be worse than
            #     ignoring it, and the EOD sweep still backstops it.
            if str(updated.get("status") or "").upper() == "OPEN":
                _sq = (updated.get("risk_hints") or {}).get("square_at_ist")
                if _sq:
                    try:
                        _sq_h, _sq_m = (int(x) for x in str(_sq).split(":", 1))
                        _now_ist = _now_utc() + timedelta(hours=5, minutes=30)
                        if (_now_ist.hour, _now_ist.minute) >= (_sq_h, _sq_m):
                            _fill = _clock_exit_fill(updated, option_price)
                            if _fill is not None:
                                _px, _src, _stale = _fill
                                updated = close_trade(updated, exit_price=_px,
                                                      reason="exit_time", at=at)
                                updated["exit_price_source"] = _src
                                updated["exit_price_stale"] = _stale
                                wrote = True
                    except (TypeError, ValueError):
                        pass

            # 2. Tick-level time-stop: close at the live premium when the
            #    strategy's time_stop_minutes has elapsed (parity with the
            #    backtest's time exit).  Uses created_at as the entry timestamp
            #    because that is the field paper_trade_from_signal stamps.
            if str(updated.get("status") or "").upper() == "OPEN":
                tsm = (updated.get("risk_hints") or {}).get("time_stop_minutes")
                created_at = updated.get("created_at")
                if tsm and created_at:
                    entry_ts_ms = _iso_to_ms(created_at)
                    elapsed_min = (now_ms - entry_ts_ms) / 60000.0
                    if elapsed_min >= float(tsm):
                        _fill = _clock_exit_fill(updated, option_price)
                        if _fill is not None:
                            _px, _src, _stale = _fill
                            updated = close_trade(updated, exit_price=_px,
                                                  reason="time_stop", at=at)
                            updated["exit_price_source"] = _src
                            updated["exit_price_stale"] = _stale
                            wrote = True

            # 3. Spot-mirror exits (the backtest's spot_exit mode, live): close
            #    the option at its current premium when the UNDERLYING hits the
            #    strategy's spot level. When no FRESH option tick exists the fill
            #    is the last known premium — booked (the spot level was hit) but
            #    flagged stale so the journal shows it is an estimate, not a fill.
            spot_exit = updated.get("spot_exit") or {}
            if str(updated.get("status") or "").upper() == "OPEN" and spot_exit:
                spot_price = _tick_price(str(spot_exit.get("instrument_key") or ""))
                if spot_price is not None:
                    reason = spot_exit_reason(spot_exit, spot_price)
                    if reason:
                        had_fresh_option = option_price is not None
                        exit_premium = option_price
                        if exit_premium is None:
                            try:
                                exit_premium = float(updated.get("last_price")
                                                     or updated.get("entry_price") or 0.0)
                            except (TypeError, ValueError):
                                exit_premium = 0.0
                        updated = close_trade(updated, exit_price=exit_premium,
                                              reason=reason, at=at)
                        updated["spot_exit"] = {**spot_exit, "hit_spot_price": spot_price}
                        updated["exit_price_source"] = "live_tick" if had_fresh_option else "last_mark"
                        updated["exit_price_stale"] = not had_fresh_option
                        wrote = True

            # Advance the running-max in the doc that will be written (after the mark
            # has already checked the eff-stop against the PRIOR peak — look-ahead safe).
            if str(updated.get("status") or "").upper() == "OPEN" and option_price is not None:
                prev = float(updated.get("running_max_premium") or updated.get("entry_price") or 0.0)
                updated["running_max_premium"] = max(prev, float(option_price))
                wrote = True

            if not wrote:
                continue  # no tick on either leg — leave untouched (no stale marks)

            if (str(updated.get("status") or "").upper() == "CLOSED"
                    and option_quote is not None):
                updated["exit_market_data"] = option_quote.get("market_data") or {}
                _attach_execution_surface_evidence(
                    trade, updated, updated["exit_market_data"])

            # Conditional on status=OPEN so a concurrent manual close is never
            # clobbered by this stale-read replacement.
            res = await db.paper_trades.replace_one(
                {"id": trade["id"], "status": "OPEN"}, updated, upsert=False)
            if int(getattr(res, "matched_count", 0) or 0) != 1:
                continue  # someone else closed it first — their write wins

            closed = str(updated.get("status") or "").upper() == "CLOSED"
            summaries.append({
                "id": trade["id"],
                # Carried so LiveExitMonitor can build its watch set (the contracts
                # whose ticks should wake it) without a second DB round-trip.
                "instrument_key": trade.get("instrument_key"),
                "last_price": updated.get("last_price"),
                "closed": closed, "exit_reason": updated.get("exit_reason"),
                "realized_pnl": updated.get("realized_pnl") if closed else None,
                "exit_price_stale": updated.get("exit_price_stale") if closed else None,
            })
            if closed:
                await _exit_linked_signal(updated)
                # Arm the opposite lazy leg on a PRIMARY stop-out (paper parity
                # with the live guard-close hook; no-op for everything else).
                await _maybe_arm_paper_lazy_leg(db, updated)
        except Exception as exc:
            log.exception("mark failed for paper trade %s: %s", trade.get("id"), exc)
            summaries.append({"id": trade.get("id"),
                              "instrument_key": trade.get("instrument_key"),
                              "error": str(exc)})
    return summaries
