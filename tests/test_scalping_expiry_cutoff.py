"""The paper runner and historical scalper share the same millisecond matcher."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.scalping import engine as engine_module
from app.scalping.config import NIFTY_N1, SENSEX_S1E, with_overrides
from app.scalping.engine import Action, ScalperEngine
from app.scalping.market import Contract, MarketState, quote_from_tick
from app.scalping.replay import drive_second, session_bounds_ms
from app.scalping.signals import EntrySignal
from app.scalping.sim_broker import SimBroker, SimParams
from tests.test_scalping_engine import tick


def ms(day, at):
    return int(datetime.fromisoformat(f"{day}T{at}+05:30").timestamp() * 1000)


@pytest.mark.parametrize("day,close", [
    ("2026-07-28", "15:30"), ("2026-12-04", "15:40"),
    ("2026-12-07", "15:45"), ("2026-12-29", "15:45"),
])
def test_replay_loads_full_segment_exclusively(day, close):
    assert session_bounds_ms(day) == (ms(day, "09:00"), ms(day, close))


@pytest.mark.parametrize("expiry,close", [
    ("2026-12-29", "15:30"), ("2027-01-05", "15:45"),
])
def test_arrival_and_receipt_cutoffs_are_exclusive_even_for_cached_ltp(expiry, close):
    end = ms("2026-12-29", close)
    leg = Contract("NSE_FO|101", "NIFTY", 25100, "CE", expiry, 65)
    broker = SimBroker(SimParams(exchange_latency_ms=120, depth_take_ratio=1))
    broker.set_reference({}, contracts={leg.instrument_key: leg})

    def submit(cid, ts):
        return broker.submit(Action("place", ts, cid=cid, side="B", instrument_key=leg.instrument_key,
                                    qty=65, price=60.1), ts)

    assert submit("early", end - 121).ok
    assert submit("late", end - 120).reject_reason == "contract_session_closed"
    # A stale trade timestamp on an after-close book does not allow a fill.
    delayed = dict(tick(leg.instrument_key, 60, 60.1, end), ts=end - 1)
    broker.on_quote(quote_from_tick(delayed))
    events = broker.advance(end)
    assert events[-1][1]["status"] == "CANCELED"
    assert not broker.net_qty and not broker.orders_keys()


@pytest.mark.parametrize("template,contract", [
    (NIFTY_N1, Contract("NSE_FO|101", "NIFTY", 25100, "CE", "2026-12-29", 65)),
    (SENSEX_S1E, Contract("BSE_FO|102", "SENSEX", 81000, "PE", "2026-12-24", 20)),
])
@pytest.mark.parametrize("mode", ["after_close_entry", "resting", "filled", "coarse"])
def test_paper_and_replay_cannot_reprice_or_fill_after_expiry(monkeypatch, template, contract, mode):
    end = ms(contract.expiry, "15:30")
    cfg = with_overrides(template, entry_windows_ist=(("15:25", "15:43"),), force_exit_ist="15:44")
    engine = ScalperEngine(cfg, lot_size=contract.lot_size)
    market, broker = MarketState([contract]), SimBroker()
    monkeypatch.setattr(engine_module, "evaluate_signal",
                        lambda *_: EntrySignal(contract.side, contract, "synthetic-test"))

    def step(now, observed):
        frame = tick(contract.instrument_key, 60, 60.1, observed)
        market.on_tick(frame)
        drive_second(now, market, [(engine, broker)], [], None if mode == "coarse" else [frame])

    if mode != "after_close_entry":
        step(end - 1000, end - 1001)
        assert broker.orders_keys()
        if mode == "filled":
            step(end - 1, end - 1)
            assert engine.position()["qty"] == contract.lot_size
    step(end, end)
    step(end + 30_000, end + 30_000)
    assert not broker.orders_keys() and not engine.closed_trades
    assert broker.stats["submits"] == int(mode != "after_close_entry")
    if mode == "filled":
        assert engine.halted == "contract_session_closed_open_position"
        assert engine.position()["qty"] == contract.lot_size and engine.stats.realized_net_inr == 0
    else:
        assert not broker.net_qty


def test_next_expiry_keeps_trading_without_admitting_a_future_quote():
    at = ms("2026-12-29", "15:30")
    contract = Contract("NSE_FO|101", "NIFTY", 25100, "CE", "2027-01-05", 65)
    market = MarketState([contract])
    market.on_tick(tick(contract.instrument_key, 60, 60.1, at + 1))
    market.on_second(at)
    assert market.fresh_quote(contract.instrument_key, 3000) is None
    market.on_second(at + 1)
    assert market.fresh_quote(contract.instrument_key, 3000).ask == 60.1


def test_frame_clock_does_not_prove_receipt_before_expiry():
    raw = tick("NSE_FO|101", 60, 60.1, ms("2026-12-29", "15:29:59"))
    raw["received_ts"] = raw.pop("ingest_ts")
    assert quote_from_tick(raw) is None
    raw["ts"] = raw["received_ts"] = ms("2026-09-01", "15:29:59")
    assert quote_from_tick(raw).ask == 60.1
