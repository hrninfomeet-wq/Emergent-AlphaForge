"""Read-only chart and journal projection with derived references for confirmed observations."""

from __future__ import annotations

import asyncio
from copy import deepcopy

from . import session_strategies
from .chart_levels import price_plan
from .config import COLLECTION, MINUTE, SHARED_JOURNAL, chart_watch_enabled, local_enabled, readable, shadow_enabled, tick_watch_enabled
from .diagnostics import Diagnostics
from .kernel import arbitrate
from .local_fields import MODE
from .readiness import readiness
from .replay import snapshot
from .terms import require

VERSION = "observed-events-v1"


def _rupees(value):
    return value / 100 if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _event(s, frame, strategy, status, term, row, kind, event_id, mode, arbitration):
    key = term["contract_key"]
    details = {}
    if mode == MODE and frame.get("recovery"):
        details.update(recovered_history=True, recovery=frame["recovery"])
    if strategy in ("S3", "S4"):
        price = frame["books"].get(key) or {}
        spot = _rupees(frame["spot_paise"])
        premium = _rupees(price.get("ask_paise"))
        details.update(
            premium_basis="Best ask",
            bid=_rupees(price.get("bid_paise")),
            oi=price.get("oi"),
            vix=frame["vix_bps"] / 100,
        )
        if strategy == "S4":
            details.update(
                {
                    k: v
                    for k, v in row.get("greeks", {}).items()
                    if isinstance(v, (int, float, str)) and not isinstance(v, bool)
                }
            )
        field = (frame.get("local_oi") or {}).get(key)
    else:
        bars = frame["bars"]
        spot = _rupees(bars[s.index_key][-1]["close"])
        premium = _rupees(bars[key][-1]["close"]) if bars.get(key) else None
        details.update(premium_basis="Closed option candle")
        if term.get("delta_bps") is not None:
            details["delta"] = term["delta_bps"] / 10000
        current = (frame.get("oi") or {}).get("current", {}).get(key)
        if current:
            details["oi"] = current["value"]
            previous = frame["oi"]["prior"].get(key)
            if previous and previous.get("value"):
                details["oi_change_pct"] = round((current["value"] / previous["value"] - 1) * 100, 4)
        field = term.get("local_delta") or current
        for k in ("anchor", "above_vwap", "new_highs", "new_lows", "rank", "trigger", "opposite_boost"):
            if k in row:
                details[k] = row[k]
        if strategy == "S6":
            details["spot_target"] = _rupees((row.get("thesis") or row.get("arm") or {}).get("target"))
            if status.get("variant"):
                details["cash_members"] = frame["basket"]["keys"]
        if strategy == "S2" and status.get("variant"):
            details["ranking_received_ms"] = frame["oi"]["ranking"]["received_at_ms"]
            details["history_known_ms"] = frame["cycle"]["known_ms"]
    if mode == MODE:
        policy = (field or {}).get("timing_policy") or frame.get("timing_policy")
        if policy:
            details["timing_policy"] = policy
            if field and field.get("timestamp_source") == MODE:
                details[field["field"] + "_lag_milliseconds"] = field["seen_ms"] - field["frame_ms"]
    if mode == MODE and field and field.get("timestamp_source") == MODE:
        name = field["field"]
        details.update(
            {
                name: field["value"],
                name + "_seen_ms": field["seen_ms"],
                name + "_changed_ms": field["changed_ms"],
            }
        )
    if status.get("conviction_bps") is not None:
        details["conviction_bps"] = status["conviction_bps"]
    return dict(
        id=event_id,
        signal_id=event_id if kind == "signal" else None,
        symbol=s.symbol,
        session=s.day,
        expiry=frame["expiry"],
        mode=mode,
        **({"variant": status["variant"]} if "variant" in status else {}),
        strategy=strategy,
        side=term["side"],
        contract_key=key,
        instrument_key=term["instrument_key"],
        strike=term.get("strike") or term["strike_paise"] / 100,
        decision_ms=status["decision_ms"],
        kind=kind,
        reason=status["reason"],
        spot=spot,
        premium=premium,
        stop=_rupees(status.get("stop_paise")),
        target=None,
        regime=None,
        arbitration=arbitration,
        details={k: v for k, v in details.items() if v is not None},
    )


