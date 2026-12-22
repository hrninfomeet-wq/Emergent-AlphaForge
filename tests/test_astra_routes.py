"""End-to-end synthetic admissions through the shared event and cost model."""

from copy import deepcopy
import json

import pytest

from app.option_engine.config import Session
from app.option_engine.lab import replay
from tests.test_astra_directional import scenario
from tests.test_astra_expiry import expiry_frames


def tape_for(name, symbol="NIFTY", side="CE", variant="close"):
    s = Session(symbol, "2026-12-22" if symbol == "NIFTY" else "2026-12-24")
    gamma = name in ("S3", "S4")
    source = (
        list(expiry_frames(s, name, side, variant).items()) if gamma else scenario(name, s, s.day, side)
    )
    events = []
    terms = []
    for item in source[0][1]["terms"]:
        strike = item["strike_paise"] / 100 if gamma else item["strike"]
        terms.append(
            dict(
                instrument_key=item["instrument_key"],
                contract_key=item["contract_key"],
                strike=strike,
                tick_paise=item["tick_paise"],
                expiry=s.day,
                side=item["side"],
                lot_size=item.get("lot_size", 10),
                freeze_qty=1200,
            )
        )
    master = dict(complete=True, known_ms=s.at(557), expiries=[s.day, "2027-01-05"], terms=terms)
    for m, frame in source:
        now = s.at(m) + 10000
        cut = m // 5 * 5
        regime = dict(
            symbol=s.symbol,
            expiry=s.day,
            minute=cut,
            received_ms=s.at(cut) + 5000,
            vix_bps=1500,
            gap_bps=0,
            range_bps=55,
            above=(4 if side == "CE" else 1) if name == "S1" else 3,
            members=5,
            pair="fixed",
            pair_paise=21000,
            reference_paise=20000,
        )
        if gamma:
            regime.update(frozen_range_bps=5, frozen_ms=s.at(835) + 1000)
        spot = frame["spot_paise"] if gamma else frame["bars"][s.index_key][-1]["close"]
        books = {}
        for t in terms:
            key = t["contract_key"]
            ask = frame.get("books", {}).get(key, {}).get("ask_paise", 11000)
            books[key] = dict(
                bid_paise=ask - 5,
                ask_paise=ask,
                quote_ms=now - 15,
                received_ms=now,
                bid_qty=600,
                ask_qty=600,
            )
        events.append(
            dict(
                kind="bar",
                symbol=s.symbol,
                decision_ms=now,
                regime=regime,
                spot=spot / 100,
                spot_ms=now - 20,
                books=books,
                inputs={name: frame},
            )
        )
    events.append(
        dict(
            kind="quote",
            symbol=s.symbol,
            decision_ms=now + 500,
            books={k: dict(q, quote_ms=now + 490, received_ms=now + 500) for k, q in books.items()},
        )
    )
    return dict(
        schema="astra-tape-v1", session=s.day, synthetic=True, masters={s.symbol: master}, events=events
    )


@pytest.mark.parametrize("symbol", ["NIFTY", "SENSEX"])
@pytest.mark.parametrize("name", ["S1", "S6", "S2", "S3", "S4"])
@pytest.mark.parametrize("side", ["CE", "PE"])
def test_admission_across_indices(symbol, name, side):
    tape = tape_for(name, symbol, side)
    cfg = {"enabled": [name]}
    assert len(json.dumps(tape).encode()) < 2 * 1024 * 1024
    r = replay(tape, cfg)
    reasons = [row["reason"] for row in r["receipts"]][-5:]
    assert r["summary"]["signals"] == r["summary"]["filled"] == 1, reasons
    signal, fill = r["receipts"][-2:]
    assert signal["id"] == fill["signal_id"]
    assert signal["side"] == side and signal["strategy"] == name and signal["expiry"] == tape["session"]
    assert signal["decision_ms"] < fill["quote_ms"] <= fill["decision_ms"]
    partial = replay(tape, cfg, signal["decision_ms"])
    assert partial["receipts"] == r["receipts"][:-1]
    assert replay(tape, cfg, checkpoint=partial["checkpoint"]) == r


