"""Pure replay on synthetic evidence. No server, provider or database."""

import json
from copy import deepcopy

import pytest
from app.option_engine.config import Session
from app.option_engine.lab import replay
from app.option_engine.policy import arbitrate, blocked, classify, settings, veto
from app.option_engine.sample import sample
from app.option_engine.simulation import Portfolio
from app.option_engine.terms import MissingEvidence

S = Session("NIFTY", "2026-12-22")
T = S.at(565) + 10000


def select(r, k):
    return [e for e in r["receipts"] if e["kind"] == k]


def test_two_indices_every_clock_prefix_roundtrip_and_recovery():
    tape = sample()
    full = replay(tape)
    for cursor in sorted(set(e["decision_ms"] for e in tape["events"])):
        part = replay(tape, as_of_ms=cursor)
        assert part["receipts"] == [r for r in full["receipts"] if r["decision_ms"] <= cursor]
        assert replay(json.loads(json.dumps(tape)), checkpoint=part["checkpoint"]) == full
    assert [r["expiry"] for r in select(full, "signal")] == [S.day, "2026-12-24"]
    for r in select(full, "signal"):
        assert (
            r["id"]
            == r["signal_id"]
            == f"astra-replay-v1:{r['symbol']}:{S.day}:{T}:S5:{r['side']}:signal"
        )
        assert r["source_id"].endswith(":signal")
        assert [
            x["kind"] for x in full["receipts"] if x.get("signal_id") == r["id"] and x["kind"] != "status"
        ] == ["signal", "fill", "exit"]
    assert all(h["gaps"] == 1 for h in full["health"])
    assert sum(x["reason"] == "FEED_RESTORED" for x in full["receipts"]) == 2
    result = full["summary"]
    assert result["signals"] == result["filled"] == result["closed"] == 2
    assert result["charges"] > 0 and round(result["gross"] - result["charges"], 2) == result["net"]
    assert replay(tape, {"slippage_ticks": 5, "brokerage": 50})["summary"]["net"] < result["net"]
    assert not select(replay(tape, {"enabled": []}), "signal")
    assert len(select(replay(tape, {"max_positions": 1}), "signal")) == 1


def test_duplicate_checkpoint_and_monotone_clock():
    tape = sample()
    full = replay(tape)
    tape["events"].append(deepcopy(tape["events"][0]))
    assert replay(tape) == full
    tape["events"][-1]["spot"] += 1
    with pytest.raises(MissingEvidence, match="CONFLICTING"):
        replay(tape)
    tape = sample()
    tape["events"][0]["books"] = {}
    with pytest.raises(MissingEvidence, match="CHECKPOINT"):
        replay(tape, checkpoint=full["checkpoint"])
    tape["events"][0], tape["events"][2] = tape["events"][2], tape["events"][0]
    with pytest.raises(MissingEvidence, match="OUT_OF_ORDER"):
        replay(tape)


@pytest.mark.parametrize(
    "mode",
    [
        "late",
        "missing",
        "zero",
        "wrong",
        "wrong_minute",
        "identity",
        "spot",
        "unknown",
        "volume",
        "late_regime",
        "late_book",
        "unknown_list",
        "changed_list",
        "late_list",
        "conflicting_book",
    ],
)
def test_never_use_a_substitute_or_an_unsealed_reference(mode):
    tape = sample()
    opening = tape["events"][0]["inputs"]["S5"]
    bar = opening["bars"][-1]
    trigger = tape["events"][10]
    master = tape["masters"]["NIFTY"]
    if mode == "late_list":
        master["shortlist"]["received_ms"] = S.at(559)
    if mode == "unknown_list":
        del master["shortlist"]
    if mode == "changed_list":
        master["shortlist"]["keys"][-1] = master["shortlist"]["keys"][0]
    if mode == "conflicting_book":
        next(iter(trigger["books"].values()))["expiry"] = "2027-01-05"
    if mode == "late":
        bar["received_ms"] += 10001
    if mode == "missing":
        opening["bars"].pop()
    if mode == "zero":
        bar["volume"] = 0
    if mode == "volume":
        del bar["volume"]
    if mode == "wrong":
        bar["contract_key"] += "5"
    if mode == "identity":
        opening["universe"]["contracts"] = deepcopy(opening["universe"]["contracts"])
        opening["universe"]["contracts"][0]["strike"] += 1
    if mode == "wrong_minute":
        bar["ts"] += 60000
    if mode == "spot":
        trigger["spot_ms"] += 10001
    if mode == "unknown":
        del trigger["regime"]
    if mode == "late_regime":
        trigger["regime"]["received_ms"] += 9999
    if mode == "late_book":
        next(iter(trigger["books"].values()))["received_ms"] += 1
    r = replay(tape)
    assert [x["symbol"] for x in select(r, "signal")] == ["SENSEX"]
    assert any(x["symbol"] == "NIFTY" for x in select(r, "rejected"))


def test_later_expiry_rejected_when_dte_zero_present():
    tape = sample()
    tape["masters"]["NIFTY"]["terms"][0]["expiry"] = "2027-01-05"
    with pytest.raises(MissingEvidence, match="NOT_CURRENT"):
        replay(tape)
    tape = sample()
    tape["masters"]["SENSEX"]["expiries"].append(S.day)
    with pytest.raises(MissingEvidence, match="NOT_CURRENT"):
        replay(tape)


