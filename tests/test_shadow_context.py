import asyncio
import copy
import json
from datetime import datetime

import pytest

from app import shadow_context as ctx
from app import shadow_setups as setups
from app.shadow_setups import IST, MINUTE
from tests.test_shadow_setups import trend

DAY = "2026-11-19"


def session_open(day):
    return int(datetime.fromisoformat(day + "T09:15:00").replace(tzinfo=IST).timestamp() * 1000)


def minutes(day, base=25_000, count=375, *, final=True):
    start = session_open(day)
    rows = []
    for i in range(count):
        p = base + i / 10
        row = dict(ts=start + i * MINUTE, open=p, high=p+2, low=p-2, close=p+1)
        if final:
            row.update(bar_status="final", bar_revision=1, bar_source="test",
                       available_ms=start + (i+1) * MINUTE, bar_end_ms=start + (i+1) * MINUTE)
        rows.append(row)
    return rows


def archive(day=DAY):
    rows = []
    refs = {}
    for i, prior in enumerate(ctx._prior_sessions(day)):
        session = minutes(prior, base=24_200 + i * 100, final=False)
        refs[prior] = dict(open=session[0]["open"], high=max(b["high"] for b in session),
                           low=min(b["low"] for b in session), close=session[-1]["close"])
        rows.extend(session)
    return rows, refs


def ready(day=DAY, mutate=None):
    rows, refs = archive(day)
    if mutate is not None:
        mutate(rows, refs)
    seed_ms = session_open(day) - 2 * MINUTE
    store = ctx.ShadowContextStore(None, clock=lambda: seed_ms)
    store.seeds[("NIFTY", day)] = ctx.build_seed(day, rows, seed_ms)
    store.references[("NIFTY", day)] = dict(bars=refs, available_ms=seed_ms + MINUTE)
    return store


def get(store, day, rows, stamp):
    return asyncio.run(store.context("NIFTY", day, rows, stamp))


def test_prior_daily_alignment_and_floor_pivots_rederive_from_raw_history():
    day = "2026-11-23"  # Monday follows a regular Friday session.
    rows, refs = archive(day)
    assert max(refs) == "2026-11-20"
    friday = refs["2026-11-20"]
    result = get(ready(day), day, [], session_open(day))
    daily, hourly = result["daily"], result["hourly"]
    assert daily["status"] == "ready" and daily["bias"] == "up" and daily["trend_samples"] == 5
    assert daily["session"] == "2026-11-20" and daily["reconciliation"] == "matched"
    h, l, c = (friday[k] for k in ("high", "low", "close"))
    p = (h+l+c)/3
    assert daily["levels"] == pytest.approx(dict(cpr_p=p, cpr_bc=(h+l)/2,
        cpr_tc=2*p-(h+l)/2, R1=2*p-l, S1=2*p-h, R2=p+(h-l), S2=p-(h-l)))
    assert daily["prior_close"] == c
    assert hourly["session"] == daily["session"] and hourly["previous_session"]
    assert hourly["age_ms"] == session_open(day) - (session_open("2026-11-20") + 360*MINUTE)
    assert daily["end_ms"] == session_open("2026-11-20") + 375*MINUTE
    assert hourly["end_ms"] != daily["end_ms"] and hourly["atr"] > 0
    json.dumps(result, allow_nan=False)


def test_muhurat_in_trailing_window_retains_pivots_but_interrupts_full_session_bias():
    day = "2026-11-16"
    daily = get(ready(day), day, [], session_open(day))["daily"]
    assert daily["status"] == "ready" and daily["session"] == "2026-11-13"
    assert daily["bias"] is None and daily["trend_samples"] == 4


def test_session_open_first_full_hour_cutoff_including_auction_tail_and_current_day_legacy():
    store, rows, start = ready(), minutes(DAY), session_open(DAY)
    before = get(store, DAY, rows, start + 60*MINUTE-1)
    assert before["hourly"]["previous_session"]
    edge = get(store, DAY, rows, start + 60*MINUTE)
    assert edge["hourly"]["end_ms"] == edge["hourly"]["available_ms"] == start + 60*MINUTE
    assert edge["hourly"]["session"] == DAY and not edge["hourly"]["previous_session"]
    unchanged = get(store, DAY, rows, start + 119*MINUTE)
    assert unchanged["hourly"]["end_ms"] == edge["hourly"]["end_ms"]
    assert unchanged["hourly"]["age_ms"] == 59*MINUTE
    rows[-1]["high"] = 1_000_000
    close = get(store, DAY, rows, start + 375*MINUTE)
    assert close["hourly"]["end_ms"] == start + 360*MINUTE
    assert close["hourly"]["swing_high"] < rows[-1]["high"]
    assert get(store, DAY, minutes(DAY, final=False), start + 60*MINUTE)["hourly"]["status"] == "unavailable"


