import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from app.mtf_resumption import EXIT_POLICY, evaluate_resumptions
from app.option_flow import IST
from app.shadow_journal import ShadowJournal, next_state
from tests.test_shadow_journal import T, pending, quote

M = 60_000


def minutes(day, prices):
    start = int(datetime.fromisoformat(day + "T09:15:00").replace(tzinfo=IST).timestamp() * 1000)
    return [
        dict(ts=start + i * M, open=p - .1, high=p + .1, low=p - .2, close=p)
        for i, p in enumerate(prices)
    ]


def fixture():
    prior = [minutes("2026-11-16", [100] * 375), minutes("2026-11-17", [101] * 375)]
    prices = [102 + i / 10 for i in range(60)]
    prices += [108, 108.1, 108.2, 108.4, 108.5, 108.6, 108.7, 108.8, 108.9, 109]
    prices += [108.9, 108.8, 108.6, 108.4, 108.3, 109.2, 109.3, 109.4, 109.5, 109.6]
    return minutes("2026-11-18", prices), prior


def test_native_clocks_and_prefix_parity():
    current, prior = fixture()
    arm = evaluate_resumptions("NIFTY", current[:75], prior)
    assert arm["candidates"] == []
    assert "1m or 5m" in arm["reason"]
    first = evaluate_resumptions("NIFTY", current[:76], prior)["candidates"]
    assert "Waiting for the 5m close" in evaluate_resumptions("NIFTY", current[:77], prior)["reason"]
    resolved = evaluate_resumptions("NIFTY", current, prior)
    both = resolved["candidates"]
    assert resolved["reason"] == "Research trigger at the 5m candle close."
    assert [item["trigger_timeframe"] for item in first] == ["1m"]
    assert [item["trigger_timeframe"] for item in both] == ["1m", "5m"]
    assert first[0] == both[0]
    assert both[0]["signal_ms"] < both[1]["signal_ms"]
    assert both[0]["arm_ms"] == both[1]["arm_ms"]
    assert both[0]["trigger_level"] == both[1]["trigger_level"]
    assert both[0]["invalid_spot"] == both[1]["invalid_spot"]


def test_missing_context_and_five_minute_invalidation():
    current, prior = fixture()
    assert evaluate_resumptions("NIFTY", current, prior[1:])["status"] == "waiting"
    assert evaluate_resumptions("NIFTY", current[:20] + current[21:], prior)["status"] == "waiting"
    current[77]["low"] = 107
    both = evaluate_resumptions("NIFTY", current, prior)["candidates"]
    assert [item["trigger_timeframe"] for item in both] == ["1m"]


def test_session_exit_keeps_legacy_timeout_separate():
    row = pending()
    row["square_ms"] = T + 20 * M
    row.update(next_state(row, quote(T + 1000), T + 1000))
    moment = T + 11 * M
    row["last_seen_ms"] = moment - 1000
    assert next_state(row, quote(moment), moment)["exit_reason"] == "Time exit"
    row["exit_policy"] = EXIT_POLICY
    assert "exit_reason" not in next_state(row, quote(moment), moment)
    moment = row["square_ms"]
    row["last_seen_ms"] = moment - 1000
    assert next_state(row, quote(moment), moment)["exit_reason"] == "Session exit"


def test_transient_one_minute_cross_does_not_trigger_five_minute_arm():
    current, prior = fixture()
    current[-1].update(open=108.9, high=109.1, low=108.8, close=109)
    candidates = evaluate_resumptions("NIFTY", current, prior)["candidates"]
    assert [row["trigger_timeframe"] for row in candidates] == ["1m"]
    assert candidates[0]["research_only"]


def test_gap_after_both_signals_preserves_the_valid_prefix():
    current, prior = fixture()
    bar = current[-1]
    gap = {**bar, "ts": bar["ts"] + 2 * M}
    expected = evaluate_resumptions("NIFTY", current, prior)
    partial = evaluate_resumptions("NIFTY", [*current, gap], prior)
    assert [row["trigger_timeframe"] for row in expected["candidates"]] == ["1m", "5m"]
    assert partial["candidates"] == expected["candidates"]
    assert partial["status"] == "partial"
    assert "invalid minute" in partial["reason"]


async def _risk_check():
    class Plans:
        def __init__(self):
            self.rows = [
                dict(kind="candidate", status="pending", symbol="NIFTY", risk_rupees=500, cash_rupees=500),
                dict(kind="experiment", setup="mtf_resumption_1m", status="filled", symbol="NIFTY",
                     risk_rupees=500, cash_rupees=500),
                dict(kind="experiment", setup="mtf_resumption_5m", status="unresolved", symbol="SENSEX"),
            ]

        def find(self, query, projection):
            return SimpleNamespace(to_list=lambda limit: self.match(query))

        async def match(self, query):
            return [
                row for row in self.rows
                if row["status"] in query["status"]["$in"] and row["kind"] == query["kind"]
                and ("setup" not in query or row.get("setup") == query["setup"])
                and ("symbol" not in query or row["symbol"] == query["symbol"])
            ]

    journal = SimpleNamespace(plans=Plans())
    values = dict(risk_rupees=500, cash_rupees=500)
    assert await ShadowJournal.risk_block(journal, "2026-11-18", "NIFTY", values, experiment="mtf_resumption_5m") is None
    assert await ShadowJournal.risk_block(journal, "2026-11-18", "NIFTY", values, experiment="mtf_resumption_1m")
    assert await ShadowJournal.risk_block(journal, "2026-11-18", "NIFTY", values)


