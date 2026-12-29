"""Software-monitored exits for LIVE positions — the margin-free SL/TP/trailing
that REPLACES the always-margin-rejected resting broker SL.

Why this exists (proven live 2026-06-24): a resting SELL stop-loss on a long
option needs full naked-short SPAN margin (~₹1.8L for a SENSEX lot) which an
option-buyer account does not have — so the broker SL backstop is REJECTED every
time and the position is left unprotected. The research-backed redesign (spec §5)
is: never rest a standing SL; watch the live premium in SOFTWARE and square
through the margin-safe cancel-all-then-close path when a stop/target/trailing
breaches. No margin is reserved; the protection always works.

Two pieces
----------
1. ``LiveMonitorRegistry`` — a process-singleton registry of positions to guard.
   Populated on arm (entry placed); each entry carries the per-position monitor
   ``state`` (from ``live_sl_monitor.build_monitor_state``) plus the broker tsym
   used to match the position book.

2. ``LivePositionGuard`` — an async lifecycle loop (mirrors ``LiveExitMonitor``:
   start/stop/status) that every ~1.5 s reads the BROKER position book (the
   broker's own ``lp`` mark + ``netqty`` — no Upstox-stream dependency), evaluates
   each guarded position's stop/target/trailing via the pure
   ``live_sl_monitor.evaluate_exit``, and on a breach squares the position via the
   injected margin-safe ``square_fn`` (``auto_square.square_position``).

Safety properties
-----------------
- A guard square is PLACE-AND-TRACK, not place-and-forget: a place-acceptance is
  not a fill. On a breach the entry is MARKED ``squaring`` (and KEPT registered,
  OCO resting); the flag stops it being re-issued. Only when the broker book
  confirms the position FLAT (netqty→0) does ``_finalize_flat`` cancel the OCO,
  journal the close, and drop the entry — so a resting-unfilled exit never leaves
  the position open-and-unprotected yet reported closed.
- A stale / missing ``lp`` is treated as "no reading" by ``evaluate_exit`` → never
  a spurious square.
- The cycle NEVER raises out — a broker/feed error records and skips.
- The square is the SAME cancel-all-then-confirm-then-close path used everywhere
  (no naked-short margin trap).
- The 15:00 IST EOD square is the ultimate "never left open" backstop for every
  guarded position (manual + deployed); deployed positions can additionally carry
  a resting broker OCO for the PC-down case (opt-in via ``LIVE_BROKER_OCO_ENABLED``,
  off by default since 2026-09-03). (The old 10-minute manual auto-square timer
  was removed — see docs/DEVELOPER_GUIDE.md, section "auto_square.py's manual
  10-minute timer is gone".)
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, time as dtime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.execution_policy import spot_mirror_exit_reason
from app.session_spec import OPTIONS, segment_close_time
from app.live.broker_protocol import BrokerReadError, TOKEN_EXPIRED_HINT
from app.live.kill_switch import _parse_netqty
from app.live.live_sl_monitor import build_monitor_state, evaluate_exit
from app.live.oco_verify import matching_alert_ids
from app.live.order_sm import canonical_status
from app.live.ownership import attribution_for
from app.live.overall_controls import build_overall_state, evaluate_overall

log = logging.getLogger(__name__)

POLL_SECONDS = 1.5
#: Wall-clock grace for an entry that never appears in the position book while
#: that book is EMPTY (a flat account before the day's first fill). An empty book
#: is UNKNOWN and cannot advance `misses`, so past this the ORDER BOOK decides.
PENDING_MAX_SECONDS = 60.0
#: Minimum gap between order-book checks for one such entry (shared key budget).
PENDING_ORDERBOOK_RECHECK_SECONDS = 5.0
#: Entry-order statuses that can never fill again (canonical spellings — the
#: order book's REJECT / CANCELLED drift is folded by order_sm.canonical_status).
_ENTRY_DEAD_STATUSES = frozenset({"CANCELED", "REJECTED"})
#: Minimum gap between TICK-driven premium passes. Ticks arrive at a measured p50
#: 40/s; a premium pass is pure in-memory arithmetic, but there is no value in
#: re-deciding a stop more often than this and a floor keeps the loop honest.
TICK_FLOOR_SECONDS = 0.2
#: A premium tick older than this is treated as absent and the broker mark is used
#: instead. Deliberately far tighter than the display path's 10s: this number
#: fires real exit orders.
PREMIUM_TICK_MAX_AGE_MS = 2_000
#: How stale the cached broker book may be before the fast pass stands down. The
#: fast pass sizes its square off the cached netqty, so an unrefreshed snapshot
#: (broker down, slow cycle wedged) must not be acted on.
BOOK_SNAPSHOT_MAX_AGE_S = 5.0

#: Noren exchange -> Upstox segment. Options only; anything else returns None
#: rather than guessing, because a wrong key marks a position against a DIFFERENT
#: contract's premium.
_EXCH_TO_SEGMENT = {"NFO": "NSE_FO", "BFO": "BSE_FO"}


def premium_tick_key(exch: Any, token: Any) -> Optional[str]:
    """Upstox instrument_key for a broker position row, or None.

    The broker row's ``token`` IS the exchange token, and for a position the
    account currently holds it unambiguously names the live contract — so unlike
    the display path (which must join through option_contracts, where recycled
    tokens also match long-expired rows) this needs no lookup and no DB.
    """
    segment = _EXCH_TO_SEGMENT.get(str(exch or "").strip().upper())
    tok = str(token or "").strip()
    if not segment or not tok:
        return None
    return f"{segment}|{tok}"
_IST = timedelta(hours=5, minutes=30)
# A non-confirming square whose reason is one of these placed NOTHING at the
# broker, so it must not burn the square-retry exhaustion budget (whose whole
# rationale is bounding real order-API hammering):
#   exit_in_flight_elsewhere — benign contention: another exit path holds the
#       per-tsym exit claim (see exit_claims); resolves when it finishes.
#   unpriced — no usable mark to price the exit; transient market-data gap.
#   cancel_unconfirmed — the pre-place cancel/confirm could not verify the scrip
#       is clear (unreadable order book / surviving working order); placing would
#       risk a naked short, so nothing was placed. ~40s of an order-book blip
#       must not permanently stop the guard (it previously could).
# All three retry next cycle and surface via last_error; only genuine place
# REJECTS/raises count toward the budget.
_SOFT_RETRY_REASONS = frozenset(
    {"exit_in_flight_elsewhere", "unpriced", "cancel_unconfirmed"})
# A spot tick older than this is treated as absent — the guard never squares on
# a minutes-old underlying price (mirrors paper_auto.MARK_TICK_MAX_AGE_SECONDS).
MARK_TICK_MAX_AGE_SECONDS = 120

# ── Layer 2 widening re-price defaults ──
# Widening marketable band for escalating a resting-unfilled guard exit. band[0]
# is the FIRST square (Layer 1, byte-identical); band[1:] are the escalations.
# Mirrors kill_switch.FLATTEN_BAND_SCHEDULE.
REPRICE_BAND_SCHEDULE = (1.0, 2.0, 4.0)
# Minimum seconds between a square and its re-price (≈ 2-3 poll cycles → the
# marketable LMT gets a real fill chance before we cancel+re-place).
REPRICE_INTERVAL_SECONDS = 4.0
# Max re-prices ISSUED per cycle across ALL guarded positions — bounds a
# synchronized N-leg burst inside Noren's order rate limit (10/s, 40/min); the
# per-position interval alone does not de-synchronize a basket.
REPRICE_MAX_PER_CYCLE = 2
# Fixed epoch for sorting entries with no square_last_ts yet (oldest-first).
_EPOCH0 = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _basket_members(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Entries that belong to the AGGREGATE overall-controls basket.

    Every registered entry qualifies. Adoption requires PROVEN ownership
    (``rehydrate_from_broker``), so a registry row is always a position AlphaForge
    opened — including one re-attached after a restart.

    An earlier version of this filter dropped ``source == "rehydrated"`` rows,
    reasoning that they were "positions the strategy never opened". The ownership
    gate landing in the same change made that premise unreachable, and the filter
    then removed EXACTLY the opposite population: AlphaForge's own restart-
    recovered positions. Because only premium-momentum re-registers as
    ``auto_live`` on recovery, every other deployment's legs came back
    ``"rehydrated"`` — so after a restart the basket was empty,
    ``_evaluate_overall_basket`` returned early, and the operator's account-level
    overall SL/target silently never evaluated while the UI still showed it armed.

    The genuine half of that concern survives as ``entry_price_is_mark``: a
    recovered entry price is a recovery-time MARK, so ``basket_premium`` (and only
    ``basket_premium``, consulted solely for ``premium_pct`` thresholds) is
    approximate for it. ``basket_mtm`` comes from the broker's own ``urmtom`` and
    is exact regardless. A rupee-denominated account stop must never be silently
    disabled because one member's entry price was reconstructed.
    """
    return list(entries)


def _in_market_hours(now_utc: Optional[datetime] = None) -> bool:
    """True while the positions this guard protects are still tradeable.

    Bounded by the OPTIONS close: from 2026-08-03 the derivatives segment trades
    until 15:40, so a 15:30 bound would leave an open position unguarded for the
    last ten minutes of its own tradeable session.
    """
    ist = (now_utc or datetime.now(timezone.utc)) + _IST
    if ist.weekday() >= 5:
        return False
    return dtime(9, 15) <= ist.time() < segment_close_time(ist.strftime("%Y-%m-%d"), OPTIONS)


def _finite_pos(x: Any) -> Optional[float]:
    """Return x as a finite positive float, else None."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0:
        return None
    return v


def _finite_num(x: Any) -> Optional[float]:
    """Return x as a finite float (any sign — MTM can be negative), else None."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _entry_basket_premium(entry: Dict[str, Any]) -> float:
    """One entry's contribution to the basket notional, in rupees.

    Prefers the OBSERVED fill over the seeded reference. ``entry_price`` comes
    from ``ref_ltp`` because Noren's PlaceOrder response carries no ``avgprc``,
    so the fill is unknowable at registration; the guard learns it from
    ``daybuyavgprc`` at the first mark and stamps ``entry_fill_price`` on this
    same entry. Every ``premium_pct`` threshold on the Overall controls resolves
    to rupees through this number, and "a percentage of premium" has to mean the
    premium actually PAID (2026-08-14: ref 61.35 vs fill 61.70).

    Unlike the trailing anchor this is NOT ratcheted, and does not need to be: a
    notional is not a live stop level. A dearer fill yields a larger basket and
    therefore more rupees of risk budget, which is the honest reading of "20% of
    premium", not a loosened stop.

    Falls back to the reference while no fill is known — contributing 0.0 there
    would silently shrink the basket and TIGHTEN every threshold on a position
    that is genuinely open. A whole entry that cannot be priced at all
    contributes 0.0 rather than raising, so one bad row cannot blind the basket.
    """
    px = _finite_pos(entry.get("entry_fill_price"))
    if px is None:
        px = _finite_pos(entry.get("entry_price"))
    if px is None:
        return 0.0
    try:
        return px * int(entry["qty"])
    except (TypeError, ValueError, KeyError):
        return 0.0


def _to_utc_dt(x: Any) -> Optional[datetime]:
    """Coerce an entry timestamp to a tz-aware UTC datetime, else None.

    Accepts a datetime (naive → assumed UTC) or an ISO-8601 string. Anything
    unparseable returns None so a missing/garbage entry_ts simply disables the
    time-stop rather than raising."""
    if isinstance(x, datetime):
        dt = x
    elif isinstance(x, str) and x:
        try:
            dt = datetime.fromisoformat(x)
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# 1. Registry — process-singleton set of positions to guard
# ---------------------------------------------------------------------------

