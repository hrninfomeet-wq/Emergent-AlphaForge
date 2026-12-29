"""AlphaForge Trading Lab — FastAPI server.

All routes prefixed with /api. CORS enabled. MongoDB via Motor.

Slice C (2026-06-13): this module is now only the app factory — request
models live in app/schemas.py, shared helpers/singletons in app/runtime.py,
and the routes in app/routers/*. Route registration order is preserved.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI
from starlette.middleware.cors import CORSMiddleware

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from app.db import ensure_indexes, get_db
from app.strategies.base import get_registry
from app.option_coverage_cache import get_option_coverage_cached
from app.chain_recorder import chain_recorder_loop
from app.upstox_stream import DEFAULT_STREAM_MODE
from app.warehouse_autoupdate import daily_autoupdate_loop
from app import upstox_client
from app.encryption import fernet_startup_warning
from app.build_identity import read_manifest as read_build_manifest

from app.runtime import (
    DEFAULT_PROFILES,
    _autoupdate_compute_plan,
    _autoupdate_connection_status,
    _autoupdate_execute_plan,
    _default_stream_instrument_keys,
    _deployment_evaluator_loop,
    _live_feed_supervisor_loop,
    _preopen_readiness_loop,
    _risk_supervisor_loop,
    _topup_vix,
    _trigger_autoupdate,
    live_candle_roller,
    live_exit_monitor,
    live_position_guard,
    maybe_recover_candles,
    maybe_run_live_recovery,
    upstox_stream_manager,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
log = logging.getLogger("alphaforge")

app = FastAPI(title="AlphaForge Trading Lab API")
api = APIRouter(prefix="/api")

async def _capture_intraday_options():
    """Refresh completed opening-ATM option candles independently of chart clients."""
    from app.intraday_option_capture import IntradayOptionCapture
    from app.warehouse_autoupdate import STATE
    capture = IntradayOptionCapture()
    while True:
        try:
            if STATE.enabled:
                await capture.refresh()
        except Exception:
            log.exception("Intraday ATM candle capture failed")
        # A short poll lets the capture worker decide which minute is due after
        # slow responses or a delayed spot opening candle.
        await asyncio.sleep(15)


@app.on_event("startup")
async def startup() -> None:
    fernet_warning = fernet_startup_warning()
    if fernet_warning:
        log.warning(fernet_warning)
    await ensure_indexes()
    from app.live.receipt_capture import initialize as initialize_receipts
    await initialize_receipts(get_db().execution_receipt_events)
    registry = get_registry()
    registry.auto_discover()
    log.info(f"Discovered {len(registry.list_all())} strategy plugins")
    # Seed default profiles
    db = get_db()
    for name, settings in DEFAULT_PROFILES.items():
        await db.pretrade_profiles.update_one(
            {"name": name},
            {"$set": {"name": name, "settings": settings, "is_default": True}},
            upsert=True,
        )
    log.info("Pre-trade profiles seeded")

    # Reconcile orphaned optimization jobs. Optimization workers are in-process
    # fire-and-forget asyncio tasks, so any job left "queued"/"running"/
    # "analyzing" in the DB belongs to a previous process (e.g. a container
    # rebuild). Mark them "interrupted" — a resumable state — so the UI stops
    # polling, the Auto-Optimize button re-enables, and the user can Resume the
    # job from its last persisted trial instead of starting over.
    try:
        reconciled = await db.optimization_jobs.update_many(
            {"status": {"$in": ["queued", "running", "analyzing"]}},
            {"$set": {
                "status": "interrupted",
                "paused": False,
                "error": "Interrupted by a server restart — resume to continue.",
                "interrupted_at": datetime.now(timezone.utc).isoformat(),
            }},
        )
        if reconciled.modified_count:
            log.info("Reconciled %d interrupted optimization job(s) (resumable)", reconciled.modified_count)
    except Exception as exc:
        log.warning("Optimization job reconciliation failed: %s", exc)

    # Reconcile orphaned BACKTEST runs. `run_backtest_job` is the same
    # fire-and-forget asyncio task shape, so a container rebuild orphans any row
    # left "queued"/"running" — and unlike an optimization job there is no resume
    # mechanism, so the honest terminal state is FAILED with a reason rather than
    # "interrupted". Without this the row polled forever and rendered as a blank
    # results page with no explanation.
    try:
        stale_runs = await db.backtest_runs.update_many(
            {"status": {"$in": ["queued", "running"]}},
            {"$set": {
                "status": "failed",
                "error": "Interrupted by a server restart — re-run this backtest.",
                "finished_at": datetime.now(timezone.utc).isoformat(),
            }},
        )
        if stale_runs.modified_count:
            log.info("Reconciled %d orphaned backtest run(s) as failed", stale_runs.modified_count)
    except Exception as exc:
        log.warning("Backtest run reconciliation failed: %s", exc)

    # Reconcile stuck WAREHOUSE runs. Same fire-and-forget task shape, but the
    # consequence is worse than a stale row: the frontend's hygiene batch is
    # persisted to localStorage and polls until every tracked run leaves
    # TERMINAL_EXCLUDED = ["queued","running"]. A run orphaned by a restart never
    # does, so `isHygieneActive()` stays true and disables BOTH "Fill gaps" and
    # "Sync now" PERMANENTLY — the only escape being to clear browser storage.
    # "failed" is terminal, so marking these lets the batch finish and clear.
    try:
        stale_wh = await db.warehouse_runs.update_many(
            {"status": {"$in": ["queued", "running"]}},
            {"$set": {
                "status": "failed",
                "error": "Interrupted by a server restart — re-run this sync.",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }},
        )
        if stale_wh.modified_count:
            log.info("Reconciled %d orphaned warehouse run(s) as failed", stale_wh.modified_count)
    except Exception as exc:
        log.warning("Warehouse run reconciliation failed: %s", exc)

    # Square off paper trades stranded by a MISSED 15:00 square-off. That sweep
    # lives in the deployment-evaluator loop, which skips outside 09:15-15:30 IST
    # and latches on a per-PROCESS date — so on a machine that is rarely up during
    # market hours, missing it is the normal case. A stranded OPEN trade holds a
    # max_concurrent slot and committed capital forever, is marked against a later
    # session's ticks for a possibly-expired contract, and counts as an EOD
    # violation that fails the promotion policy.
    #
    # STALE-ONLY, deliberately: a restart at 11:00 must not flatten a position the
    # strategy legitimately opened at 09:30, which would turn a restart into an
    # unintended exit. `allow_overnight` deployments are skipped by the function
    # itself, and it is idempotent.
    try:
        _today_ist = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()
        from app.paper_squareoff import square_off_open_paper_trades
        _swept = await square_off_open_paper_trades(
            db,
            reason="boot_reconcile_missed_squareoff",
            entered_before_ist_date=_today_ist,
            honour_allow_overnight=True,  # this IS the missed EOD sweep
        )
        _closed = [s for s in _swept if not s.get("skipped")]
        if _closed:
            log.info("Boot reconcile: squared %d paper trade(s) stranded by a "
                     "missed square-off", len(_closed))
    except Exception as exc:
        log.warning("Stranded paper-trade reconciliation failed: %s", exc)

    # Retire CONFIRMED signals nothing will ever act on. A signal is acted on only
    # inside the evaluator pass for its own bar; on a machine that is rarely up in
    # market hours the 15:00 sweep that also does this is usually missed, so the
    # boot pass covers it. Bar-age guarded and claim-aware (never touches a signal a
    # sink may still route), idempotent, never raises. Operator-approved 2026-09-29.
    try:
        from app.signal_lifecycle import expire_unactioned_signals
        _expired_sigs = await expire_unactioned_signals(db)
        if _expired_sigs:
            log.info("Boot reconcile: %d unactioned CONFIRMED signal(s) -> AUDITED",
                     _expired_sigs)
    except Exception as exc:
        log.warning("Unactioned-signal sweep failed: %s", exc)

    # Warm the option-coverage cache in the background so the first Data Warehouse
    # page load is fast. The persisted cache from the previous run is still valid
    # at boot (the backend is the only writer to options_1m and refreshes the
    # cache on every write), so this only pays the slow aggregation when the
    # cache is genuinely empty (first ever boot / after a clear).
    async def _warm_option_coverage_cache() -> None:
        try:
            await get_option_coverage_cached(get_db(), underlying=None)
            log.info("Option coverage cache warmed")
        except Exception as exc:
            log.warning(f"Option coverage cache warm-up failed: {exc}")

    asyncio.create_task(_warm_option_coverage_cache(), name="option-coverage-cache-warm")
    # Best-effort: auto-start Upstox WS stream if token is connected and not expired.
    # Header tiles configured with source=upstox will then serve live ticks instead of REST.
    try:
        token_status = await upstox_client.get_connection_status()
        if token_status.get("connected") and not token_status.get("expired"):
            keys = _default_stream_instrument_keys()
            if keys:
                await upstox_stream_manager.start(
                    instrument_keys=keys,
                    mode=DEFAULT_STREAM_MODE,
                    persist=True,
                )
                log.info(f"Upstox WS stream auto-started with {len(keys)} instruments")
                # Also start the live tick -> 1m bar roller so candles_1m gets today's bars.
                # This is what makes the deployment evaluator able to fire on intraday data.
                await live_candle_roller.start()
                await live_exit_monitor.start()
                # The roller only aggregates ticks it personally witnesses, so a
                # boot after 09:15 is permanently missing the morning unless the
                # gap is fetched from the historical API. WebSockets cannot supply
                # history. Backgrounded so a slow broker cannot stall startup; the
                # live-data gate blocks new live activations until it succeeds, and
                # the feed supervisor retries.
                asyncio.create_task(
                    maybe_recover_candles(force=True, reason="startup"),
                    name="candle-recovery-startup")
        else:
            log.info("Upstox not connected at startup; skipping WS auto-start")
    except Exception as exc:
        log.warning(f"Upstox WS auto-start skipped: {exc}")

    # Live software exit guard — starts unconditionally (reads the BROKER position
    # book, not the Upstox stream). It no-ops when the guard registry is empty /
    # outside market hours. It ALWAYS transmits its squares: the old
    # LIVE_GUARD_ARMED gate (and with it the dangerous "real entries + dry-run
    # exits" split, audit L20) has been removed.
    try:
        await live_position_guard.start()
        _autoplace = os.environ.get("LIVE_AUTOPLACE_ARMED", "0").strip().lower() in ("1", "true", "yes", "on")
        log.info("Live position guard started (auto-exits always armed; "
                 "LIVE_AUTOPLACE_ARMED=%s)", _autoplace)
    except Exception as exc:
        log.warning(f"Live position guard start skipped: {exc}")

    # One-shot live recovery (non-blocking, best-effort): adopt orphaned orders
    # (resume_pending) + re-attach the software guard to open broker positions left
    # unwatched by a restart. Skips when the broker isn't connected.
    asyncio.create_task(maybe_run_live_recovery(), name="live-startup-recovery")

    # Background scheduler: evaluate ACTIVE deployments ~10s after each 1-minute bar closes.
    asyncio.create_task(_deployment_evaluator_loop(), name="deployment-evaluator")
    log.info("Deployment evaluator scheduler started")

    asyncio.create_task(_live_feed_supervisor_loop(), name="live-feed-supervisor")
    asyncio.create_task(_risk_supervisor_loop(), name="risk-supervisor")
    asyncio.create_task(_preopen_readiness_loop(), name="preopen-readiness")
    log.info("Live-feed supervisor started")

    # Option-chain history. Reads /v2/option/chain on a timer — a SEPARATE read
    # from the trading WebSocket, so it cannot perturb the feed the live path
    # depends on. This is the only unrecoverable dataset in the warehouse: an
    # option chain has no historical endpoint behind it, so a session not
    # recorded is a session that can never be studied.
    asyncio.create_task(chain_recorder_loop(), name="chain-recorder")
    from app.premium_forward import run as run_premium_forward
    app.state.premium_forward_task = asyncio.create_task(run_premium_forward(), name="premium-forward")

    # Scalper lab (docs/scalping/) — PAPER / REPLAY ONLY; app.scalping has no path to a broker.
    # Tape archive (default ON, SCALP_TAPE_ARCHIVE): copies full-depth index/option ticks out of the
    # 30-day-TTL `ticks` collection into `tick_archive` so recorded sessions stay replayable.
    # Paper runner (default OFF, SCALP_PAPER_ENABLED=1): live-tick paper trading of the specs.
    try:
        from app.scalping.paper_runner import ScalpPaperRunner
        from app.scalping.recorder import tape_archive_loop
        from app.routers import scalping as scalping_routes

        asyncio.create_task(tape_archive_loop(), name="scalp-tape-archive")
        _scalp_runner = ScalpPaperRunner(upstox_stream_manager, db_factory=get_db)
        scalping_routes.set_runner(_scalp_runner)
        _scalp_runner.start()
    except Exception as exc:  # noqa: BLE001 — a lab feature must never block startup
        log.warning("Scalper lab start skipped: %s", exc)

    # Warehouse auto-update: catch up missing data to yesterday's close.
    # Runs once at startup (best-effort, only if Upstox is connected) and then
    # daily at ~18:00 IST. Today's intraday bars come from the live roller.
    async def _startup_autoupdate() -> None:
        try:
            await _trigger_autoupdate("startup")
        except Exception as exc:
            log.warning(f"Startup warehouse auto-update skipped: {exc}")

    asyncio.create_task(_startup_autoupdate(), name="warehouse-autoupdate-startup")
    from app.option_engine.config import enabled as observe_s5, shared_enabled
    if shared_enabled():
        from app.option_engine.observer import run as run_observations
        app.state.astra_observer = asyncio.create_task(
            run_observations(db, upstox_stream_manager), name="astra-observations"
        )
    if observe_s5():
        from app.option_engine.coordinator import run as run_current_observer
        app.state.current_observer = asyncio.create_task(run_current_observer(db), name="s5-current-observer")
    from app.settlement_store import run_settlements
    app.state.settlement_task = asyncio.create_task(run_settlements(db), name="index-settlements")
    app.state.intraday_option_task = asyncio.create_task(
        _capture_intraday_options(), name="warehouse-intraday-atm")
    from app.routers.chart_option_signals import service as chart_signal_service
    app.state.chart_signal_task = asyncio.create_task(chart_signal_service().run(), name="chart-option-journal")
    from app.candle_versions import run_integrity_worker
    app.state.candle_integrity_task = asyncio.create_task(run_integrity_worker(db), name="candle-integrity")
    asyncio.create_task(
        daily_autoupdate_loop(
            connection_status_fn=_autoupdate_connection_status,
            compute_plan_fn=_autoupdate_compute_plan,
            execute_plan_fn=_autoupdate_execute_plan,
            pre_run_fn=_topup_vix,  # keep India VIX current on the daily timer too
        ),
        name="warehouse-autoupdate-daily",
    )
    log.info("Warehouse auto-update scheduler started")

    # Independent lifecycle; never arms a live order at startup. Persisted
    # actions are reconciled before dispatch, and paper remains the UI default.
    try:
        from app.conditional.service import start as start_conditional
        await start_conditional(db)
    except Exception:
        log.exception("Conditional-order service failed to start; its API remains unavailable")


@app.on_event("shutdown")
async def shutdown() -> None:
    settlements = getattr(app.state, "settlement_task", None)
    if settlements:
        settlements.cancel()
        await asyncio.gather(settlements, return_exceptions=True)
        from app.settlement_store import flush
        try:
            await flush(get_db())
        except Exception:
            log.warning("Final CTS history flush failed")
    shared = getattr(app.state, "astra_observer", None)
    if shared:
        shared.cancel()
        await asyncio.gather(shared, return_exceptions=True)
    observer = getattr(app.state, "current_observer", None)
    if observer:
        observer.cancel()
        await asyncio.gather(observer, return_exceptions=True)
    forward = getattr(app.state, "premium_forward_task", None)
    if forward:
        forward.cancel()
        await asyncio.gather(forward, return_exceptions=True)
    journal_task = getattr(app.state, "chart_signal_task", None)
    if journal_task:
        journal_task.cancel()
        await asyncio.gather(journal_task, return_exceptions=True)
    capture_task = getattr(app.state, "intraday_option_task", None)
    if capture_task:
        capture_task.cancel()
        await asyncio.gather(capture_task, return_exceptions=True)
    try:
        from app.conditional.service import stop as stop_conditional
        await stop_conditional()
    except Exception as exc:
        log.warning("conditional.stop() failed: %s", exc)
    try:
        await live_candle_roller.stop()
    except Exception as exc:
        log.warning("live_candle_roller.stop() failed: %s", exc)
    integrity = getattr(app.state, "candle_integrity_task", None)
    if integrity:
        integrity.cancel()
        await asyncio.gather(integrity, return_exceptions=True)
    try:
        await live_exit_monitor.stop()
    except Exception as exc:
        log.warning("live_exit_monitor.stop() failed: %s", exc)
    try:
        await live_position_guard.stop()
    except Exception as exc:
        log.warning("live_position_guard.stop() failed: %s", exc)
    from app.db import get_client
    get_client().close()


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@api.get("/")
async def root():
    return {"app": "AlphaForge Trading Lab", "status": "ok", "version": "1.0.0"}


@api.get("/health")
async def health():
    db = get_db()
    try:
        await db.command("ping")
        return {"db": "ok"}
    except Exception as e:
        raise HTTPException(503, str(e))


@api.get("/build-info")
async def build_info():
    """Read baked source provenance; never contacts a database or broker."""
    return read_build_manifest()


# ---------------------------------------------------------------------------
# Mount + CORS — group routers in first-appearance order of the original
# server.py. No cross-group literal-vs-param conflicts exist (verified by
# the Slice C first-match probe), so matching behavior is unchanged.
# ---------------------------------------------------------------------------

from app.routers import broker, deployments, journals, live_broker, premium_momentum_routes, research, scalping, strategies_admin, warehouse  # noqa: E402

api.include_router(research.api)
api.include_router(strategies_admin.api)
api.include_router(warehouse.api)
api.include_router(journals.api)
api.include_router(deployments.api)
api.include_router(broker.api)
api.include_router(live_broker.api)
api.include_router(premium_momentum_routes.api)
api.include_router(scalping.api)
from app.routers import conditional_orders
api.include_router(conditional_orders.api)
from app.routers import charts
api.include_router(charts.api)

from app.routers import option_engine
api.include_router(option_engine.api)
from app.routers import astra_lab
api.include_router(astra_lab.api)

app.include_router(api)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)