def test_late_and_repaired_minute_asof_reverse_replay_do_not_change_emitted_snapshot():
    store, rows, start = ready(), minutes(DAY, count=62), session_open(DAY)
    edge = start + 60*MINUTE
    old = dict(rows[14])
    new = dict(old, high=50_000, bar_revision=2, available_ms=edge + 20_000, bar_history=[old])
    rows[14] = new
    before = get(store, DAY, rows, edge)
    assert before["hourly"]["swing_high"] < 50_000
    after = get(store, DAY, rows, edge+20_000)
    assert after["hourly"]["swing_high"] == 50_000
    assert after["hourly"]["available_ms"] == edge+20_000
    assert before == get(store, DAY, rows, edge)
    rows[14] = dict(new, bar_history=[])
    assert get(store, DAY, rows, edge)["hourly"]["reason"] == "hour_missing_or_incomplete"
    rows[14] = dict(old, repair_pending_ms=edge-1)
    assert get(store, DAY, rows, edge)["hourly"]["status"] == "unavailable"


def test_gap_duplicate_partial_and_native_mismatch_cannot_certify_levels():
    start = session_open(DAY)
    def corrupt(_rows, refs):
        refs[max(refs)]["high"] += 10
    snapshot = get(ready(mutate=corrupt), DAY, [], start)
    daily = snapshot["daily"]
    assert daily["reconciliation"] == "mismatch" and daily["reference_deltas"]["high"] == -10
    assert not daily["levels"] and daily["bias"] is None
    def duplicate(rows, _refs):
        rows.append(rows[-1].copy())
    assert get(ready(mutate=duplicate), DAY, [], start)["daily"]["reason"] == "prior_session_incomplete"
    def partial(rows, _refs):
        rows[-1].update(bar_status="partial")
    assert get(ready(mutate=partial), DAY, [], start)["daily"]["reason"] == "prior_session_incomplete"
    store = ready()
    missing = get(store, DAY, [], start-2*MINUTE)
    assert missing["daily"]["reason"] == "daily_reference_unavailable"
    assert get(store, DAY, [], start-2*MINUTE-1)["daily"]["reason"] == "history_warming"
    assert "2025-10-21" in ctx._prior_sessions("2025-10-23")  # Muhurat counts as prior, no substitution.
    result = get(ready("2025-10-23"), "2025-10-23", [], session_open("2025-10-23"))
    assert result["daily"]["session"] == "2025-10-21"
    assert result["daily"]["reason"] == "prior_session_incomplete"


@pytest.mark.parametrize("high_delta,eligible", [(.05, True), (2.44, False)])
def test_native_daily_tolerance_records_observed_nifty_and_sensex_discrepancies(high_delta, eligible):
    def edit(_rows, refs):
        refs[max(refs)]["high"] += high_delta
    daily = get(ready(mutate=edit), DAY, [], session_open(DAY))["daily"]
    assert daily["tolerance_points"] == .05
    assert daily["reference_deltas"]["high"] == -high_delta
    assert daily["warehouse_ohlc"]["high"] == pytest.approx(daily["reference_ohlc"]["high"]-high_delta)
    assert daily["mismatch_fields"] == ([] if eligible else ["high"])
    assert (daily["status"] == "ready") is eligible


def test_hourly_features_and_aggregation_run_only_on_covered_hour_or_revision(monkeypatch):
    store, rows, start = ready(), minutes(DAY, count=120), session_open(DAY)
    aggregated, recalculated = [], []
    block, hourly = ctx._block, ctx._hourly
    def count_block(index, start, length):
        aggregated.append(start)
        return block(index, start, length)
    def count_features(bars, day, seen):
        recalculated.append(len(bars))
        return hourly(bars, day, seen)
    monkeypatch.setattr(ctx, "_block", count_block)
    monkeypatch.setattr(ctx, "_hourly", count_features)
    for minute in (60, 61, 119, 120):
        get(store, DAY, rows, start+minute*MINUTE)
    assert aggregated == [start, start + 60*MINUTE] and len(recalculated) == 2
    rows[5] = dict(rows[5], high=60_000, bar_revision=2, available_ms=start + 121*MINUTE)
    get(store, DAY, rows, start + 121*MINUTE)
    assert aggregated == [start, start + 60*MINUTE, start] and len(recalculated) == 3