def test_experiments_have_separate_paper_risk_lanes():
    asyncio.run(_risk_check())


def test_forward_advance_uses_only_finalized_close_after_entry_cutoff_and_restart():
    async def run():
        entry = pending()
        stamp = int(datetime(2026, 11, 19, 14, 54, 1, tzinfo=IST).timestamp() * 1000)
        closed = stamp // M * M
        entry.update(next_state(entry, quote(T + 1000), T + 1000))
        entry.update(_id="experiment", revision=0, signal_ms=T, exit_policy=EXIT_POLICY,
                     last_seen_ms=stamp - 1000, square_ms=closed + 6 * M)
        legacy = {k: v for k, v in entry.items() if k != "exit_policy"} | {
            "_id": "legacy", "filled_ms": stamp - M,
        }
        rows = SimpleNamespace(sort=lambda *_: rows, limit=lambda *_: rows,
                               to_list=AsyncMock(return_value=[entry, legacy]))
        plans = SimpleNamespace(find=lambda *_: rows, update_one=AsyncMock(
            return_value=SimpleNamespace(modified_count=1)))
        quotes = AsyncMock(return_value={quote()["instrument_key"]: quote(stamp)})
        minute = {"ts": closed - M, "bar_status": "final", "bar_revision": 1,
                  "available_ms": stamp + 1, "close": 25001}
        find = AsyncMock(return_value=minute)
        instance = SimpleNamespace(in_session=True, plans=plans, market=SimpleNamespace(quotes=quotes),
                                   clock=lambda: stamp, spots={}, forming=Mock(
                                       return_value={"last_tick_ts": stamp, "close": 24999}),
                                   resumption_closes={}, db=SimpleNamespace(candles_1m=SimpleNamespace(find_one=find)),
                                   publish=Mock())
        instance.resumption_spot = lambda *args: ShadowJournal.resumption_spot(instance, *args)
        assert await instance.resumption_spot("NIFTY", stamp) == (0, None)
        minute["available_ms"] = stamp
        await ShadowJournal.advance(instance, stamp)
        find.assert_awaited_with({"instrument": "NIFTY", "ts": closed - M})
        instance.forming.assert_called_once_with("NIFTY")
        changes = {call.args[0]["_id"]: call.args[1]["$set"] for call in plans.update_one.await_args_list}
        assert "status" not in changes["experiment"]
        assert changes["legacy"]["exit_reason"] == "Index invalidation"

        # A fresh process reads the persisted finalized close with no in-memory spot.
        instance.resumption_closes.clear()
        minute["close"] = 24999
        plans.update_one.reset_mock()
        await ShadowJournal.advance(instance, stamp)
        changes = {call.args[0]["_id"]: call.args[1]["$set"] for call in plans.update_one.await_args_list}
        assert changes["experiment"]["exit_reason"] == "Index invalidation"
        assert changes["experiment"]["exit_ms"] == stamp

    asyncio.run(run())


def test_experiment_status_and_blocked_plan_publish_journal_refresh():
    async def run():
        candidate = evaluate_resumptions("NIFTY", *fixture())["candidates"][0]
        current, _ = fixture()
        bar = current[75]
        decision = candidate["signal_ms"]
        missing_low = {k: v for k, v in quote(decision).items() if k != "previous_low"}
        quote_observation = {"decision_ms": decision, "quote": missing_low}
        plans = SimpleNamespace(find_one=AsyncMock(return_value=None),
                                update_one=AsyncMock(return_value=SimpleNamespace(upserted_id="experiment")))
        state = SimpleNamespace(update_one=AsyncMock())
        worker = SimpleNamespace(plans=plans, state=state, resumption_status={}, clock=lambda: decision,
                                 publish=Mock(), db=SimpleNamespace(chart_option_quote_decisions=SimpleNamespace(
                                     find_one=AsyncMock(return_value=quote_observation))))
        midnight = decision - (10 * 60 + 31) * M
        await ShadowJournal.admit(worker, "NIFTY", "2026-11-18", midnight, bar["ts"], bar,
                                  {"candidates": [candidate]}, {"available_ms": decision, "evaluated_ms": decision})
        row = plans.update_one.await_args.args[1]["$setOnInsert"]
        assert row["status"] == "blocked"
        assert row["contract"]["instrument_key"] == missing_low["instrument_key"]
        worker.publish.assert_called_once_with("NIFTY")
        await ShadowJournal.store_resumption_status(worker, "NIFTY", decision, "observed", "Research trigger")
        await ShadowJournal.store_resumption_status(worker, "NIFTY", decision, "observed", "Research trigger")
        assert worker.publish.call_count == 2
        assert state.update_one.await_count == 1

    asyncio.run(run())