def test_no_fill_before_latency_no_delayed_fill_and_no_bridging_a_feed_gap():
    tape = sample()
    assert replay(tape, as_of_ms=T)["summary"]["pending"] == 2
    assert replay(tape, {"delay_ms": 700}, T + 500)["summary"]["filled"] == 0
    late = replay(tape, {"delay_ms": 3000})
    assert len(select(late, "unfilled")) == 2
    assert not select(late, "fill")
    tape["events"].insert(12, dict(kind="gap", symbol=S.symbol, decision_ms=T + 1))
    assert select(replay(tape), "unfilled")[0]["reason"] == "FEED_GAP"
    tape = sample()
    tape["events"].insert(12, dict(kind="config", decision_ms=T + 1, settings={"daily_loss_pct": 0.01}))
    assert len(select(replay(tape), "unfilled")) == 2
    assert not select(replay(tape), "fill")


def test_open_risk_recheck_clamp_exit_even_if_disabled():
    tape = sample()
    tape["events"].insert(
        14, dict(kind="config", decision_ms=T + 501, settings={"daily_loss_pct": 0.01, "enabled": []})
    )
    result = replay(tape)
    assert result["summary"]["halted"]
    assert [r["reason"] for r in select(result, "exit")] == ["DAILY_HALT", "DAILY_HALT"]
    assert all(r["decision_ms"] > T + 501 for r in select(result, "exit"))
    before = replay(tape, as_of_ms=T + 501)
    assert before["summary"]["open"] == 2
    assert not select(before, "exit")


def test_config_priority_windows_and_breadth_conflict():
    cfg = settings()
    assert not blocked("S5", 565, cfg, {})
    assert blocked("S5", 564, cfg, {}) and blocked("S5", 840, cfg, {})
    assert not blocked("S3", 899, settings({"enabled": ["S3"]}), {})
    assert blocked("S3", 900, settings({"enabled": ["S3"]}), {})
    assert blocked("S1", 720, settings({"enabled": ["S1"]}), {}) == "MIDDAY"
    assert not blocked("S1", 720, settings({"enabled": ["S1"]}), {"midday_override": True})
    assert veto("S5", "CE", 565, cfg, {}) == "UNKNOWN_INPUT"
    rows = [
        dict(strategy=a, side=b, contract_key=a) for a, b in [("S5", "CE"), ("S1", "CE"), ("S2", "PE")]
    ]
    for n, expected in [(1, "S2"), (3, None), (4, "S1")]:
        res, suppressed = arbitrate(rows, {"breadth": n})
        assert (res and res["strategy"]) == expected
        assert len(suppressed) == len(rows) - bool(expected)
        assert arbitrate(rows[::-1], {"breadth": n})[0] == res
    for patch in (
        {"risk_pct": True},
        {"capital": 0},
        {"allow_execution": True},
        {"enabled": ["S9"]},
        {"delay_ms": 0},
    ):
        with pytest.raises(ValueError):
            settings(patch)


def test_stale_or_rotated_pair_never_counts_twice():
    rows = sample()["events"]
    prev = classify(S, S.day, 560, S.at(560) + 10000, rows[0]["regime"], {})
    current = rows[10]["regime"]
    assert "TREND_EXPANSION" in classify(S, S.day, 565, T, current, prev)["flags"]
    assert "TREND_EXPANSION" not in classify(S, S.day, 565, T, dict(current, pair="reset"), prev)["flags"]
    assert not classify(S, S.day, 565, T, rows[0]["regime"], prev)


def test_marked_loss_and_direct_deadline_checks():
    tape = sample()
    port = Portfolio(
        settings(
            {"enabled": ["S2"], "capital": 100000, "daily_loss_pct": 1, "risk_pct": 0.5, "brokerage": 0}
        )
    )
    regime = dict(vix=1450, flags=[])

    def leg(sym):
        return dict(
            tape["masters"][sym]["terms"][0],
            structure=0,
            conviction_bps=10000,
            reason="FIXTURE",
            strategy="S2",
            regime=regime,
        )

    def q(now, bid=9995):
        return dict(
            quote_ms=now, received_ms=now, bid_paise=bid, ask_paise=bid + 5, bid_qty=10, ask_qty=10
        )

    t = S.at(600)
    key = leg("NIFTY")["contract_key"]
    port.admit(S, t, leg("NIFTY"), q(t), regime, 25000, [])
    port.update(S, t + 3100, {key: q(t + 3100)})
    assert port.rows[-1]["reason"] == "QUOTE_TIMEOUT" and not port.legs
    port.admit(S, t + 4000, leg("NIFTY"), q(t + 4000), regime, 25000, [])
    port.update(S, t + 4300, {key: q(t + 4300)})
    port.update(S, t + 4600, {key: q(t + 4600, 1200)})
    assert port.loss(reserve=True) > port.legs["NIFTY"]["reserved"]
    port.admit(Session("SENSEX", S.day), t + 4600, leg("SENSEX"), q(t + 4600), regime, 82000, [])
    assert port.rows[-1]["reason"] == "EXIT_UNRESOLVED"