class LiveMonitorRegistry:
    """In-memory registry of live positions under software guard. One instance
    per process (the router + the guard share it)."""

    def __init__(self) -> None:
        self._items: Dict[str, Dict[str, Any]] = {}

    def register(
        self,
        *,
        key: str,
        tsym: str,
        exch: str,
        qty: int,
        prd: str,
        entry_price: float,
        state: Dict[str, Any],
        spot_exit: Optional[Dict[str, Any]] = None,
        time_stop_minutes: Any = None,
        entry_ts: Any = None,
        source: str = "manual",
        deployment_id: Optional[str] = None,
        oco_al_id: Optional[str] = None,
        token: Optional[str] = None,
        square_at_ist: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Register (or replace) a position to guard. ``state`` is a monitor state
        from ``live_sl_monitor.build_monitor_state``. ``key`` is the entry
        norenordno (stable + unique per position).

        Deployed positions get FULL exit parity with the paper/backtest path via
        the optional keyword-only fields below; the manual single-shot caller
        (``live_broker._make_arm``) omits them entirely, so its items keep
        ``source="manual"``, ``spot_exit=None`` etc. — manual behavior unchanged.

        ``spot_exit``: ``{"direction","instrument_key","spot_target","spot_stop"}``
                       — the live equivalent of the backtest's ``spot_exit`` mode
                       (close the option when the UNDERLYING hits a level).
        ``time_stop_minutes``: close after this many minutes from ``entry_ts``.
        ``entry_ts``: ISO-8601 / datetime entry timestamp (basis for the time-stop).
        ``source``: ``"manual"`` (LIVE_TEST single-shot) or e.g. ``"auto_live"``
                    (deployed). BOTH are EOD-squared at 15:00 IST — the manual
                    10-min auto-square timer was removed, so EOD is the manual
                    position's "never left open" backstop too.
        ``deployment_id``: the owning deployment (audit; deployed positions only).
        """
        item = {
            "id": str(key),
            "tsym": str(tsym),
            "exch": str(exch or "NFO"),
            "qty": int(qty),
            "prd": str(prd or "I"),
            "entry_price": float(entry_price),
            "state": state,
            "spot_exit": spot_exit,
            "time_stop_minutes": time_stop_minutes,
            "entry_ts": entry_ts,
            "source": str(source or "manual"),
            "deployment_id": deployment_id,
            "oco_al_id": oco_al_id,
            # Phase 5B B5: optional per-entry hard square time (IST HH:MM),
            # normalized + clamped at registration below. The 15:00 EOD square
            # remains the universal backstop and always wins if earlier.
            "square_at_ist": None,
            # Async-fill bookkeeping: a just-armed position may not be in the
            # position book yet. seen_filled flips True once we observe netqty!=0;
            # misses counts consecutive not-yet-filled cycles so a never-filling
            # (rejected/canceled) entry is resolved via the order book after a
            # grace window — but a pending fill is NEVER dropped before it appears.
            "seen_filled": False,
            "misses": 0,
            # Consecutive authenticated flat reads for a seen-filled entry — the
            # finalize gate (see LivePositionGuard._cycle / flat_confirm_reads).
            "flat_reads": 0,
            # Confirm-flat bookkeeping (Layer 1): once a guard square is placed and
            # accepted, `squaring` flips True and the entry is KEPT (the OCO stays
            # resting) until the broker book confirms netqty→0 — only then is the OCO
            # cancelled, the close journaled (with `square_reason`), and the entry
            # dropped. A place-accept is NOT a fill, so nothing irreversible fires on it.
            "squaring": False,
            "square_reason": None,
            # Layer 2 widening re-price state (only meaningful while `squaring`):
            #   square_band_idx  — index into the band schedule for the NEXT re-price
            #                      (0 = first square used band[0]; 1+ = escalations).
            #   square_last_ts   — when the last square/re-price was ISSUED (interval gate).
            #   square_ordno     — broker id of the currently-resting guard exit (so a
            #                      re-price can cancel exactly IT, and _finalize_flat can
            #                      cancel it on confirmed-flat → no orphaned naked short).
            #   square_qty       — the qty the resting exit was placed for (over-sell math).
            #   reprice_exhausted/reprice_stopped — terminal signals (schedule spent /
            #                      hard reject) so a stuck exit is surfaced, never silent.
            "square_band_idx": 0,
            "square_last_ts": None,
            "square_ordno": None,
            "square_qty": 0,
            "reprice_exhausted": False,
            "reprice_stopped": False,
            # the dict handed to square_fn (the margin-safe square reads tsym/exch/
            # netqty/lp); netqty/lp are refreshed from the broker each cycle.
            "position": {
                "tsym": str(tsym),
                "exch": str(exch or "NFO"),
                "netqty": int(qty),
                "lp": None,
                "prd": str(prd or "I"),
                "token": token,
            },
        }
        # Phase 5B B5: normalize-or-drop the per-entry square time. normalize
        # (review C1: raw HH:MM compares are fail-open for unpadded input),
        # then clamp STRICTLY BEFORE the registry's EOD square — the EOD
        # backstop always wins; a later/equal value is dropped with a log
        # (the deploy-side advisory covers user-facing honesty). Invalid
        # values are dropped too (an exit TIME must never break registration
        # of the stop monitor itself).
        if square_at_ist is not None:
            try:
                from app.premium_momentum import normalize_hhmm
                _sq = normalize_hhmm(square_at_ist)
                # The registry has no handle on the guard's configured EOD
                # (that lives on LivePositionGuard); clamp against the shared
                # 15:00 default. Runtime-safe either way: _evaluate_eod_square
                # always squares EVERYTHING once the guard's actual EOD is
                # reached, so a per-entry time can never OUTLIVE a
                # differently-configured EOD — it could only fire earlier,
                # which is the conservative direction.
                _eod = "15:00"
                if _sq is not None and _sq < _eod:
                    item["square_at_ist"] = _sq
                else:
                    log.warning("register %s: square_at_ist %r >= EOD %s — dropped (EOD backstop wins)",
                                key, square_at_ist, _eod)
            except ValueError:
                log.warning("register %s: invalid square_at_ist %r — dropped", key, square_at_ist)
        self._items[str(key)] = item
        return item

    def snapshot(self) -> List[Dict[str, Any]]:
        """Live entry dicts (NOT copies) so the guard's state updates persist."""
        return list(self._items.values())

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        return self._items.get(str(key))

    def mark_square_pending(
        self,
        key: str,
        result: Dict[str, Any],
        *,
        exit_reason: str,
        now: Optional[datetime] = None,
    ) -> bool:
        """Track a real, broker-accepted flatten attempt until confirmed flat.

        This is the shared transition used by the background guard and by
        user-initiated deployment Stop.  ``square_position`` returning
        ``squared=True`` means that an exit was accepted (or that a fresh broker
        read found/cancelled a flat position); it does *not* prove a fill.  The
        registry entry and any resting OCO therefore stay in place until the
        guard obtains its normal consecutive authenticated flat reads and calls
        ``_finalize_flat``.
        """
        entry = self.get(key)
        if entry is None or not result.get("squared") or result.get("dry_run"):
            return False
        # Older/injected square executors returned only ``squared=True``.  Treat
        # that established contract as an accepted exit order; production's
        # auto_square supplies the explicit ``via`` discriminator.
        via = str(result.get("via") or "exit_order")
        if via not in {"exit_order", "already_flat", "cancel"}:
            return False

        entry["seen_filled"] = True
        entry["squaring"] = True
        if not entry.get("square_reason"):
            entry["square_reason"] = str(exit_reason)
        entry["square_retries"] = 0
        entry["square_stopped"] = False
        entry["reprice_exhausted"] = False
        entry["reprice_stopped"] = False
        entry["square_last_ts"] = now or datetime.now(timezone.utc)
        if via == "exit_order":
            entry["square_band_idx"] = 1
            entry["square_ordno"] = result.get("norenordno")
            try:
                entry["square_qty"] = int(
                    result.get("qty")
                    or abs(int(entry["position"].get("netqty") or 0))
                )
            except (TypeError, ValueError):
                entry["square_qty"] = 0
        else:
            entry["square_ordno"] = None
            entry["square_qty"] = 0
        return True

    def remove(self, key: str) -> None:
        self._items.pop(str(key), None)

    def clear(self) -> None:
        self._items.clear()

    def keys(self) -> List[str]:
        return list(self._items.keys())

    def __len__(self) -> int:
        return len(self._items)


# ---------------------------------------------------------------------------
# 2. Async guard loop
# ---------------------------------------------------------------------------

#: A guard that has not completed a cycle for this long is not watching anything,
#: whatever its last successful cycle said. Cycles run every POLL_SECONDS.
GUARD_STALLED_AFTER_SECONDS = 30.0

#: last_error values that mean the guard cannot SEE the book — it is running, but
#: every cycle ends before a single stop or target is evaluated.
_BLIND_ERROR_PREFIXES = (TOKEN_EXPIRED_HINT, "position read failed", "no client")


def guard_health(stats: Dict[str, Any], *, now_utc: datetime) -> Dict[str, Any]:
    """What the software guard is ACTUALLY doing, from its own ``status()``. PURE.

    ``{"state", "label", "reason"}`` where state is:

      * ``not_running`` — its task is not running;
      * ``off_hours``   — outside the options session, where ``_run`` skips every
                          cycle on purpose (reading that as ``stalled`` called a
                          sleeping guard broken every evening and weekend);
      * ``stalled``     — no cycle has completed for GUARD_STALLED_AFTER_SECONDS;
      * ``blind``       — cycling, but every cycle stops at an unreadable position
                          book (e.g. the daily token expired) — no stop or target
                          can fire;
      * ``idle``        — cycling with nothing registered to guard;
      * ``watching``    — cycling over registered positions.

    Every guard indicator used to read "ARMED" / "Auto-exit live" from a constant
    (the transmit gate that no longer exists). An operator looking at a real
    position on an expired token saw a guard described as live that could not
    read a single price.
    """
    if not stats.get("running"):
        return {"state": "not_running", "label": "NOT RUNNING",
                "reason": "the guard task is not running — nothing is watching stops"}
    if stats.get("in_market_hours") is False:
        held = int(stats.get("guarded") or 0)
        return {"state": "off_hours", "label": "OFF HOURS",
                "reason": "outside the options session — the guard cycles only while the "
                          "market is open" + (f"; {held} registered position(s) resume "
                                              "being watched at the next open" if held else "")}
    last = stats.get("last_run_at")
    try:
        last_dt = datetime.fromisoformat(str(last)) if last else None
    except ValueError:
        last_dt = None
    if last_dt is not None and last_dt.tzinfo is None:
        last_dt = last_dt.replace(tzinfo=timezone.utc)
    if last_dt is None or (now_utc - last_dt).total_seconds() > GUARD_STALLED_AFTER_SECONDS:
        return {"state": "stalled", "label": "STALLED",
                "reason": f"no guard cycle completed since {last or 'start'}"}
    err = str(stats.get("last_error") or "")
    if err and err.startswith(_BLIND_ERROR_PREFIXES):
        return {"state": "blind", "label": "BLIND",
                "reason": f"{err} — stops and targets cannot fire"}
    if not int(stats.get("guarded") or 0):
        return {"state": "idle", "label": "IDLE", "reason": "nothing to guard"}
    return {"state": "watching", "label": "WATCHING",
            "reason": err or "cycling over the guarded positions"}


class LivePositionGuard:
    """Polls the broker position book and software-squares a guarded position on
    a stop/target/trailing breach. Mirrors LiveExitMonitor's lifecycle.

    Injected collaborators (so the guard is host-testable with no network):
      registry:        a LiveMonitorRegistry.
      client_factory:  async () -> broker client | None  (None ⇒ skip the cycle).
      square_fn:       async (client, position, *, reason) -> dict
                       (auto_square.square_position bound with uid/actid/band).
      poll_seconds:    cycle period.
    """

    def __init__(
        self,
        *,
        registry: LiveMonitorRegistry,
        client_factory: Callable[[], Awaitable[Any]],
        square_fn: Callable[..., Awaitable[Dict[str, Any]]],
        poll_seconds: float = POLL_SECONDS,
        max_pending_misses: int = 40,
        max_pending_seconds: float = PENDING_MAX_SECONDS,
        flat_confirm_reads: int = 2,
        max_square_retries: int = 25,
        overall_provider: Optional[Callable[[], Awaitable[Optional[Dict[str, Any]]]]] = None,
        spot_tick_fn: Optional[Callable[[], Dict[str, Any]]] = None,
        # Live OPTION premium ticks: () -> {instrument_key: tick}. When wired, a
        # FRESH tick is the PRIMARY input to the stop decision and the broker's
        # `lp` becomes the fallback. None ⇒ byte-identical to the broker-only
        # behaviour this replaced.
        premium_tick_fn: Optional[Callable[[], Dict[str, Any]]] = None,
        premium_max_age_ms: int = PREMIUM_TICK_MAX_AGE_MS,
        tick_floor_seconds: float = TICK_FLOOR_SECONDS,
        subscribe: Optional[Callable[..., "asyncio.Queue"]] = None,
        unsubscribe: Optional[Callable[["asyncio.Queue"], None]] = None,
        in_market_hours: Callable[[], bool] = _in_market_hours,
        eod_square_ist: dtime = dtime(15, 0),
        now_fn: Optional[Callable[[], datetime]] = None,
        on_close: Optional[Callable[..., Awaitable[None]]] = None,
        on_expire: Optional[Callable[..., Awaitable[None]]] = None,
        on_mark: Optional[Callable[..., Awaitable[None]]] = None,
        reprice_fn: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = None,
        reprice_band_schedule: tuple = REPRICE_BAND_SCHEDULE,
        reprice_interval_seconds: float = REPRICE_INTERVAL_SECONDS,
        reprice_max_per_cycle: int = REPRICE_MAX_PER_CYCLE,
    ) -> None:
        self._registry = registry
        self._client_factory = client_factory
        self._square_fn = square_fn
        # Layer 2 over-sell-safe widening re-price of a resting-unfilled guard exit.
        # reprice_fn(client, position, *, band_pct, prev_ordno, prev_qty, reason) is a
        # DISTINCT executor from square_fn (NOT square_position — that sizes off a
        # stale netqty and can't reliably cancel the prior exit → over-sell). It
        # cancels the tracked prev order, re-reads its fillshares, and places ONLY the
        # confirmed-remaining qty at a bid-anchored, circuit-clamped price. Default
        # None ⇒ no re-pricing (Layer-1 behavior: the first exit rests until flat —
        # host tests that don't exercise re-price pass None).
        self._reprice_fn = reprice_fn
        # Fired when a pending entry is AGED OUT because it never appeared in
        # the position book. Distinct from on_close: nothing was squared and
        # no position ever existed, so `should_journal_close` (which demands a
        # real squared result) must not be bent to cover it. Without this the
        # live_trades row stays OPEN forever and permanently consumes a
        # max_concurrent slot — the governor counts OPEN rows with no date
        # filter. Best-effort: a failure here must never strand the entry.
        self._on_expire = on_expire
        # Fired once per cycle with the broker's CURRENT P&L for every guarded
        # position, so the live day-stop can see OPEN risk. `live_trades`
        # .unrealized_pnl is written 0.0 at insert and had no other live writer,
        # so `live_deploy_governor._open_unrealized_today` summed zeros forever
        # and the mandatory daily_loss_cap could only ever see CLOSED trades.
        # Best-effort: a failure must never break the guard cycle.
        self._on_mark = on_mark
        self._reprice_band_schedule = tuple(reprice_band_schedule)
        self._reprice_interval_seconds = float(reprice_interval_seconds)
        self._reprice_max_per_cycle = int(reprice_max_per_cycle)
        # Optional close-loop hook fired from ``_finalize_flat`` when the broker
        # confirms a guard-squared position FLAT (NOT on place-acceptance). Signature:
        #   async on_close(entry, exit_price, exit_reason, result) -> None
        # It is called with a synthesized confirmed-flat result
        # ({"squared": True, "via": "confirmed_flat"}) only when a guard square was
        # pending (`squaring`). The production impl (runtime._live_guard_on_close)
        # journals realized P&L to live_trades; should_journal_close still gates out
        # manual/dry-run. Default None ⇒ no-op (host tests stay db-free). A close-loop
        # failure NEVER kills the guard cycle.
        self._on_close = on_close
        self._poll_seconds = float(poll_seconds)
        # Spot-mirror source: () -> live tick map {instrument_key: {"last_price",
        # "ts"/"received_ts"}}. None ⇒ spot-mirror is skipped entirely (the manual
        # path never sets a spot_exit, so this is a no-op for it regardless).
        self._spot_tick_fn = spot_tick_fn
        # Premium tick wiring. `_ticks` caches the map for the duration of one
        # pass so a single failing read degrades the whole pass consistently
        # rather than per-entry.
        self._premium_tick_fn = premium_tick_fn
        self._premium_max_age_ms = int(premium_max_age_ms)
        self._tick_floor_seconds = float(tick_floor_seconds)
        self._subscribe = subscribe
        self._unsubscribe = unsubscribe
        self._in_market_hours = in_market_hours
        self._queue: Optional["asyncio.Queue"] = None
        self._ticks: Dict[str, Any] = {}
        # Book snapshot carried BETWEEN broker reads so the tick-driven fast pass
        # can size a square without spending a broker call. Refreshed only by the
        # slow cycle; `_book_at` is what the fast pass checks before trusting it.
        self._book_by_tsym: Dict[str, Dict[str, Any]] = {}
        self._book_at: Optional[float] = None
        self._book_known: bool = False
        # 15:00 IST EOD square cutoff for EVERY guarded position, manual and deployed
        # (no source is EOD-exempt since the manual 10-minute timer was removed).
        self._eod_square_ist = eod_square_ist
        # Injectable clock (time-stop elapsed + EOD + market hours where the cycle
        # needs "now"). Default → wall-clock UTC.
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        # Optional basket-level overall controls: async () -> config dict | None.
        # The guard evaluates the AGGREGATE basket MTM each cycle and squares ALL
        # guarded positions on an overall SL / target / trailing breach. The
        # overall_state (monotonic trailing floor) persists across cycles and is
        # reset whenever the guarded set empties.
        self._overall_provider = overall_provider
        self._overall_state: Optional[Dict[str, Any]] = None
        # consecutive not-yet-filled cycles before the ORDER BOOK is asked whether a
        # never-filling entry is dead (40 × ~1.5s ≈ 60s — well past a marketable
        # fill, short enough to clean up a rejected/canceled entry). See
        # _resolve_pending_via_order_book.
        self._max_pending_misses = int(max_pending_misses)
        # The same grace on the wall clock, for an EMPTY (flat-account) book that
        # cannot advance `misses` — the order book then decides (see
        # _resolve_pending_on_empty_book).
        self._max_pending_seconds = float(max_pending_seconds)
        # A seen-filled position that reads flat is FINALIZED (OCO cancelled,
        # close journaled, entry dropped) ONLY after this many CONSECUTIVE
        # AUTHENTICATED flat reads — a single flat read (broker book eventual-
        # consistency, a transient blip) must not un-watch a live position. A
        # BrokerReadError read is NOT a flat read and never advances this counter
        # (the cycle skips instead); an UNKNOWN/empty book neither advances nor
        # resets it; a live read resets it.
        self._flat_confirm_reads = max(1, int(flat_confirm_reads))
        # A guard square that does NOT confirm and is NOT a dry-run or benign
        # contention (broker reject / raise) is retried next cycle, bounded by this
        # many attempts. On exhaustion the guard ESCALATES (escalations stat +
        # operator error log) and STOPS re-issuing (square_stopped) — the entry
        # STAYS registered, so the broker OCO remains the backstop and the
        # confirmed-flat finalize still cleans up (audit L20, adapted to Layer 1).
        # 25 × ~1.5s ≈ 40s of retries before escalation.
        self._max_square_retries = max(1, int(max_square_retries))
        # Monotonic per-cycle token: bumped once at the top of each _cycle. An
        # entry whose square FAILED (squaring never set) stamps this on itself so
        # a LATER path in the SAME cycle (overall-basket / EOD) does not square it
        # again — the retry waits for the next cycle (else the retry budget burns
        # 2-3× per cycle and hammers the order API).
        self._cycle_token = 0
        self._task: Optional[asyncio.Task] = None
        self._stats: Dict[str, Any] = {
            "running": False, "started_at": None, "cycles": 0,
            "guarded": 0, "exits": 0, "reprices": 0, "stuck": 0,
            "last_run_at": None, "last_error": None,
            # Durable across cycles (last_error is cleared each clean cycle): a
            # square that exhausted its retry budget and was STOPPED (entry kept
            # registered — the OCO + confirmed-flat finalize remain — but the guard
            # no longer re-issues it). Non-zero = operator intervention required.
            "escalations": 0, "last_escalation": None,
        }

    @property
    def eod_square_ist(self):
        """The IST wall-clock time this guard squares deployed positions at — the
        ONE source for any EOD countdown (read-only; not a copy of the literal)."""
        return self._eod_square_ist

    def status(self) -> Dict[str, Any]:
        st = dict(self._stats)
        st["guarded"] = len(self._registry)
        # `stuck` = guarded positions whose exit machinery has terminated with the
        # position (possibly) still open: the re-price loop ended unfilled
        # (exhausted / hard reject) or the initial square exhausted its retry
        # budget (square_stopped) — surfaced so an operator sees an un-fillable
        # exit, never a silent one.
        st["stuck"] = sum(1 for e in self._registry.snapshot()
                          if e.get("reprice_exhausted") or e.get("reprice_stopped")
                          or e.get("square_stopped"))
        # `_run` skips every cycle outside this window BY DESIGN, so "no cycle for
        # 30 s" means nothing then. guard_health reads this to say OFF HOURS
        # instead of STALLED. None when the window cannot be evaluated.
        try:
            st["in_market_hours"] = bool(self._in_market_hours())
        except Exception:  # noqa: BLE001 — a status read never raises
            st["in_market_hours"] = None
        return st

    async def _cycle(self) -> List[Dict[str, Any]]:
        """One guard pass over all registered positions. NEVER raises."""
        exits: List[Dict[str, Any]] = []
        self._cycle_token += 1  # new cycle → a re-added entry is eligible again
        try:
            if len(self._registry) == 0:
                self._stats["cycles"] += 1
                self._stats["last_run_at"] = datetime.now(timezone.utc).isoformat()
                return exits

            client = await self._client_factory()
            if client is None:
                self._stats["last_error"] = "no client"
                return exits

            # A READ FAILURE (e.g. expired token) is UNKNOWN, not flat. Since the
            # broker-truth contract, FlattradeClient's position_book() RAISES a
            # typed BrokerReadError on any Noren failure instead of returning [].
            # Skip the ENTIRE cycle so the finalize / stop / EOD logic below can
            # never act on an unreadable book and un-watch a live position. (The
            # cycle is also wrapped in a broad except, but handling it here lets
            # us surface token-expiry and guarantees no partial-cycle side effects.)
            try:
                book = await client.position_book()
            except BrokerReadError as exc:
                self._stats["last_error"] = (
                    TOKEN_EXPIRED_HINT if exc.is_session_expired
                    else f"position read failed: {str(exc.emsg)[:180]}")
                return exits

            # A NON-EMPTY list is a KNOWN book. With the raise-on-error contract an
            # empty [] is the doc-confirmed "no data" flat account — but we STILL
            # hold on an empty/non-list book as defense-in-depth: a legacy/mock
            # client may return [] on error, the "no data" discriminator is only
            # doc-verified for PositionBook, and a seen-filled guard entry implies
            # a position existed today (Noren keeps its netqty=0 row intraday), so
            # a truly-empty book while guarding is anomalous, not proof of flat.
            # We must NEVER read UNKNOWN as flat and finalize a still-open position
            # (cancel its OCO / journal a false CLOSE). Mirrors reboot_reconcile's
            # "empty-book false-close hole" guard.
            book_is_known = isinstance(book, list) and len(book) > 0
            by_tsym: Dict[str, Dict[str, Any]] = {}
            for p in (book or []):
                by_tsym[str(p.get("tsym", ""))] = p

            now = self._now_fn()
            # Hand the tick-driven fast pass a book to size squares off between
            # broker reads. Only a KNOWN book is cached — an UNKNOWN read must not
            # become a snapshot the fast pass then trusts for 5 seconds.
            if book_is_known:
                self._book_by_tsym = by_tsym
                self._book_at = now.timestamp()
                self._book_known = True
            # One tick snapshot for the whole cycle (see _refresh_ticks).
            self._refresh_ticks()
            # Read the live spot tick map ONCE per cycle (None when no source is
            # wired ⇒ spot-mirror is skipped). A factory error is non-fatal — the
            # whole cycle is already wrapped, but degrade to "no spot data" so the
            # premium/basket paths still run.
            spot_map: Dict[str, Any] = {}
            if self._spot_tick_fn is not None:
                try:
                    spot_map = self._spot_tick_fn() or {}
                except Exception:
                    spot_map = {}

            # Layer 2: pick the ≤ K squaring entries to ESCALATE (widen the band) this
            # cycle — global per-cycle budget so a synchronized basket can't burst past
            # the order rate limit. Empty on an UNKNOWN book (never re-price on a bad read).
            # Persist the broker's own P&L for every guarded position. ONLY on a
            # KNOWN book: an empty/unreadable book is UNKNOWN, and stamping 0.0
            # from it would silently recreate the blindness this exists to fix.
            # Keyed on norenordno (== the registry key for an auto_live entry),
            # NEVER on trading_symbol — live_trades stores the UPSTOX symbol while
            # the position book is NOREN-keyed, and joining those two spaces is a
            # long-standing source of real bugs here.
            if self._on_mark is not None and book_is_known:
                marks: List[Dict[str, Any]] = []
                _marked_at = now.isoformat()
                for entry in self._registry.snapshot():
                    pos = by_tsym.get(entry.get("tsym"))
                    if pos is None:
                        continue
                    _u = _finite_num(pos.get("urmtom"))
                    _r = _finite_num(pos.get("rpnl"))
                    _parts = [x for x in (_u, _r) if x is not None]
                    if not _parts:
                        continue          # neither field parsed — UNKNOWN, not zero
                    # The broker's TRUE average buy price for this contract today.
                    # Entries are long-only (the executor refuses sells), so the
                    # buy average IS the entry. live_trades.entry_price is the
                    # pre-trade REFERENCE premium used to band the limit — an
                    # intent, not a fill — so without this every live rupee is
                    # measured from a price the account never paid. The exact
                    # per-order `avgprc` lives on live_orders, but its only writer
                    # (order_sm via engine.on_om) has NO production feed, so the
                    # position book is the reachable source.
                    # Stamp the observed fill on the REGISTRY entry so guard-status
                    # shows the basis honestly. The guard seeds entry_price from
                    # ref_ltp because OrderResult carries no avgprc — the fill is
                    # simply not knowable when the position is registered. The
                    # monitor's LEVELS are deliberately NOT re-based here: _raise_stop
                    # enforces a monotonic ratchet, and re-pricing a live stop off a
                    # slightly different entry could LOWER it under an open position,
                    # which is a worse failure than a level that is 0.57% off (the
                    # 2026-08-14 gap: ref 61.35 vs fill 61.70, a Rs 11 stop
                    # difference on 65 qty). Visible beats silently adjusted.
                    _fill_obs = _finite_pos(pos.get("daybuyavgprc"))
                    if _fill_obs is not None and entry.get("entry_fill_price") is None:
                        entry["entry_fill_price"] = _fill_obs
                        try:
                            entry["entry_basis_error"] = round(
                                _fill_obs - float(entry.get("entry_price") or 0.0), 4)
                        except (TypeError, ValueError):
                            pass
                        # Re-anchor the TRAILING basis to the true fill. Every mode
                        # in live_sl_monitor derives its level from state["entry"],
                        # so a "breakeven" exit anchored to the reference books a
                        # GUARANTEED loss (2026-08-14: ref 61.35 vs fill 61.70 =
                        # -Rs 22.75 on 65 qty). A bounded sizing error on a
                        # catastrophe stop is a rounding issue; an exit that cannot
                        # keep the promise in its own name is not.
                        #
                        # Safe BECAUSE _raise_stop is a monotonic ratchet: a fill
                        # above the reference raises the levels (accepted, more
                        # protective), a fill below is REJECTED and the live stop
                        # stays put. The already-resolved stop_level/initial_stop
                        # are deliberately untouched — writing those directly
                        # bypasses the ratchet and could loosen protection.
                        _st = entry.get("state")
                        if isinstance(_st, dict) and _st.get("entry") is not None:
                            _st["entry"] = _fill_obs
                    marks.append({
                        "norenordno": entry.get("id"),
                        "unrealized_pnl": sum(_parts),
                        "mark_price": _finite_num(pos.get("lp")),
                        "entry_fill_price": _finite_pos(pos.get("daybuyavgprc")),
                        "marked_at": _marked_at,
                    })
                if marks:
                    try:
                        await self._on_mark(marks)
                    except Exception as exc:
                        log.warning("guard mark: persisting position P&L failed "
                                    "(the day-stop may be running on a stale "
                                    "mark): %s", exc)

            reprice_ids = self._select_reprice_ids(now, by_tsym, book_is_known)
            # Snapshot last_error so the end-of-cycle "clean cycle → clear stale error"
            # reset does NOT clobber a signal a re-price / finalize sets THIS cycle
            # (e.g. exit exhausted / rejected / unpriced — never a silent stuck exit).
            _err_at_start = self._stats.get("last_error")
            # At most ONE order-book read per cycle, and only if a pending entry
            # past its grace actually needs it.
            order_book_cache: Dict[str, Any] = {}

            for entry in self._registry.snapshot():
                pos = by_tsym.get(entry["tsym"])
                netqty = _parse_netqty(pos.get("netqty")) if pos else None

                # Not a live non-zero position in the book — flat / absent / unparseable.
                if pos is None or netqty is None or netqty == 0:
                    if not entry.get("seen_filled"):
                        # Still pending its fill — KEEP, but bound a never-filling
                        # (rejected/canceled) entry by a grace window. An UNKNOWN
                        # book gives NO information about the fill, so it must not
                        # advance the age-out counter (60s of broker blips would
                        # otherwise age out a perfectly pending entry). That
                        # includes the EMPTY book of a flat account before the
                        # day's first fill — there the grace runs on the wall
                        # clock instead, so the entry cannot rest forever.
                        # Either way, once the grace is spent the ORDER BOOK
                        # decides: never drop on a cancel REQUEST.
                        if not book_is_known:
                            await self._resolve_pending_on_empty_book(
                                client, entry, now, order_book_cache)
                            continue
                        entry["misses"] = int(entry.get("misses", 0)) + 1
                        if entry["misses"] >= self._max_pending_misses:
                            await self._resolve_pending_via_order_book(
                                client, entry, now, order_book_cache)
                        continue
                    # seen_filled: decide CONFIRMED-FLAT vs UNKNOWN. Finalizing
                    # (cancel OCO + journal close + drop) is IRREVERSIBLE, so it must
                    # fire ONLY on a real "the broker says this position is gone",
                    # never on an UNKNOWN read.
                    if not book_is_known:
                        # Empty/non-list book == UNKNOWN (broker hiccup) → HOLD: keep
                        # the entry registered + the OCO resting. The position may
                        # well still be open; the next good read decides. (Does not
                        # advance flat_reads — an UNKNOWN read is not a flat read.)
                        continue
                    if pos is not None and netqty is None:
                        # Present row but UNPARSEABLE netqty ("nan"/"abc") == UNKNOWN
                        # for this scrip → HOLD (never coerce unparseable to flat,
                        # per kill_switch._parse_netqty's contract).
                        continue
                    # book_is_known AND (present row netqty==0, OR this tsym absent
                    # from a complete non-empty book) → an authenticated flat read.
                    # Require N CONSECUTIVE such reads before finalizing, so a single
                    # broker-book eventual-consistency blip (a KNOWN book momentarily
                    # missing this row) can't un-watch a still-live position. UNKNOWN
                    # reads neither advance nor reset the count; a live read resets it.
                    entry["flat_reads"] = int(entry.get("flat_reads", 0)) + 1
                    if entry["flat_reads"] < self._flat_confirm_reads:
                        continue
                    # N consecutive authenticated flat reads → genuinely FLAT. The SOLE
                    # place the OCO is cancelled, the close journaled, and the entry
                    # dropped (however it went flat: the guard's exit filled, the OCO
                    # fired, or it was closed elsewhere).
                    await self._finalize_flat(client, entry)
                    continue

                # Live, filled position.
                entry["seen_filled"] = True
                entry["misses"] = 0
                entry["flat_reads"] = 0
                # TICK-PRIMARY: the freshest premium decides the stop. The broker
                # `lp` is up to one poll interval old by the time it is read, so
                # deciding a real-money stop on it means acting on a price that has
                # already moved. `_premium_for` falls back to exactly that `lp`
                # whenever a fresh tick is not available, so every degraded path is
                # the behaviour this replaced.
                broker_lp = _finite_pos(pos.get("lp"))
                lp, premium_source = self._premium_for(entry, pos, now)
                # Refresh the square dict from the broker truth.
                entry["position"].update({
                    "netqty": netqty,
                    "lp": lp,
                    "broker_lp": broker_lp,
                    "premium_source": premium_source,
                    "exch": pos.get("exch", entry["exch"]),
                    # Capture the broker book row's contract token (best-effort;
                    # None if the row has no token). The depth-aware square refreshes
                    # its exit ref price from a fresh GetQuotes when a token is set.
                    "token": pos.get("token"),
                })

                # A guard square is already working for this entry (place accepted,
                # not yet confirmed flat). Do NOT re-evaluate stops or re-issue. If it
                # was selected for escalation this cycle, over-sell-safely re-price the
                # exit at the next (wider) band; otherwise WAIT (the resting exit + the
                # still-intact OCO protect it). Layer-1 invariant preserved: no stop
                # re-eval while squaring; finalize still only on confirmed-flat.
                if entry.get("squaring"):
                    if entry["id"] in reprice_ids:
                        await self._reprice(client, entry, now, exits)
                    continue

                # Log-only guard (LIVE_GUARD_ARMED unset): once a dry-run square has
                # surfaced this position's exit intent, KEEP it registered (so
                # guard_status still shows it as watched) but don't re-fire the same
                # dry-run every cycle. A real transmitted square never sets this
                # flag, and since the guard is always armed now, production never
                # sets it at all (only an injected square_fn can).
                # square_stopped (retry budget exhausted, audit L20) likewise stays
                # registered — the OCO backstop + confirmed-flat finalize still
                # apply — and its DISCRETIONARY squares (premium/spot/time) stop
                # here; the 15:00 EOD backstop still attempts it every cycle
                # (ignore_square_stopped=True) since a no-OCO manual/rehydrated
                # position has no other automated exit left.
                if entry.get("dry_run_exit_logged") or entry.get("square_stopped"):
                    continue

                verdict = evaluate_exit(entry["state"], lp)
                entry["state"] = verdict["state"]
                if verdict["exit"]:
                    await self._issue_square(
                        client, entry, f"software_{verdict['reason']}",
                        verdict["reason"], exits, now)
                    continue

                # ── Deployed-position exit parity (paper/backtest mirror) ──
                # Only entries STILL OPEN after the premium evaluate_exit, and only
                # when the relevant fields are set. Spot-mirror first (it can fire
                # on the underlying even when the premium leg is quiet), then the
                # time-stop. Both use the same remove-before-square ordering.
                if await self._evaluate_spot_mirror(client, entry, spot_map, now, exits):
                    continue
                await self._evaluate_time_stop(client, entry, now, exits)

            # ── Basket-level overall controls (overall SL / target / trailing) ──
            await self._evaluate_overall_basket(client, by_tsym, exits, now)

            # ── 15:00 IST EOD square (deployed positions only) ──
            await self._evaluate_eod_square(client, now, exits)

            self._stats["cycles"] += 1
            self._stats["last_run_at"] = datetime.now(timezone.utc).isoformat()
            # Clear a STALE error only when nothing this cycle set a new one — so a
            # re-price / finalize signal (exhausted / rejected / unpriced) survives to
            # be surfaced in status(), rather than being wiped by the clean-cycle reset.
            if self._stats.get("last_error") == _err_at_start:
                self._stats["last_error"] = None
        except Exception as exc:
            self._stats["last_error"] = str(exc)[:240]
            log.exception("live position guard cycle failed: %s", exc)
        return exits

    async def _issue_square(
        self, client: Any, entry: Dict[str, Any], square_reason: str,
        exit_reason: str, exits: List[Dict[str, Any]], now: datetime,
        ignore_square_stopped: bool = False,
    ) -> None:
        """Issue a margin-safe square exit for a breached position and MARK it
        squaring — place-and-track, NOT place-and-forget. NEVER raises.

        This does NOT drop the entry, cancel the OCO, or journal the close. A
        ``square_fn`` result is a place-ACCEPTANCE (or a dry-run), not a fill: on a
        fast crash the marketable exit can rest unfilled. So the entry stays
        registered and the OCO stays resting until the broker book confirms the
        position flat, at which point ``_finalize_flat`` (the sole finalizer) cancels
        the OCO, journals the close, and drops the entry.

        Result handling:
          * real + accepted (squared, not dry_run) → set ``squaring`` so we don't
            re-issue; wait for confirmed-flat.
          * dry-run (LIVE_GUARD_ARMED off) → transmits nothing; keep the entry + OCO,
            journal nothing — and log the intent ONCE (``dry_run_exit_logged``), not
            every 1.5s cycle (audit L20 visibility without spam).
          * contention (``exit_in_flight_elsewhere`` — another path holds the item-#3
            per-tsym exit claim) → retry next cycle; NOT counted toward exhaustion
            (a legitimate concurrent exit must never burn this entry's budget).
          * real + failed (reject / raise) → retry next cycle, bounded by
            ``max_square_retries``; on exhaustion ESCALATE (escalations stat +
            operator log) and STOP re-issuing (``square_stopped``) — the entry STAYS
            registered so the broker-OCO backstop, the confirmed-flat finalize, and
            guard_status visibility all remain (audit L20, adapted to Layer 1:
            un-watching a live position is never the answer).

        Cross-path idempotency (audit-item-#6 hardening): the premium loop, the
        overall-basket square, and the EOD square all funnel through here in the
        same cycle — the per-cycle token makes a FAILED square wait for the next
        cycle instead of burning 2-3 broker attempts per cycle.
        """
        from app.live_marks import index_order_closed
        if index_order_closed(entry.get("position") or {}, int(now.timestamp() * 1000)):
            return  # continue broker reconciliation, never fabricate an exit
        if entry.get("dry_run_exit_logged"):
            return
        if entry.get("square_stopped") and not ignore_square_stopped:
            # Retry budget exhausted — no more discretionary squares. The EOD
            # square passes ignore_square_stopped=True: the 15:00 backstop must
            # keep attempting (a manual/rehydrated position may have NO OCO, so
            # EOD is its ONLY remaining automated exit; a persistent RMS reject
            # retried once per cycle for the last 30 min is the acceptable cost).
            return
        if entry.get("last_square_cycle") == self._cycle_token:
            return
        entry["last_square_cycle"] = self._cycle_token
        try:
            result = await self._square_fn(
                client, entry["position"], reason=square_reason)
        except Exception as exc:  # square must never kill the loop
            log.exception("guard square failed for %s: %s", entry["tsym"], exc)
            result = {"squared": False, "error": str(exc)[:200]}
        squared_ok = bool(result.get("squared"))
        dry_run = bool(result.get("dry_run"))
        if squared_ok and not dry_run:
            self._registry.mark_square_pending(
                entry["id"], result, exit_reason=exit_reason, now=now)
            # "exits" counts squares the broker ACCEPTED — a dry-run intent or a
            # failed attempt is recorded in the cycle's exits list but must not
            # inflate the stat.
            self._stats["exits"] += 1
        elif dry_run:
            # DEFENSIVE, not a production path. The LIVE_GUARD_ARMED gate is gone and
            # neither _live_guard_square_fn nor _live_guard_reprice_fn can return a
            # dry-run result any more — but an injected/custom square_fn (tests, and
            # any future offline harness) still can. This branch is deliberately
            # RETAINED rather than deleted: without it a {"squared": False,
            # "dry_run": True} result would fall through to the retry/escalation
            # `else` below and burn the square-retry budget against a position that
            # was never actually transmitted for.
            entry["dry_run_exit_logged"] = True
            log.info("guard DRY-RUN square for %s (%s) — injected square_fn "
                     "transmitted nothing (logged once)", entry["tsym"], exit_reason)
        elif str(result.get("reason") or "") in _SOFT_RETRY_REASONS:
            # Placed NOTHING (contention / unpriced / cancel-unconfirmed). Retry
            # next cycle; never counts toward the retry budget — but surface it so
            # a position that can't square is never silent.
            _soft = str(result.get("reason"))
            self._stats["last_error"] = (
                f'{entry["tsym"]}: square deferred ({_soft}) — retrying')
            log.info("guard square for %s deferred (%s) — retrying next cycle",
                     entry["tsym"], _soft)
        else:
            entry["square_retries"] = int(entry.get("square_retries", 0)) + 1
            if entry["square_retries"] >= self._max_square_retries:
                # Exhausted: stop re-issuing (the broker keeps rejecting — more
                # attempts only burn the order-rate budget) but KEEP the entry
                # registered: the resting OCO is the remaining backstop and the
                # confirmed-flat finalize still cleans up when it fires.
                entry["square_stopped"] = True
                self._stats["escalations"] = int(self._stats.get("escalations", 0)) + 1
                self._stats["last_escalation"] = (
                    f"square exhausted for {entry['tsym']} after "
                    f"{entry['square_retries']} attempts")
                self._stats["last_error"] = (
                    f'{entry["tsym"]}: square FAILED {entry["square_retries"]}x — '
                    "STOPPED re-issuing; broker OCO is the remaining backstop (operator)")
                log.error(
                    "guard: square for %s FAILED %d times — STOPPING re-issue; "
                    "broker OCO is the only remaining automated backstop, OPERATOR "
                    "INTERVENTION REQUIRED", entry["tsym"], entry["square_retries"])
            else:
                log.warning(
                    "guard: square NOT confirmed for %s (%s) — kept under guard, "
                    "retry %d/%d",
                    entry["tsym"], result.get("reason") or result.get("error"),
                    entry["square_retries"], self._max_square_retries)
        exits.append({"id": entry["id"], "tsym": entry["tsym"],
                      "reason": exit_reason, "result": result})

    def _select_reprice_ids(
        self, now: datetime, by_tsym: Dict[str, Dict[str, Any]], book_is_known: bool
    ) -> set:
        """Return the ≤ reprice_max_per_cycle entry ids to ESCALATE (widen the band)
        this cycle. Bounds a synchronized N-leg burst inside the order rate limit.

        Excludes an entry that: has no reprice_fn wired; is on an UNKNOWN book (empty/
        [] read — never re-price on a broker hiccup); is not squaring; has already
        terminated (exhausted / stopped); has no band left; is not a LIVE non-zero
        position this cycle; or whose interval has not elapsed. Eligible entries are
        drained OLDEST-square_last_ts first (round-robin) so no leg starves."""
        if not book_is_known or self._reprice_fn is None:
            return set()
        sched = self._reprice_band_schedule
        eligible: List[Dict[str, Any]] = []
        for e in self._registry.snapshot():
            if not e.get("squaring"):
                continue
            if e.get("reprice_stopped") or e.get("reprice_exhausted"):
                continue
            if int(e.get("square_band_idx", 0)) >= len(sched):
                continue
            pos = by_tsym.get(e["tsym"])
            nq = _parse_netqty(pos.get("netqty")) if pos else None
            if pos is None or nq is None or nq == 0:
                continue  # not a live non-zero position this cycle (flat/absent/unparseable)
            ts = e.get("square_last_ts")
            if ts is not None and (now - ts).total_seconds() < self._reprice_interval_seconds:
                continue  # give the current resting exit time to fill before re-pricing
            eligible.append(e)
        eligible.sort(key=lambda e: e.get("square_last_ts") or _EPOCH0)
        return {e["id"] for e in eligible[: self._reprice_max_per_cycle]}

    async def _reprice(
        self, client: Any, entry: Dict[str, Any], now: datetime,
        exits: List[Dict[str, Any]],
    ) -> None:
        """One over-sell-safe escalation of a resting-unfilled guard exit via the
        injected ``reprice_fn`` (which cancels the TRACKED prior order, re-reads its
        fillshares, and places ONLY the confirmed remaining qty at a bid-anchored,
        circuit-clamped price). NEVER raises. The band advances ONLY on a genuine new
        placement; a re-price NEVER cancels the OCO, journals, or drops the entry —
        those stay with the confirmed-flat finalizer. ``square_reason`` is never
        mutated (the ``_reprice`` suffix is a local remarks string only)."""
        sched = self._reprice_band_schedule
        band = sched[int(entry["square_band_idx"])]
        try:
            result = await self._reprice_fn(
                client, entry["position"], band_pct=band,
                prev_ordno=entry.get("square_ordno"),
                prev_qty=int(entry.get("square_qty", 0)),
                reason=f'{entry.get("square_reason")}_reprice')
        except Exception as exc:  # a re-price must never kill the loop
            log.exception("guard reprice failed for %s: %s", entry["tsym"], exc)
            result = {"squared": False, "reason": "error", "error": str(exc)[:200]}

        reason = result.get("reason")
        via = result.get("via")

        # Stamp square_last_ts on EVERY attempt (not just placements). This is what
        # makes the interval a true rate gate AND — critically — keeps an
        # unpriceable-yet-open leg from monopolizing the oldest-first K-budget and
        # STARVING priceable legs (a leg whose ts never advanced would be re-selected
        # every cycle). An attempt was made this cycle either way.
        entry["square_last_ts"] = now

        # unpriced == the primitive placed NOTHING (no usable anchor — illiquid strike /
        # quote outage); the prior exit still rests. Surface it (so a leg that can't
        # escalate is not silent) and do NOT count it as a re-price; the next interval
        # re-attempts.
        if reason == "unpriced":
            self._stats["last_error"] = f'{entry["tsym"]}: reprice unpriced (no quote) — retrying'
            return

        # Another exit path (kill switch / manual square) holds this tsym's exit
        # claim — the primitive placed NOTHING. Same band, retry next interval (by
        # then the other path has either flattened it — the confirmed-flat finalize
        # cleans up — or released the claim).
        if reason == "exit_in_flight_elsewhere":
            self._stats["last_error"] = (
                f'{entry["tsym"]}: reprice deferred — exit in flight on another path')
            return

        self._stats["reprices"] = self._stats.get("reprices", 0) + 1
        exits.append({"id": entry["id"], "tsym": entry["tsym"],
                      "reason": "reprice", "band_pct": band, "result": result})

        # The fill happened during/before the cancel → do NOT advance the band; the
        # next cycle's confirmed-flat path finalizes.
        if via == "already_flat" or result.get("remaining") == 0:
            return

        if result.get("squared") and via == "exit_order":
            entry["square_band_idx"] = int(entry["square_band_idx"]) + 1
            entry["square_ordno"] = result.get("norenordno")
            try:
                entry["square_qty"] = int(result.get("qty") or entry.get("square_qty", 0))
            except (TypeError, ValueError):
                pass
            if int(entry["square_band_idx"]) >= len(sched):
                # Terminal band placed, still unfilled — surface it (never silent).
                entry["reprice_exhausted"] = True
                self._stats["last_error"] = (
                    f'{entry["tsym"]}: exit resting at {band}% (terminal band) — unfilled')
                log.warning(
                    "guard reprice exhausted for %s at %s%% band — resting unfilled",
                    entry["tsym"], band)
            return

        # ── failures — band NOT advanced ──
        if reason == "cancel_unconfirmed":
            # Could not confirm the prior exit is dead → the primitive placed NOTHING
            # (over-sell-safe). Same band, retry next interval.
            self._stats["last_error"] = f'{entry["tsym"]}: reprice cancel unconfirmed — retrying'
            return
        if result.get("failures"):
            # Hard REJECT (placed ok=False twice) — RMS/margin/session; re-pricing
            # cannot cure it. STOP escalating this entry and page the operator.
            entry["reprice_stopped"] = True
            self._stats["last_error"] = (
                f'{entry["tsym"]}: exit REJECTED — position may be unprotected (operator)')
            log.warning("guard reprice REJECTED for %s: %s", entry["tsym"], result.get("failures"))
            return
        # transport / unknown error → keep same band, retry next interval.
        return

    async def _finalize_flat(self, client: Any, entry: Dict[str, Any]) -> None:
        """The broker confirms this position FLAT (netqty→0). The SOLE place that
        cancels the resting OCO, journals the close, and drops the entry — gated on
        broker truth, never on a place-acceptance. NEVER raises.

        * cancel_oco runs on ANY confirmed flat when an oco_al_id exists: a no-op if
          the OCO itself fired, and it clears an OCO that a close-elsewhere would
          otherwise orphan (a resting alert against a flat account could open a fresh
          naked short).
        * cancel the tracked guard exit (``square_ordno``) too: the guard leaves a
          marketable SELL resting alongside the OCO, so if the OCO (or a manual close)
          filled FIRST, that guard SELL is now orphaned against a flat account → a
          fresh naked short if the market ticks back into it. Best-effort cancel it.
        * on_close journals ONLY when a guard square was pending (``squaring``), using
          the tracked reason and the last-seen broker mark (an estimate; reboot
          reconcile back-fills the true fill price). A position closed OUTSIDE the
          guard is dropped without a journal.
        """
        if entry.get("oco_al_id") and hasattr(client, "cancel_oco"):
            try:
                await client.cancel_oco(entry["oco_al_id"])
            except Exception as exc:  # a cancel failure logs, never breaks the cycle
                log.exception(
                    "guard cancel_oco failed for %s (al_id=%s): %s",
                    entry["tsym"], entry.get("oco_al_id"), exc)
        await self._cancel_unresolved_oco(client, entry, "confirmed_flat")
        sq_ordno = entry.get("square_ordno")
        if sq_ordno and hasattr(client, "cancel_order"):
            try:
                await client.cancel_order(sq_ordno)
            except Exception as exc:  # best-effort; a no-op if already terminal
                log.exception(
                    "guard cancel resting exit failed for %s (%s): %s",
                    entry["tsym"], sq_ordno, exc)
        if entry.get("squaring") and self._on_close is not None:
            try:
                await self._on_close(
                    entry, entry["position"].get("lp"),
                    entry.get("square_reason"),
                    {"squared": True, "via": "confirmed_flat"})
            except Exception as exc:
                log.exception("guard on_close failed for %s: %s", entry["tsym"], exc)
        self._registry.remove(entry["id"])

    async def _cancel_oco_best_effort(
        self, client: Any, entry: Dict[str, Any], why: str
    ) -> None:
        """Cancel a carried resting OCO/GTT alert (best-effort) when its position
        leaves the guard by a NON-square path — closed-elsewhere flat-drop or
        never-filled age-out. Otherwise the resting NRML OCO rests ORPHANED at the
        broker and can fill against a position that no longer exists (audit L21).

        A confirmed square cancels via the confirmed-square gate in
        ``_square_and_record`` instead; a retry / exhaustion drop deliberately KEEPS
        the OCO as the remaining backstop, so those paths never call this."""
        await self._cancel_unresolved_oco(client, entry, why)
        al_id = entry.get("oco_al_id")
        if not al_id or not hasattr(client, "cancel_oco"):
            return
        try:
            await client.cancel_oco(al_id)
            log.info("guard: canceled orphaned OCO %s for %s (%s)",
                     al_id, entry.get("tsym"), why)
        except Exception as exc:  # never breaks the cycle — the drop still proceeds
            log.warning("guard: cancel orphaned OCO %s for %s failed (%s): %s",
                        al_id, entry.get("tsym"), why, exc)

    async def _cancel_unresolved_oco(
        self, client: Any, entry: Dict[str, Any], why: str
    ) -> None:
        """Cancel an OCO whose PLACEMENT outcome was unknown, as its position
        leaves the guard. NEVER raises.

        A non-200 / timeout on PlaceOCOOrder that the GTT book could not resolve
        leaves no al_id — only the remarks tag the arm recorded as
        ``oco_unresolved_remarks``. If the broker did create it, it rests
        untracked, and once the position is gone its SELL legs could fire
        against a flat account (a naked short). Look the tag up now and cancel
        whatever rests under it. Costs one GetPendingGTTOrder, and only for such
        an entry. An unreadable book is left to reboot reconcile, which sweeps a
        tagged OCO once its trade is CLOSED."""
        tag = entry.get("oco_unresolved_remarks")
        if entry.get("oco_al_id") or not tag:
            return
        if not (hasattr(client, "gtt_book") and hasattr(client, "cancel_oco")):
            return
        try:
            book = await client.gtt_book()
        except Exception as exc:
            log.warning("guard: GTT book unreadable — cannot clear unresolved OCO %s "
                        "for %s (%s): %s", tag, entry.get("tsym"), why, exc)
            return
        for al_id in matching_alert_ids(book, tsym=entry.get("tsym"), remarks=tag):
            try:
                await client.cancel_oco(al_id)
                log.warning("guard: canceled UNTRACKED OCO %s (%s) for %s (%s)",
                            al_id, tag, entry.get("tsym"), why)
            except Exception as exc:
                log.warning("guard: cancel untracked OCO %s (%s) for %s failed (%s): %s",
                            al_id, tag, entry.get("tsym"), why, exc)

    async def _age_out(self, client: Any, entry: Dict[str, Any]) -> None:
        """Drop a pending entry the ORDER BOOK shows dead with nothing filled:
        journal ``never_filled`` and cancel its resting OCO so no stray alert
        survives (audit L21). A confirmed-flat drop cancels its OCO via
        _finalize_flat instead.

        Only ``_resolve_pending_via_order_book`` calls this. It used to also
        run straight after a cancel REQUEST for a still-working entry, so a
        fill that raced the cancel was an open position with no guard and no
        OCO, journalled as never filled."""
        await self._cancel_oco_best_effort(client, entry, "age_out")
        if self._on_expire is not None:
            try:
                await self._on_expire(entry, "never_filled")
            except Exception as exc:
                log.warning("guard age-out: journalling %s as never_filled failed "
                            "(its live_trades row may still count against "
                            "max_concurrent): %s", entry.get("id"), exc)
        self._registry.remove(entry["id"])

    async def _resolve_pending_on_empty_book(
        self, client: Any, entry: Dict[str, Any], now: datetime,
        order_book_cache: Dict[str, Any],
    ) -> None:
        """Age out a never-filled entry while the position book is EMPTY.

        Before the day's first fill the account is flat and PositionBook is ``[]``,
        which the guard reads as UNKNOWN (never as flat), so ``misses`` cannot
        advance and a resting DAY LMT would never be cancelled. The grace runs on
        the wall clock instead; past it the ORDER BOOK decides.
        """
        since = entry.get("pending_since")
        if since is None:
            entry["pending_since"] = now
            return
        if (now - since).total_seconds() < self._max_pending_seconds:
            return
        await self._resolve_pending_via_order_book(
            client, entry, now, order_book_cache)

    async def _resolve_pending_via_order_book(
        self, client: Any, entry: Dict[str, Any], now: datetime,
        order_book_cache: Dict[str, Any],
    ) -> None:
        """Decide a never-filled entry whose grace is spent, from the ORDER BOOK.

        Shared by the known-book (``misses``) and empty-book (wall-clock) paths:

          * dead with nothing filled (CANCELED / REJECTED, any spelling) → age out;
          * still working → cancel it, but KEEP guarding until the book confirms
            it dead — a fill can race the cancel, and dropping on the request
            would leave that fill unwatched;
          * any fill, an unreadable book, or the order not visible → HOLD.
        """
        checked = entry.get("pending_ob_checked_at")
        if (checked is not None and (now - checked).total_seconds()
                < PENDING_ORDERBOOK_RECHECK_SECONDS):
            return
        entry["pending_ob_checked_at"] = now

        if "rows" not in order_book_cache:
            rows: Optional[List[Dict[str, Any]]] = None
            if hasattr(client, "order_book"):
                try:
                    got = await client.order_book()
                    rows = got if isinstance(got, list) else None
                except Exception as exc:  # unreadable == UNKNOWN → hold
                    log.warning("guard: order book unreadable while resolving "
                                "pending entry %s — holding: %s", entry["id"], exc)
            order_book_cache["rows"] = rows
        rows = order_book_cache["rows"]
        if rows is None:
            return
        row = next((o for o in rows
                    if str(o.get("norenordno")) == str(entry["id"])), None)
        if row is None:
            return
        status = canonical_status(row.get("status"))
        if (_parse_netqty(row.get("fillshares")) or 0) > 0 or status == "COMPLETE":
            return  # a position exists — hold until the position book shows it
        if status in _ENTRY_DEAD_STATUSES:
            await self._age_out(client, entry)
            return
        # Still working. Re-send at most once per grace window: cancels spend the
        # per-key ORDER budget, which exits need more.
        sent = entry.get("pending_cancel_at")
        if sent is not None and (now - sent).total_seconds() < self._max_pending_seconds:
            return
        entry["pending_cancel_at"] = now
        if hasattr(client, "cancel_order"):
            try:
                await client.cancel_order(entry["id"])
                log.info("guard: cancel sent for unfilled entry %s (%s) — still "
                         "guarded until the order book confirms it dead",
                         entry["id"], entry.get("tsym"))
            except Exception as exc:
                log.warning("guard: cancel of unfilled entry %s failed: %s",
                            entry["id"], exc)

    # ── Premium ticks: the primary input to the stop decision ──────────────
    def _refresh_ticks(self) -> None:
        """Snapshot the premium tick map once per pass. Never raises — a broken
        tick source degrades the whole pass to the broker mark rather than
        half-deciding some entries on ticks and some on `lp`."""
        if self._premium_tick_fn is None:
            self._ticks = {}
            return
        try:
            self._ticks = self._premium_tick_fn() or {}
        except Exception as exc:  # noqa: BLE001
            log.warning("guard: premium tick source failed, falling back to broker lp: %s", exc)
            self._ticks = {}

    def _premium_for(
        self, entry: Dict[str, Any], pos: Optional[Dict[str, Any]], now: datetime,
    ) -> tuple:
        """(price, source) for the stop decision: the FRESH tick if there is one,
        otherwise the broker's `lp`.

        A tick is used only when it is positive, finite, and younger than
        ``premium_max_age_ms`` by OUR local ingest clock. Anything else is treated
        as absent — never as a price — so every failure mode lands on exactly the
        broker-only behaviour this replaced.
        """
        broker_lp = _finite_pos((pos or {}).get("lp"))
        key = (premium_tick_key((pos or {}).get("exch") or entry.get("exch"),
                                (pos or {}).get("token")
                                or (entry.get("position") or {}).get("token")))
        if not key:
            return broker_lp, "broker"
        tick = self._ticks.get(key)
        if not tick:
            return broker_lp, "broker"
        price = _finite_pos(tick.get("last_price"))
        if price is None:
            return broker_lp, "broker"
        # `ingest_ts` is OUR receive clock. `received_ts`/`ts` are broker-side and
        # sit a measured p50 254ms apart from each other, so they cannot bound our
        # own staleness. Fall back to them only when ingest_ts is absent.
        age_ref = tick.get("ingest_ts") or tick.get("received_ts") or tick.get("ts")
        if age_ref is not None:
            try:
                if int(now.timestamp() * 1000) - int(age_ref) > self._premium_max_age_ms:
                    return broker_lp, "broker"
            except (TypeError, ValueError, OverflowError, OSError):
                return broker_lp, "broker"
        return price, "tick"

    def _watched_tick_keys(self) -> set:
        """Tick keys the guard actually holds — the only ones worth waking for."""
        keys = set()
        for entry in self._registry.snapshot():
            key = premium_tick_key(entry.get("exch"),
                                   (entry.get("position") or {}).get("token"))
            if key:
                keys.add(key)
        return keys

    async def _fast_premium_pass(self, now: datetime) -> List[Dict[str, Any]]:
        """Tick-driven stop evaluation against the CACHED book. NEVER raises.

        Deliberately does a strict subset of `_cycle`: premium stop only. It does
        NOT read the broker, advance flat/miss counters, finalize, re-price, run
        the basket or EOD paths, or persist marks — all of those need a fresh
        authenticated book and are irreversible, so they stay on the slow cycle.
        """
        exits: List[Dict[str, Any]] = []
        try:
            if len(self._registry) == 0 or not self._book_known:
                return exits
            # An unrefreshed snapshot means the slow cycle has stopped seeing the
            # broker; its netqty is no longer something to size a square off.
            if self._book_at is None or (now.timestamp() - self._book_at) > BOOK_SNAPSHOT_MAX_AGE_S:
                return exits
            self._refresh_ticks()
            if not self._ticks:
                return exits
            client = await self._client_factory()
            if client is None:
                return exits
            for entry in self._registry.snapshot():
                if entry.get("squaring") or entry.get("dry_run_exit_logged")                         or entry.get("square_stopped") or not entry.get("seen_filled"):
                    continue
                pos = self._book_by_tsym.get(entry["tsym"])
                if pos is None:
                    continue
                netqty = _parse_netqty(pos.get("netqty"))
                if netqty is None or netqty == 0:
                    continue
                price, source = self._premium_for(entry, pos, now)
                if source != "tick" or price is None:
                    continue  # nothing new since the slow cycle already decided
                entry["position"]["lp"] = price
                entry["position"]["premium_source"] = source
                verdict = evaluate_exit(entry["state"], price)
                entry["state"] = verdict["state"]
                if verdict["exit"]:
                    self._stats["tick_exits"] = int(self._stats.get("tick_exits") or 0) + 1
                    await self._issue_square(
                        client, entry, f"software_{verdict['reason']}",
                        verdict["reason"], exits, now)
            self._stats["fast_passes"] = int(self._stats.get("fast_passes") or 0) + 1
        except Exception as exc:  # noqa: BLE001 — the slow cycle must still run
            self._stats["last_error"] = str(exc)[:240]
            log.exception("guard fast premium pass failed: %s", exc)
        return exits

    def _fresh_spot_price(
        self, spot_map: Dict[str, Any], instrument_key: str, now: datetime
    ) -> Optional[float]:
        """Latest spot price for the underlying key, but ONLY when FRESH — a tick
        older than MARK_TICK_MAX_AGE_SECONDS (vs ``now``) is treated as absent so
        the guard never squares on a minutes-old underlying (mirrors paper's
        staleness bound). Ticks with no timestamp are treated as current. A
        zero/non-positive/garbage price ⇒ None (held)."""
        if not instrument_key:
            return None
        tick = spot_map.get(instrument_key)
        if not tick or tick.get("last_price") in (None, ""):
            return None
        try:
            price = float(tick["last_price"])
        except (TypeError, ValueError):
            return None
        if not math.isfinite(price) or price <= 0:
            return None
        age_ref = tick.get("received_ts") or tick.get("ts")
        if age_ref is not None:
            try:
                now_ms = int(now.timestamp() * 1000)
                if now_ms - int(age_ref) > MARK_TICK_MAX_AGE_SECONDS * 1000:
                    return None
            except (TypeError, ValueError, OverflowError, OSError):
                pass
        return price

    async def _evaluate_spot_mirror(
        self, client: Any, entry: Dict[str, Any], spot_map: Dict[str, Any],
        now: datetime, exits: List[Dict[str, Any]],
    ) -> bool:
        """Spot-mirror exit (the backtest's spot_exit mode, live): close the option
        when the UNDERLYING hits the strategy's direction-aware level. Stop-first
        (delegates to execution_policy.spot_mirror_exit_reason). Returns True iff
        the position was squared (so the caller skips the time-stop)."""
        spot_exit = entry.get("spot_exit")
        if not spot_exit or self._spot_tick_fn is None:
            return False
        instrument_key = str(spot_exit.get("instrument_key") or "")
        spot_price = self._fresh_spot_price(spot_map, instrument_key, now)
        if spot_price is None:
            return False  # stale / zero / absent ⇒ no spot-mirror square (held)
        reason = spot_mirror_exit_reason(
            str(spot_exit.get("direction") or ""),
            spot_price,
            spot_target=spot_exit.get("spot_target"),
            spot_stop=spot_exit.get("spot_stop"),
        )
        if not reason:
            return False
        await self._issue_square(
            client, entry, f"software_{reason}", reason, exits, now)
        return True

    async def _evaluate_time_stop(
        self, client: Any, entry: Dict[str, Any], now: datetime,
        exits: List[Dict[str, Any]],
    ) -> bool:
        """Time-stop exit (parity with the backtest's time exit): close when the
        strategy's time_stop_minutes has elapsed since entry_ts. Returns True iff
        squared."""
        tsm = entry.get("time_stop_minutes")
        entry_ts = _to_utc_dt(entry.get("entry_ts"))
        if not tsm or entry_ts is None:
            return False
        try:
            minutes = float(tsm)
        except (TypeError, ValueError):
            return False
        if minutes <= 0:
            return False
        elapsed_min = (now - entry_ts).total_seconds() / 60.0
        if elapsed_min < minutes:
            return False
        await self._issue_square(
            client, entry, "software_time_stop", "time_stop", exits, now)
        return True

    async def _evaluate_eod_square(
        self, client: Any, now: datetime, exits: List[Dict[str, Any]]
    ) -> None:
        """15:00 IST EOD square for guarded positions (manual + deployed) that are
        NOT already being squared.

        The 10-minute auto-square timer that once bounded manual LIVE_TEST positions
        was removed, so the 15:00 IST EOD square is the "never left open" backstop for
        a still-open, not-yet-squared position (no source is EOD-exempt any more).
        Deployed positions additionally follow their strategy rules + resting OCO;
        manual positions rely on the software guard stop + this EOD square. reason=
        "eod_square"; the actual transmit is gated by the injected square_fn
        (LIVE_GUARD_ARMED).

        LIMITATION (Layer-1): an entry already `squaring` (a guard exit was issued but
        the broker hasn't confirmed flat) is SKIPPED here — re-issuing it every ~1.5s
        cycle from 15:00 onward would breach the order rate limit for no benefit at
        the same 1% band. So EOD does NOT force-fill a guard exit that is resting
        unfilled on a blown-through market; that position waits on its resting exit +
        (for deployed) the OCO. Delivering an EOD-time re-price/escalation for a stuck
        `squaring` entry is Layer 2 (interval-gated widening re-price, mirroring
        kill_switch.panic_squareoff_verified)."""
        if len(self._registry) == 0:
            return
        ist_now = (now.astimezone(timezone.utc) + _IST).time()
        eod_reached = ist_now >= self._eod_square_ist
        # Phase 5B B5: entries may carry an EARLIER per-entry square time
        # (square_at_ist, normalized+clamped strictly before EOD at
        # registration). Same semantics as EOD (ignore_square_stopped), reason
        # "exit_time". Entries WITHOUT the field behave byte-identically to the
        # pre-5B EOD-only flow.
        ist_hhmm = f"{ist_now.hour:02d}:{ist_now.minute:02d}"
        if not eod_reached and not any(
            e.get("square_at_ist") and not e.get("squaring")
            and ist_hhmm >= e["square_at_ist"]
            for e in self._registry.snapshot()
        ):
            return
        for entry in self._registry.snapshot():
            if entry.get("squaring"):
                continue  # a square is already working (Layer 2 re-price escalates it)
            if eod_reached:
                reason = "eod_square"
            elif entry.get("square_at_ist") and ist_hhmm >= entry["square_at_ist"]:
                reason = "exit_time"
            else:
                continue
            await self._issue_square(
                client, entry, reason, reason, exits, now,
                ignore_square_stopped=True)

    async def _evaluate_overall_basket(
        self, client: Any, by_tsym: Dict[str, Dict[str, Any]],
        exits: List[Dict[str, Any]], now: datetime,
    ) -> None:
        """Evaluate the AGGREGATE basket MTM against the overall controls and, on
        an overall SL / target / trailing breach, square ALL remaining guarded
        positions (via the same dry-run-gated margin-safe square_fn). The trailing
        floor (self._overall_state) persists across cycles; it resets when the
        guarded set empties. A config with nothing enabled is a no-op."""
        remaining = _basket_members(self._registry.snapshot())
        if not remaining or self._overall_provider is None:
            self._overall_state = None  # no basket → reset trailing
            return

        basket_mtm = 0.0
        basket_premium = 0.0
        have_mtm = False
        for entry in remaining:
            pos = by_tsym.get(entry["tsym"])
            if pos is None:
                continue
            u = _finite_num(pos.get("urmtom"))
            if u is not None:
                basket_mtm += u
                have_mtm = True
            basket_premium += _entry_basket_premium(entry)
        if not have_mtm:
            return

        # (Re)build the overall state for a fresh basket. Nothing enabled → ValueError → skip.
        if self._overall_state is None:
            try:
                cfg = await self._overall_provider()
            except Exception:
                cfg = None
            if not cfg:
                return
            try:
                self._overall_state = build_overall_state(cfg, basket_premium)
            except ValueError:
                self._overall_state = None
                return

        ov = evaluate_overall(self._overall_state, basket_mtm)
        self._overall_state = ov["state"]
        if not ov["exit"]:
            return

        # Overall breach → square EVERY remaining guarded position through the
        # single _issue_square choke-point (place-and-mark; the OCO cancel + close-
        # loop happen later on confirmed-flat). An entry already `squaring` is
        # skipped — its exit is already working.
        for entry in _basket_members(self._registry.snapshot()):
            if entry.get("squaring"):
                continue
            await self._issue_square(
                client, entry, f"software_{ov['reason']}", ov["reason"], exits, now)
        self._overall_state = None  # basket squared → reset

    async def _wait_for_work(self, deadline: float) -> bool:
        """Block until ``deadline`` (the slow cycle is due) or a tick on a contract
        we hold. True ⇒ the tick.

        With no stream wired this is a plain sleep to the deadline. With one, a
        tick on a held contract cuts the wait short so the stop is re-decided in
        ~200ms instead of ~1.5s. Ticks for the other ~50 subscribed instruments
        are drained and ignored.

        ``deadline`` belongs to ``_run`` and a tick wake never moves it. It used to
        be restarted from "now" on every call, so while a held contract ticked
        faster than ``poll_seconds`` (Upstox full mode: ~1/s per option) the slow
        cycle — the only broker read — never ran, and the fast pass went blind
        once its cached book passed BOOK_SNAPSHOT_MAX_AGE_S (2026-10-07).
        """
        loop = asyncio.get_event_loop()
        if self._queue is None:
            await asyncio.sleep(max(0.0, deadline - loop.time()))
            return False

        watched = self._watched_tick_keys()
        while True:
            timeout = deadline - loop.time()
            if timeout <= 0:
                return False
            try:
                tick = await asyncio.wait_for(self._queue.get(), timeout=timeout)
            except asyncio.TimeoutError:
                return False
            hit = str((tick or {}).get("instrument_key") or "") in watched
            while True:
                try:
                    other = self._queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                hit = hit or str((other or {}).get("instrument_key") or "") in watched
            if hit:
                return True

    async def _run(self) -> None:
        self._stats["running"] = True
        self._stats["started_at"] = datetime.now(timezone.utc).isoformat()
        self._queue = self._subscribe(max_queue=512) if self._subscribe else None
        last_fast = 0.0
        loop = asyncio.get_event_loop()
        next_cycle = loop.time() + self._poll_seconds
        try:
            while True:
                woke_on_tick = await self._wait_for_work(next_cycle)
                if woke_on_tick:
                    if self._in_market_hours():
                        # Floor the tick path so a 40/s feed cannot spin the premium
                        # evaluation, then run the CHEAP pass — no broker read.
                        wait = (last_fast + self._tick_floor_seconds) - loop.time()
                        if wait > 0:
                            await asyncio.sleep(wait)
                        last_fast = loop.time()
                        await self._fast_premium_pass(self._now_fn())
                    continue
                if self._in_market_hours():
                    await self._cycle()
                # The slow-cycle deadline moves ONLY here, once it has come due, and
                # is measured from the end of the cycle — so the broker read period
                # is poll_seconds + cycle time with or without ticks: no faster (the
                # rate budget is shared with the Flattrade MCP), and no tick can
                # push it out.
                next_cycle = loop.time() + self._poll_seconds
        except asyncio.CancelledError:
            raise
        finally:
            self._stats["running"] = False
            if self._queue is not None and self._unsubscribe is not None:
                self._unsubscribe(self._queue)
            self._queue = None

    async def rehydrate_from_broker(
        self, *, default_stop_pct: float = 50.0,
        owned_tsyms: Optional[set] = None,
        attribution: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> int:
        """Re-attach the software guard to open broker positions after a restart.

        The registry is an in-memory singleton (EMPTY on boot), so any position
        opened before a backend/PC restart would be left UNWATCHED — no software
        stop/target/EOD square — while the UI still believed it was guarded. This
        reads the broker position book and re-registers every open (netqty != 0)
        position the registry isn't already tracking, with a DEEP-DEFAULT premium
        catastrophe stop (the original per-position levels are lost on restart) and
        ``source="rehydrated"`` so the UI can flag "levels reset to default". A fresh
        arm that already registered a tsym is never clobbered.

        ``owned_tsyms`` is the set of Noren tsyms AlphaForge can PROVE it opened
        (resolved by the caller from live_trades / the intent store via the broker
        order book's norenordno + remarks join). Adoption FAILS CLOSED: ``None``
        or an empty set adopts NOTHING. Guarding a position AlphaForge did not open
        is not a safe default — on 2026-08-04 this adopted a hand-placed position
        from the operator's mobile app and squared it for real money.

        SHORT positions are refused outright: ``build_monitor_state`` /
        ``evaluate_exit`` are LONG-only, so a short's "stop" sits below its entry
        and would fire on profit while never firing on loss.

        ``attribution`` (``ownership.resolve_rehydrate_attribution``) gives the
        position back to its deployment. When ``attribution_for`` accepts it, the
        entry carries that ``deployment_id`` (so the deployment's Flatten / Stop
        reach it) and, for a single journal row, is keyed by that row's
        ``norenordno`` exactly like the original arm — the guard's marks and its
        confirmed-flat close are written by that key. Anything unproven stays a
        bare tsym-keyed entry, as before. Levels are NOT restored: still the
        default stop, still ``source="rehydrated"``.

        A re-attached entry starts ``seen_filled``: it was adopted BECAUSE the book
        showed it held. Left False, a position that went flat before the first
        cycle would age out as ``never_filled`` — and with the real order number as
        its key, that would journal a filled trade as never filled.

        Best-effort: returns the count rehydrated; never raises out (a broker/feed
        error logs and returns 0). Safe to re-run — already-watched tsyms are
        skipped — which matters because live recovery retries while incomplete.
        """
        try:
            client = await self._client_factory()
            if client is None:
                return 0
            book = await client.position_book()
        except Exception as exc:
            log.warning("guard rehydrate: could not read broker position book: %s", exc)
            return 0
        # Already-watched set keyed by TSYM (registry entries are keyed by
        # norenordno, but the guard matches positions to entries by tsym — so a
        # fresh arm for this tsym must NOT be double-watched/clobbered).
        watched_tsyms = {str(e.get("tsym") or "") for e in self._registry.snapshot()}
        watched_ids = {str(e.get("id") or "") for e in self._registry.snapshot()}
        rehydrated = 0
        for pos in (book or []):
            try:
                netqty = _parse_netqty(pos.get("netqty"))
                if netqty is None or netqty == 0:
                    continue  # flat — nothing to guard
                tsym = str(pos.get("tsym", ""))
                if not tsym or tsym in watched_tsyms:
                    continue  # already watched (e.g. a fresh arm) — don't clobber
                if not owned_tsyms or tsym not in owned_tsyms:
                    log.warning(
                        "guard rehydrate: SKIPPING %s (netqty=%s) — no AlphaForge "
                        "entry order or live_trades record proves we opened it; "
                        "NOT adopting an externally-opened position", tsym, netqty)
                    continue
                if netqty < 0:
                    log.error(
                        "guard rehydrate: %s is SHORT (netqty=%s) — the software "
                        "guard's stop/target logic is LONG-ONLY; NOT adopting. "
                        "This position is UNGUARDED by AlphaForge", tsym, netqty)
                    continue
                # Entry mark: prefer the live lp, else the net/buy average price.
                entry = (_finite_pos(pos.get("lp")) or _finite_pos(pos.get("netavgprc"))
                         or _finite_pos(pos.get("daybuyavgprc")))
                if entry is None:
                    continue
                key, dep_id = tsym, None
                att = attribution_for(tsym, netqty, attribution)
                if att is not None:
                    ordno = str(att.get("norenordno") or "")
                    if ordno and ordno in watched_ids:
                        # That order is already guarded under a different tsym —
                        # the journal and the registry disagree. Own nothing.
                        log.warning(
                            "guard rehydrate: %s maps to order %s, already guarded "
                            "under another symbol — re-attaching UNATTRIBUTED",
                            tsym, ordno)
                    else:
                        key = ordno or tsym
                        dep_id = str(att.get("deployment_id") or "") or None
                elif (attribution or {}).get(tsym):
                    log.warning(
                        "guard rehydrate: %s netqty=%s exceeds its journal rows' "
                        "quantity %s — re-attaching UNATTRIBUTED (no deployment's "
                        "Flatten will reach it)", tsym, netqty,
                        (attribution or {})[tsym].get("quantity"))
                state = build_monitor_state(float(entry), stop_pct=default_stop_pct)
                self._registry.register(
                    key=key, tsym=tsym, exch=str(pos.get("exch", "NFO")),
                    qty=abs(int(netqty)), prd=str(pos.get("prd", "I")),
                    entry_price=float(entry), state=state, source="rehydrated",
                    deployment_id=dep_id,
                )
                # entry_price above is the RECOVERY-TIME MARK, not the true entry.
                # basket_premium (premium_pct thresholds only) is therefore
                # approximate for this row; basket_mtm stays exact.
                _reg_entry = self._registry.get(key)
                if isinstance(_reg_entry, dict):
                    _reg_entry["entry_price_is_mark"] = True
                    _reg_entry["seen_filled"] = True
                watched_tsyms.add(tsym)  # guard against duplicate tsyms in the book
                watched_ids.add(key)
                rehydrated += 1
                log.warning(
                    "guard rehydrate: re-attached %s (netqty=%s) at default %.0f%% stop "
                    "— original levels lost on restart; deployment=%s key=%s",
                    tsym, netqty, default_stop_pct, dep_id or "unattributed", key,
                )
            except Exception as exc:
                log.warning("guard rehydrate: register failed for %s: %s", pos.get("tsym"), exc)
        return rehydrated

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._run(), name="live-position-guard")

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None


# ---------------------------------------------------------------------------
# Process-singleton registry — SHARED between the router (which registers a
# position on arm) and the guard loop (which reads + squares).
# ---------------------------------------------------------------------------

_REGISTRY_SINGLETON: Optional[LiveMonitorRegistry] = None


def get_registry() -> LiveMonitorRegistry:
    """Return the process-wide LiveMonitorRegistry (lazily constructed)."""
    global _REGISTRY_SINGLETON
    if _REGISTRY_SINGLETON is None:
        _REGISTRY_SINGLETON = LiveMonitorRegistry()
    return _REGISTRY_SINGLETON