@pytest.mark.parametrize("side,stop,alignment,barrier,anchor", [
    ("CE", 95, "aligned", "prior_high", "swing_low"), ("PE", 105, "opposed", "swing_low", "prior_high")])
def test_spot_risk_room_and_symmetric_anchors(side, stop, alignment, barrier, anchor):
    daily = dict(status="ready", reconciliation="matched", bias="up", prior_high=107, prior_low=90, levels={})
    hourly = dict(status="ready", bias="up", swing_high=110, swing_low=98)
    snap = dict(daily=daily, hourly=hourly)
    plan = ctx.plan_context(snap, side, 100, stop)
    assert plan["alignment"] == alignment and plan["room_status"] == "known"
    assert plan["nearest_level"]["name"] == barrier and plan["anchor_level"]["name"] == anchor
    assert plan["room_r"] == abs(plan["nearest_level"]["price"] - 100) / 5
    touch = ctx.plan_context(snap, "CE", 107, 100)
    assert touch["room_r"] == 0
    assert ctx.plan_context(snap, "CE", 120, 100)["room_status"] == "no_level_ahead"
    assert ctx.plan_context(snap, side, 100, 100)["room_status"] == "invalid_risk"
    snap["hourly"] = dict(status="unavailable")
    partial = ctx.plan_context(snap, side, 100, stop)
    assert partial["room_status"] == "incomplete_context" and partial["alignment"] == "unknown"


def test_feature_cache_reuses_between_boundaries_and_invalidates_corrections(monkeypatch):
    cached = setups.FiveMinuteCache()
    bars = trend()
    original = setups._five_minute_context
    calls = []
    def tracked(rows):
        calls.append(len(rows))
        return original(rows)
    results = [setups.evaluate_setups("NIFTY", bars[:n], {}) for n in range(145, 151)]
    monkeypatch.setattr(setups, "_five_minute_context", tracked)
    for n, expected in zip(range(145, 151), results):
        assert setups.evaluate_setups("NIFTY", bars[:n], {}, context_cache=cached) == expected
    assert calls == [145, 150]
    bars[0]["high"] += 100
    result = setups.evaluate_setups("NIFTY", bars, {}, context_cache=cached)
    assert calls == [145, 150, 150]
    assert result == setups.evaluate_setups("NIFTY", bars, {})


class Collection:
    def __init__(self, rows=()):
        self.rows, self.saved, self.reads = rows, {}, 0

    def find(self, query, projection):
        self.reads += 1
        return self

    def sort(self, *args):
        return self

    async def to_list(self, length):
        return self.rows[:length]

    async def find_one(self, query):
        return copy.deepcopy(self.saved.get(query["_id"]))

    async def find_one_and_update(self, query, update, **kwargs):
        return copy.deepcopy(self.saved.setdefault(query["_id"], update["$setOnInsert"]))


def test_durable_daily_seed_warms_once_and_reference_retries_without_future_leak():
    async def run():
        rows, refs = archive()
        class DB:
            candles_1m = Collection(rows)
            chart_option_context_seeds = Collection()
        db, start = DB(), session_open(DAY)
        stamp, calls = [start-6*MINUTE], []
        async def provider(symbol, first, last):
            calls.append((symbol, first, last))
            if len(calls) == 1:
                raise ConnectionError("outage")
            return refs
        def new():
            return ctx.ShadowContextStore(db, provider, lambda: stamp[0])
        s = new()
        assert (await s.context("NIFTY", DAY, [], start))["daily"]["reason"] == "history_warming"
        await asyncio.gather(s.prime("NIFTY", DAY), s.prime("NIFTY", DAY))
        before = await s.context("NIFTY", DAY, [], stamp[0])
        assert before["daily"]["reason"] == "daily_reference_unavailable"
        assert before["hourly"]["previous_session"]
        stamp[0] += 5*MINUTE
        assert s.needs_prime("NIFTY", DAY)
        await s.prime("NIFTY", DAY)
        later = await s.context("NIFTY", DAY, [], stamp[0])
        assert later["daily"]["reconciliation"] == "matched"
        assert before == await s.context("NIFTY", DAY, [], start-6*MINUTE)
        restarted = new()
        await restarted.prime("NIFTY", DAY)
        assert later == await restarted.context("NIFTY", DAY, [], stamp[0])
        assert before == await restarted.context("NIFTY", DAY, [], start-6*MINUTE)
        assert db.candles_1m.reads == 1 and len(calls) == 2 and not restarted.needs_prime("NIFTY", DAY)
    asyncio.run(run())
