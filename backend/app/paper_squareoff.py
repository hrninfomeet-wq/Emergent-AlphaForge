"""End-of-day square-off for open paper trades.

Per user decision (2026-05-27): all open paper trades must be force-closed at 15:00 IST,
regardless of expiry date. Signals continue to be journaled for the rest of the session;
only paper-trade exits are forced. This is a research-tool safety rule, not a market rule.

Configurable per deployment in a future slice via deployment.risk.square_off_time_ist.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from app.nse_calendar import is_trading_day
from app.paper_trading import close_trade
from app.paper_settlement import resolve_expired_trade
from app.signal_lifecycle import exit_linked_signal
from app.trade_time import parse_instant

log = logging.getLogger(__name__)

IST_OFFSET = timedelta(hours=5, minutes=30)
DEFAULT_SQUARE_OFF_IST = time(15, 0)
# A tick older than this is not treated as a usable fill (it gets flagged stale).
SQUAREOFF_TICK_MAX_AGE_SECONDS = 120


def _ist_now() -> datetime:
    return datetime.now(timezone.utc) + IST_OFFSET


def _is_market_day(ist_dt: datetime) -> bool:
    """Trading-session check — holiday-aware. Was weekday-only, which would fire
    the 15:00 square-off on a gazetted holiday (a day the market never opened) and
    book entry-price fake-zero closes; now it uses the NSE/BSE trading calendar."""
    return is_trading_day(ist_dt.strftime("%Y-%m-%d"))


def is_square_off_due(now_ist: Optional[datetime] = None, *, cutoff: time = DEFAULT_SQUARE_OFF_IST) -> bool:
    """Return True when current IST time is at-or-after the square-off cutoff on a market day."""
    ist = now_ist or _ist_now()
    if not _is_market_day(ist):
        return False
    return ist.time() >= cutoff


async def _resolve_exit_price(
    db: Any,
    trade: Dict[str, Any],
    *,
    latest_tick_lookup: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
    max_tick_age_seconds: int = SQUAREOFF_TICK_MAX_AGE_SECONDS,
) -> tuple:
    """Pick an exit price for square-off AND report how it was resolved, so a
    stale or fabricated close is flagged rather than silently booked.

    Returns (price, source, stale):
      1. ("live_tick",  False) — fresh WS tick for the contract
      2. ("stale_tick", True)  — a tick older than max_tick_age_seconds
      3. ("last_mark",  False) — the trade's last per-minute mark (a real premium)
      4. ("entry_fallback", True) — never marked all session: closing at entry is an
         estimate (₹0 P&L), NOT a real fill. The price is still used so the trade
         doesn't dangle OPEN forever, but it is flagged so the journal/metrics can
         tell it apart from a genuine exit (was a silent fake-zero before).
    """
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    instrument_key = str(trade.get("instrument_key") or "")
    if instrument_key and latest_tick_lookup:
        tick = latest_tick_lookup(instrument_key)
        if tick and tick.get("last_price") not in (None, ""):
            try:
                price = float(tick["last_price"])
            except (TypeError, ValueError):
                price = None
            if price and price > 0:
                age_ref = tick.get("received_ts") or tick.get("ts")
                fresh = True
                if age_ref is not None:
                    try:
                        fresh = (now_ms - int(age_ref)) <= max_tick_age_seconds * 1000
                    except (TypeError, ValueError):
                        fresh = True
                return (price, "live_tick", False) if fresh else (price, "stale_tick", True)
    last_price = trade.get("last_price")
    if last_price not in (None, ""):
        try:
            lp = float(last_price)
            entry = float(trade.get("entry_price") or 0.0)
            # "Marked" = touched after creation (the per-minute marker / a manual
            # mark moved updated_at). An untouched last_price == entry is the
            # fake-zero case the review flagged.
            marked = trade.get("updated_at") not in (None, "") and trade.get("updated_at") != trade.get("created_at")
            if marked or lp != entry:
                return lp, "last_mark", False
            return lp, "entry_fallback", True
        except (TypeError, ValueError):
            pass
    try:
        return float(trade.get("entry_price") or 0.0), "entry_fallback", True
    except (TypeError, ValueError):
        return 0.0, "entry_fallback", True


def _entry_instant(trade: Dict[str, Any]) -> Optional[datetime]:
    """The trade's entry as an aware UTC instant, or None when unparseable."""
    return parse_instant(trade.get("created_at") or trade.get("entry_time"))