def events_for_cut(s, old, states, packet, result, scope, local):
    """Only real state transitions. An idle minute cannot repeat a setup or a signal."""
    events = []
    for name, status in result["strategies"].items():
        frame = packet["inputs"][name]
        if name == "S5" or not isinstance(frame, dict) or status["decision_ms"] != result["decision_ms"]:
            continue
        state = states.get(name, {})
        prior = old.get("states", {}).get(name, {})
        reason = status["reason"]
        if status.get("signal_id"):
            kind, keys = "signal", [status["contract_key"]]
        elif name in ("S3", "S4") and reason == "PAIR_PINNED":
            kind, keys = "setup", [v["contract_key"] for v in state["pair"].values()]
        elif name == "S1" and reason == "PAIR_WARMUP" and state.get("pair") != prior.get("pair"):
            kind, keys = "setup", state["pair"]
        elif name == "S6" and reason in ("ARMED", "ARM_INVALIDATED", "ARM_EXPIRED"):
            arm = state.get("arm") if reason == "ARMED" else prior.get("arm")
            if not arm:
                continue
            kind = "armed" if reason == "ARMED" else "invalidated"
            keys = [
                t["contract_key"]
                for t in frame["terms"]
                if t["side"] == arm["side"] and t["strike"] == arm["strike"]
            ]
        else:
            continue
        terms = {term["contract_key"]: term for term in frame["terms"]}
        for key in keys:
            term = terms[key]
            event_id = status.get("signal_id") or f"{scope}:{packet['minute']}:{name}:{term['side']}:{kind}"
            events.append(
                _event(
                    s,
                    frame,
                    name,
                    status,
                    term,
                    state,
                    kind,
                    event_id,
                    MODE if local else "strict",
                    result["arbitration"],
                )
            )
    return events


def _s5_events(s, doc, cutoff):
    if not doc:
        return [], None
    replay = snapshot(s, doc, cutoff, enabled=True, replay=True)
    rows = []
    for item in replay["events"]:
        if item["kind"] not in ("signal", "opening"):
            continue
        confirmed = item["kind"] == "signal"
        rows.append(
            dict(
                id=item["id"],
                signal_id=item["id"] if confirmed else None,
                kind="signal" if confirmed else "setup",
                mode="strict",
                contract_key=item["evidence"]["contract_key"],
                stop=None,
                target=None,
                regime=None,
                arbitration=None,
                details=dict(
                    base=item["base"], trigger=item["trigger"], premium_basis="Closed option candle"
                ),
                **{
                    k: item[k]
                    for k in (
                        "strategy",
                        "symbol",
                        "session",
                        "expiry",
                        "instrument_key",
                        "side",
                        "strike",
                        "spot",
                        "premium",
                        "reason",
                        "decision_ms",
                    )
                },
            )
        )
    return rows, replay["expiry"]


def master_decisions(s, events, cutoff, observed=None):
    """Adjudicate the visible-as-of index tape before chart or strategy filters.

    S5 can publish before its contemporaries. Keep both original clocks and all
    IDs. A later result may veto the display only from its own publication time.
    """
    groups = {}
    for event in events:
        if event["kind"] != "signal" or event["decision_ms"] > cutoff:
            continue
        require(event["symbol"] == s.symbol and event["session"] == s.day
                and event["id"] == event.get("signal_id"), "WRONG_LIVE_SCOPE")
        minute = (event["decision_ms"] - s.at(0)) // MINUTE
        groups.setdefault(minute, []).append(event)
    decisions = []
    required = {False, True} if local_enabled() else {False}
    for minute, rows in sorted(groups.items()):
        verdict = arbitrate([
            {field: e[field] for field in ("id", "strategy", "side", "contract_key")} for e in rows
        ])
        # Explicit per-lane vetoes also survive a missing peer projection.
        if any("SIDE_CONFLICT" in (e.get("arbitration"), e.get("reason")) for e in rows):
            verdict.update(side=None, reason="SIDE_CONFLICT")
        pending = (observed is not None and verdict["side"] is not None
                   and not required.issubset(observed.get(minute, set())))
        decisions.append(dict(
            minute=minute, decision_ms=max(e["decision_ms"] for e in rows),
            reason=verdict["reason"], side=None if pending else verdict["side"], pending=pending,
            signal_ids=[v["id"] for v in verdict["candidates"]],
            strategies=sorted({e["strategy"] for e in rows}),
        ))
    return decisions


