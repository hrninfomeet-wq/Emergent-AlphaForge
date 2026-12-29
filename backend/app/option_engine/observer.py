"""Independent minute clock. Decisions are research observations, never fills."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from . import directional_data, expiry_data, latency, local_fields, local_ws
from .capture import _until
from .config import (
    COLLECTION,
    END,
    GRACE_MS,
    IST,
    MINUTE,
    OPEN,
    REFERENCE,
    SHARED_JOURNAL,
    STUDIES,
    Session,
    chart_watch_enabled,
    enabled,
    live_view,
    local_enabled,
    preopen_study,
    shadow_enabled,
    shared_enabled,
    tick_watch_enabled,
)
from .coordinator import now_ms
from .kernel import arbitrate
from .market import MarketCut, session_book
from .policy import ARMS, WINDOWS, blocked, settings
from .preopen_study import VARIANTS, valid_variant
from .replay import snapshot
from .strategies import directional, expiry
from .terms import MissingEvidence, require

log = logging.getLogger(__name__)
VERSION = "astra-shared-v1"
STOP = max(end for _, end in WINDOWS.values())
# Begin as soon as the +10s cut and the short quote-write margin have elapsed.
# The old +20s wake is now only the fallback for an outstanding S5 receipt.
S5_DEADLINE_MS = GRACE_MS + 10_000
S5_RETRY_MS = 200


def _wake(minute):
    return GRACE_MS + 250


OBSERVATION = settings({"enabled": list(ARMS)})


def identity(s, *, local=False):
    return f"{local_fields.VERSION if local else VERSION}:{s.symbol}:{s.day}"


def due(s, now):
    minute = (now - s.at(0)) // MINUTE
    if s.regular and REFERENCE <= minute < STOP and now >= s.at(minute) + _wake(minute):
        return minute


async def _s5(db, s, minute, now):
    """Consume the already committed receipt, preserving the chart ID and clock."""
    if not enabled():
        return "S5_OBSERVER_DISABLED"
    if minute >= END:
        return "OBSERVATION_WINDOW_CLOSED"
    tail = await db[COLLECTION].find_one(
        {"_id": s.key}, {"steps": {"$slice": -1}, "state.last": 1, "state.done": 1}
    )
    if not tail or not tail["steps"]:
        return "AWAITING_S5"
    step = tail["steps"][-1]
    packet = step["packet"]
    if packet["minute"] != minute or packet["decision_ms"] > now:
        return "S5_COMPLETE" if tail["state"]["done"] and packet["minute"] < minute else "NO_S5_RECEIPT"
    reason = step["events"][-1]["reason"] if step["events"] else "WATCHING"
    result = dict(
        reason=reason,
        decision_ms=packet["decision_ms"],
        signals=[],
        expiry=packet.get("universe", {}).get("expiry"),
    )
    if any(e["kind"] == "signal" for e in step["events"]):
        # Replay only on a signal (at most once per side) to validate its lineage.
        doc = await db[COLLECTION].find_one({"_id": s.key})
        view = await asyncio.to_thread(snapshot, s, doc, now, enabled=True, replay=True)
        require(view["verified"] and view["through_ms"] == packet["decision_ms"], "S5_REPLAY_DIVERGED")
        result["expiry"] = view["expiry"]
        for e in view["events"]:
            if e["kind"] == "signal" and e["decision_ms"] == view["through_ms"]:
                result["signals"].append(
                    dict(
                        signal_id=e["id"],
                        side=e["side"],
                        reason=e["reason"],
                        contract_key=e["evidence"]["contract_key"],
                    )
                )
    return result


async def _read(family, cut, states, names):
    try:
        return await asyncio.wait_for(family.frames(cut, states), 4)
    except Exception as exc:
        log.warning("ASTRA %s cut unavailable (%s)", names, type(exc).__name__)
        return dict.fromkeys(names, "MARKET_READ_FAILED")


async def _source(db, s, minute, now):
    try:
        return await asyncio.wait_for(_s5(db, s, minute, now), 2)
    except Exception:
        return "S5_READ_UNAVAILABLE"


async def _context(db, s, *, labels_only=False):
    try:
        table = db.astra_directional_manifest
        query = {"_id": f"{s.symbol}:{s.day}"}
        read = table.find_one(query, {"cycle.frozen": 0}) if labels_only else table.find_one(query)
        return await asyncio.wait_for(read, 1)
    except Exception:
        log.warning("ASTRA optional basket/cycle metadata unavailable for %s", s.key)
        return None


def _names(local, variants):
    if not local:
        return ARMS
    return local_fields.NAMES + (("S6",) if "S6" in variants else ())


async def collect(db, s, minute, previous, book, now, *, local=None, source=None, clock=None, context_out=None):
    """Keep the two data families and the independent S5 writer fault-isolated."""
    if source is None:
        source = await _source(db, s, minute, now)
    context = None
    variants = {}
    study = local is not None and preopen_study()
    if study and book:
        context = await _context(db, s, labels_only=bool(minute % 5))
        if context and context.get("expiry") == book["expiry"]:
            for name, part in (("S2", "cycle"), ("S6", "basket")):
                value = (context.get(part) or {}).get("variant")
                if valid_variant(name, value, s.symbol):
                    variants[name] = value
        if variants:
            local["variants"] = variants
    names = _names(local is not None, variants)
    inputs = {"S5": source} if local is None else {}
    pinned = previous.get("expiry")
    current = book and book["expiry"]
    observed = source.get("expiry") if isinstance(source, dict) else None
    conflict = len({value for value in (pinned, current, observed) if value}) > 1
    if conflict:
        return pinned, dict.fromkeys(names, "CURRENT_EXPIRY_CONFLICT")
    front = pinned or current or observed
    active = []
    for name in names:
        if name == "S5":
            continue
        start, stop = WINDOWS[name]
        if not (start <= minute < stop or name == "S1" and minute == 570):
            inputs[name] = "WINDOW_BLOCKED"
        elif name in directional_data.NAMES and minute % 5:
            inputs[name] = "AWAITING_5M"
        elif not book:
            inputs[name] = "CURRENT_MASTER_UNAVAILABLE"
        elif name in expiry.STOP and front != s.day:
            inputs[name] = "NOT_EXPIRY_DAY"
        else:
            active.append(name)
    if not active:
        return front, inputs
    directions = [n for n in active if n in directional_data.NAMES]
    expiries = [n for n in active if n in expiry.STOP]
    if directions and not study:
        context = await _context(db, s)
    try:
        cut = MarketCut(db, s, minute, book, context)
    except (KeyError, ValueError, TypeError):
        return front, {**inputs, **dict.fromkeys(active, "UNPROVEN_MASTER")}
    states = previous.get("states", {})
    if local is not None:
        cut.local = await asyncio.wait_for(local_ws.read(cut, now, clock=clock), 2)
        sample = cut.local["expiry"] if expiries else cut.local["current"]
        local["evidence"] = sample.get("summary")
    families = [(directional_data, directions), (expiry_data, expiries)]
    groups = await asyncio.gather(*(_read(module, cut, states, names) for module, names in families if names))
    for group in groups:
        if context_out is not None and "S6" in group:
            context_out["frame"] = group["S6"]
        inputs.update({name: frame for name, frame in group.items() if name in active})
    return front, inputs


def reduce(s, old, packet, *, local=False):
    """Pure transition. An absent input can gate its own family only."""
    require(packet.get("mode") == (local_fields.MODE if local else None), "INVALID_OBSERVATION_SCOPE")
    minute, clock = packet["minute"], packet["decision_ms"]
    require(due(s, clock) == minute and old.get("last", -1) < minute, "INVALID_OBSERVATION_CLOCK")
    front = packet["expiry"]
    require(not old.get("expiry") or old["expiry"] == front, "PINNED_EXPIRY_CHANGED")
    states, statuses, signals = {}, {}, []
    variants = packet.get("variants", {})
    require(isinstance(variants, dict) and (not variants or local and all(
        valid_variant(name, value, s.symbol) for name, value in variants.items()
    )), "INVALID_STUDY_VARIANT")
    for name in _names(local, variants):
        frame = packet["inputs"][name]
        prior = old.get("states", {}).get(name, {})
        status = statuses[name] = dict(decision_ms=clock)
        if name in variants:
            status["variant"] = variants[name]
        if isinstance(frame, str):
            if frame == "AWAITING_5M" and old.get("last") == minute - 1 and name in old.get("statuses", {}):
                statuses[name] = old["statuses"][name]
                if prior:
                    states[name] = prior
            else:
                status["reason"] = frame
            continue
        try:
            if name == "S5":
                when = frame["decision_ms"]
                require(s.at(minute) + GRACE_MS <= when <= clock, "INVALID_S5_CLOCK")
                status.update(reason=frame["reason"], decision_ms=when)
                offers = frame["signals"]
            else:
                if name in VARIANTS:
                    part = frame.get("cycle" if name == "S2" else "basket") or {}
                    require(part.get("variant") == variants.get(name), "STUDY_VARIANT_MISMATCH")
                require(
                    front and "position" not in frame and frame["received_ms"] <= s.at(minute) + GRACE_MS,
                    "INVALID_FRAME_CUT",
                )
                if prior and old.get("last") != minute - 1:
                    prior = {}
                module = expiry if name in expiry.STOP else directional
                state = module.evaluate(name, s, minute, front, frame, prior, local=local)
                status["reason"] = state["reason"]
                states[name] = state
                if not state.get("candidate"):
                    continue
                if name in expiry.STOP:
                    require(
                        clock - frame["received_ms"] <= 3000
                        and clock - frame["spot_ms"] <= 5000
                        and clock - frame["vix_ms"] <= 5000,
                        "STALE_EXPIRY_EVIDENCE",
                    )
                gate = blocked(name, minute, OBSERVATION, {})
                if gate:
                    status["reason"] = gate
                    continue
                candidate = state["candidate"]
                offers = [
                    dict(
                        signal_id=f"{identity(s, local=local)}:{minute}:{name}:{candidate['side']}",
                        reason=state["reason"],
                        **candidate,
                    )
                ]
            approved = []
            for offer in offers:
                side, key = offer["side"], offer["contract_key"]
                require(
                    front
                    and side in ("CE", "PE")
                    and key.endswith("|" + front)
                    and key.startswith(s.study.segment + "|"),
                    "WRONG_CANDIDATE_SCOPE",
                )
                if name == "S5":
                    require(offer["signal_id"] == f"{s.key}:{minute}:{side}:signal", "WRONG_S5_ID")
                else:
                    require(
                        any(t["contract_key"] == key and t["side"] == side for t in frame["terms"]),
                        "WRONG_CANDIDATE_TERM",
                    )
                approved.append(dict(offer, strategy=name, decision_ms=status["decision_ms"]))
                if name in variants:
                    approved[-1]["variant"] = variants[name]
            signals.extend(approved)
            if len(approved) == 1:
                status.update(approved[0])
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError) as exc:
            states.pop(name, None)
            status["reason"] = str(exc) if isinstance(exc, MissingEvidence) else "INVALID_FRAME"
    # Keep both sides of raw research observations even when consensus abstains.
    decision = arbitrate(
        [
            dict(id=o["signal_id"], strategy=o["strategy"], side=o["side"], contract_key=o["contract_key"])
            for o in signals
        ]
    )
    receipt = dict(
        minute=minute,
        decision_ms=clock,
        expiry=front,
        strategies=statuses,
        signals=signals,
        arbitration=decision["reason"],
        gap=bool(old and old["last"] != minute - 1),
    )
    if local:
        receipt.update(mode=local_fields.MODE, evidence=packet.get("evidence"))
    if packet.get("view_version"):
        from . import live_view as view

        require(packet["view_version"] == view.VERSION, "UNSUPPORTED_LIVE_VIEW")
        receipt["view_events"] = []
        for name, status in statuses.items():
            try:
                rows = view.events_for_cut(
                    s,
                    old,
                    states,
                    packet,
                    dict(receipt, strategies={name: status}),
                    identity(s, local=local),
                    local,
                )
                receipt["view_events"].extend(rows)
            except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError):
                # One incomplete chart annotation must never lose a strategy decision.
                receipt.setdefault("view_gaps", []).append(name)
    return dict(last=minute, states=states, statuses=statuses, expiry=front), receipt


async def observe_once(db, s, book, clock=None, *, window=None):
    """Check once. None means S5 can still arrive and no lane has committed."""
    if clock is None:
        clock = now_ms
    now = clock()
    minute = due(s, now)
    if minute is None or not shared_enabled():
        return False
    source = await _source(db, s, minute, now)
    if (minute < END and enabled() and source in ("AWAITING_S5", "NO_S5_RECEIPT")
            and now < s.at(minute) + S5_DEADLINE_MS):
        return None
    if not local_enabled():
        return await _observe(db, s, book, clock, now, minute, local=False, source=source, window=window)
    outcomes = await asyncio.gather(
        *(
            _observe(db, s, book, clock, now, minute, local=local, source=source, window=window)
            for local in (False, True)
        ),
        return_exceptions=True,
    )
    if isinstance(outcomes[1], BaseException):
        log.warning("ASTRA %s local observation interrupted (%s)", s.key, type(outcomes[1]).__name__)
    if isinstance(outcomes[0], BaseException):
        raise outcomes[0]
    return outcomes[0] or outcomes[1] is True


async def _observe(db, s, book, clock, now, minute, *, local, source=None, window=None):
    from .observation_store import commit, digest

    previous = await db[SHARED_JOURNAL].find_one(
        {"_id": identity(s, local=local)}, {"state": 1, "checkpoint": 1}
    )
    state = previous["state"] if previous else {}
    require(not previous or previous["checkpoint"] == digest(state), "CHECKPOINT_DIVERGED")
    if state.get("last", -1) >= minute:
        return False
    extra = dict(mode=local_fields.MODE) if local else {}
    if live_view():
        from .live_view import VERSION as view_version

        extra["view_version"] = view_version
    context = {} if shadow_enabled() else None
    front, inputs = await collect(
        db, s, minute, state, book, now, local=extra if local else None, source=source, clock=clock,
        **({"context_out": context} if context is not None else {}),
    )
    when = clock()
    if when < now or due(s, when) != minute or not shared_enabled() or (local and not local_enabled()):
        return False
    packet = dict(minute=minute, expiry=front, decision_ms=when, inputs=inputs, **extra)
    watch = chart_watch_enabled()
    terms = {"chart_book": book} if book and extra.get("view_version") else {}
    sealed_states = {}
    if tick_watch_enabled():
        terms["state_out"] = sealed_states
    saved = await commit(db, s, state, packet, local=local, return_step=True, **terms)
    if not saved:
        return False
    # Record the actual write acknowledgement, even on a quiet minute.
    events = saved["result"].get("view_events", [])
    latency.commit(s, "local" if local else "strict", minute, when, events)
    if tick_watch_enabled():
        from .tick_watch import confirmed, sealed
        confirmed(db, s, events, book)
        await sealed(db, s, packet, saved["result"], sealed_states, local)
    if context is not None:
        try:
            from .shadow_store import record
            await asyncio.wait_for(record(db, s, saved, inputs, book, context.get("frame"), clock, local=local), 1)
        except Exception as exc:
            log.warning("ASTRA %s shadow unavailable (%s)", s.symbol, type(exc).__name__)
    if watch:
        try:
            from .chart_watch import record
            await asyncio.wait_for(record(db, s, saved, book, inputs, clock, local=local, window=window), 1)
        except Exception as exc:
            log.warning("ASTRA %s chart sample unavailable (%s)", s.symbol, type(exc).__name__)
    return True


async def _observe_ready(db, s, book, window):
    """Retry only the S5 journal read, never the market collection or a committed cut."""
    started = now_ms()
    minute = (started - s.at(0)) // MINUTE
    deadline = s.at(minute) + S5_DEADLINE_MS
    while True:
        observation = observe_once(db, s, book, window=window) if window else observe_once(db, s, book)
        # Polls finish before collection starts. The actual observation retains its full budget.
        if await asyncio.wait_for(observation, 12) is not None:
            return
        if minute >= END or started >= deadline or not enabled() or not shared_enabled():
            return
        now = now_ms()
        if now < started or due(s, now) != minute:
            return
        if now < deadline:
            await asyncio.sleep(min(S5_RETRY_MS, deadline - now) / 1000)
        started = now_ms()
        if (started <= now and now < deadline) or due(s, started) != minute:
            return


async def _watch(db, symbol, stream=None):
    from . import daily
    from .manifest import prepare

    book, retry = None, 0
    window = None
    if stream is not None and chart_watch_enabled():
        from .chart_watch import LiveBids

        window = LiveBids(stream)
    while shared_enabled():
        now = now_ms()
        s = Session(symbol, datetime.fromtimestamp(now / 1000, IST).date().isoformat())
        if book and book["session"] != s.day:
            book, retry = None, 0
        if s.regular and s.at(OPEN - 30) <= now < s.at(STOP) and not book and now >= retry:
            retry = now + 5 * MINUTE
            try:
                book = await asyncio.wait_for(session_book(db, s, now_ms), 20)
                if tick_watch_enabled():
                    from .tick_watch import master
                    master(db, s, book)
            except Exception as exc:
                reason = str(exc) if isinstance(exc, MissingEvidence) else type(exc).__name__
                log.warning("ASTRA %s master unavailable (%s)", symbol, reason)
                failed = now_ms()
                if failed < s.at(OPEN) and daily.daily_enabled():
                    # Only retry a not-yet-published list faster. Retain the
                    # five-minute cooldown for transport errors and throttling.
                    if reason == "STALE_MASTER":
                        retry = now + MINUTE
                    try:
                        await asyncio.wait_for(daily.master_failure(db, s, exc, failed), 1)
                    except Exception:
                        log.warning("ASTRA %s master diagnostic unavailable", symbol)
        if book and now < s.at(OPEN):
            try:
                result = await asyncio.wait_for(prepare(db, s, book, now_ms), 2)
                if any(v not in {"OFF", "PINNED"} for v in result.values()):
                    log.info("ASTRA %s pre-open %s", symbol, result)
            except Exception as exc:
                log.warning("ASTRA %s pre-open evidence unavailable (%s)", symbol, type(exc).__name__)
        try:
            await _observe_ready(db, s, book, window)
        except Exception as exc:
            log.warning("ASTRA %s observation interrupted (%s)", symbol, type(exc).__name__)
        now = now_ms()
        minute = (now - s.at(0)) // MINUTE
        if now >= s.at(minute) + _wake(minute):
            minute += 1
        if minute >= STOP:
            book = None
            if window and window.keys:
                window = LiveBids(stream)
        # Use only the idle interval. Never wait for the optional chart
        # window past the original observation wake time.
        sample = None
        if window and window.keys and book and REFERENCE <= minute < STOP and chart_watch_enabled():
            sample = asyncio.create_task(window.sample(s, book, minute, now_ms))
        try:
            await _until(max(now + 50, s.at(minute) + _wake(minute)), now_ms, asyncio.sleep)
        finally:
            if sample:
                sample.cancel()
                await asyncio.gather(sample, return_exceptions=True)


async def run(db, stream=None):
    import os

    from . import field_clocks, market_inputs
    from .config import daily_enabled, expiry_books, market_inputs as collect_inputs
    from .maintenance import maintain

    jobs = [maintain(db)]
    if stream is not None and live_view():
        from . import s7_observer

        jobs.append(s7_observer.run(db, stream))
    if daily_enabled():
        from . import daily

        jobs.append(daily.run(db))
    if stream is not None and local_enabled():
        jobs.extend(local_ws.run(db, stream, symbol) for symbol in STUDIES)
    if collect_inputs():
        jobs.append(market_inputs.run(db, stream))
        from . import forward_setups, future_windows, snapshot_rank
        from .config import preopen_study
        if forward_setups.enabled():
            jobs.append(forward_setups.run(db))
        if future_windows.enabled() and preopen_study():
            jobs.append(snapshot_rank.run(db))
        if tick_watch_enabled() and local_enabled():
            from . import recovery
            jobs.append(recovery.run(db, stream))
    if stream is not None and tick_watch_enabled():
        from . import flow_shadow, tick_watch
        jobs.extend((tick_watch.run(db, stream), latency.run(db), flow_shadow.run(db, stream)))
    if os.getenv(field_clocks.SOURCE) and os.getenv(field_clocks.DIRECTORY):
        jobs.append(market_inputs.run_fields(db))
    if stream is not None and expiry_books():
        from .quote_window import run_quotes
        from . import s3_books, s3_minute, s3_shadow

        jobs.extend(run_quotes(db, stream, symbol) for symbol in STUDIES)
        if s3_shadow.enabled():
            jobs.extend((s3_books.run(db, stream), s3_shadow.run(db), s3_minute.run(db)))
    await asyncio.gather(*jobs, *(_watch(db, symbol, stream) for symbol in STUDIES))
