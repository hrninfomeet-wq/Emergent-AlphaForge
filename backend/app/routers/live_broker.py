"""Read-only + L3 live-broker routes.

Mirrors the Upstox auth/status patterns in app/routers/broker.py.
READ routes never crash when not connected: return 400/empty, never 500.

Routes
------
GET  /flattrade/status                  — token connection status
GET  /flattrade/auth/start              — return login URL (400 if not configured)
GET  /flattrade/auth/callback?code=...  — exchange code, save token, redirect to frontend
POST /flattrade/disconnect              — delete the stored token

GET  /live-broker/positions             — broker position book (real API)
GET  /live-broker/orders                — broker order book (real API)
GET  /live-broker/trades                — broker trade book (real API)
GET  /live-broker/limits                — broker account limits / margin (real API)
GET  /live-broker/reconcile             — reconcile report (broker vs empty internal state)
GET  /live-broker/symbol/resolve        — preview Noren tsym resolution for a contract

GET  /live-broker/order/dry-run         — build intent + run safety checks WITHOUT placing

GET  /live-broker/safety-config         — get safety guardrails config
PUT  /live-broker/safety-config         — update numeric thresholds
POST /live-broker/safety-config/reset-latch — clear the blocked_until_reset latch

L3 routes (new — order entry, mode, test-session, kill)
---------------------------------------------------------
GET  /live-broker/mode                  — current mode doc
PUT  /live-broker/mode                  — transition mode (PAPER/LIVE_OFFLINE/LIVE_TEST)
POST /live-broker/order/place           — THE ONLY entry route → executor (guarded chokepoint)
POST /live-broker/order/square          — manual square of the test position (exit-only)
GET  /live-broker/test-session          — heartbeat/status/entry-order (no timer)
POST /live-broker/kill-switch           — EXECUTE panic squareoff + revert mode (L3: transmits)

CHOKEPOINT CLASSIFICATION (grep-verifiable):
  ENTRY place_order  : executor.place_live_test_order ONLY (via POST /order/place)
  EXIT  place_order  : auto_square.square_position (square route + kill)
  EXIT  cancel_order : auto_square.square_position + kill_switch.panic_squareoff
  Backstop           : software guard premium stop + 15:00 IST EOD square (the manual
                       10-min auto-square timer was removed)
"""
from __future__ import annotations

import asyncio
import logging
import os
import uuid
import re
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, StrictBool
from typing import Literal as _Literal

from app.live import flattrade_token, receipt_capture
from app.live.flattrade_token import (
    DEFAULT_USER_ID,
    build_login_url,
    disconnect,
    exchange_code_for_token,
    get_status,
    get_token,
    is_configured,
    save_token,
)
from app.live.flattrade_client import FlattradeClient
from app.live.broker_protocol import BrokerReadError, TOKEN_EXPIRED_HINT
from app.live_mark_cache import StaleSnapshotError
from app.live.reconcile import reconcile
from app.live.flattrade_symbol import (
    SymbolResolutionError,
    resolve,
    _parse_exd,
    _strike_from_dname,
)
from app.live.portfolio_greeks import compute_portfolio_greeks
from app.live.greeks_book import FLAT as _BOOK_FLAT, OPEN as _BOOK_OPEN, classify_broker_book, open_rows as _book_open_rows
from app.live.kill_switch import (
    panic_squareoff_verified,
    SafetyConfigStore,
    default_store as _default_safety_store,
    plan_squareoff,
    panic_squareoff,
    _parse_netqty,
)
from app.live.mode import ModeStore, default_store as _default_mode_store
from app.live.idempotency import IntentStore, default_store as _default_intent_store
from app.live.session_store import SessionStore, default_store as _default_session_store
from app.live.auto_square import square_position
from app.live.exit_claims import registry as _exit_claim_registry
from app.live import executor as _executor_mod
from app.live.engine import LiveEngine
from app.live.option_premium import match_contract, resolve_premium
from app.live.atm_suggest import nearest_expiry, atm_strike as _atm_strike_pure
from app.live.overall_settings_store import (
    OverallSettingsStore,
    default_store as _default_overall_store,
)
from app.live import gtt as _gtt_mod
from app.live.live_position_guard import get_registry as _get_live_registry
from app.live.live_sl_monitor import build_monitor_state

if TYPE_CHECKING:  # import-time-free: the real import is lazy inside _marks_service()
    from app.live_marks_service import LiveMarksService

log = logging.getLogger(__name__)

api = APIRouter()

# ---------------------------------------------------------------------------
# Module-level LiveEngine singleton
#
# The singleton matters because LiveEngine.halted is in-memory: a halt set by
# the executor's _abort_protect during one request must survive to the next
# request's can_trade() check.  A fresh engine per request would lose that flag.
#
# The config-store latch (blocked_until_reset) persists in Mongo, but the
# in-memory halted flag does not — hence the singleton.
#
# Fail-CLOSED rule: if a real engine cannot be constructed (e.g. DB down at
# import time), _l3_engine() returns a _ClosedEngine whose can_trade() always
# returns (False, "engine_unavailable"). NEVER fall back to an always-True
# permissive engine in production.
# ---------------------------------------------------------------------------

_live_engine_singleton: Optional["LiveEngine"] = None
_live_engine_init_error: Optional[str] = None


def _build_live_engine_singleton() -> None:
    """Construct and cache the LiveEngine singleton from the real stores.

    Called once at first use.  On any error the singleton remains None and
    _live_engine_init_error is set; subsequent calls to _l3_engine() return
    the fail-closed _ClosedEngine.
    """
    global _live_engine_singleton, _live_engine_init_error
    try:
        from app.db import get_db
        db = get_db()
        _live_engine_singleton = LiveEngine(
            client=_order_client(),         # may be None if not yet connected
            orders_collection=db.live_orders,
            intent_store=_intent_store(),
            config_store=_config_store(),
        )
        log.info("LiveEngine singleton constructed (client=%r)", _order_client())
    except Exception as exc:
        _live_engine_init_error = str(exc)
        log.error("LiveEngine singleton construction FAILED — will fail CLOSED: %s", exc)


class _ClosedEngine:
    """Fail-closed sentinel engine returned when a real engine cannot be built.

    can_trade() always returns (False, "engine_unavailable") so the halt/latch
    gate is never bypassed. This is the ONLY acceptable fallback; the permissive
    (always-True) engine must NOT be used in production.
    """
    halted: bool = True
    halt_reason: str = "engine_unavailable"

    async def can_trade(self):
        return False, "engine_unavailable"

    async def halt(self, reason: str) -> None:
        log.error("_ClosedEngine.halt called (engine unavailable): %s", reason)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_FRONTEND_POST_AUTH_URL = lambda: os.environ.get("FRONTEND_POST_AUTH_URL", "http://localhost:3000/live-trading")


async def _get_client() -> FlattradeClient:
    """Return a FlattradeClient for the default user's stored token.

    Raises HTTPException(400) if no token is stored.
    """
    doc = await _get_token_doc()
    return FlattradeClient(
        jKey=doc["jKey"],
        uid=doc["uid"],
        actid=doc["actid"],
    )


async def _get_token_doc() -> dict:
    """Return the raw token doc for the default user.

    Raises HTTPException(400) if missing.
    """
    from app.db import get_db
    db = get_db()
    doc = await db.live_broker_tokens.find_one(
        {"user": DEFAULT_USER_ID, "broker": "flattrade"},
    )
    if not doc:
        raise HTTPException(400, "Flattrade not connected. Complete OAuth at /flattrade/auth/start.")
    return doc


# ---------------------------------------------------------------------------
# Wiring getters — monkeypatched by tests to inject fakes
#
# All production instances are created lazily here; tests patch these
# module-level functions so no real DB / client is touched in tests.
# ---------------------------------------------------------------------------

def _order_client() -> Optional[FlattradeClient]:
    """Return the FlattradeClient for ORDER routes (None if not connected).

    Tests monkeypatch this to return a MockNoren. The real version does a
    synchronous-style best-effort check; ORDER routes that need this must call
    it and raise 400 on None.

    NOTE: this is intentionally *not* async because the routes call it
    synchronously before the async broker calls. The actual FlattradeClient
    object is cheap to create; the network cost is in the individual method calls.
    """
    # In production we try to build from the stored token synchronously.
    # We cannot await here; routes that use _order_client() fetch the token
    # via _get_client() if they need the actual async-fetched version.
    # For L3 routes, tests monkeypatch this to a MockNoren so it never runs.
    return None  # prod routes call _get_client() directly; tests patch this


def _l3_engine():
    """Return the LiveEngine singleton (real or fail-closed).

    Production path:
      - Builds the singleton on first call (lazy, so DB must be ready).
      - Subsequent calls return the SAME object (halted flag persists).
      - If construction fails, returns _ClosedEngine (can_trade → False always).

    Tests monkeypatch this function to inject a FakeEngine. The _PermissiveEngine
    (always True) must NEVER appear on the production path — only in test helpers.
    """
    global _live_engine_singleton
    if _live_engine_singleton is None and _live_engine_init_error is None:
        _build_live_engine_singleton()
    if _live_engine_singleton is not None:
        return _live_engine_singleton
    # Construction failed — fail CLOSED
    return _ClosedEngine()


def _mode_store() -> ModeStore:
    """Return the production ModeStore. Tests monkeypatch to a fake."""
    return _default_mode_store()


def _intent_store() -> IntentStore:
    """Return the production IntentStore. Tests monkeypatch to a fake."""
    return _default_intent_store()


def _config_store() -> SafetyConfigStore:
    """Return the production SafetyConfigStore. Tests monkeypatch to a fake."""
    return _default_safety_store()


def _session_store() -> SessionStore:
    """Return the production SessionStore. Tests monkeypatch to a fake."""
    return _default_session_store()


# Process-singleton approval queue for the live order page (P1.6/P1.7). It is
# in-memory by design — a pending approval should NOT survive a restart (a stale
# approval must never fire against a stale price). Tests monkeypatch _approval_store.
_APPROVAL_STORE_SINGLETON: Optional["ApprovalStore"] = None


def _approval_store() -> "ApprovalStore":
    """Return the process-wide ApprovalStore singleton (lazily constructed)."""
    global _APPROVAL_STORE_SINGLETON
    if _APPROVAL_STORE_SINGLETON is None:
        from app.live.approval_store import ApprovalStore
        _APPROVAL_STORE_SINGLETON = ApprovalStore()
    return _APPROVAL_STORE_SINGLETON


# "paper" = the Paper page's basket controls (same store/collection, evaluated
# by paper_overall_controls from the LiveExitMonitor cycle — zero broker calls).
_OVERALL_SCOPES = ("overall", "broker_level", "paper")


def _overall_store(scope: str = "overall") -> "OverallSettingsStore":
    """Return the OverallSettingsStore for a scope. Tests monkeypatch this."""
    return _default_overall_store(scope if scope in _OVERALL_SCOPES else "overall")


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Arm factory
#
# CHOKEPOINT: _make_arm only places EXIT-ONLY orders:
#   1. The SL backstop is a sell-to-close (trantype='S') protective SL-LMT.
#   2. The session is recorded without any buy.
# ---------------------------------------------------------------------------

#: Default software-guard stop (% premium below entry) when the order carries no
#: explicit stop. A DEEP disaster stop — manual Square + the 15:00 IST EOD square are
#: the near-term protection; the software guard is the catastrophe net that the
#: resting broker SL could never be (it always margin-rejected for an option buyer).
_GUARD_DEFAULT_STOP_PCT = 50.0


def _live_guard_armed() -> bool:
    """The software exit guard ALWAYS transmits — the LIVE_GUARD_ARMED env gate was
    removed by explicit user decision (a deployed strategy's stop/target/trailing
    exits are part of the strategy, not an opt-in). Retained as a function so the
    executor's Gate 1.5 interlock and the guard-status route keep a single named
    source of truth rather than a scatter of `True` literals."""
    return True


def _make_arm(
    *,
    ref_ltp: float,
    session_store: SessionStore,
    levels: Optional[Dict[str, Any]] = None,
) -> Any:
    """Return an async arm(intent, norenordno) callable for use by the executor.

    The arm callable (software-monitored exits — no resting broker SL):
    1. REGISTERS the position with the live software guard (build_monitor_state from
       the order's stop/target/trailing, or a deep default stop). The guard watches
       the live premium and squares through the margin-safe cancel-all-then-close —
       there is NO resting SELL SL (which always margin-rejected for an option-buyer
       account: a resting sell-stop needs full naked-short SPAN margin).
    2. Records the session doc via session_store.arm(...). A failure here RAISES
       (so the executor's _abort_protect path runs).

    The manual 10-minute auto-square timer was removed (see docs/DEVELOPER_GUIDE.md,
    section "auto_square.py's manual 10-minute timer is gone"); the armed position is
    protected by the software guard's premium stop and the guard's 15:00 IST EOD
    square (a manual position is no longer EOD-exempt), plus manual Square / Kill.

    Registration is now MANDATORY. Both replacement backstops (the guard stop and
    the EOD square) iterate the guard registry, so an unregistered position would be
    protected by NEITHER — with the timer gone there is no longer a backstop that
    protects an unregistered fill. So a registration failure PROPAGATES (matching the
    deployed ``arm_for``), and the executor's ``_abort_protect`` squares + halts
    rather than leaving a real position live-and-unguarded. The session record is
    likewise mandatory.
    """
    levels = levels or {}

    async def _arm(intent: Any, norenordno: str) -> None:
        now = _utcnow_iso()

        # --- Register with the software guard (replaces the doomed resting SL).
        # MANDATORY: any failure PROPAGATES → executor _abort_protect squares the
        # fill. Do NOT swallow — the guard stop + EOD square both need the registry
        # entry, and the old ungated 10-min timer that used to protect an unregistered
        # fill is gone. ---
        stop_pct = levels.get("stop_pct")
        if stop_pct is None and levels.get("stop_pts") is None:
            stop_pct = _GUARD_DEFAULT_STOP_PCT
        state = build_monitor_state(
            float(ref_ltp),
            stop_pct=stop_pct,
            stop_pts=levels.get("stop_pts"),
            target_pct=levels.get("target_pct"),
            target_pts=levels.get("target_pts"),
            trail=levels.get("trail"),
        )
        _get_live_registry().register(
            key=norenordno,
            tsym=intent.tsym,
            exch=intent.exch,
            qty=intent.qty,
            prd=intent.prd,
            entry_price=float(ref_ltp),
            state=state,
        )
        log.info("arm: registered %s with software guard (stop_pct=%s)", intent.tsym, stop_pct)

        # --- Record session (hard failure raises — executor will abort-protect).
        # sl_norenordno is None: no resting broker SL is placed anymore. ---
        await session_store.arm(
            entry_norenordno=norenordno,
            sl_norenordno=None,
            now_iso=now,
            tsym=intent.tsym,
            exch=intent.exch,
        )

    return _arm


