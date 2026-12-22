from types import SimpleNamespace

import pytest

from app.chart_replay_options import replay_option_signals


START = 1_796_262_300
STAMP = START * 1000
NIFTY = {"kind": "index", "instrument_key": "NSE_INDEX|Nifty 50"}


class Archive:
    def __init__(self, *rows):
        self.rows = rows
        self.calls = []

    def find(self, query, projection):
        self.calls.append((query, projection))
        self.query = query
        return self

    def sort(self, field, order):
        assert (field, order) == ("decision_ms", -1)
        return self

    def limit(self, limit):
        self.maximum = limit
        return self

    async def to_list(self, length):
        assert self.maximum == length and 0 < length <= 1000
        window = self.query["decision_ms"]
        return [row for row in self.rows if row["symbol"] == self.query["symbol"]
                and window["$gte"] <= row["decision_ms"] <= window["$lte"]][:length]


@pytest.mark.asyncio
async def test_replay_receipt_uses_decision_fill_and_exit_clocks():
    decision, fill, exit_time = STAMP + 1, STAMP + 60_000, STAMP + 120_001
    row = {
        "id": "paper-123", "symbol": "NIFTY", "kind": "candidate", "side": "CE", "setup": "breadth_resumption",
        "bar_ms": STAMP - 60_000, "decision_ms": decision, "status": "closed", "updated_ms": exit_time + 9000,
        "entry_spot": 25000, "invalid_spot": 24980, "target_spot": 25040,
        "contract": {"instrument_key": "NSE_FO|123", "expiry": "2026-12-08", "strike": 25000, "side": "CE"},
        "entry_limit": 104, "stop": 101, "target": 106, "risk_rupees": 212,
        "filled_ms": fill, "fill_price": 103, "exit_ms": exit_time, "exit_price": 107, "net_rupees": 170,
        "blocker": "future-only fake blocker", "exit_reason": "later mutated reason", "charges": 70,
        "entry_quote": {"bid": 102}, "fill_quote": {"bid": 103}, "exit_quote": {"bid": 107},
        "last_seen_ms": exit_time, "review": {"outcome": "win"}, "probability": {"eligible": True},
        "events": [{"at_ms": decision, "status": "pending"}, {"at_ms": fill, "status": "filled"},
                   {"at_ms": exit_time, "status": "closed", "reason": "Premium target"}],
    }
    archive = Archive(row)
    db = SimpleNamespace(chart_option_plans=archive)

    assert await replay_option_signals(db, NIFTY, START, START) == []
    pending, = await replay_option_signals(db, NIFTY, START, START + 1)
    assert pending["status"] == "pending" and pending["updated_ms"] == decision
    assert pending["events"] == [{"status": "pending", "at_ms": decision}]
    assert pending["risk_rupees"] == 212 and pending["contract"] == row["contract"]
    assert not pending.keys() & {"target", "filled_ms", "fill_price", "exit_ms", "exit_price", "exit_reason",
                                "blocker", "net_rupees", "charges", "last_seen_ms", "review", "probability",
                                "entry_quote", "fill_quote", "exit_quote"}

    filled, = await replay_option_signals(db, NIFTY, START, START + 60)
    assert (filled["status"], filled["filled_ms"], filled["fill_price"], filled["target"]) == ("filled", fill, 103, 106)
    before_exit, = await replay_option_signals(db, NIFTY, START, START + 120)
    assert before_exit == filled
    closed, = await replay_option_signals(db, NIFTY, START, START + 121)
    assert (closed["status"], closed["updated_ms"], closed["exit_ms"], closed["exit_price"], closed["net_rupees"]) == (
        "closed", exit_time, exit_time, 107, 170,
    )
    assert closed["exit_reason"] == "Premium target"
    assert row["exit_reason"] == "later mutated reason"
    assert await replay_option_signals(db, NIFTY, START + 1, START + 121) == []


@pytest.mark.asyncio
async def test_expiry_needs_timed_receipt_and_only_canonical_spot_reads_archive():
    sent = STAMP + 1
    pending = {"id": "paper-1", "symbol": "SENSEX", "decision_ms": sent, "status": "expired",
               "expires_ms": STAMP + 10_000, "exit_reason": "Index invalidation before entry.",
               "events": [{"at_ms": sent, "status": "pending"},
                          {"at_ms": STAMP + 20_000, "status": "expired", "reason": "Index invalidation before entry."}]}
    missing = {**pending, "id": "missing-history", "events": []}
    archive = Archive(pending, missing)
    db = SimpleNamespace(chart_option_plans=archive)
    assert await replay_option_signals(db, {**NIFTY, "kind": "option"}, START, START + 30) == []
    assert await replay_option_signals(db, {**NIFTY, "instrument_key": "SENSEX"}, START, START + 30) == []
    assert archive.calls == []
    assert await replay_option_signals(db, NIFTY, START, START + 30) == []
    sensex = {**NIFTY, "instrument_key": "BSE_INDEX|SENSEX"}
    first, = await replay_option_signals(db, sensex, START, START + 15)
    assert first["status"] == "pending" and "exit_reason" not in first and "risk_rupees" not in first
    expired, = await replay_option_signals(db, sensex, START, START + 20)
    assert expired["status"] == "expired" and expired["updated_ms"] == STAMP + 20_000
    assert expired["exit_reason"] == "Index invalidation before entry." and "exit_price" not in expired
