"""Flow history is a dated read. It must not advance plans or create research receipts."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import premium_history as h
from app import premium_candle_study as candles
from app.chart_premium_flow import receipt_key

DAY = "2026-12-14"
T = 1797231000000
INDEX = dict(instrument_key="NSE_INDEX|Nifty 50", kind="index")
OPTION = dict(instrument_key="NSE_FO|123", kind="option", option_type="CE", strike=25900,
              underlying_key=INDEX["instrument_key"], expiry="2026-12-15", lot_size=65)
ROW = dict(id="record", contract=OPTION, decision_ms=T, status="closed", entry_ms=T+60000,
           stop=70, entry=80, target1=90, target2=100, exit=70, exit_ms=T+300000, net=-660)
TRADE = dict(contract=OPTION, decision_ms=T, limit=80, stop=70, target2=100, plan=ROW,
             state="unknown", reason="entry_gap")


class Collection:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.queries = []

    async def distinct(self, field, query):
        return [DAY, "2026-12-16", "2026-11-30"]

    async def find_one(self, query):
        return None

    def find(self, query):
        self.queries.append(query)
        return self

    async def to_list(self, length):
        return self.rows[:length]


def run(monkeypatch, *, records=(), trades=(), subject=INDEX, strict=False, source="auto", day=None):
    db = SimpleNamespace(chain_snapshots=Collection(), premium_flow_receipts=Collection(records), premium_review_tapes=Collection(),
                         premium_forward_trades=Collection(trades), candles_1m=Collection())
    monkeypatch.setattr(h, "saved_index", AsyncMock(return_value=[]))
    monkeypatch.setattr(h, "saved_option", AsyncMock(return_value=(OPTION, [])))
    monkeypatch.setattr(h, "current_tape", AsyncMock(side_effect=RuntimeError("Feed unavailable")))
    result = asyncio.run(h.history(db, None, subject, day, source, strict, clock=lambda: T/1000+3600))
    return result, db


def receipt(**kw):
    return dict(_id=receipt_key(DAY, INDEX["instrument_key"], "CE", False),
                row=ROW, plan=ROW, **kw)


def test_saved_chart_records_take_priority_without_blending_paper_or_reconstructing(monkeypatch):
    h_replay = AsyncMock(side_effect=AssertionError("unrequested replay"))
    monkeypatch.setattr(h, "flow_frame", h_replay)
    result, db = run(monkeypatch, records=[receipt()], trades=[TRADE])
    assert result["source"] == "recorded" and result["signals"] == [ROW]
    assert result["paper_count"] == 1 and result["recorded_count"] == 1
    assert result["sessions"] == [DAY, "2026-11-30"]
    assert result["charts"] == {"index": [], "options": {"record": []}}
    assert db.premium_forward_trades.queries[-1]["arm"] == "flow"
    h_replay.assert_not_called()


def test_exact_option_requires_expiry_strike_side_and_strict_receipt(monkeypatch):
    result, db = run(monkeypatch, records=[receipt()], subject=OPTION, strict=True, trades=[TRADE])
    assert result["source"] == "paper" and result["recorded_count"] == 0
    assert result["signals"][0]["status"] == "unknown" and not result["signals"][0]["filled"]
    assert result["signals"][0]["net"] is None
    query = db.premium_forward_trades.queries[-1]
    assert query["arm"] == "flow_chop"
    assert all(query["contract."+k] == OPTION[k] for k in ("instrument_key", "expiry", "strike", "option_type"))
    result, _ = run(monkeypatch, records=[receipt(chop_allowed=True)], subject=OPTION, strict=True)
    assert result["signals"] == [ROW]
    result, _ = run(monkeypatch, records=[receipt()], subject=dict(OPTION, expiry="2026-12-22"), source="recorded")
    assert result["signals"] == []


def test_replay_uses_explicit_closed_cutoff_even_for_today(monkeypatch):
    replay = AsyncMock(return_value=dict(signals=[], reason="No timestamped chain receipts"))
    monkeypatch.setattr(h, "flow_frame", replay)
    data, _ = run(monkeypatch, records=[receipt()], source="replay")
    assert data["source"] == "replay" and not data["signals"]
    assert replay.call_args.args[3] == data["as_of_ms"] == T+3600000
    data, _ = run(monkeypatch, day="2026-11-30", source="replay")
    assert replay.call_args.args[3] == data["as_of_ms"] < T
    with pytest.raises(ValueError):
        run(monkeypatch, day="2026-12-15")
    with pytest.raises(ValueError):
        run(monkeypatch, day="2026-12-13", subject=dict(OPTION, expiry="2026-12-12"))


def test_unknown_exit_does_not_erase_a_real_fill_or_book_an_exit():
    row = h.paper_row(dict(TRADE, bought_ms=T+60200, buy=79, net=999, sell=100, ended_ms=T+77000))
    assert row["filled"] and row["status"] == "unresolved" and row["entry"] == 79
    assert row["exit"] is row["exit_ms"] is row["net"] is None


def test_cross_contract_or_future_receipt_fails_closed(monkeypatch):
    for other in (dict(ROW, contract=dict(OPTION, underlying_key="BSE_INDEX|SENSEX")), dict(ROW, exit_ms=T+7200000)):
        doc = receipt()
        doc["row"] = other
        with pytest.raises(ValueError):
            run(monkeypatch, records=[doc])


def test_archive_cannot_splice_bars_change_contract_or_leak_future_candles():
    start = T // 1000
    bars = [dict(time=start + 60*i, open=1, close=2, high=3, low=1, volume=10) for i in range(3)]
    review = h.ReviewSource({"tapes": [{"instrument": OPTION, "bars": bars}]})
    key = OPTION["instrument_key"]
    original = [dict(bars[0], volume=99)]
    assert review.supplement(key, start, 1, original, OPTION) == original
    assert review.supplement(key, start, 2, original, dict(OPTION, lot_size=50)) == original
    assert review.supplement(key, start + 60, 2, original, OPTION) == original
    assert not review.supplemented
    assert review.supplement(key, start, 2, original, OPTION) == bars[:2]
    assert review.supplemented
    with pytest.raises(ValueError, match="history only"):
        asyncio.run(review.read(None, None, "NIFTY", DAY, start, 2, True, None))


def test_auto_preserves_actual_history_and_labels_unranked_candles(monkeypatch):
    mock = AsyncMock(return_value=([], "No pullback.", "Exact contract"))
    monkeypatch.setattr(h, "study_days", AsyncMock(return_value={"2026-12-10", DAY}))
    monkeypatch.setattr(h, "candle_study", mock)
    actual, _ = run(monkeypatch, subject=OPTION, records=[receipt()])
    assert actual["source"] == "recorded" and actual["candle_only"] == ["2026-12-10"]
    mock.assert_not_called()
    candle_only, _ = run(monkeypatch, day="2026-12-10", subject=OPTION, strict=True)
    assert candle_only["source"] == "candles" and candle_only["study_note"] == "Exact contract"
    assert mock.call_args.args[5:7] == (OPTION, True)


def test_candle_study_pins_atm_before_a_later_move_and_skips_ambiguous_terms():
    class Terms:
        async def find_one(self, *args, **kwargs):
            return {"expiry_date": "2026-12-15"}

        def find(self, q, fields):
            assert q["strike"] == 25900
            return Collection([OPTION] if q["side"] == "CE" else [OPTION, dict(OPTION, lot_size=12)])
    spot = [{"close": 25877}] * 15 + [{"close": 26010}] * 50
    contracts, note = asyncio.run(candles.atm_contracts(SimpleNamespace(option_contracts=Terms()), "NIFTY", DAY, spot))
    assert contracts == [OPTION] and "09:30 ATM" in note


def test_candle_study_never_substitutes_live_chain_or_fabricates_early_results(monkeypatch):
    start = T//1000
    bars = [dict(time=start + 60*i, open=1, close=2, high=3, low=1, volume=10) for i in range(346)]
    spot = AsyncMock(return_value=bars)
    monkeypatch.setattr(candles, "saved_index", spot)
    monkeypatch.setattr(h, "saved_option", AsyncMock(return_value=(OPTION, bars)))
    from unittest.mock import Mock
    evaluate = Mock(return_value=("filtered", None))
    monkeypatch.setattr(candles, "evaluate_flow", evaluate)
    def study(count):
        return asyncio.run(candles.candle_study(None, "NIFTY", DAY, start, count, OPTION, True, h.ReviewSource(None)))
    assert "15:01" in study(345)[1]
    spot.assert_not_called()
    assert "blocked" in study(346)[1]
    assert evaluate.call_args.kwargs["flows"] is None and evaluate.call_args.kwargs["strict_chop"]
    assert evaluate.call_args.kwargs["square"] == 345