# ---------------------------------------------------------------------------
def _select_session_position(
    positions: List[Dict[str, Any]], sess: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Pick the armed session's OPEN position from the broker book. Prefer an exact
    ``tsym`` (and ``exch`` when both are set) match so a co-existing DEPLOYED
    position is never flattened by mistake (audit L13 — the old code squared "the
    first non-zero row in the whole account"). Falls back to the legacy first-open
    heuristic ONLY when the session pinned no tsym (an older armed session). Returns
    the position dict (with a parsed non-zero netqty) or None when this session's
    contract is flat."""
    def _nz(pos: Dict[str, Any]) -> bool:
        return (_parse_netqty(pos.get("netqty")) or 0) != 0

    sess_tsym = str(sess.get("tsym") or "").strip()
    sess_exch = str(sess.get("exch") or "").strip()
    if sess_tsym:
        # Match by tsym (the contract is uniquely identified by it). exch is only a
        # TIEBREAKER when multiple open rows share the tsym — it must never EXCLUDE
        # the sole match (a broker exch-string quirk mustn't fail-open into "flat").
        matches = [pos for pos in (positions or [])
                   if str(pos.get("tsym") or "").strip() == sess_tsym and _nz(pos)]
        if not matches:
            return None  # pinned contract not open ⇒ this session is already flat
        if sess_exch and len(matches) > 1:
            for pos in matches:
                if str(pos.get("exch") or "").strip() == sess_exch:
                    return dict(pos)
        return dict(matches[0])
    for pos in positions or []:  # legacy session (no tsym pinned): old heuristic
        if _nz(pos):
            return dict(pos)
    return None


# ---------------------------------------------------------------------------
# Auth / status routes (mirror /upstox/... pattern from broker.py)
# ---------------------------------------------------------------------------

@api.get("/flattrade/status")
async def flattrade_status():
    """Return Flattrade token connection status (never raises; no-token = connected:False)."""
    try:
        return await get_status(DEFAULT_USER_ID)
    except Exception as exc:
        log.exception("flattrade_status failed")
        return {
            "connected": False,
            "expired": False,
            "regenerate_after_6am": False,
            "uid": None,
            "actid": None,
            "static_ip_primary": "",
            "static_ip_secondary": "",
            "configured": is_configured(),
            "error": str(exc)[:200],
        }


@api.get("/flattrade/auth/start")
async def flattrade_auth_start():
    """Return the Flattrade OAuth login URL.

    Returns 400 if FLATTRADE_API_KEY / FLATTRADE_API_SECRET are not set.
    """
    if not is_configured():
        raise HTTPException(
            400,
            "Flattrade credentials not configured. "
            "Set FLATTRADE_API_KEY and FLATTRADE_API_SECRET in backend/.env",
        )
    url = build_login_url()
    return {"login_url": url}


@api.get("/flattrade/auth/callback")
async def flattrade_auth_callback(
    code: Optional[str] = None,
    client: Optional[str] = None,
    error: Optional[str] = None,
):
    """Browser is redirected here by Flattrade after login.

    Flattrade appends the account id as ``&client=<UID>`` to the redirect; the
    /trade/apitoken response itself carries no uid. Resolve the uid from the
    token payload, then the ``client`` query param, then FLATTRADE_USER_ID — so
    the saved token never has a blank uid (which fails SearchScrip with
    "Invalid User Id").
    """
    frontend_url = _FRONTEND_POST_AUTH_URL()
    if error:
        return RedirectResponse(f"{frontend_url}?flattrade_error={error}")
    if not code:
        return RedirectResponse(f"{frontend_url}?flattrade_error=missing_code")
    try:
        payload = await exchange_code_for_token(code)
        jKey = payload.get("token") or payload.get("jKey")
        uid = payload.get("uid") or client or os.environ.get("FLATTRADE_USER_ID", "")
        actid = payload.get("actid") or uid
        if not jKey:
            return RedirectResponse(f"{frontend_url}?flattrade_error=missing_token_in_response")
        await save_token(DEFAULT_USER_ID, jKey=jKey, uid=uid, actid=actid)
        # Mirror the fresh token into the Flattrade MCP's session file so the one
        # daily login serves both consumers (one-key policy; see
        # docs/flattrade-mcp-integration.md).
        # Best-effort: a sync failure must never break the login flow.
        try:
            from app.live.mcp_session_sync import sync_session_file
            sync_session_file(uid=uid, actid=actid, jkey=jKey,
                              api_key=os.environ.get("FLATTRADE_API_KEY"))
        except Exception as exc:
            log.warning("flattrade MCP session sync failed (non-fatal): %s", exc)
        # Fire live recovery NOW that a token exists — the boot-time run is SKIPPED
        # when the PC boots before this daily login, so without this an overnight
        # position stays unguarded + unreconciled + the auto-square timer un-armed.
        # Non-blocking (broker reads take a moment); the redirect proceeds.
        try:
            from app import runtime as _rt
            asyncio.create_task(_rt.maybe_run_live_recovery(force=True),
                                name="live-recovery-oauth")
        except Exception as exc:
            log.warning("post-OAuth live recovery trigger failed: %s", exc)
        return RedirectResponse(f"{frontend_url}?flattrade_connected=1")
    except Exception as exc:
        log.exception("flattrade token exchange failed")
        return RedirectResponse(f"{frontend_url}?flattrade_error={str(exc)[:200]}")


@api.post("/flattrade/disconnect")
async def flattrade_disconnect():
    """Delete the stored Flattrade token for the default user."""
    deleted = await disconnect(DEFAULT_USER_ID)
    return {"disconnected": deleted}


# ---------------------------------------------------------------------------
# Live-broker data routes (hit the real Flattrade API; require a stored token)
# ---------------------------------------------------------------------------

def _broker_read_400(exc: BrokerReadError, route: str) -> HTTPException:
    """Map a BrokerReadError to a 400 that names the actionable cause (token
    expiry) so the dashboard shows 'reconnect Flattrade' rather than an
    empty/flat-looking book."""
    msg = TOKEN_EXPIRED_HINT if exc.is_session_expired else str(exc.emsg)[:300]
    return HTTPException(400, f"Flattrade {route}: {msg}")


@api.get("/live-broker/positions")
async def live_broker_positions():
    """Return the broker net position book. Returns 400 if not connected."""
    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc
    try:
        positions = await client.position_book()
        return {"positions": positions, "count": len(positions)}
    except BrokerReadError as exc:
        raise _broker_read_400(exc, "position_book") from exc
    except Exception as exc:
        log.exception("live_broker_positions failed")
        raise HTTPException(400, f"Flattrade position_book error: {str(exc)[:300]}") from exc


# ---------------------------------------------------------------------------
# Tick-fresh marks — the Live page's LTP / MTM without extra broker calls
#
# /live-broker/positions above is the raw broker book at the broker's own
# cadence. The routes here re-mark that book against the Upstox WS tick already
# in memory, so LTP and unrealized MTM move at tick rate while quantity, average
# price and realized P&L stay broker-owned.
#
# Broker cost: ONE position_book per BROKER_REFRESH_S, shared by every connected
# stream and every tab — strictly less than the old per-tab 15s poll.
# ---------------------------------------------------------------------------

_live_marks_service: Optional["LiveMarksService"] = None


def _marks_service() -> "LiveMarksService":
    """Process-wide marks service (monkeypatched by tests).

    A singleton ON PURPOSE: the broker snapshot cache inside it is what makes N
    streams cost one broker read. A per-request service would restore the old
    one-poll-per-client behaviour and quietly multiply the shared rate budget.
    """
    global _live_marks_service
    if _live_marks_service is None:
        from app.live_marks_service import LiveMarksService, load_contracts_for
        from app.runtime import upstox_stream_manager

        async def fetch_positions() -> List[Dict[str, Any]]:
            client = await _get_client()
            return await client.position_book()

        async def load_contracts(idents):
            from app.db import get_db
            return await load_contracts_for(get_db(), idents)

        _live_marks_service = LiveMarksService(
            fetch_positions=fetch_positions,
            load_contracts=load_contracts,
            tick_map_factory=upstox_stream_manager.latest_tick_map,
        )
    return _live_marks_service


@api.get("/live-broker/marks")
async def live_broker_marks(refresh: bool = Query(False)):
    """One-shot tick-marked position book — the polling fallback for the stream.

    ``refresh=true`` forces a broker read instead of serving the cached book. Used
    right after a square / kill so the screen shows the real post-action book, not
    the pre-action snapshot. Costs exactly the one broker call the old
    /live-broker/positions refetch cost.
    """
    service = _marks_service()
    if refresh:
        service.invalidate()
    try:
        payload = await service.payload()
    except HTTPException:
        raise
    except StaleSnapshotError as exc:
        # The book aged past the staleness bound while the broker stayed
        # unreadable. Fail like every other broker route rather than returning
        # 200 with a position that may no longer exist — a 400 is what makes the
        # client drop back to its honest polling path instead of rendering this.
        raise HTTPException(400, f"Flattrade position_book: {exc}") from exc
    except BrokerReadError as exc:
        raise _broker_read_400(exc, "position_book") from exc
    except Exception as exc:
        log.exception("live_broker_marks failed")
        raise HTTPException(400, f"Flattrade marks error: {str(exc)[:300]}") from exc
    payload["source"] = "poll"
    return payload


@api.get("/live-broker/marks/stream")
async def live_broker_marks_stream(request: Request):
    """SSE feed of the tick-marked position book.

    Pushes on connect, then on every Upstox tick (coalesced to ~10/s), with a
    15s heartbeat. The client falls back to polling /live-broker/marks if SSE is
    unavailable or the stream drops.
    """
    from app.runtime import upstox_stream_manager
    from app.tick_stream import SSE_HEADERS, tick_event_stream

    service = _marks_service()
    return StreamingResponse(
        tick_event_stream(
            subscribe=upstox_stream_manager.subscribe,
            unsubscribe=upstox_stream_manager.unsubscribe,
            build_payload=service.payload,
            is_disconnected=request.is_disconnected,
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@api.get("/live-broker/call-meter")
async def live_broker_call_meter(reset: bool = Query(False)):
    """Flattrade REST calls made by this process — the shared-rate-budget readout.

    Every REST call funnels through FlattradeClient._post, so this counts all of
    them. ``reset=true`` zeroes the window to take a clean before/after reading.
    """
    from app.live.broker_call_meter import broker_call_snapshot, reset_broker_calls
    if reset:
        return {"reset": True, "before": reset_broker_calls()}
    return broker_call_snapshot()


@api.get("/live-broker/holdings")
async def live_broker_holdings(prd: str = "C"):
    """Return the broker DP/demat holdings book. READ-ONLY; 400 if not connected.

    Feeds the cockpit account panel's Holdings tab. ``prd`` defaults to "C"
    (CNC/delivery) — the product that carries long-term holdings. Mirrors
    /live-broker/positions: a genuinely-empty demat is [], while a failed read
    raises rather than masquerading as "no holdings".
    """
    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc
    try:
        holdings = await client.holdings(prd)
        return {"holdings": holdings, "count": len(holdings)}
    except BrokerReadError as exc:
        raise _broker_read_400(exc, "holdings") from exc
    except Exception as exc:
        log.exception("live_broker_holdings failed")
        raise HTTPException(400, f"Flattrade holdings error: {str(exc)[:300]}") from exc


@api.get("/live-broker/orders")
async def live_broker_orders():
    """Return the broker order book. Returns 400 if not connected."""
    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc
    try:
        orders = await client.order_book()
        receipt_capture.observe_book(orders)
        return {"orders": orders, "count": len(orders)}
    except BrokerReadError as exc:
        raise _broker_read_400(exc, "order_book") from exc
    except Exception as exc:
        log.exception("live_broker_orders failed")
        raise HTTPException(400, f"Flattrade order_book error: {str(exc)[:300]}") from exc


@api.get("/live-broker/trades")
async def live_broker_trades():
    """Return the broker trade book (filled orders). Returns 400 if not connected."""
    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc
    try:
        trades = await client.trade_book()
        receipt_capture.observe_book(trades, trades=True)
        return {"trades": trades, "count": len(trades)}
    except BrokerReadError as exc:
        raise _broker_read_400(exc, "trade_book") from exc
    except Exception as exc:
        log.exception("live_broker_trades failed")
        raise HTTPException(400, f"Flattrade trade_book error: {str(exc)[:300]}") from exc


@api.get("/live-broker/limits")
async def live_broker_limits():
    """Return broker account limits / margin. Returns 400 if not connected."""
    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc
    try:
        lims = await client.limits()
        return lims
    except BrokerReadError as exc:
        raise _broker_read_400(exc, "limits") from exc
    except Exception as exc:
        log.exception("live_broker_limits failed")
        raise HTTPException(400, f"Flattrade limits error: {str(exc)[:300]}") from exc


@api.get("/live-broker/margin-probe")
async def live_broker_margin_probe(exch: str, tsym: str, qty: int, prc: float):
    """Read-only NRML margin readback for a prospective option leg.

    Asks the broker (GetOrderMargin) what NRML (prd="M") margin a 1x BUY LMT of
    this exact contract would block, so the operator can confirm it before the
    live readback.

    NRML ONLY: GetOrderMargin's prd enum is C/M/H — there is no MIS "I", so an
    MIS leg would be rejected and is never probed here. M-vs-MIS parity, if
    wanted, is read from Limits (/live-broker/limits), not from this route.

    Returns 400 if not connected (mirrors the other read routes)."""
    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc
    try:
        resp = await client.order_margin(
            exch=exch, tsym=tsym, qty=qty, prc=prc,
            prd="M", trantype="B", prctyp="LMT",
        )
    except Exception as exc:
        log.exception("live_broker_margin_probe failed")
        raise HTTPException(400, f"Flattrade order_margin error: {str(exc)[:300]}") from exc
    return {
        "prd": "M",
        "cash": resp.get("cash"),
        "marginused": resp.get("marginused"),
        "stat": resp.get("stat"),
        "emsg": resp.get("emsg"),
    }


@api.get("/live-broker/reconcile")
async def live_broker_reconcile():
    """Fetch broker orders+positions and return a reconcile diff report."""
    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc
    try:
        broker_orders = await client.order_book()
        broker_positions = await client.position_book()
    except Exception as exc:
        log.exception("live_broker_reconcile: broker fetch failed")
        raise HTTPException(400, f"Flattrade fetch error: {str(exc)[:300]}") from exc

    # Feed the app's REAL internal POSITIONS so the diff can actually detect a
    # divergence. Previously internal_positions was [] → reconcile falsely flagged
    # EVERY live broker position as `unknown_broker_position` the moment one
    # existed (and "Reconciled ✓" was a meaningless green when flat).
    #
    # internal_positions = the SOFTWARE GUARD registry (the watched set). A broker
    # position NOT in the registry surfaces as `unknown_broker_position` — the same
    # "exposed but unwatched" signal as the UNGUARDED banner, so the two agree. A
    # watched position at the expected qty reconciles cleanly.
    #
    # internal_orders stays EMPTY *on purpose*. The `live_orders` store is an
    # idempotency LEDGER, not an order-lifecycle tracker: no om-feed daemon runs in
    # this deployment, so a doc written SUBMITTED never advances to COMPLETE.
    # Feeding those as "working" orders would falsely flag every FILLED order as
    # `internal_order_not_at_broker`. With [], reconcile only flags a NON-TERMINAL
    # broker order that has no internal claim — which in the software-guard model
    # (entries fill to COMPLETE, exits are market squares) is genuinely unexpected
    # and worth surfacing. (A lifecycle-maintained order reconcile lives in
    # LiveEngine.reconcile_tick, which halts the engine — not usable for this
    # read-only dashboard chip.)
    internal_positions: List[Dict[str, Any]] = []
    try:
        internal_positions = [
            {"tsym": e.get("tsym"), "qty": e.get("qty", 0)}
            for e in _get_live_registry().snapshot()
        ]
    except Exception as exc:
        log.debug("reconcile: guard registry read failed: %s", exc)

    report = reconcile(
        internal_orders=[],
        internal_positions=internal_positions,
        broker_orders=broker_orders,
        broker_positions=broker_positions,
    )
    return report


@api.get("/live-broker/blotter")
async def live_broker_blotter(limit: int = Query(100, ge=1, le=500)):
    """Deployment-attributed live blotter.

    Joins the ``live_trades`` journal (attribution: deployment / strategy /
    signal / entry / lots) against the live broker position book (the P&L source
    of truth — Noren ``urmtom``/``rpnl``/``lp``). The raw position/order tables
    show what the broker holds; this adds WHICH deployed strategy opened it and
    how that strategy is doing. Read-only; degrades gracefully (attribution still
    shown with null P&L when the broker is unreachable)."""
    from app.db import get_db
    from app.live.live_blotter import build_live_blotter

    db = get_db()
    trades: List[Dict[str, Any]] = []
    try:
        trades = await (
            db.live_trades.find({}, {"_id": 0}).sort("created_at", -1).to_list(length=limit)
        )
    except Exception as exc:
        log.debug("blotter: live_trades fetch failed: %s", exc)

    # Broker position book = P&L truth. Best-effort: a disconnected broker still
    # yields attributed rows rather than a 4xx. But a READ FAILURE (expired token)
    # must NOT render OPEN positions as FLAT — carry broker_ok=False so those rows
    # show UNKNOWN and the UI can prompt a reconnect.
    broker_positions: List[Dict[str, Any]] = []
    broker_ok = True
    broker_read_error: Optional[str] = None
    try:
        client = await _get_client()
        broker_positions = await client.position_book()
    except BrokerReadError as exc:
        broker_ok = False
        broker_read_error = TOKEN_EXPIRED_HINT if exc.is_session_expired else str(exc.emsg)
        log.debug("blotter: position book read failed: %s", exc)
    except Exception as exc:
        broker_ok = False
        broker_read_error = "broker unreachable"
        log.debug("blotter: position book unavailable: %s", exc)

    # Resolve deployment display names for attribution.
    dep_ids = sorted({str(t.get("deployment_id") or "") for t in trades if t.get("deployment_id")})
    deployments_by_id: Dict[str, Dict[str, Any]] = {}
    if dep_ids:
        try:
            deps = await db.strategy_deployments.find(
                {"id": {"$in": dep_ids}},
                {"_id": 0, "id": 1, "name": 1, "strategy_id": 1, "instrument": 1},
            ).to_list(length=None)
            deployments_by_id = {str(d.get("id")): d for d in deps}
        except Exception as exc:
            log.debug("blotter: deployment name lookup failed: %s", exc)

    rows = build_live_blotter(trades, broker_positions, deployments_by_id, broker_ok=broker_ok)
    return {"rows": rows, "count": len(rows), "broker_ok": broker_ok,
            "broker_read_error": broker_read_error}


def _open_verification_clock():
    """(today_ist, fresh_cut, now) for judging whether an OPEN journal row is still
    being marked by the guard. The same freshness bound the governor and the
    deployments overview use (``MARK_STALE_AFTER_SECONDS``)."""
    from app.live_deploy_governor import MARK_STALE_AFTER_SECONDS
    now = datetime.now(timezone.utc)
    today_ist = (now + timedelta(hours=5, minutes=30)).date().isoformat()
    return today_ist, now - timedelta(seconds=MARK_STALE_AFTER_SECONDS), now


def _annotate_open_verification(stats: List[Dict[str, Any]], rows: List[Dict[str, Any]]) -> None:
    """Add ``open_unverified`` / ``open_carried`` / ``open_carried_oldest`` to each
    per-strategy row of /live-broker/trade-stats (in place)."""
    from app.overview_open import summarize_open_rows
    today_ist, fresh_cut, _ = _open_verification_clock()
    opens: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        if str(r.get("status") or "").upper() == "OPEN":
            opens.setdefault(str(r.get("strategy_id") or "—"), []).append(r)
    for s in stats:
        o = summarize_open_rows(opens.get(str(s.get("strategy_id") or "—"), []),
                                book="live", today_ist=today_ist, fresh_cut=fresh_cut)
        s["open_unverified"] = o["open_unverified"]
        s["open_carried"] = o["open_carried"]
        s["open_carried_oldest"] = o["open_carried_oldest"]


@api.get("/live-broker/trade-stats")
async def live_trade_stats():
    """Aggregate statistics over the journaled live_trades for analysis:
    lifetime/today/week/month realized P&L, win rate, profit factor, and a
    per-strategy/deployment breakdown. Reuses the proven paper aggregators —
    live_trades docs share the same field contract (status / realized_pnl /
    closed_at / strategy_id / deployment_id). Read-only, no broker calls."""
    from app import paper_analytics
    from app.db import get_db

    db = get_db()
    rows = await db.live_trades.find(
        {}, {"_id": 0, "status": 1, "realized_pnl": 1, "unrealized_pnl": 1,
             "closed_at": 1, "updated_at": 1, "created_at": 1,
             "strategy_id": 1, "deployment_id": 1, "exit_reason": 1,
             "risk_amount": 1, "total_charges": 1, "marked_at": 1},
    ).to_list(length=100000)
    closed = [r for r in rows if str(r.get("status") or "").upper() == "CLOSED"]
    stats = paper_analytics.per_strategy_stats(rows)
    # An OPEN row's status is the journal's word, not the broker's. Say how many of each
    # strategy's OPEN rows nobody is vouching for (no fresh guard mark) and how many are
    # carried from an earlier day, so "Open 1" is never read as "a live position".
    _annotate_open_verification(stats, rows)
    dep_ids = sorted({str(s.get("deployment_id")) for s in stats if s.get("deployment_id")})
    if dep_ids:
        deps = await db.strategy_deployments.find(
            {"id": {"$in": dep_ids}}, {"_id": 0, "id": 1, "name": 1},
        ).to_list(length=len(dep_ids))
        names = {str(d["id"]): str(d.get("name") or "") for d in deps}
        for s in stats:
            s["deployment_name"] = names.get(str(s.get("deployment_id") or ""), "")
    return paper_analytics.json_safe_floats({
        "period_pnl": paper_analytics.period_pnl(closed),
        "per_strategy": stats,
        "trade_count": len(rows),
        "closed_count": len(closed),
    })


@api.get("/live-broker/execution-receipts")
async def live_execution_receipts(limit: int = Query(50, ge=1, le=100),
                                  skip: int = Query(0, ge=0)):
    """Existing intent/fill/journal evidence only. No broker call or mutation."""
    from app.db import get_db
    from app.live.execution_receipts import receipt_page

    try:
        guards = _get_live_registry().snapshot()
    except Exception:
        guards = None  # unavailable is not an empty/healthy registry
    result = await receipt_page(get_db(), limit=limit, skip=skip, guards=guards)
    result["read_at"] = datetime.now(timezone.utc).isoformat()
    return result


@api.get("/live-broker/trade-history")
async def live_trade_history(limit: int = Query(100, ge=1, le=500),
                             skip: int = Query(0, ge=0),
                             status: Optional[str] = Query(None, description="OPEN or CLOSED")):
    """Paginated journaled live-trade history (raw live_trades docs, newest
    first — the same records the Flattrade close-loop finalizes). Unlike the
    blotter this returns the FULL close fields (closed_at, exit_price,
    exit_reason, realized_pnl) for analysis. Read-only, no broker calls.
    exit_price/realized_pnl may be None on CLOSED docs (never fabricated)."""
    from app.db import get_db

    db = get_db()
    q: Dict[str, Any] = {}
    s = str(status or "").strip().upper()
    if s in ("OPEN", "CLOSED"):
        q["status"] = s
    total = await db.live_trades.count_documents(q)
    rows = await (
        db.live_trades.find(q, {"_id": 0})
        .sort("created_at", -1).skip(skip).to_list(length=limit)
    )
    dep_ids = sorted({str(r.get("deployment_id") or "") for r in rows if r.get("deployment_id")})
    names: Dict[str, str] = {}
    if dep_ids:
        deps = await db.strategy_deployments.find(
            {"id": {"$in": dep_ids}}, {"_id": 0, "id": 1, "name": 1},
        ).to_list(length=len(dep_ids))
        names = {str(d["id"]): str(d.get("name") or "") for d in deps}
    # An OPEN row is the JOURNAL's word, not the broker's. Say whether the app's own
    # guard is still marking it (open_state verified / unverified, mark_age_s) and
    # whether it was entered on an earlier day, so a stranded row never reads as a
    # live position. CLOSED rows get nothing added.
    from app.overview_open import annotate_live_open_row
    today_ist, fresh_cut, now = _open_verification_clock()
    for r in rows:
        r["deployment_name"] = names.get(str(r.get("deployment_id") or ""), "")
        r.update(annotate_live_open_row(r, today_ist=today_ist, fresh_cut=fresh_cut, now=now))
    return {"items": rows, "count": len(rows), "total": total,
            "skip": skip, "limit": limit}


@api.get("/live-broker/symbol/resolve")
async def live_broker_symbol_resolve(
    underlying: str = Query(..., description="e.g. NIFTY, BANKNIFTY, SENSEX"),
    strike: float = Query(..., description="Strike price, e.g. 25000"),
    side: str = Query(..., description="CE or PE"),
    expiry: str = Query(..., description="ISO date YYYY-MM-DD"),
    lot_size: Optional[int] = Query(None, description="Expected lot size; auto-filled from spec if omitted"),
):
    """Preview Noren symbol resolution for a given option contract."""
    from app.live.flattrade_symbol import UNDERLYING_SPEC

    if lot_size is None:
        spec = UNDERLYING_SPEC.get(underlying.strip().upper())
        if spec is None:
            raise HTTPException(
                400,
                f"Unknown underlying {underlying!r}. Supported: {sorted(UNDERLYING_SPEC)}",
            )
        lot_size = spec[2]

    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc

    contract = {
        "underlying": underlying,
        "strike": strike,
        "side": side,
        "expiry_date": expiry,
        "lot_size": lot_size,
    }

    try:
        underlying_upper = underlying.strip().upper()
        from app.live.flattrade_symbol import UNDERLYING_SPEC as _SPEC
        if underlying_upper not in _SPEC:
            raise HTTPException(400, f"Unknown underlying {underlying!r}")
        exch = _SPEC[underlying_upper][0]
        strike_val = float(strike)
        query = (
            f"{underlying_upper} {int(strike_val)}"
            if strike_val == int(strike_val)
            else f"{underlying_upper} {strike_val}"
        )
        scrip_rows = await client.search_scrip(exch, query)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"SearchScrip error: {str(exc)[:300]}") from exc

    def _sync_search(exch: str, q: str):
        return scrip_rows

    try:
        result = resolve(contract, search_fn=_sync_search)
        return result
    except SymbolResolutionError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        log.exception("symbol resolve unexpected error")
        raise HTTPException(400, f"Symbol resolution error: {str(exc)[:300]}") from exc


# ---------------------------------------------------------------------------
# Dry-run route (L1.3) — NEVER transmits
# ---------------------------------------------------------------------------

class _DryRunBody(BaseModel):
    contract: Dict[str, Any]
    side: str
    order_kind: str
    lots: int
    ref_ltp: float
    band_pct: float
    fat_finger_cap: int
    levels: Dict[str, Any] = {}
    buffer_pct: Optional[float] = None


@api.post("/live-broker/order/dry-run")
async def live_order_dry_run(body: _DryRunBody):
    """Build an OrderIntent and run all safety checks WITHOUT placing any order."""
    from app.live.idempotency import new_client_order_id
    from app.live.order_builder import build_intent
    from app.live.flattrade_symbol import UNDERLYING_SPEC
    from app.live.margin import margin_verdict

    cid = new_client_order_id()

    underlying = str(body.contract.get("underlying") or "").strip().upper()
    strike = body.contract.get("strike")

    pre_fetched_rows: List[Dict[str, Any]] = []
    fetch_error: Optional[str] = None

    try:
        client = await _get_client()
        spec = UNDERLYING_SPEC.get(underlying)
        if spec is not None and strike is not None:
            exch = spec[0]
            strike_val = float(strike)
            query = (
                f"{underlying} {int(strike_val)}"
                if strike_val == int(strike_val)
                else f"{underlying} {strike_val}"
            )
            pre_fetched_rows = await client.search_scrip(exch, query)
    except HTTPException:
        fetch_error = "Flattrade not connected; symbol resolution will fail"
    except Exception as exc:
        fetch_error = f"SearchScrip error: {str(exc)[:200]}"

    def _sync_search(exch: str, q: str) -> List[Dict[str, Any]]:
        return pre_fetched_rows

    intent, verdicts, resolved_lot = build_intent(
        body.contract,
        side=body.side,
        order_kind=body.order_kind,
        lots=body.lots,
        ref_ltp=body.ref_ltp,
        band_pct=body.band_pct,
        fat_finger_cap=body.fat_finger_cap,
        levels=body.levels,
        client_order_id=cid,
        buffer_pct=body.buffer_pct,
        search_fn=_sync_search,
    )

    if fetch_error and verdicts and verdicts[0]["check"] == "symbol" and not verdicts[0]["ok"]:
        verdicts[0]["detail"] = f"{fetch_error}; {verdicts[0]['detail']}"

    would_send: Optional[Dict[str, Any]] = None
    if intent is not None:
        uid = ""
        actid = ""
        try:
            doc = await _get_token_doc()
            uid = doc.get("uid", "")
            actid = doc.get("actid", uid)
        except HTTPException:
            pass
        would_send = intent.to_jdata(uid=uid, actid=actid)

    return {
        "would_send": would_send,
        "verdicts": verdicts,
        "client_order_id": cid,
        "lot_size": resolved_lot,  # authoritative broker lot size (None if resolution failed)
    }


# ---------------------------------------------------------------------------
# Live order page routes (P1.7) — exchange-aware preview + approval-gated place
#
# These expose the choke-point (order_builder.validate_and_build) and the
# per-trade approval queue (approval_store) to the UI. The ACTUAL real-order
# placement still flows through the SINGLE executor chokepoint (live_order_place
# → executor.place_live_test_order); the one-shot approval token is an added gate
# in FRONT of it, not a second entry path.
# ---------------------------------------------------------------------------

class _OrderTicketBody(BaseModel):
    underlying: str
    strike: float
    option_type: str = "CE"          # CE / PE
    side: str = "B"                  # B / S (Noren trantype)
    expiry_date: str                 # ISO YYYY-MM-DD
    lots: int = 1
    order_type: str = "LIMIT"        # LIMIT / MARKET / SL-LMT
    product: str = "MIS"             # MIS / NRML
    ref_ltp: Optional[float] = None
    band_pct: float = 5.0
    fat_finger_cap: int = 1
    levels: Dict[str, Any] = {}
    buffer_pct: Optional[float] = None


async def _validate_order_ticket(body: "_OrderTicketBody") -> Dict[str, Any]:
    """Pre-fetch scrip rows then run validate_and_build (the choke-point).

    Mirrors the dry-run route's async→sync search adapter. Returns the built
    children (OrderIntent objects or None), the verdicts, the JSON-safe jdata
    preview, and the minted client_order_id.
    """
    from app.live.order_builder import validate_and_build
    from app.live.flattrade_symbol import UNDERLYING_SPEC
    from app.live.idempotency import new_client_order_id

    cid = new_client_order_id()
    underlying = str(body.underlying or "").strip().upper()
    strike = body.strike

    pre_fetched_rows: List[Dict[str, Any]] = []
    fetch_error: Optional[str] = None
    client = None
    try:
        client = await _get_client()
        spec = UNDERLYING_SPEC.get(underlying)
        if spec is not None and strike is not None:
            exch = spec[0]
            sv = float(strike)
            query = f"{underlying} {int(sv)}" if sv == int(sv) else f"{underlying} {sv}"
            pre_fetched_rows = await client.search_scrip(exch, query)
    except HTTPException:
        fetch_error = "Flattrade not connected; symbol resolution will fail"
    except Exception as exc:
        fetch_error = f"SearchScrip error: {str(exc)[:200]}"

    def _sync_search(exch_: str, q: str) -> List[Dict[str, Any]]:
        return pre_fetched_rows

    ticket = {
        "underlying": underlying,
        "strike": strike,
        "option_type": body.option_type,
        "side": body.side,
        "expiry_date": body.expiry_date,
        "lots": body.lots,
        "order_type": body.order_type,
        "product": body.product,
        "ref_ltp": body.ref_ltp,
        "band_pct": body.band_pct,
        "fat_finger_cap": body.fat_finger_cap,
        "levels": body.levels,
        "client_order_id": cid,
        "buffer_pct": body.buffer_pct,
        "search_fn": _sync_search,
    }
    children, verdicts = validate_and_build(ticket)

    if fetch_error and children is None:
        for v in verdicts:
            if v.get("check") == "symbol" and not v.get("ok"):
                v["detail"] = f"{fetch_error}; {v['detail']}"

    # ------------------------------------------------------------------
    # Margin pre-check — runs after validate_and_build so we have the
    # resolved lot_size (total qty / lots).  Skipped if validation already
    # failed (children is None) or if ref_ltp is absent (MARKET orders).
    # Uses the same client that was built for search_scrip above.
    # ------------------------------------------------------------------
    if children is not None and body.ref_ltp is not None and client is not None:
        from app.live.margin import margin_verdict as _margin_verdict
        try:
            total_qty = sum(c.qty for c in children)
            resolved_lot_size = total_qty // (body.lots or 1)
            limits_data = await client.limits()
            mv = _margin_verdict(limits_data, ref_ltp=body.ref_ltp, lot_size=resolved_lot_size)
            verdicts.append(mv)
            if not mv["ok"]:
                children = None
        except Exception as exc:
            verdicts.append({"check": "margin", "ok": False, "detail": f"margin pre-check error: {exc}"})
            children = None

    uid = actid = ""
    try:
        doc = await _get_token_doc()
        uid = doc.get("uid", "")
        actid = doc.get("actid", uid)
    except HTTPException:
        pass
    would_send = [c.to_jdata(uid=uid, actid=actid) for c in (children or [])]

    return {"children": children, "verdicts": verdicts, "would_send": would_send, "cid": cid}


@api.get("/live-broker/order-rules/{underlying}")
async def live_order_rules(underlying: str):
    """Exchange rules for the UI (products/order-types/freeze/tick/lot/expiry)."""
    from app.live.flattrade_symbol import rules_for

    rules = rules_for(underlying)
    if rules is None:
        raise HTTPException(404, f"Unknown underlying {underlying!r}")
    return rules


@api.post("/live-broker/order/preview")
async def live_order_preview(body: _OrderTicketBody):
    """Run the choke-point as a DRY-RUN — exchange/tick/freeze/order-type checks
    with NO placement. Returns the would-send child jdata + full verdicts."""
    from app.live.manual_ticket import manual_ticket_verdict
    res = await _validate_order_ticket(body)
    placement = manual_ticket_verdict(body.dict())
    return {
        "ok": res["children"] is not None,
        "children": res["would_send"],
        "verdicts": res["verdicts"],
        "client_order_id": res["cid"],
        "placement_supported": placement["ok"],
        "placement_reason": placement["detail"],
    }


@api.post("/live-broker/order/approvals")
async def live_order_create_approval(body: _OrderTicketBody):
    """Validate the ticket and, if it passes, QUEUE it for explicit approval.

    Returns the one-shot token (surfaced once) so the operator can redeem it via
    the approve route. A ticket that fails validation is NOT queued."""
    from app.live.manual_ticket import manual_ticket_verdict
    placement = manual_ticket_verdict(body.dict())
    if not placement["ok"]:
        return {"ok": False, "verdicts": [placement]}
    res = await _validate_order_ticket(body)
    if res["children"] is None:
        return {"ok": False, "verdicts": res["verdicts"]}

    summary = {
        "underlying": str(body.underlying).upper(),
        "strike": body.strike,
        "option_type": body.option_type,
        "side": body.side,
        "order_type": body.order_type,
        "product": body.product,
        "lots": body.lots,
        "ref_ltp": body.ref_ltp,
        "child_count": len(res["would_send"]),
        "would_send": res["would_send"],
    }
    payload = {"ticket": body.dict(), "would_send": res["would_send"]}
    rec = _approval_store().create(payload=payload, summary=summary, now_iso=_utcnow_iso())
    return {
        "ok": True,
        "approval_id": rec["approval_id"],
        "token": rec["token"],
        "summary": rec["summary"],
        "verdicts": res["verdicts"],
    }


@api.get("/live-broker/order/approvals")
async def live_order_list_approvals():
    """List currently-pending approvals (JSON-safe; never exposes the token)."""
    pending = _approval_store().list_pending(_utcnow_iso())
    return {
        "pending": [
            {
                "approval_id": p["approval_id"],
                "status": p["status"],
                "summary": p["summary"],
                "created_at": p["created_at"],
            }
            for p in pending
        ]
    }


class _ApproveBody(BaseModel):
    token: str


@api.post("/live-broker/order/approvals/{approval_id}/approve")
async def live_order_approve(approval_id: str, body: _ApproveBody):
    """Redeem the one-shot token and place the approved entry.

    The token gate sits in FRONT of the existing single executor chokepoint
    (live_order_place → executor.place_live_test_order): a bad/expired/replayed
    token NEVER reaches the executor. On a successful place the approval is marked
    CONSUMED (terminal — it can never be re-placed). A confirmed non-placement
    (BUY-only, mode not armed, broker reject) is REVERTED to pending so it can be
    retried. A lost broker acknowledgement is terminal INDETERMINATE because the
    order may already be live; re-queueing that token risks a duplicate order."""
    store = _approval_store()
    now = _utcnow_iso()
    res = store.approve(approval_id, body.token, now)
    if not res["ok"]:
        # bad_token / expired / not pending / not_found → record unchanged
        # (bad_token leaves it pending; expired/not-pending are already terminal).
        # The executor is NOT called and nothing is stranded.
        return {"placed": False, "approval_id": approval_id, "reason": res["reason"]}

    # Token is now redeemed (status=approved). Confirmed non-placement paths revert
    # to pending; an unknown broker outcome is terminal and must never be retried.
    def _not_placed(reason: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        store.revert_to_pending(approval_id, now)
        out = {"placed": False, "approval_id": approval_id, "reason": reason, "retryable": True}
        if extra:
            out.update(extra)
        return out

    approved_payload = res.get("payload") or {}
    ticket = approved_payload.get("ticket") or {}
    # Recheck legacy pending tickets too: approval must not silently turn a
    # different size/product/type/buffer into the supervised executor's defaults.
    from app.live.manual_ticket import manual_ticket_verdict, same_approved_entry
    placement = manual_ticket_verdict(ticket)
    if not placement["ok"]:
        return {**_not_placed(placement["detail"]), "retryable": False}
    approved_children = approved_payload.get("would_send")
    if (not isinstance(approved_children, list) or len(approved_children) != 1
            or not same_approved_entry(approved_children[0], approved_children[0])):
        return {**_not_placed("Approved order snapshot missing; preview and approve again."), "retryable": False}

    receipt_capture.approval_decided(approval_id, approved_children[0])

    contract = {
        "underlying": ticket.get("underlying"),
        "strike": ticket.get("strike"),
        "side": ticket.get("option_type"),   # CE/PE leg for resolution
        "expiry_date": ticket.get("expiry_date"),
    }
    place_body = _PlaceBody(
        contract=contract,
        side="B",
        ref_ltp=float(ticket.get("ref_ltp") or 0.0),
        band_pct=float(ticket.get("band_pct") if ticket.get("band_pct") is not None else 5.0),
        levels=ticket.get("levels") or {},
    )
    try:
        result = await _place_manual_order(place_body, approved_entry=approved_children[0])
    except HTTPException as exc:
        return _not_placed(f"placement blocked: {exc.detail}")

    if isinstance(result, dict) and (result.get("cid") or result.get("norenordno")):
        receipt_capture.approval_decided(approval_id, approved_children[0], result)

    if isinstance(result, dict) and result.get("placed"):
        store.mark_consumed(approval_id, now)
        return {"approval_id": approval_id, **result}
    if isinstance(result, dict) and result.get("indeterminate"):
        reason = str(result.get("reason") or "placement_indeterminate")
        store.mark_indeterminate(approval_id, now, reason=reason)
        return {"approval_id": approval_id, **result, "retryable": False}
    # Executor returned without placing (halt / margin / broker reject) → revert so
    # the operator can retry; preserve the executor's reason/verdicts for the UI.
    extra = result if isinstance(result, dict) else {"result": result}
    reason = (extra.get("reason") if isinstance(result, dict) else None) or "not placed"
    return _not_placed(reason, extra={k: v for k, v in extra.items() if k != "placed"})


@api.post("/live-broker/order/approvals/{approval_id}/reject")
async def live_order_reject(approval_id: str):
    """Operator declines a pending approval (it can never be placed afterwards)."""
    res = _approval_store().reject(approval_id, _utcnow_iso())
    return {"ok": res["ok"], "approval_id": approval_id, "reason": res.get("reason")}


# ---------------------------------------------------------------------------
# Overall / broker-level controls (Phase 2) — config persistence for the
# basket-level SL / target / trailing / re-entry engine (overall_controls.py).
# scope = "overall" (per-deployment defaults) | "broker_level" (across all live,
# re-armed daily). The evaluation runs in the exit engine; these routes are CRUD.
# ---------------------------------------------------------------------------

def _norm_scope(scope: Optional[str]) -> str:
    s = str(scope or "overall").strip().lower()
    return s if s in _OVERALL_SCOPES else "overall"


@api.get("/live-broker/overall-settings")
async def get_overall_settings(scope: str = Query("overall")):
    """Return the overall-controls config for a scope (merged with defaults)."""
    try:
        return await _overall_store(_norm_scope(scope)).get_config()
    except Exception as exc:
        log.warning("get_overall_settings failed: %s", exc)
        from app.live.overall_settings_store import DEFAULT_OVERALL_CONFIG
        return dict(DEFAULT_OVERALL_CONFIG)


class _OverallSettingsBody(BaseModel):
    config: Dict[str, Any]


@api.put("/live-broker/overall-settings")
async def put_overall_settings(body: _OverallSettingsBody, scope: str = Query("overall")):
    """Persist a validated overall-controls config. Fail-closed: a config that
    the store rejects (bad mode / unknown key / reentry.max>5) returns 400."""
    try:
        return await _overall_store(_norm_scope(scope)).put_config(body.config or {})
    except ValueError as exc:
        raise HTTPException(400, f"invalid overall-controls config: {exc}") from exc
    except Exception as exc:
        log.exception("put_overall_settings failed")
        raise HTTPException(400, f"could not save overall settings: {str(exc)[:200]}") from exc


# ---------------------------------------------------------------------------
# GTT / OCO disaster-backstop (Phase 3). NRML-only PC-died net.
#
# Schema CONFIRMED against the Flattrade PiConnect PDF (ch.1.13–1.20, 2026-06-25)
# and wired through FlattradeClient.{gtt_book,place_gtt,place_oco,cancel_gtt,
# cancel_oco}. Two shapes:
#   kind="oco"  → bracket (SL leg + TP leg); ai_t is the DOCUMENTED "LMT_BOS_O".
#   kind="gtt"  → single leg; ai_t (direction) is REQUIRED from the caller — the
#                 PDF does not document the LTP_A/LTP_B direction suffix, so the
#                 UI must choose it explicitly and confirm by reading one back.
# place is gated behind an explicit transmit=true (preview otherwise); cancel +
# read are always live (they can only remove a resting order / read the book).
# ---------------------------------------------------------------------------

@api.get("/live-broker/gtt")
async def list_gtt():
    """List the broker GTT/OCO book (GetPendingGTTOrder). Best-effort: returns an
    empty list + a human note if not connected."""
    gtts: List[Dict[str, Any]] = []
    note = None
    try:
        client = await _get_client()
        raw = await client.gtt_book()
        gtts = raw if isinstance(raw, list) else []
    except HTTPException:
        note = "not connected"
    except Exception as exc:
        note = f"gtt read error: {str(exc)[:160]}"
    return {"gtt": gtts, "note": note}


class _GttBody(BaseModel):
    kind: str = "oco"                       # "oco" (SL+TP bracket) | "gtt" (single)
    exch: str
    tsym: str
    qty: int
    prd: str = "M"                          # NRML only
    remarks: Optional[str] = None
    transmit: bool = False                  # preview unless explicitly transmitted
    # --- OCO bracket fields ---
    sl_trigger: Optional[float] = None
    sl_limit: Optional[float] = None
    tp_trigger: Optional[float] = None
    tp_limit: Optional[float] = None
    # --- single-GTT fields ---
    trantype: str = "S"
    ai_t: Optional[str] = None              # REQUIRED for kind="gtt" (direction)
    d_trigger: Optional[float] = None
    prc_limit: Optional[float] = None


def _build_gtt_or_oco(body: "_GttBody") -> tuple[str, Optional[Dict[str, Any]]]:
    """Return (kind, intent) from a _GttBody, building via the right gtt.py builder.
    intent is None when the builder rejects (NRML/tick/qty/ai_t validation)."""
    kind = (body.kind or "oco").strip().lower()
    if kind == "oco":
        # ⚠ 2026-09-03 READBACK: the oivariable x/y -> leg pairing this builder uses
        # is SWAPPED (leg1/`x` is the ABOVE slot), so a transmitted kind="oco" fires
        # its STOP leg at placement instead of resting, and the exchange rejects it
        # ("BEYOND LPP LIMIT"). The AUTOMATIC arm path is gated off by
        # LIVE_BROKER_OCO_ENABLED for exactly this reason. This manual route is left
        # ungated deliberately — an operator hitting the API explicitly is a different
        # decision from an automatic arm — but it carries the identical defect.
        # Confirm the pairing per docs/live-readback-checklist.md §E1 before
        # transmitting one for real.
        return kind, _gtt_mod.build_oco_intent(
            exch=body.exch, tsym=body.tsym, qty=body.qty, prd=body.prd,
            sl_trigger=body.sl_trigger, sl_limit=body.sl_limit,
            tp_trigger=body.tp_trigger, tp_limit=body.tp_limit,
            trantype=body.trantype, remarks=body.remarks,
        )
    if kind == "gtt":
        if not (isinstance(body.ai_t, str) and body.ai_t.strip()):
            return kind, None
        return kind, _gtt_mod.build_gtt_intent(
            exch=body.exch, tsym=body.tsym, qty=body.qty, trantype=body.trantype,
            ai_t=body.ai_t, d_trigger=body.d_trigger, prc_limit=body.prc_limit,
            prd=body.prd, remarks=body.remarks,
        )
    return kind, None


@api.post("/live-broker/gtt")
async def place_gtt(body: _GttBody):
    """Build (and, when transmit=true, transmit) a GTT/OCO backstop.

    NRML-only, tick-rounded, fail-closed. With transmit=false (default) it
    returns the built intent for preview WITHOUT any broker call. With
    transmit=true it sends it via the confirmed PiConnect endpoint and returns
    the broker's alert id."""
    kind, intent = _build_gtt_or_oco(body)
    if kind not in ("oco", "gtt"):
        raise HTTPException(400, f"unknown GTT kind {kind!r} (use 'oco' or 'gtt')")
    if intent is None:
        detail = ("invalid GTT (NRML/prd=M only, tick-valid prices, qty>0"
                  + (", ai_t required for single GTT" if kind == "gtt" else "") + ")")
        raise HTTPException(400, detail)

    if not body.transmit:
        return {
            "placed": False,
            "preview": True,
            "kind": kind,
            "intent": intent,
            "note": "preview only — set transmit=true to send this to the broker",
        }

    # Real transmit (explicit). NRML resting backstop blocks no margin.
    try:
        client = await _get_client()
    except HTTPException:
        raise
    res = await (client.place_oco(intent) if kind == "oco" else client.place_gtt(intent))
    # indeterminate: the broker answered non-200 and the GTT book could not show
    # whether it was created — "not placed" would be a guess. Check the book.
    return {"placed": bool(res.get("ok")), "indeterminate": bool(res.get("indeterminate")),
            "kind": kind, "intent": intent, "result": res}


@api.delete("/live-broker/gtt/{al_id}")
async def cancel_gtt(al_id: str, kind: str = "gtt"):
    """Cancel a GTT/OCO by alert id (live — only removes a resting order).
    kind query param routes to CancelGTTOrder ('gtt') or CancelOCOOrder ('oco')."""
    try:
        _gtt_mod.cancel_gtt_jdata(al_id)   # validate id fail-closed before any call
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    client = await _get_client()
    res = await (client.cancel_oco(al_id) if kind.strip().lower() == "oco"
                 else client.cancel_gtt(al_id))
    return {"canceled": bool(res.get("ok")), "kind": kind, "result": res}


# ---------------------------------------------------------------------------
# Software exit-guard status — what the LivePositionGuard is watching + whether
# it's armed (offline-first: dry-run logs intended squares until LIVE_GUARD_ARMED=1).
# ---------------------------------------------------------------------------

@api.get("/live-broker/guard-status")
async def guard_status():
    """Report the software exit guard's state + each guarded position's entry,
    stop/target levels, peak, and fill status. `armed` is always True now (the
    LIVE_GUARD_ARMED gate is gone); the field is retained for payload compat."""
    reg = _get_live_registry()
    armed = _live_guard_armed()   # always True: the guard is no longer env-gated
    guarded = []
    for e in reg.snapshot():
        st = e.get("state") or {}
        guarded.append({
            "tsym": e.get("tsym"),
            "qty": e.get("qty"),
            "entry_price": e.get("entry_price"),
            "stop_level": st.get("stop_level"),
            "target_level": st.get("target_level"),
            "peak": st.get("peak"),
            "seen_filled": e.get("seen_filled"),
            # source == "rehydrated" ⇒ re-attached after a restart with a DEEP-DEFAULT
            # catastrophe stop (the original per-position levels were lost); the UI
            # can flag "levels reset to default — re-set your stop/target".
            "source": e.get("source"),
        })
    rehydrated = sum(1 for g in guarded if g.get("source") == "rehydrated")
    # What the guard is ACTUALLY doing — `armed` above is a constant and says
    # nothing about whether the guard can read a price. An expired token leaves it
    # cycling "blind": running, but stopping every cycle at an unreadable book.
    try:
        from app.live.live_position_guard import guard_health
        from app.runtime import live_position_guard as _guard
        health = guard_health(_guard.status(), now_utc=datetime.now(timezone.utc))
    except Exception as exc:  # never fail the status route over its own health
        health = {"state": "unknown", "label": "UNKNOWN",
                  "reason": f"guard status unreadable: {str(exc)[:120]}"}
    return {
        "armed": armed,
        "mode": "ARMED — transmits real squares" if armed else "dry-run — logs intended squares, no transmit",
        "count": len(reg),
        "rehydrated_count": rehydrated,
        "guarded": guarded,
        "health": health,
    }


@api.get("/live-broker/preopen-readiness")
async def live_preopen_readiness():
    """The latest 08:45 IST pre-open readiness verdict, read-only.

    The check (runtime._run_preopen_readiness) detects e.g. "Flattrade token expired
    while live deployments are armed" but only persisted it and logged it — no
    surface showed it. This returns the latest stored verdict wrapped with
    ``is_today`` / ``days_ago`` so a previous day's verdict is never mistaken for
    today's. ``verdict`` is None when the check has never run (a PC that is rarely up
    at 08:45) — that is "no verdict", not "all clear". Reads Mongo only; no broker
    call, and it never raises: an unreadable store is reported as ``error``.
    """
    from app.db import get_db
    from app.preopen_readiness import describe_stored_verdict

    ist_now = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    today = ist_now.date().isoformat()
    try:
        doc = await get_db().preopen_readiness.find_one(
            {}, {"_id": 0}, sort=[("session_date", -1), ("evaluated_at", -1)])
    except Exception as exc:  # noqa: BLE001 - a status read must not 500
        log.debug("preopen readiness: store unreadable: %s", exc)
        return {**describe_stored_verdict(None, today), "error": "verdict store unreadable"}
    return {**describe_stored_verdict(doc, today), "error": None}


@api.get("/live-broker/recovery-status")
async def live_recovery_status_route():
    """Did overnight-position recovery run for the CURRENT Flattrade token? Lets the
    UI show a red strip while a live position exists but recovery hasn't succeeded
    (boot-before-OAuth). ``succeeded`` flips true once resume_pending + guard
    rehydrate + reboot reconcile + auto-square re-arm complete for the live token."""
    from app import runtime as _rt
    return _rt.live_recovery_status()


# ---------------------------------------------------------------------------
# Portfolio Greeks (net Δ / net Θ) — read-only observability
#
# Contract metadata is static per tsym — resolve once via SearchScrip, then reuse.
# ---------------------------------------------------------------------------

_greeks_contract_cache: dict = {}

#: Returned ONLY when the broker book was read and is genuinely flat — the one case
#: in which zero is a fact rather than a guess.
_GREEKS_EMPTY = {
    "net_delta_rupees_per_point": 0.0, "net_theta_rupees_per_day": 0.0,
    "n_computed": 0, "n_skipped": 0, "positions": [],
}


def _greeks_unknown(book: Dict[str, Any], error: Optional[str] = None,
                    n_skipped: int = 0) -> Dict[str, Any]:
    """No figure could be produced. Net Δ/Θ are ``None`` — NEVER 0.0, which would
    render as a calm "₹0" beside a position the card simply could not price."""
    return {
        "net_delta_rupees_per_point": None, "net_theta_rupees_per_day": None,
        "n_computed": 0, "n_skipped": n_skipped, "positions": [],
        "book": book, "error": error,
    }


async def _greeks_broker_book() -> Dict[str, Any]:
    """Read the broker's raw position book from the SHARED marks cache — zero extra
    broker calls (one PositionBook per 15s serves every stream, tab and this route).

    Returns ``{"rows": list | None, "stale": bool, "error": str | None}``; ``rows``
    is None whenever the book could not be read. Never raises.
    """
    try:
        snap = await _marks_service().book()
        return {"rows": snap.get("rows"), "stale": bool(snap.get("stale")),
                "error": snap.get("error")}
    except HTTPException as exc:          # no stored token: "Flattrade not connected"
        return {"rows": None, "stale": False, "error": str(exc.detail)[:240]}
    except StaleSnapshotError as exc:
        return {"rows": None, "stale": True, "error": str(exc)[:240]}
    except BrokerReadError as exc:
        return {"rows": None, "stale": False,
                "error": TOKEN_EXPIRED_HINT if exc.is_session_expired else str(exc.emsg)[:240]}
    except Exception as exc:              # noqa: BLE001 - a status read must not raise
        log.debug("greeks: broker book unreadable: %s", exc)
        return {"rows": None, "stale": False, "error": "broker unreachable"}


async def _resolve_greeks_client():
    """Resolve a broker client for the (read-only) Greeks route, fail-soft.

    `_get_client` is async in production (raises HTTPException when not connected)
    but tests monkeypatch it with a sync lambda returning a MockNoren or None. We
    support both: call it, await the result if it is awaitable, and treat any
    error / None as "not connected" (the caller returns zeros — never a 500).
    """
    import inspect
    try:
        client = _get_client()
        if inspect.isawaitable(client):
            client = await client
        return client
    except Exception:
        return None


@api.get("/live-broker/greeks")
async def live_broker_greeks():
    """Portfolio net-Δ (₹/index point) + net-Θ (₹/day) across live positions.

    Fail-soft, and honest about what it cannot know. The figures are computed over the
    positions the BROKER holds (its position book, read through the shared marks cache
    — no extra broker call), not over the software guard's registry: an empty
    registry means the guard watches nothing, not that the account is flat. The
    response carries ``book`` = ``{state: flat|open|unknown, open_count, unguarded,
    error}``. Zeros are returned ONLY for a book that was read and is flat; anything
    that could not be read or priced has ``None`` figures. General API (40/s); never
    on the guard hot path. IV solved from the GetQuotes premium (no market IV exists).
    """
    from app.session_spec import IST

    snap = await _greeks_broker_book()
    try:
        registry = _get_live_registry().snapshot()
    except Exception:
        registry = []
    book = classify_broker_book(
        snap["rows"], [e.get("tsym") for e in registry],
        error=snap["error"], stale=snap["stale"],
    )
    if book["state"] == _BOOK_FLAT:
        return {**_GREEKS_EMPTY, "book": book, "error": None}

    # Open at the broker -> price THOSE rows (guarded or not). Unreadable book ->
    # all we can still see is the guard's registry; the figures are then partial and
    # the response says so via book.state == "unknown".
    positions = _book_open_rows(snap["rows"]) if book["state"] == _BOOK_OPEN else registry
    client = await _resolve_greeks_client()
    if client is None:
        return _greeks_unknown(book, "Flattrade not connected — positions cannot be priced")
    if not positions:
        return _greeks_unknown(book)

    async def _resolve(tsym: str, exch: str):
        if tsym in _greeks_contract_cache:
            return _greeks_contract_cache[tsym]
        m = re.match(r"[A-Za-z]+", tsym)
        underlying = m.group(0) if m else tsym
        # Full tsym first (most specific), then the underlying prefix (broad,
        # matches the proven SearchScrip query idiom) — exact-tsym-filtered in both,
        # so we never accept the wrong contract; this only widens query coverage.
        queries = [tsym] if tsym == underlying else [tsym, underlying]
        for q in queries:
            try:
                rows = await client.search_scrip(exch, q)
            except Exception:
                rows = []
            for r in rows or []:
                if str(r.get("tsym")) == str(tsym):
                    try:
                        strike = _strike_from_dname(str(r.get("dname", "")))
                        expiry_iso = _parse_exd(str(r.get("exd", "")))
                    except SymbolResolutionError:
                        return None
                    token = str(r.get("token") or "")
                    if not token:
                        return None
                    out = (strike, expiry_iso, str(r.get("optt", "")).upper() == "CE", token)
                    _greeks_contract_cache[tsym] = out
                    return out
        log.info("greeks: could not resolve contract for tsym=%s exch=%s (skipped)", tsym, exch)
        return None

    try:
        as_of = datetime.now(IST)
        out = await compute_portfolio_greeks(
            positions,
            get_quote_fn=client.get_quotes,
            resolve_contract_fn=_resolve,
            today=as_of.date(), as_of_ms=int(as_of.timestamp() * 1000),
        )
    except Exception:
        log.exception("greeks: compute failed")
        return _greeks_unknown(book, "greeks computation failed", n_skipped=len(positions))
    out["book"] = book
    out["error"] = None
    if out.get("n_computed", 0) == 0:
        # Positions exist but none could be priced: a sum over nothing is "we do
        # not know", not "zero exposure".
        out["net_delta_rupees_per_point"] = None
        out["net_theta_rupees_per_day"] = None
    return out


# ---------------------------------------------------------------------------
# Safety config routes (L2.2)
# ---------------------------------------------------------------------------

@api.get("/live-broker/safety-config")
async def get_safety_config():
    """Return the current live-trading safety guardrails config."""
    store = _config_store()
    return await store.get_config()


class _SafetyConfigBody(BaseModel):
    daily_loss_limit: Optional[float] = None
    profit_lock_target: Optional[float] = None
    max_open_positions: Optional[int] = None
    # Account-level per-order lot ceiling (default 20 in SafetyConfigStore). The
    # store validates it (positive int, bool rejected); put_config flows it through.
    max_lots_per_order: Optional[int] = None


@api.put("/live-broker/safety-config")
async def put_safety_config(body: _SafetyConfigBody):
    """Update live-trading safety guardrails (numeric thresholds only)."""
    store = _config_store()
    updates: Dict[str, Any] = {
        k: v
        for k, v in body.dict().items()
        if v is not None
    }
    if not updates:
        return await store.get_config()
    try:
        return await store.put_config(updates)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@api.post("/live-broker/safety-config/reset-latch")
async def reset_safety_latch():
    """Explicitly clear BOTH stops: the broker-stop-loss latch AND the engine halt.

    ``can_trade()`` reads two independent gates and the kill switch sets both, so
    an operator reset that cleared only the latch left the desk stopped by the
    other one — with a message telling them to reset the latch they had just
    reset (2026-09-02 incident). They are one operator concept behind one button.

    Order is deliberate: persisted state FIRST, then the in-memory flag. If the
    second step fails the desk stays stopped by the in-memory halt, which is the
    safe direction; the reverse order could leave a cleared process flag over a
    still-persisted halt, and the operator would see a reset that "worked" once
    and then re-blocked on the next restart.
    """
    store = _config_store()
    config = await store.reset()
    engine_resumed = False
    try:
        eng = _l3_engine()
        if eng is not None and hasattr(eng, "resume"):
            await eng.resume()
            engine_resumed = True
    except Exception as exc:
        # Report it — never swallow. The desk is still stopped in this case.
        log.error("reset-latch: engine resume FAILED (desk stays halted): %s", exc)
    return {**config, "engine_resumed": engine_resumed}


# ---------------------------------------------------------------------------
# Unified arm-state — the single "will a signal place a REAL order right now?"
# verdict, collapsing mode / per-deployment arm / the two env gates / connectivity.
# ---------------------------------------------------------------------------

@api.get("/live-broker/arm-state")
async def get_arm_state():
    """Return the one execution-state verdict the UI renders unambiguously.

    Read-only; never raises (every input is best-effort with a safe fallback)."""
    import os
    from app.live.arm_state import compute_arm_state
    from app.live.mode import is_deployment_live_allowed

    # ONE clock read for the whole verdict, so the deployment scan and the session
    # clock returned beside it can never disagree about which side of a boundary
    # "now" is on.
    now = datetime.now(timezone.utc)
    # mode singleton
    try:
        mode_doc = await _mode_store().get()
    except Exception:
        mode_doc = None
    # Broker connectivity. A STORED token is not a USABLE one: Flattrade's daily
    # token expires, after which every call 401s. This used to read "connected"
    # whenever a token doc existed, so on an expired token the strip said
    # "LIVE — entries transmit real orders" / "auto-squares: TRANSMIT" while nothing
    # could reach the broker (seen 2026-09-26: the operator read Flattrade as
    # connected while every broker call was 401ing). Connected now means what the
    # entry path itself requires (build_live_deploy_context): a token that exists
    # AND has not expired.
    connected = False
    session_expired = False
    try:
        await _get_token_doc()
        from app.live.flattrade_token import DEFAULT_USER_ID, get_status
        st = await get_status(DEFAULT_USER_ID)
        session_expired = bool(st.get("expired"))
        connected = bool(st.get("connected")) and not session_expired
    except Exception:
        connected = False
    # offline-first env gates
    def _env(name: str) -> bool:
        return os.environ.get(name, "0").strip().lower() in ("1", "true", "yes", "on")
    autoplace_armed = _env("LIVE_AUTOPLACE_ARMED")
    # LIVE deployments currently inside the entry window. Selector is mode=="live"
    # (the arm field is gone); the predicate then applies connectivity + the 15:00
    # IST entry cutoff, so a live deployment after the cutoff correctly stops
    # counting toward "would transmit an entry right now".
    armed_n = 0
    try:
        from app.db import get_db
        # status=="ACTIVE" as well as mode=="live": a PAUSED live deployment (e.g.
        # daily-loss breaker fired) must NOT count toward "would transmit an entry
        # now" or the banner would read LIVE while the deployment is actually halted.
        # (The v0.56.0 invariant demotes mode on pause, so this is also defensive.)
        #
        # A deployment under the reversible HOLD (risk.live.paused) stays live AND
        # ACTIVE, so this selector still returns it — is_deployment_live_allowed
        # below is what drops it from the count. That is the intended split: it is
        # still a live deployment (still guarding its open book), it just would not
        # transmit an entry right now, which is exactly what this number means.
        cur = get_db().strategy_deployments.find(
            {"mode": "live", "status": "ACTIVE"}, {"_id": 0, "id": 1, "mode": 1, "risk": 1})
        # Off session nothing can transmit (the evaluator does not run), but the
        # gate itself has no calendar — without this a holiday or 08:00 read as
        # "LIVE — entries transmit real orders" whenever a token was stored.
        _phase = _session_clock(now).get("phase")
        for dep in await cur.to_list(length=500):
            ok, _reason = is_deployment_live_allowed(dep, now, connected=connected)
            if ok and _phase not in ("closed_day", "pre_open"):
                armed_n += 1
    except Exception as exc:
        log.debug("arm-state: deployment scan failed: %s", exc)
    out = compute_arm_state(
        mode_doc=mode_doc, connected=connected,
        autoplace_armed=autoplace_armed,
        armed_deployment_count=armed_n,
        session_expired=session_expired,
    )
    out["session"] = _session_clock(now)
    return out


def _session_clock(now_utc: datetime) -> Dict[str, Any]:
    """The trading clock (live/session_clock.describe_session) with the guard's
    OWN EOD time. Never raises: an unreadable guard leaves the EOD fields null
    rather than substituting a literal; a failure yields {"error": ...}."""
    try:
        from app.runtime import live_position_guard as _guard
        eod = getattr(_guard, "eod_square_ist", None)
    except Exception:
        eod = None
    try:
        from app.live.session_clock import describe_session
        return describe_session(now_utc, eod_square_ist=eod)
    except Exception as exc:
        log.warning("session clock failed: %s", exc)
        return {"error": f"session_clock_failed:{type(exc).__name__}"}


@api.get("/live-broker/session-clock")
async def live_session_clock():
    """The trading clock on its own, for pages that do not poll arm-state:
    phase, the entry cutoff, the EOD square, the next event — each as an absolute
    epoch-ms so a browser counts down against the SERVER's instants."""
    return _session_clock(datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# L3: Mode routes
# ---------------------------------------------------------------------------

class _ModePutBody(BaseModel):
    mode: _Literal["PAPER", "LIVE_OFFLINE", "LIVE_TEST"]
    confirm: StrictBool = False


@api.get("/live-broker/mode")
async def get_mode():
    """Return the current mode doc (mode, single_shot_consumed, since, ...)."""
    ms = _mode_store()
    return await ms.get()


@api.put("/live-broker/mode")
async def put_mode(body: _ModePutBody):
    """Transition the trading mode.

    Guards:
    - LIVE_ARMED → 400 (L4 feature, not available in L3)
    - LIVE_TEST without confirm=True → 400
    - LIVE_TEST without a connected broker token → 400
    - LIVE_TEST with engine.can_trade() == False → 400
    """
    ms = _mode_store()

    # Determine connected status (True if a token is stored)
    connected = False
    try:
        await _get_token_doc()
        connected = True
    except HTTPException:
        connected = False

    # Determine can_trade (True if engine permits and not halted).
    # _l3_engine() always returns an engine (real or fail-closed _ClosedEngine);
    # it never returns None, so no permissive fallback is needed.
    can_trade = False
    try:
        engine = _l3_engine()
        ok, _ = await engine.can_trade()
        can_trade = ok
    except Exception:
        can_trade = False

    try:
        result = await ms.set_mode(
            body.mode,
            confirm=body.confirm,
            connected=connected,
            can_trade=can_trade,
        )
        return result
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# ---------------------------------------------------------------------------
# L3: Order place route — THE ONLY ENTRY CHOKEPOINT
#
# ENTRY place_order reachable ONLY through executor.place_live_test_order.
# All other place_order / cancel_order calls in this file are EXIT-ONLY.
# ---------------------------------------------------------------------------

class _PlaceBody(BaseModel):
    contract: Dict[str, Any]
    side: _Literal["B"] = "B"
    ref_ltp: float
    band_pct: float = 5.0
    levels: Dict[str, Any] = {}


@api.post("/live-broker/order/place")
async def live_order_place(body: _PlaceBody):
    return await _place_manual_order(body)


async def _place_manual_order(body: _PlaceBody, *, approved_entry: Optional[Dict[str, Any]] = None):
    """Place one real option order through ALL safety gates.

    This is the ONLY route that can cause an ENTRY order to be placed.
    The executor is the single entry chokepoint — no other code path in
    this router reaches client.place_order for a buy entry.

    Requires LIVE_TEST mode with an unconsumed single-shot.
    Returns {placed, protected, norenordno, cid, verdicts} on success.
    """
    from app.live.flattrade_symbol import UNDERLYING_SPEC

    # Validate the underlying is in our allow-list (the executor no longer needs lot_size;
    # it comes from the resolved broker scrip ls via build_intent).
    underlying = str(body.contract.get("underlying") or "").strip().upper()
    spec = UNDERLYING_SPEC.get(underlying)
    if spec is None:
        raise HTTPException(400, f"Unknown underlying {underlying!r}. Supported: {sorted(UNDERLYING_SPEC)}")

    # Get the broker client for order operations
    try:
        client = await _get_client()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not build Flattrade client: {exc}") from exc

    # Get uid/actid for to_jdata calls
    try:
        token_doc = await _get_token_doc()
        uid = token_doc.get("uid", "")
        actid = token_doc.get("actid", uid)
    except HTTPException:
        uid = ""
        actid = ""

    # Build async→sync search_fn adapter (same pattern as /symbol/resolve)
    exch = spec[0]
    strike = body.contract.get("strike")
    pre_fetched_rows: List[Dict[str, Any]] = []
    if strike is not None:
        try:
            strike_val = float(strike)
            query = (
                f"{underlying} {int(strike_val)}"
                if strike_val == int(strike_val)
                else f"{underlying} {strike_val}"
            )
            pre_fetched_rows = await client.search_scrip(exch, query)
        except Exception as exc:
            raise HTTPException(400, f"SearchScrip error: {str(exc)[:300]}") from exc

    def _sync_search(exch_: str, q: str) -> List[Dict[str, Any]]:
        return pre_fetched_rows

    ms = _mode_store()
    is_ = _intent_store()
    engine = _l3_engine()
    ss = _session_store()

    # Build the arm callable (guard registration + session record; no timer)
    arm = _make_arm(
        ref_ltp=body.ref_ltp,
        session_store=ss,
        levels=body.levels,  # software-guard stop/target/trailing (falls back to a deep default)
    )

    # _l3_engine() always returns a real engine or _ClosedEngine (fail-closed).
    # The old _PermissiveEngine fallback (can_trade always True) has been removed —
    # it would bypass the halt/latch gate in production.

    result = await _executor_mod.place_live_test_order(
        body.contract,
        side=body.side,
        ref_ltp=body.ref_ltp,
        band_pct=body.band_pct,
        levels=body.levels,
        client=client,
        mode_store=ms,
        intent_store=is_,
        engine=engine,
        search_fn=_sync_search,
        arm=arm,
        fat_finger_cap=1,
        buffer_pct=0.5,
        uid=uid,
        actid=actid,
        # Never open a REAL manual position the guard/EOD can't auto-close: a
        # LIVE_TEST entry transmits real, but its automated exits transmit only when
        # LIVE_GUARD_ARMED=1 (the removed 10-min timer used to square ungated).
        guard_armed=_live_guard_armed(),
        approved_entry=approved_entry,
    )
    return result


# ---------------------------------------------------------------------------
# L3: Square route — manual exit (EXIT-ONLY)
#
# CHOKEPOINT: calls auto_square.square_position (exit-only, sell-to-close).
# No entry order is placed here.
# ---------------------------------------------------------------------------

@api.post("/live-broker/order/square")
async def live_order_square():
    """Manually square the open test position (exit-only, no new entries).

    Fetches the current position from the broker, calls square_position, and
    reverts the mode to LIVE_OFFLINE.
    """
    try:
        client = await _get_client()
    except HTTPException:
        raise

    try:
        token_doc = await _get_token_doc()
        uid = token_doc.get("uid", "")
        actid = token_doc.get("actid", uid)
    except HTTPException:
        uid = ""
        actid = ""

    ss = _session_store()
    sess = await ss.get()

    # Fetch broker positions to build the position dict. A read FAILURE (e.g.
    # expired token) must surface as an error — NEVER be mistaken for a flat
    # account and mark the session 'squared' (the false-squared bug). The raise
    # here is above the squared-write, so a read error can never false-square.
    try:
        positions = await client.position_book()
    except BrokerReadError as exc:
        msg = TOKEN_EXPIRED_HINT if exc.is_session_expired else str(exc.emsg)
        raise HTTPException(400, f"Could not fetch positions ({msg}) — position NOT squared") from exc
    except Exception as exc:
        raise HTTPException(400, f"Could not fetch positions: {exc}") from exc

    # Select THIS session's position by its pinned tsym (audit L13), not the first
    # open row — a co-existing deployed position must not be flattened by a manual
    # live-test square.
    entry_norenordno = sess.get("entry_norenordno")
    position = _select_session_position(positions, sess)
    if position is not None:
        position["working_norenordno"] = entry_norenordno

    if position is None:
        # No open position — still revert mode
        await _revert_mode()
        await ss.update_status("squared")
        return {"squared": True, "via": "cancel", "note": "no open position found"}

    # EXIT-ONLY: square_position calls place_order with a sell/buy-to-close exit
    result = await square_position(
        client,
        position,
        reason="manual",
        band_pct=5.0,
        uid=uid,
        actid=actid,
    )

    # Only mark 'squared' + revert mode on a CONFIRMED square. On failure keep the
    # session armed and return the failed result so the UI can surface it and the
    # operator can retry (the software guard / 15:00 EOD square remain the
    # automated backstops) — never record an open position as squared.
    if isinstance(result, dict) and result.get("squared"):
        await ss.update_status("squared")
        await _revert_mode()
    else:
        log.error("manual square NOT confirmed (result=%s) — session stays armed", result)
    return result


async def _revert_mode() -> None:
    """Revert to LIVE_OFFLINE (best-effort; logs but never raises)."""
    try:
        ms = _mode_store()
        await ms.revert_to_offline()
    except Exception as exc:
        log.warning("_revert_mode: failed: %s", exc)


# ---------------------------------------------------------------------------
# L3: Test-session route
# ---------------------------------------------------------------------------

_ACTIVE_SESSION_STATUSES = frozenset({"armed", "filled", "open"})

# Broker order statuses that mean the entry was never (or will never be) a real position.
_BROKER_REJECT_STATUSES = frozenset({"REJECTED", "CANCELED"})
# Broker order statuses that confirm a real / working fill — leave session active.
_BROKER_ACTIVE_STATUSES = frozenset({"COMPLETE", "OPEN", "TRIGGER_PENDING", "PARTIAL"})


@api.get("/live-broker/test-session")
async def live_test_session():
    """Return the current test-session state (heartbeat, status, entry order).

    The 10-minute auto-square timer was removed, so there is no ``deadline`` or
    ``remaining_secs`` countdown (see docs/DEVELOPER_GUIDE.md, section
    "auto_square.py's manual 10-minute timer is gone"). The armed position is
    protected by the software guard's premium stop + the 15:00 IST EOD square.

    Auto-detects a rejected/canceled entry order:
    If the session is active (armed/filled/open) AND the broker order book reports the
    entry order as REJECTED or CANCELED, the session is automatically transitioned to
    'rejected' and the mode is reverted to LIVE_OFFLINE.
    """
    ss = _session_store()
    now = _utcnow_iso()

    # Bump heartbeat
    try:
        await ss.bump_heartbeat(now_iso=now)
    except Exception:
        pass

    sess = await ss.get()
    status = sess.get("status", "none")
    entry_norenordno = sess.get("entry_norenordno")

    # --- Auto-detect a rejected/canceled entry order ---
    # Only bother checking when the session appears active and has an entry order.
    # MUST use the async _get_client() (the real broker client) — NOT _order_client(),
    # which returns None in production (only tests patch it), so the detection was
    # silently dead live: a broker-rejected entry kept the session 'armed'.
    # _get_client() raises HTTPException when not connected.
    if status in _ACTIVE_SESSION_STATUSES and entry_norenordno:
        client = None
        try:
            client = await _get_client()
        except HTTPException:
            client = None
        except Exception as exc:
            log.debug("test_session: could not build client: %s", exc)
            client = None
        if client is not None:
            try:
                orders = await client.order_book()
                for order in orders:
                    nordno = order.get("norenordno") or order.get("norenordno") or ""
                    if nordno == entry_norenordno:
                        broker_status = str(order.get("status") or "").upper()
                        if broker_status in _BROKER_REJECT_STATUSES:
                            # Entry was rejected/canceled — auto-resolve the session
                            rejreason = order.get("rejreason") or f"broker_status:{broker_status}"
                            try:
                                await ss.update_status("rejected", reject_reason=rejreason)
                            except Exception as exc:
                                log.warning("test_session: could not update_status to rejected: %s", exc)
                            try:
                                ms = _mode_store()
                                await ms.revert_to_offline(now_iso=now)
                            except Exception as exc:
                                log.warning("test_session: could not revert mode: %s", exc)
                            # Reload session after update
                            sess = await ss.get()
                            status = sess.get("status", "rejected")
                        elif broker_status == "COMPLETE":
                            # Entry FILLED. The software guard registers the fill keyed
                            # by this entry norenordno and drops it ONLY on a confirmed-
                            # flat finalize (guard stop / EOD / manual square). So if the
                            # registry no longer holds it, the position was squared →
                            # resolve the session to 'squared' so the "Live Position
                            # Active" card clears (the guard/EOD auto-close path does not
                            # touch the session store). Mode is already LIVE_OFFLINE
                            # (consume_single_shot reverted it at entry).
                            if _get_live_registry().get(entry_norenordno) is None:
                                try:
                                    await ss.update_status("squared")
                                except Exception as exc:
                                    log.warning("test_session: could not update_status to squared: %s", exc)
                                sess = await ss.get()
                                status = sess.get("status", "squared")
                        break
            except Exception as exc:
                # Not connected or order_book failed — leave session unchanged, never 500
                log.debug("test_session: could not read order_book: %s", exc)

    # Re-read status after potential auto-update
    status = sess.get("status", "none")

    return {
        "position": sess.get("entry_norenordno"),
        "heartbeat": now,
        "sl_norenordno": sess.get("sl_norenordno"),
        "status": status,
        "reject_reason": sess.get("reject_reason"),
    }


# ---------------------------------------------------------------------------
# L3: Kill-switch route — EXECUTING (L3 wires real client; exits test position)
#
# CHOKEPOINT: calls panic_squareoff (exit-only: cancel + flatten).
# No entry order is placed here.
# ---------------------------------------------------------------------------

# Seconds between the verified-flatten passes (patched to ~0 in route tests).
_KILL_POLL_SECONDS: float = 2.0


def _kill_summary_message(panic: Dict[str, Any], connected: bool) -> str:
    """One honest sentence for the UI headline — the per-leg report carries
    the detail; a partial flatten must never read as success."""
    if not connected:
        return "Broker not connected — squareoff PLAN only, nothing transmitted."
    legs = panic.get("legs")
    if legs is None:
        return "Kill switch executed."
    filled = int(panic.get("filled") or 0)
    pending = int(panic.get("pending") or 0)
    rejected = len(panic.get("flatten_failures") or [])
    unpriced = len(panic.get("unpriced") or [])
    bits = [f"{filled}/{len(legs)} legs filled"] if legs else ["no open positions"]
    if pending:
        bits.append(f"{pending} unfilled (exit left working)")
    if rejected:
        bits.append(f"{rejected} REJECTED")
    if unpriced:
        bits.append(f"{unpriced} unpriced")
    cf = len(panic.get("cancel_failures") or [])
    if cf:
        bits.append(f"{cf} cancel failure(s)")
    if panic.get("all_flat") is True:
        verdict = "ALL FLAT."
    elif panic.get("all_flat") is False:
        verdict = "POSITIONS REMAIN — check the per-leg report."
    else:
        verdict = "flat-check unavailable — verify positions manually."
    return f"Kill switch: {', '.join(bits)}. {verdict}"


# Serializes the kill route against itself — a second kill while one is running
# would re-pass a stale open-position list to a non-self-idempotent panic and risk
# a double-flatten. A concurrent kill fast-rejects (see the route).
_kill_lock = asyncio.Lock()

# After the main flatten, wait this long then re-read the books once and re-flatten
# any residual — catches an in-flight entry fill (or a post-fill OCO) that lands
# just after the panic pass. New entries are already blocked by the latch/halt.
_KILL_RESWEEP_DELAY: float = 2.0

# TTL for the kill's per-tsym exit claims. The kill holds its claims across the
# ENTIRE multi-pass verified flatten + GTT sweep + resweep — on a degraded broker
# (20s per round-trip) that can run far past the registry's single-square default.
# An EXPIRED kill claim would let the guard place a competing exit mid-kill (the
# exact double-sell the mutex prevents), so this is sized to the pathological
# ceiling. Claims are explicitly released in the kill's finally on every normal /
# raised / cancelled path; the TTL only backstops a hung task, and the in-memory
# registry dies with the process anyway.
_KILL_CLAIM_TTL_SECONDS: float = 900.0


async def _disarm_all_live_deployments(db: Any, reason: str) -> List[str]:
    """Take every LIVE deployment out of live mode AND pause it, so the auto-live
    entry path and the UI both stop. The kill flatten is broker-wide, so (unlike
    stop-all) we do NOT re-square per deployment here. Returns the ids.

    Selector is mode=="live" — the old {"risk.live.armed": True} filter would match
    nothing now and silently reduce the kill switch to two legs. Those two legs (the
    persistent SafetyConfig latch and the LiveEngine halt) DO still block entries at
    the executor chokepoint, so this is defence-in-depth rather than the sole stop —
    but it is what makes the stop visible in the deployment list and durable across
    an engine restart.
    """
    now = _utcnow_iso()
    armed = await db.strategy_deployments.find(
        {"mode": "live"}, {"_id": 0, "id": 1, "risk": 1}
    ).to_list(length=None)
    disarmed: List[str] = []
    for d in armed:
        dep_id = d.get("id")
        if not dep_id:
            continue
        risk = dict(d.get("risk") or {})
        live = dict(risk.get("live") or {})
        live["last_block_reason"] = reason
        live["disabled_at"] = now
        risk["live"] = live
        # mode→paper stops live routing; status→PAUSED stops the evaluator reaching
        # this deployment at all. A kill must not leave a deployment one manual
        # un-pause away from re-entering with real money.
        await db.strategy_deployments.update_one(
            {"id": dep_id},
            {"$set": {"mode": "paper", "status": "PAUSED",
                      "risk": risk, "updated_at": now}})
        disarmed.append(dep_id)
    return disarmed


@api.post("/live-broker/kill-switch")
async def live_kill_switch():
    """STOP-ALL: block every new entry, then flatten everything, then re-sweep.

    Order matters (all local stop-all steps run FIRST and UNCONDITIONALLY — even a
    token-expired kill must stop new entries):
      1. Trip the persistent SafetyConfig latch → the executor's Gate 6
         (engine.can_trade) blocks every new entry across restarts.
      2. Halt the LiveEngine singleton (the same object the executor consults).
      3. Disarm every armed live deployment.
    Only then flatten via panic_squareoff_verified (exit-only cancel + marketable-
    LIMIT flatten with a bounded re-price loop + per-leg verification), sweep resting
    GTT/OCO, and — after a short delay — re-read and re-flatten any residual to catch
    an in-flight fill. Serialized against itself; reverts mode; records the session.

    Returns the verified panic report + a stop_all block (latch/halt/disarm) +
    the re-sweep result + config + a one-line message.
    """
    if _kill_lock.locked():
        # Distinct shape: `already_running` (NOT connected:False, which the UI would
        # misread as "broker not connected / plan-only"). The frontend special-cases
        # already_running to show just the "in progress" notice.
        return {
            "already_running": True,
            "transmitted": False,
            "armed": True,
            "message": "Kill switch already in progress — ignoring the duplicate request.",
        }

    async with _kill_lock:
        return await _run_kill_switch()


async def _run_kill_switch() -> Dict[str, Any]:
    from app.db import get_db

    store = _config_store()

    # ── STOP-ALL (local, UNCONDITIONAL — runs FIRST, before ANY broker/DB read that
    #    could raise, so a token-expired kill OR a transient DB blip still blocks
    #    every new entry). Each step is independently try-guarded. ────────────────
    stop_all: Dict[str, Any] = {
        "latch_tripped": False, "engine_halted": False, "disarmed_deployment_ids": [],
    }
    try:
        await store.trip()                       # persistent latch → can_trade() False
        stop_all["latch_tripped"] = True
    except Exception as exc:
        log.error("kill_switch: safety-latch trip FAILED: %s", exc)
    try:
        eng = _l3_engine()
        if eng is not None:
            await eng.halt("kill_switch")        # in-process singleton halt (no DB needed)
            stop_all["engine_halted"] = True
    except Exception as exc:
        log.warning("kill_switch: engine halt failed: %s", exc)
    try:
        from app.conditional.service import block_mode as block_conditional_mode
        stop_all['conditional_orders'] = await block_conditional_mode('live')
    except Exception as exc:
        # Keep performing the account kill even if conditional storage failed.
        stop_all['conditional_error'] = str(exc)
        log.error('kill_switch: conditional live latch failed: %s', exc)
    try:
        stop_all["disarmed_deployment_ids"] = await _disarm_all_live_deployments(
            get_db(), "kill_switch")
    except Exception as exc:
        log.error("kill_switch: disarm-all FAILED: %s", exc)

    # config is a RESPONSE-ONLY field — read it AFTER the safety actions and guarded,
    # so a transient DB error can never gate the stop-all (esp. the Mongo-free halt).
    try:
        config = await store.get_config()
    except Exception as exc:
        log.warning("kill_switch: config read failed (report-only): %s", exc)
        config = {}

    open_orders: List[Dict[str, Any]] = []
    open_positions: List[Dict[str, Any]] = []
    connected = False
    transmitted = False
    panic_result: Dict[str, Any] = {}
    read_error: Optional[str] = None
    token_expired = False

    try:
        client = await _get_client()
        open_orders = await client.order_book()
        open_positions = await client.position_book()
        connected = True
    except HTTPException:
        pass
    except BrokerReadError as exc:
        # A broker READ failure (e.g. an expired daily token) is NOT a flat
        # account and NOT merely "not connected" — do NOT let it read as a benign
        # plan-only no-op. Keep connected=False (fail-safe: transmit nothing, do
        # NOT mark the session kill_switch), but surface token-expiry so the
        # operator re-auths and re-fires the kill against a live position.
        read_error = str(exc.emsg)
        token_expired = exc.is_session_expired
        log.warning("kill_switch: broker read failed (positions UNKNOWN): %s", exc)
    except Exception as exc:
        log.warning("kill_switch: broker fetch failed: %s", exc)

    # Also get uid/actid for exit intents — best-effort, don't crash on missing token
    uid = ""
    actid = ""
    if connected:
        try:
            token_doc = await _get_token_doc()
            uid = token_doc.get("uid", "")
            actid = token_doc.get("actid", uid)
        except Exception:
            pass

    resweep: Optional[Dict[str, Any]] = None
    if connected:
        # Claim every open tsym's EXIT lock so no other exit path (the software
        # guard's square/re-price, the EOD square, the manual square route — all
        # funnel through square_position / reprice_exit_leg) can start a COMPETING
        # exit while we flatten — that would double-sell into a naked short. A tsym
        # we CANNOT claim is being exited by another path RIGHT NOW; panic-
        # flattening it would place a SECOND sell, so we DEFER it (the other path
        # exits it; the all_flat re-read reports any residual so the operator
        # re-fires). Released in the finally below (TTL backstops a leak).
        kill_token = uuid.uuid4().hex
        claimed_tsyms: List[str] = []
        for _p in (open_positions or []):
            _t = str(_p.get("tsym") or "")
            if _t and await _exit_claim_registry().claim(
                    _t, kill_token, ttl_seconds=_KILL_CLAIM_TTL_SECONDS):
                claimed_tsyms.append(_t)
        claimed_set = set(claimed_tsyms)
        deferred = sorted({str(p.get("tsym") or "") for p in (open_positions or [])
                           if p.get("tsym") and str(p.get("tsym")) not in claimed_set})
        if deferred:
            log.warning("kill_switch: %d tsym(s) already being exited elsewhere — "
                        "deferring (not double-selling): %s", len(deferred), deferred)
        stop_all["deferred_tsyms"] = deferred

        try:
            # Flatten ONLY claimed tsyms (positions AND their working orders).
            # BOTH books are RE-READ after the claims (inside this try so a
            # cancelled request can never leak the claims past the finally):
            #   orders — a guard exit placed in the books-read → claim window
            #     would be missing from the initial snapshot, so the panic would
            #     not cancel it and its later fill would double-sell;
            #   positions — panic legs are SIZED from this list, and a fill in
            #     the same window (e.g. a triggered OCO leg) shrinks what the
            #     account actually holds.
            # Once the claims are held no new software exit can start for a
            # claimed tsym, so a post-claim read sees the true working set. Each
            # read gets ONE retry; on repeated failure fall back to the initial
            # snapshot LOUDLY (the panic still runs — a kill must flatten — but
            # the stale-window race is then open again, so it must not be silent).
            for _attempt in (1, 2):
                try:
                    _fresh_orders = await client.order_book()
                    if isinstance(_fresh_orders, list):
                        open_orders = _fresh_orders
                    break
                except Exception as exc:
                    if _attempt == 2:
                        log.error("kill_switch: post-claim order_book re-read failed "
                                  "TWICE (using the STALE initial snapshot — a "
                                  "just-placed exit may not be cancelled): %s", exc)
            for _attempt in (1, 2):
                try:
                    _fresh_positions = await client.position_book()
                    if isinstance(_fresh_positions, list) and _fresh_positions:
                        # Only claimed tsyms are flattened either way; a fresh read
                        # re-sizes their legs. (An empty/unknown read keeps the
                        # initial snapshot — never treat unknown as flat.)
                        open_positions = _fresh_positions
                    break
                except Exception as exc:
                    if _attempt == 2:
                        log.error("kill_switch: post-claim position_book re-read "
                                  "failed TWICE (sizing legs from the STALE initial "
                                  "snapshot): %s", exc)
            panic_positions = [p for p in (open_positions or [])
                               if str(p.get("tsym") or "") in claimed_set]
            panic_orders = [o for o in (open_orders or [])
                            if str(o.get("tsym") or "") in claimed_set]
            # EXIT-ONLY: panic_squareoff_verified calls cancel_order + place_order
            # (sell/buy exits) with a bounded re-price loop + fill verification.
            panic_result = await panic_squareoff_verified(
                client, panic_orders, panic_positions,
                uid=uid, actid=actid, poll_seconds=_KILL_POLL_SECONDS,
            )
            transmitted = True

            # Sweep resting GTT/OCO alerts. panic_squareoff cancels working
            # ORDERS + flattens positions but does NOT touch resting GTT/OCO — those
            # would survive the panic and could fire later. Best-effort: a sweep
            # failure must NEVER block the panic flatten.
            # DEFERRED tsyms are EXEMPT: the kill did not flatten them (another
            # exit path holds their claim) and their resting OCO is exactly the
            # backstop that deferral relies on if that other path then fails —
            # sweeping it would leave a possibly-open position with nothing. An
            # alert row with no readable tsym is cancelled (pre-deferral behavior).
            _deferred_set = set(deferred)
            try:
                for row in (await client.gtt_book() or []):
                    al_id = row.get("al_id") or row.get("Al_id")
                    if not al_id:
                        continue
                    _row_tsym = str(row.get("tsym") or row.get("Tsym") or "")
                    if _row_tsym and _row_tsym in _deferred_set:
                        log.info("kill_switch: keeping OCO/GTT %s for DEFERRED %s "
                                 "(its exit is owned by another path)", al_id, _row_tsym)
                        continue
                    # Pick cancel_oco vs cancel_gtt from the row's ai_t: an OCO
                    # bracket reads back as the documented "LMT_BOS_O" (see gtt.py
                    # AI_T_OCO); anything else is a single-leg GTT. If ai_t is
                    # missing/ambiguous, try cancel_oco then cancel_gtt (best-effort).
                    ai_t = str(row.get("ai_t") or "").strip().upper()
                    try:
                        if ai_t == "LMT_BOS_O":
                            await client.cancel_oco(al_id)
                        elif ai_t:
                            await client.cancel_gtt(al_id)
                        else:
                            try:
                                await client.cancel_oco(al_id)
                            except Exception:
                                await client.cancel_gtt(al_id)
                    except Exception as exc:
                        log.warning("kill_switch: gtt/oco cancel failed for %s: %s",
                                    al_id, exc)
            except Exception as exc:
                log.warning("kill_switch: gtt/oco sweep failed: %s", exc)

            # Revert mode
            await _revert_mode()

            # Update session status
            ss = _session_store()
            try:
                await ss.update_status("kill_switch")
            except Exception:
                pass

            # ── RE-SWEEP — ONLY when the panic CONFIRMED all_flat (positions verified
            #    closed, incl. any deferred tsym). Then a short wait + re-read catches
            #    an in-flight entry fill (or a post-fill OCO leg) that lands just after
            #    the pass; new entries are already blocked by the latch/halt, so a
            #    residual can only be a straggler. If panic did NOT confirm flat we do
            #    NOT blindly re-flatten — a still-working exit may fill and a second
            #    exit would double-sell; the report says POSITIONS REMAIN and the
            #    operator re-fires. ─────────────────────────────────────────────────
            if panic_result.get("all_flat") is True:
                try:
                    await asyncio.sleep(_KILL_RESWEEP_DELAY)
                    r_orders = await client.order_book()
                    r_positions = await client.position_book()
                    # A row whose netqty cannot be parsed is UNKNOWN, not flat —
                    # it must poison "clean" (never a silent maybe-open position)
                    # but is NOT fed to the panic (sizing off garbage is how a
                    # naked short happens; the operator resolves it).
                    nonflat = [p for p in r_positions
                               if (_parse_netqty(p.get("netqty")) or 0) != 0]
                    unparseable = [
                        {"tsym": p.get("tsym"), "netqty": p.get("netqty")}
                        for p in r_positions
                        if p.get("netqty") is not None
                        and _parse_netqty(p.get("netqty")) is None]
                    if nonflat or r_orders:
                        # Residual tsyms were never claimed in the first pass (they
                        # weren't open then) — claim them NOW so the resweep can't
                        # race a simultaneous guard/EOD square on the same fresh
                        # position; DEFER any we cannot claim (the guard owns it).
                        _r_deferred: List[str] = []
                        for _rt in {str(p.get("tsym") or "") for p in nonflat}:
                            if not _rt:
                                continue
                            if _rt in claimed_set or await _exit_claim_registry().claim(
                                    _rt, kill_token, ttl_seconds=_KILL_CLAIM_TTL_SECONDS):
                                if _rt not in claimed_set:
                                    claimed_tsyms.append(_rt)  # released in finally
                                    claimed_set.add(_rt)
                            else:
                                _r_deferred.append(_rt)
                        r_nonflat = [p for p in nonflat
                                     if str(p.get("tsym") or "") in claimed_set]
                        r_orders_claimed = [
                            o for o in (r_orders or [])
                            if str(o.get("tsym") or "") in claimed_set]
                        log.warning("kill_switch: re-sweep found residual after ALL "
                                    "FLAT (%d positions, %d orders, %d deferred) — "
                                    "re-flattening the claimed set",
                                    len(nonflat), len(r_orders or []), len(_r_deferred))
                        resweep = await panic_squareoff_verified(
                            client, r_orders_claimed, r_nonflat, uid=uid, actid=actid,
                            poll_seconds=_KILL_POLL_SECONDS)
                        if _r_deferred:
                            resweep["deferred_tsyms"] = sorted(_r_deferred)
                            resweep["all_flat"] = None  # deferred ⇒ cannot claim flat
                    else:
                        resweep = {"clean": not unparseable,
                                   "all_flat": True if not unparseable else None}
                    if unparseable:
                        resweep["unparseable_rows"] = unparseable
                        resweep["clean"] = False
                        log.error("kill_switch: re-sweep saw %d UNPARSEABLE netqty "
                                  "row(s) — treating as UNKNOWN, not flat: %s",
                                  len(unparseable), unparseable)
                except BrokerReadError as exc:
                    resweep = {"read_error": str(exc.emsg)}
                    log.warning("kill_switch: re-sweep read failed: %s", exc)
                except Exception as exc:
                    resweep = {"error": str(exc)[:200]}
                    log.warning("kill_switch: re-sweep failed: %s", exc)
        finally:
            # ALWAYS release the kill's exit claims, even if the flatten raised.
            for _t in claimed_tsyms:
                try:
                    await _exit_claim_registry().release(_t, kill_token)
                except Exception:
                    pass  # TTL backstops any leak
    else:
        # Not connected — return a plan only (pre-L3 degraded behaviour). The
        # stop-all (latch/halt/disarm) above STILL ran, so no new entries fire.
        panic_result = plan_squareoff(open_orders, open_positions)

    message = _kill_summary_message(panic_result, connected)
    # The headline is built from the FIRST panic — if the resweep then found (or
    # failed on) a residual, "ALL FLAT" is no longer true and must not stand (the
    # operator would walk away from a rejected re-flatten).
    if resweep is not None and not (
            resweep.get("clean") is True or resweep.get("all_flat") is True):
        detail = (resweep.get("read_error") or resweep.get("error")
                  or "residual positions/orders found after the flatten")
        message = (f"Kill switch: first pass flattened, but the re-sweep is NOT "
                   f"clean ({str(detail)[:160]}). Verify the account is flat and "
                   "re-fire the kill if needed.")
    if read_error is not None:
        hint = TOKEN_EXPIRED_HINT if token_expired else f"broker read failed: {read_error}"
        entry_state = ("New entries are BLOCKED (latch tripped)"
                       if stop_all["latch_tripped"]
                       else "WARNING: could not trip the latch — new entries may NOT be blocked")
        message = (f"Kill switch could NOT read the broker ({hint}). {entry_state}, "
                   "but positions are UNKNOWN — reconnect Flattrade and re-fire the "
                   "kill to flatten.")

    return {
        "plan": plan_squareoff(open_orders, open_positions),
        "panic": panic_result,
        "resweep": resweep,
        "stop_all": stop_all,
        "config": config,
        "transmitted": transmitted,
        "armed": True,
        "connected": connected,
        "read_error": read_error,
        "token_expired": token_expired,
        "message": message,
    }


# ---------------------------------------------------------------------------
# Option-premium resolver — read-only, no order placement
# ---------------------------------------------------------------------------
#
# These three module-level getters are the only I/O seams for this feature.
# Tests monkeypatch them to inject fakes; production uses the real singletons.
# ---------------------------------------------------------------------------

def _get_db_for_option_premium():
    """Return the motor DB handle. Tests monkeypatch this."""
    from app.db import get_db
    return get_db()


def _get_tick_map_for_option_premium() -> dict:
    """Return the live tick map {instrument_key: tick_dict}.

    Wrapped so tests can monkeypatch without touching upstox_stream globally.
    Returns an empty dict if the stream manager is unavailable.
    """
    try:
        from app.upstox_stream import upstox_stream_manager
        return upstox_stream_manager.latest_tick_map()
    except Exception:
        return {}


def _now_ts_for_option_premium() -> float:
    """Return current UTC epoch seconds. Tests monkeypatch this for determinism."""
    import time
    return time.time()


class _OptionPremiumRequest(BaseModel):
    underlying: str
    strike: float
    expiry_date: str
    side: str


@api.post("/live-broker/option-premium")
async def get_option_premium(body: _OptionPremiumRequest):
    """Return the current premium for the requested option contract.

    Resolution order:
      1. Fresh live Upstox WS tick (within MARK_TICK_MAX_AGE_SECONDS = 120s).
      2. Last options_1m candle close (no age restriction — best-effort when
         market is closed).
      3. No data available → premium None.

    Always returns 200; never 500.  Read-only — no order is placed.

    Response::

        {
            "instrument_key": str | None,
            "premium": float | None,
            "source": "live_tick" | "last_candle" | "none",
            "fresh": bool,
            "ts": float | None,
            # only when contract not found:
            "reason": "contract_not_found"
        }
    """
    db = _get_db_for_option_premium()
    tick_map = _get_tick_map_for_option_premium()
    now_ts = _now_ts_for_option_premium()

    # 1. Resolve contract → instrument_key. Filter to ACTIVE expiries (>= today) and
    #    drop the row cap. option_contracts holds ~20k rows per underlying (mostly
    #    EXPIRED); the old unfiltered `.to_list(5000)` returned a natural-order slice
    #    that contained ZERO active contracts → match_contract → contract_not_found
    #    for every real strike. Mirrors deployment_evaluator._resolve_option_contract.
    today_iso = _today_utc_iso()
    try:
        contracts = await db.option_contracts.find(
            {"underlying": body.underlying, "expiry_date": {"$gte": today_iso}}
        ).to_list(length=None)
    except Exception as exc:
        log.warning("get_option_premium: option_contracts fetch failed: %s", exc)
        contracts = []

    contract = match_contract(
        contracts,
        strike=body.strike,
        side=body.side,
        expiry_date=body.expiry_date,
    )

    if contract is None:
        return {
            "instrument_key": None,
            "premium": None,
            "source": "none",
            "fresh": False,
            "ts": None,
            "reason": "contract_not_found",
        }

    instrument_key: str = contract["instrument_key"]

    # 2. Live tick (may be None if not subscribed / stream not running)
    tick = tick_map.get(instrument_key) if tick_map else None

    # 3. Last options_1m candle close (+ its ts so the resolver can report age)
    candle_close = None
    candle_ts = None
    try:
        candle = await db.options_1m.find_one(
            {"instrument_key": instrument_key},
            sort=[("ts", -1)],
        )
        if candle:
            candle_close = candle.get("close")
            candle_ts = candle.get("ts")
    except Exception as exc:
        log.warning("get_option_premium: options_1m fetch failed for %s: %s", instrument_key, exc)

    # 4. Resolve
    result = resolve_premium(
        instrument_key=instrument_key,
        tick=tick,
        candle_close=candle_close,
        now_ts=now_ts,
        candle_ts=candle_ts,
    )
    result["instrument_key"] = instrument_key
    return result


# ---------------------------------------------------------------------------
# ATM-strike suggester — read-only, no order placement
# ---------------------------------------------------------------------------
#
# Same I/O getter pattern as the option-premium route above so that tests can
# monkeypatch the same three functions.
#
# Getters reuse _get_db_for_option_premium, _get_tick_map_for_option_premium,
# and _now_ts_for_option_premium defined above — no new seams needed.
#
# Spot resolution: live Upstox tick → candle_1m fallback (same as
# live_option_universe._spot_from_latest_tick / _spot_from_latest_candle).
# ---------------------------------------------------------------------------

def _get_db_for_atm_suggest():
    """Return the motor DB handle. Tests monkeypatch this."""
    from app.db import get_db
    return get_db()


def _get_tick_map_for_atm_suggest() -> dict:
    """Return the live tick map {instrument_key: tick_dict}.

    Wrapped so tests can monkeypatch without touching upstox_stream globally.
    Returns an empty dict if the stream manager is unavailable.
    """
    try:
        from app.upstox_stream import upstox_stream_manager
        return upstox_stream_manager.latest_tick_map()
    except Exception:
        return {}


def _now_ts_for_atm_suggest() -> float:
    """Return current UTC epoch seconds. Tests monkeypatch this for determinism."""
    import time
    return time.time()


def _today_utc_iso() -> str:
    """Return today's date as ISO string (UTC). Tests monkeypatch this."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).date().isoformat()


def _to_float_or_none(value: Any) -> Optional[float]:
    """Convert value to float; return None on any failure or non-finite result."""
    import math as _math
    try:
        f = float(value)
        return f if _math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


@api.get("/live-broker/atm-suggest")
async def get_atm_suggest(
    underlying: str = Query(..., description="Index underlying, e.g. NIFTY, BANKNIFTY, SENSEX"),
    side: str = Query("CE", description="CE (call) or PE (put)"),
):
    """Return the nearest-ATM option strike, front expiry, and its premium.

    Resolution steps:
      1. Load all option_contracts for *underlying* from Mongo.
      2. Resolve SPOT: live Upstox WS tick → fallback last candles_1m close.
         If spot unavailable → return with reason="no_spot".
      3. Pick nearest expiry >= today (front weekly/monthly).
         If none found → return with reason="no_expiry".
      4. Pick the contract whose strike is nearest to spot for the given side.
         If none found → return with reason="no_atm".
      5. Fetch premium via live tick → last options_1m close (same as
         /live-broker/option-premium).

    Always returns 200; never 500.  Read-only — no order is placed.

    Response::

        {
            "underlying": str,
            "spot": float | None,
            "spot_source": "stream_tick" | "candles_1m" | None,
            "expiry": str | None,
            "atm_strike": float | None,
            "side": str,
            "instrument_key": str | None,
            "premium": float | None,
            "premium_source": "live_tick" | "last_candle" | "none",
            "fresh": bool,
            "reason": str | None,   # present only when something is missing
        }
    """
    from app.instruments import INSTRUMENT_KEYS

    db = _get_db_for_atm_suggest()
    tick_map = _get_tick_map_for_atm_suggest()
    now_ts = _now_ts_for_atm_suggest()
    today_iso = _today_utc_iso()
    side_upper = str(side).upper()

    underlying_upper = str(underlying).strip().upper()

    # 1. Load contracts — ACTIVE expiries only (>= today), no row cap. Without the
    #    expiry filter an unfiltered `.to_list(5000)` over ~20k rows returned only
    #    EXPIRED contracts → nearest_expiry found none → "no_expiry". Same root cause
    #    + fix as the option-premium route above.
    try:
        contracts = await db.option_contracts.find(
            {"underlying": underlying_upper, "expiry_date": {"$gte": today_iso}}
        ).to_list(length=None)
    except Exception as exc:
        log.warning("get_atm_suggest: option_contracts fetch failed: %s", exc)
        contracts = []

    # 2. Resolve SPOT
    # a) Live Upstox tick for the index instrument key
    spot: Optional[float] = None
    spot_source: Optional[str] = None

    index_key = INSTRUMENT_KEYS.get(underlying_upper)
    if index_key and tick_map:
        tick_data = tick_map.get(index_key)
        if tick_data:
            raw_price = tick_data.get("last_price") or tick_data.get("ltp")
            spot = _to_float_or_none(raw_price)
            if spot is not None:
                spot_source = "stream_tick"

    # b) Candle fallback
    if spot is None:
        try:
            cursor = db.candles_1m.find(
                {"instrument": underlying_upper},
                {"_id": 0, "close": 1},
            ).sort("ts", -1).limit(1)
            rows = await cursor.to_list(length=1)
            if rows:
                spot = _to_float_or_none(rows[0].get("close"))
                if spot is not None:
                    spot_source = "candles_1m"
        except Exception as exc:
            log.warning("get_atm_suggest: candles_1m fallback failed: %s", exc)

    if spot is None:
        return {
            "underlying": underlying_upper,
            "spot": None,
            "spot_source": None,
            "expiry": None,
            "atm_strike": None,
            "side": side_upper,
            "instrument_key": None,
            "premium": None,
            "premium_source": "none",
            "fresh": False,
            "reason": "no_spot",
        }

    # 3. Nearest expiry
    expiry = nearest_expiry(contracts, today_iso=today_iso)
    if expiry is None:
        return {
            "underlying": underlying_upper,
            "spot": spot,
            "spot_source": spot_source,
            "expiry": None,
            "atm_strike": None,
            "side": side_upper,
            "instrument_key": None,
            "premium": None,
            "premium_source": "none",
            "fresh": False,
            "reason": "no_expiry",
        }

    # 4. Nearest strike to spot
    atm_row = _atm_strike_pure(contracts, spot=spot, expiry_date=expiry, side=side_upper)
    if atm_row is None:
        return {
            "underlying": underlying_upper,
            "spot": spot,
            "spot_source": spot_source,
            "expiry": expiry,
            "atm_strike": None,
            "side": side_upper,
            "instrument_key": None,
            "premium": None,
            "premium_source": "none",
            "fresh": False,
            "reason": "no_atm",
        }

    instrument_key: str = str(atm_row.get("instrument_key") or "")
    atm_strike_val = _to_float_or_none(atm_row.get("strike"))

    # 5. Premium: live tick → last options_1m candle
    option_tick = tick_map.get(instrument_key) if (tick_map and instrument_key) else None
    candle_close = None
    if instrument_key:
        try:
            candle = await db.options_1m.find_one(
                {"instrument_key": instrument_key},
                sort=[("ts", -1)],
            )
            if candle:
                candle_close = candle.get("close")
        except Exception as exc:
            log.warning("get_atm_suggest: options_1m fetch failed for %s: %s", instrument_key, exc)

    prem_result = resolve_premium(
        instrument_key=instrument_key,
        tick=option_tick,
        candle_close=candle_close,
        now_ts=now_ts,
    )

    return {
        "underlying": underlying_upper,
        "spot": spot,
        "spot_source": spot_source,
        "expiry": expiry,
        "atm_strike": atm_strike_val,
        "side": side_upper,
        "instrument_key": instrument_key or None,
        "premium": prem_result["premium"],
        "premium_source": prem_result["source"],
        "fresh": prem_result["fresh"],
        "reason": None,
    }