def test_independent_state_when_another_arm_lacks_evidence():
    tape = tape_for("S1")
    arm = {"enabled": ["S1", "S2", "S6"]}
    for e in tape["events"][:-1]:
        e["inputs"]["S2"] = {"received_ms": e["decision_ms"] + 1}
    result = replay(tape, arm)
    assert result["summary"]["filled"] == 1
    assert any(r["reason"] == "INVALID_FRAME_CUT" and r["strategy"] == "S2" for r in result["receipts"])


def test_s3_bid_hold_requires_exact_book_and_frozen_regime():
    tape = tape_for("S3", variant="bid")
    cfg = {"enabled": ["S3"]}
    r = replay(tape, cfg)
    signal = r["receipts"][-2]
    assert signal["reason"] == "BID_HOLD"
    changed = deepcopy(tape)
    changed["events"][-2]["regime"]["frozen_range_bps"] = 25
    assert not replay(changed, cfg)["summary"]["signals"]
    tape["events"][-2]["books"][signal["contract_key"]]["quote_ms"] -= 2500
    assert not replay(tape, cfg)["summary"]["signals"]


@pytest.mark.parametrize("name,multiple", [("S1", 2), ("S2", 2), ("S3", 3), ("S4", 4)])
def test_partial_requires_later_bid_whole_lots_and_time_exit_without_new_entries(name, multiple):
    tape = tape_for(name)
    cfg = {"enabled": [name], "capital": 2000000}
    result = replay(tape, cfg)
    fill = result["receipts"][-1]
    key = fill["contract_key"]
    lot = next(t["lot_size"] for t in tape["masters"]["NIFTY"]["terms"] if t["contract_key"] == key)
    target = round(fill["premium"] * 100) * multiple

    def bid(at, price, depth=600):
        tape["events"].append(
            dict(
                kind="quote",
                symbol="NIFTY",
                decision_ms=at,
                books={
                    key: dict(
                        quote_ms=at - 1,
                        received_ms=at,
                        bid_qty=depth,
                        ask_qty=600,
                        bid_paise=price,
                        ask_paise=price + 5,
                    )
                },
            )
        )

    t = fill["decision_ms"]
    bid(t + 500, target)
    bid(t + 900, target, 1)
    assert not any(x["kind"] == "partial" for x in replay(tape, cfg)["receipts"])
    bid(t + 1300, target)
    s = Session("NIFTY", tape["session"])
    close = s.at(918 if name in ("S3", "S4") else 910)
    tape["events"].extend(
        [
            dict(kind="config", decision_ms=s.at(900), settings={"enabled": []}),
            dict(kind="timer", decision_ms=close),
        ]
    )
    pending = replay(tape, cfg)
    assert pending["summary"]["open"] == 1 and pending["receipts"][-1]["reason"] == "TIME_EXIT_PENDING"
    bid(close + 500, target)
    r = replay(tape, cfg)
    sales = [x for x in r["receipts"] if x["kind"] in ("partial", "exit")]
    assert [x["kind"] for x in sales] == ["partial", "exit"]
    assert all(x["qty"] % lot == 0 and x["signal_id"] == fill["signal_id"] for x in sales)
    assert sum(x["qty"] for x in sales) == fill["qty"]
    assert round(sum(x["net"] for x in sales), 2) == r["summary"]["net"]
    assert sales[-1]["reason"] == "TIME_EXIT" and r["summary"]["open"] == 0


def test_gap_after_fill_requires_an_executable_exit_without_repricing_history():
    tape = tape_for("S1")
    cfg = {"enabled": ["S1"]}
    q = tape["events"][-1]
    t = q["decision_ms"]
    tape["events"].append(dict(kind="gap", symbol="NIFTY", decision_ms=t + 1))
    before = replay(tape, cfg)
    assert before["summary"]["open"] == 1
    for offset in [500, 1000]:
        books = (
            q["books"]
            if offset == 500
            else {
                k: dict(b, quote_ms=t + offset - 10, received_ms=t + offset)
                for k, b in q["books"].items()
            }
        )
        tape["events"].append(dict(q, decision_ms=t + offset, books=books))
    full = replay(tape, cfg)
    exits = [r for r in full["receipts"] if r["kind"] == "exit"]
    assert len(exits) == 1 and exits[0]["reason"] == "FEED_GAP" and exits[0]["decision_ms"] == t + 1000
    assert before["receipts"] == full["receipts"][: len(before["receipts"])]