def _project(s, cutoff, strict, local, s5, schedule=()):
    from .observation_store import digest, report

    events, front = _s5_events(s, s5, cutoff)
    diagnostics = Diagnostics(s)
    if s5:
        diagnostics.s5_prefix(s5, cutoff)
    decisions, coverage, gaps = [], None, []
    observed, raw_sides = {}, {}
    by_id = {e["id"]: e for e in events}
    for doc, is_local in ((strict, False), (local, True)):
        if not doc:
            continue
        summary = report(s, doc, cutoff, local=is_local)
        if summary["expiry"]:
            require(not front or front == summary["expiry"], "CURRENT_EXPIRY_CONFLICT")
            front = summary["expiry"]
        if is_local:
            coverage = summary["evidence"]
        for name, status in summary["strategies"].items():
            decisions.append(
                dict(
                    mode=MODE if is_local else "strict",
                    **({"variant": status["variant"]} if "variant" in status else {}),
                    strategy=name,
                    reason=status["reason"],
                    decision_ms=status["decision_ms"],
                )
            )
        for step in doc["steps"]:
            result = step["result"]
            if result["decision_ms"] > cutoff:
                break
            observed.setdefault(result["minute"], set()).add(is_local)
            # A missing price/marker cannot cancel an opposing vote. Include
            # raw offers across both journals, even when S5 is the only marker.
            if result.get("signals") or result.get("arbitration") == "SIDE_CONFLICT":
                sides = raw_sides.setdefault(result["minute"], set())
                sides.update(v["side"] for v in result.get("signals", ())
                             if not schedule or session_strategies.include(schedule, v))
                if session_strategies.lane_vote(schedule, result) == "SIDE_CONFLICT":
                    sides.update(("CE", "PE"))
            diagnostics.observe(result, is_local)
            for name in result.get("view_gaps", []):
                gaps.append(
                    dict(
                        strategy=name, mode=MODE if is_local else "strict", decision_ms=result["decision_ms"]
                    )
                )
            for item in result.get("view_events", []):
                require(
                    item["id"] not in by_id
                    and item["decision_ms"] == result["decision_ms"]
                    and item["mode"] == (MODE if is_local else "strict"),
                    "INVALID_LIVE_EVENT",
                )
                # Later chart annotations must never mutate a checksummed receipt.
                row = by_id[item["id"]] = deepcopy(item)
                if schedule and item["kind"] == "signal":
                    row["arbitration"] = session_strategies.lane_vote(schedule, result)
            saved = step.get("chart_terms_v1")
            if isinstance(saved, dict) and isinstance(saved.get("rows"), dict):
                if digest([step["checksum"], saved["rows"]]) == saved.get("checksum"):
                    for offer in result["signals"]:
                        event = by_id.get(offer["signal_id"])
                        row = saved["rows"].get(offer["signal_id"])
                        if event and row and event["kind"] == "signal":
                            plan = price_plan(s, event, [row["term"]], row["known_ms"])
                            if plan:
                                event["plan"] = plan
            # Shared arbitration happens after the S5 candle receipt. Keep it in the
            # shared journal without rewriting the earlier S5 observation.
    for event in by_id.values():
        token = event["instrument_key"]
        require(
            event["session"] == s.day
            and event["symbol"] == s.symbol
            and event["expiry"] == front
            and s.at(0) <= event["decision_ms"] <= cutoff
            and event["side"] in ("CE", "PE")
            and token.startswith(s.study.segment + "|")
            and token.split("|", 1)[1].isdigit()
            and event["contract_key"] == token + "|" + front,
            "WRONG_LIVE_SCOPE",
        )
    if schedule:
        # Preserve the full evidence in the journals. Only selected candidates
        # participate in this minute's master vote, before any visual filter.
        by_id = {k: e for k, e in by_id.items() if session_strategies.include(schedule, e)}
        decisions = [d for d in decisions if session_strategies.include(schedule, d)
                     or d["reason"] in ("CURRENT_EXPIRY_CONFLICT", "PINNED_EXPIRY_CHANGED")]
        gaps = [g for g in gaps if session_strategies.include(schedule, g)]
    for event in by_id.values():
        if event["kind"] == "signal":
            minute = (event["decision_ms"] - s.at(0)) // MINUTE
            if raw_sides.get(minute, set()) - {event["side"]}:
                event["arbitration"] = "SIDE_CONFLICT"
    return dict(
        symbol=s.symbol,
        session=s.day,
        status="ENABLED",
        expiry=front,
        as_of_ms=cutoff,
        events=sorted(by_id.values(), key=lambda e: (e["decision_ms"], e["id"])),
        master_decisions=master_decisions(s, by_id.values(), cutoff, observed),
        decisions=decisions,
        view_gaps=gaps,
        coverage=coverage,
        diagnostics=diagnostics.summary(),
    )