def _entry_ist_date(trade: Dict[str, Any]) -> Optional[str]:
    """The trade's entry date in IST ("YYYY-MM-DD"), or None when unparseable.

    `created_at` is stored as a UTC ISO string, so the date must be converted
    before comparing: 20:00 UTC on the 6th is 01:30 IST on the 7th, and a naive
    string slice would mis-classify it as the previous day.
    """
    dt = _entry_instant(trade)
    if dt is None:
        return None
    return (dt + IST_OFFSET).date().isoformat()


def missed_squareoff_instant(entry_ist_date: str, entered_at: Optional[datetime] = None,
                             *, cutoff: time = DEFAULT_SQUARE_OFF_IST) -> datetime:
    """The instant the scheduled square-off of ``entry_ist_date`` was due, as UTC.

    Used to stamp a close that should have happened on the entry day and did not
    (this machine was off). Never earlier than the entry itself: a trade opened at
    15:10, after the day's 15:00 sweep had run, cannot have closed before it opened.
    """
    day = date.fromisoformat(str(entry_ist_date))
    due = datetime.combine(day, cutoff, tzinfo=timezone(IST_OFFSET)).astimezone(timezone.utc)
    if entered_at is not None and entered_at > due:
        return entered_at
    return due


async def square_off_open_paper_trades(
    db: Any,
    *,
    latest_tick_lookup: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
    reason: str = "auto_square_off_15_00_IST",
    now_ist: Optional[datetime] = None,
    deployment_id: Optional[str] = None,
    entered_before_ist_date: Optional[str] = None,
    honour_allow_overnight: bool = False,
) -> List[Dict[str, Any]]:
    """Force-close all OPEN paper trades. Idempotent: closed trades are skipped.

    `honour_allow_overnight` (default **False**) controls whether
    `risk.allow_overnight` exempts a deployment's trades.

    That flag is a preference about END-OF-DAY behaviour, but the skip used to live
    unconditionally inside this function — which has six callers — so it also
    exempted positions from the paper OVERALL BASKET stop-loss, from Stop-ALL and
    per-deployment manual Stop, from the manual square-off endpoint, and from
    strategy retire/delete cleanup (leaving orphan OPEN trades behind a deleted
    strategy). "Keep my position overnight" is not "ignore my stop loss".

    The default therefore IGNORES the flag and squares anyway; only the genuinely
    time-SCHEDULED sweeps opt in. A caller added later without thought gets the
    safe behaviour rather than a silent exemption from a risk control.

    When `deployment_id` is given, only that deployment's OPEN trades are squared
    off (used by the per-deployment "Stop" button); when None (the default), the
    scope is global — byte-identical to the original behaviour.

    `entered_before_ist_date` ("YYYY-MM-DD") restricts the sweep to trades entered
    on an EARLIER IST day, which is what the boot reconciler needs: this machine is
    rarely on during market hours, so a missed 15:00 square-off strands an OPEN
    trade that then consumes a max_concurrent slot and committed capital forever.
    It MUST be stale-only — a mid-session restart at 11:00 must not flatten a
    position the strategy legitimately opened at 09:30, which would turn a restart
    into an unintended exit. A trade with no parseable entry timestamp is NOT
    treated as stale: absent is not old, and we never square on an unknown date.

    A trade entered on an EARLIER IST day than `now` (a missed square-off, or an
    `allow_overnight` position being closed by hand) is exited on a stored mark, not
    a fill at this instant, so it is never labelled a fresh exit: it carries
    `exit_price_stale` plus `exit_mark_stale` / `exit_mark_age_s`. And unless its
    deployment holds overnight on purpose, `closed_at` is stamped at the scheduled
    square-off of its ENTRY day (`missed_squareoff_instant`), not at `now` — with
    `now` as the stamp, a boot days later booked the stranded trade's P&L into the
    boot day, where the daily-loss kill switch could pause a deployment that never
    traded that day. A fresh live tick is a real fill now, so it keeps `now`.

    Every trade closed here also moves its linked signal ACTIVE -> EXITED
    (`signal_lifecycle.exit_linked_signal`); that write can never fail the close.

    Returns a list of summaries with id, exit_price, realized_pnl per closed trade.
    Safe to call multiple times - only OPEN trades are touched.
    """
    query = {"status": "OPEN"}
    if deployment_id:
        query["deployment_id"] = deployment_id
    cursor = db.paper_trades.find(query, {"_id": 0})
    open_trades = await cursor.to_list(length=None)
    if entered_before_ist_date:
        open_trades = [t for t in open_trades
                       if _entry_ist_date(t) is not None
                       and _entry_ist_date(t) < str(entered_before_ist_date)]
    if not open_trades:
        return []

    # Pre-resolve allow_overnight per deployment to avoid one query per trade.
    deployment_ids = {t.get("deployment_id") for t in open_trades if t.get("deployment_id")}
    overnight_allowed: Dict[str, bool] = {}
    if deployment_ids:
        deps_cursor = db.strategy_deployments.find(
            {"id": {"$in": list(deployment_ids)}},
            {"_id": 0, "id": 1, "risk": 1},
        )
        for dep in await deps_cursor.to_list(length=None):
            overnight_allowed[dep.get("id")] = bool((dep.get("risk") or {}).get("allow_overnight"))

    now = now_ist or _ist_now()
    today_ist = now.date().isoformat()
    closed_at = now.strftime("%Y-%m-%dT%H:%M:%S+05:30")
    # `now` is IST WALL-CLOCK (labelled either way), so the real instant is the
    # wall time minus the offset.
    now_instant = now.replace(tzinfo=timezone.utc) - IST_OFFSET
    summaries: List[Dict[str, Any]] = []
    for trade in open_trades:
        try:
            expiry_result = await resolve_expired_trade(db, trade, int(now_instant.timestamp() * 1000))
            if expiry_result is not None:
                summaries.append(expiry_result)
                continue
            if honour_allow_overnight and overnight_allowed.get(trade.get("deployment_id"), False):
                summaries.append({"id": trade.get("id"), "skipped": "allow_overnight"})
                continue
            exit_price, price_source, price_stale = await _resolve_exit_price(
                db, trade, latest_tick_lookup=latest_tick_lookup)
            trade_closed_at = closed_at
            retro = False
            stale_fields: Dict[str, Any] = {}
            entry_day = _entry_ist_date(trade)
            if entry_day is not None and entry_day < today_ist and price_source != "live_tick":
                # Carried over from an earlier day and NOT priced by a fresh tick:
                # the exit is the last stored mark, whatever `_resolve_exit_price`
                # called it (it reports a days-old `last_mark` as fresh).
                price_stale = True
                close_instant = now_instant
                if not overnight_allowed.get(trade.get("deployment_id"), False):
                    close_instant = missed_squareoff_instant(entry_day, _entry_instant(trade))
                    trade_closed_at = close_instant.isoformat()
                    retro = True
                mark_at = parse_instant(trade.get("updated_at")) if price_source == "last_mark" else None
                stale_fields = {
                    "exit_mark_stale": True,
                    # None when the mark's time is unknown — never a made-up age.
                    "exit_mark_age_s": (max(0, int((close_instant - mark_at).total_seconds()))
                                        if mark_at is not None else None),
                }
            updated = close_trade(trade, exit_price=exit_price, reason=reason, at=trade_closed_at)
            # Provenance: a stale-tick / never-marked (entry-fallback) close is an
            # estimate, not a real fill — flag it so the journal/metrics can see it.
            updated["exit_price_source"] = price_source
            updated["exit_price_stale"] = bool(price_stale)
            updated.update(stale_fields)
            result = await db.paper_trades.replace_one({"id": trade["id"], "status": "OPEN"}, updated, upsert=False)
            if getattr(result, "matched_count", 1) == 0:
                summaries.append({"id": trade["id"], "skipped": "already_closed"})
                continue
            # Close the loop on the signal, after the close is safely persisted.
            # This sweep has seven callers (boot reconcile, the 15:00 sweep, basket
            # controls, manual square-off, Stop, Stop-ALL, retire) and none of them
            # ever moved the signal, so it stayed ACTIVE for good.
            await exit_linked_signal(
                db, trade.get("signal_id"),
                reason=f"paper_trade_squared_off ({reason})",
                trade_id=trade["id"], realized_pnl=updated.get("realized_pnl"),
                at=trade_closed_at if retro else None)
            summary = {
                "id": trade["id"],
                "instrument_key": trade.get("instrument_key"),
                "exit_price": exit_price,
                "exit_price_source": price_source,
                "exit_price_stale": bool(price_stale),
                "realized_pnl": updated.get("realized_pnl"),
                "reason": reason,
            }
            if stale_fields:
                summary.update(stale_fields)
                summary["closed_at"] = updated.get("closed_at")
            summaries.append(summary)
        except Exception as exc:
            log.exception("square-off failed for trade %s: %s", trade.get("id"), exc)
            summaries.append({"id": trade.get("id"), "error": str(exc)})
    return summaries
