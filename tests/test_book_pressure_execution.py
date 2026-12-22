"""Synthetic, offline tests for the book-pressure paper execution clock."""
from copy import deepcopy
from datetime import datetime

import pytest

from app.book_pressure import advance


DECISION = int(datetime.fromisoformat("2026-12-16T10:00:00+05:30").timestamp() * 1000)
GATE = DECISION + 2_000
KEY = "NSE_FO|123"


def pending():
    contract = dict(instrument_key=KEY, strike=25800, option_type="CE",
                    expiry="2026-12-22", underlying_key="NSE_INDEX|Nifty 50", lot_size=65)
    return dict(state="pending", symbol="NIFTY", lot=65, decision_ms=DECISION,
                last_ms=DECISION, entry_after_ms=GATE, contract=contract,
                connection="ws1", limit=101, risk=5, stop=95, target2=109)


def opened():
    return dict(pending(), state="open", buy=100, bought_ms=GATE, last_ms=GATE,
                target1=105, deadline_ms=GATE + 4_000)


def tick(ms, ask=100, **changes):
    frame = dict(ts=ms, received_ts=ms, ingest_ts=ms, instrument_key=KEY,
                 initial_snapshot=False, source="upstox_ws_v3", stream_connection="ws1",
                 best_bid_price=ask - 0.1, best_ask_price=ask,
                 best_bid_quantity=65, best_ask_quantity=65)
    return {**frame, **changes}


def test_first_eligible_ask_wins_and_input_is_unchanged():
    row = pending()
    frames = [
        tick(GATE - 1, 102),
        tick(GATE + 1, 102, received_ts=GATE - 1),
        tick(GATE + 2, 102, instrument_key="NSE_FO|456"),
        # A book update may carry an earlier last-trade timestamp.
        tick(GATE + 3, 101, ts=DECISION, received_ts=GATE),
        tick(GATE + 4, 99),
    ]
    before = deepcopy((row, frames))
    result = advance(row, frames, GATE + 4)
    assert (row, frames) == before
    assert result["contract"] == row["contract"]
    assert result["state"] == "open"
    assert result["buy"] == 101
    assert result["bought_ms"] == GATE + 3


def test_future_receipt_cannot_fill_and_limit_miss_cannot_be_retried():
    frame = tick(GATE + 1, 102, received_ts=GATE)
    row = advance(pending(), [frame], GATE)
    assert row["state"] == "pending"
    missed = advance(row, [frame, tick(GATE + 2, 100)], GATE + 2)
    assert missed["state"] == "missed"
    assert missed.get("buy") is None


@pytest.mark.parametrize("offset, bid", [(1, 94.5), (1, 109), (4_000, 100.5)])
def test_first_exit_uses_bid_and_accounts_for_costs(offset, bid):
    stamp = GATE + offset
    frames = [tick(stamp, bid + 0.1), tick(stamp + 1, 93)]
    result = advance(opened(), frames, stamp + 1)
    assert result["state"] == "closed"
    assert result["sell"] == bid
    assert result["ended_ms"] == stamp
    assert result["fees"] > 0
    assert result["net"] == pytest.approx(round((bid - 100) * 65 - result["fees"], 2))


def test_entry_and_stop_in_one_batch_match_incremental_processing():
    entry, stop = tick(GATE), tick(GATE + 1, 94.6)
    batch = advance(pending(), [entry, stop], GATE + 1)
    incremental = advance(advance(pending(), [entry], GATE), [stop], GATE + 1)
    assert batch == incremental
    assert batch["state"] == "closed"
    assert batch["sell"] == pytest.approx(94.5)


@pytest.mark.parametrize("row, frame", [
    (pending(), tick(GATE, best_ask_quantity=64)),
    (opened(), tick(GATE + 1, 94, best_bid_quantity=64)),
    (pending(), tick(GATE, stream_connection="ws2")),
    (opened(), tick(GATE + 1, stream_connection="ws2")),
])
def test_depth_or_connection_loss_cannot_produce_a_result(row, frame):
    result = advance(row, [frame], frame["ingest_ts"])
    assert result["state"] == "unknown"
    assert result.get("net") is None


def test_continuity_boundary_and_late_recovery():
    assert advance(pending(), [], DECISION + 5_000)["state"] == "pending"
    late = DECISION + 5_001
    assert advance(pending(), [], late)["state"] == "unknown"
    assert advance(pending(), [tick(late)], late)["state"] == "unknown"


@pytest.mark.parametrize("state", ["unknown", "missed", "closed"])
def test_terminal_rows_are_immutable(state):
    row = dict(pending(), state=state, ended_ms=GATE)
    original = deepcopy(row)
    assert advance(row, [tick(GATE + 1)], GATE + 10_000) == original
    assert row == original


def test_entire_receipt_group_and_both_clocks_must_agree():
    for a,b in ((100,102),(102,100)):
        result = advance(pending(), [tick(GATE,a), tick(GATE,a), tick(GATE,b)], GATE)
        assert (result["state"], result["reason"]) == ("unknown","ambiguous_quote")
    row = dict(opened(),last_frame_ms=GATE-2000)
    late = GATE+3500
    result = advance(row,[tick(late,94)],late)
    assert (result["state"],result["reason"]) == ("unknown","provider_gap")