async def _regime_bars(db, s, cutoff):
    """Read at most the first five and last fifteen known minutes for this index."""
    from app.candle_versions import asof_candle
    from pymongo.errors import PyMongoError
    from .config import GRACE_MS, OPEN
    from .market import _minute
    from .terms import MissingEvidence, stamp

    minute = (cutoff - s.at(0)) // MINUTE
    if minute <= OPEN or minute > 900:
        return []
    starts = {s.at(m) for m in [*range(OPEN, min(OPEN + 5, minute)), *range(max(OPEN, minute-15), minute)]}
    query = {"instrument": s.symbol, "ts": {"$in": list(starts)}}
    try:
        docs = await asyncio.wait_for(db.candles_1m.find(query).to_list(length=len(starts)+1), 0.5)
        bars = []
        for doc in docs:
            start = stamp(doc.get("ts"))
            end = start + MINUTE
            row = asof_candle(doc, min(cutoff, end + GRACE_MS))
            if (start in starts and row and row.get("instrument") == s.symbol
                    and stamp(row.get("bar_end_ms", end)) == end):
                bars.append(_minute(s.index_key, row, end, stamp(row["available_ms"])))
        return bars
    except (PyMongoError, TimeoutError, MissingEvidence, KeyError, ValueError, TypeError):
        return []


async def load(db, s, cutoff, *, include_ticks=True, session_scope=True):
    from .observer import identity

    async def journal(local):
        if local and not local_enabled():
            return None
        return await db[SHARED_JOURNAL].find_one(
            {"_id": identity(s, local=local)}, {"version": 1, "steps": 1}
        )

    async def original():
        return await db[COLLECTION].find_one({"_id": s.key}) if readable() else None

    async def choices():
        return await session_strategies.read(db, s) if session_scope else ((), 0)

    strict, local, s5, (schedule, _) = await asyncio.gather(
        journal(False), journal(True), original(), choices())
    docs = strict, local, s5
    result = await asyncio.to_thread(_project, s, cutoff, *docs, schedule)
    if schedule:
        result["session_strategies"] = list(session_strategies.enabled(schedule, cutoff))
    if include_ticks and shadow_enabled():
        from .shadow_store import load as shadow_summary
        result["shadow"] = await shadow_summary(db, s, docs[0], docs[1], cutoff, result["events"])
    signals = [e for e in result["events"] if e["kind"] == "signal" and e.get("signal_id") == e["id"]]
    terms = {e["contract_key"]: [] for e in signals if "plan" not in e}
    result["readiness"] = await readiness(
        db, s, result["expiry"], cutoff, result["coverage"], master_out=terms
    )
    for event in signals:
        if "plan" in event:
            continue
        plan = price_plan(s, event, terms[event["contract_key"]], result["readiness"]["master_known_ms"])
        if plan:
            event["plan"] = plan
    if include_ticks and signals and chart_watch_enabled():
        from .chart_watch import load as load_watch
        result["chart_updates"] = await load_watch(db, s, signals, docs[:2], cutoff)
    if include_ticks and tick_watch_enabled():
        from . import tick_watch
        result["tick_updates"] = await tick_watch.load(db, s, signals, cutoff)
    # The pinned pre-open master may be available before any journal minute exists.
    if not result["expiry"]:
        result["expiry"] = result["readiness"]["master_expiry"]
    if include_ticks:
        from . import future_windows, master_router, path_regime

        if future_windows.enabled():
            bars = await _regime_bars(db, s, cutoff)
            voting = result
            if schedule and s5 and any(e["strategy"] == "S5" and e["kind"] == "signal" for e in signals):
                # An S5 added mid-session still needs its verified opening
                # reference. Do not republish an earlier excluded marker.
                refs, _ = await asyncio.to_thread(_s5_events, s, s5, cutoff)
                pins = [e for e in refs if e["kind"] == "setup" and not session_strategies.include(schedule, e)]
                voting = dict(result, events=result["events"] + pins)
            master = result["master"] = master_router.route(s, voting, bars=bars)
            # Derived after arbitration. A quieter chart label is not a strategy vote.
            master["regime"]["path"] = path_regime.classify(
                s, bars, master["minute"], master["decision_ms"] or cutoff)
        # Separate chart-only projections. Neither enters routing, alerts or the journal.
        if tick_watch_enabled():
            result.update(tick_watch.preview_view(db, s, cutoff))
            for field in ("watch_events", "early_events"):
                result[field] = session_strategies.previews(schedule, result[field], cutoff)
        if result["expiry"] in (None, s.day):
            from . import s3_minute
            from .shadow_view import events as shadow_events
            early, baseline = await asyncio.gather(s3_minute.events(db, s, cutoff), shadow_events(db, s, cutoff))
            result["shadow_events"] = [e for e in early + baseline if session_strategies.include(schedule, e)]
        # S7 is an independent, observation-only full-session scanner. Its
        # nearest listed expiry can differ from the chart's trading date.
        if s.symbol == "SENSEX":
            from . import s7_observer
            adaptive = await s7_observer.events(db, s, cutoff)
            if adaptive:
                result.setdefault("shadow_events", []).extend(adaptive)
    return result
