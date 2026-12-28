"""Synthetic S5 evidence. No market, database, account or broker connections."""

from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from app.option_engine.config import IST
from app.option_engine.observation_store import digest
from tools import astra_s5_supplement as sup


def fixture(tmp_path, monkeypatch):
    s, decision, key = sup.S, sup.DECISION, sup.CONTRACT["contract_key"]
    at = lambda m: datetime.fromtimestamp(s.at(m)/1000, IST).isoformat()
    now = s.at(952)
    signal = dict(id=sup.EVENT, kind="signal", symbol="NIFTY", session=s.day, strategy="S5",
                  decision_ms=decision, reason="CLOSE_AT_OR_ABOVE_150_PERCENT",
                  premium=100, base=65, trigger=97.5, spot=25294, bar_ms=s.at(619),
                  evidence={"contract_key": key}, **sup.CONTRACT)
    term = dict(**sup.CONTRACT, symbol=s.symbol, strike_paise=2530000, lot_size=65, tick_paise=5)
    journal = dict(_id=s.key, steps=[
        dict(packet=dict(universe=dict(contracts=[deepcopy(term)])), events=[]),
        dict(packet=dict(minute=620), events=[signal]),
    ])
    master = dict(terms=[term], known_ms=s.at(535), symbol=s.symbol, session=s.day, expiry=term["expiry"])
    routed = dict(event_id=sup.EVENT, stage="route", kind="signal", strategy="S5", mode="strict",
                  decision_ms=decision, available_ms=decision+3, route_ms=decision+351,
                  session=s.day, symbol=s.symbol)
    row = dict(event_id=sup.EVENT, strategy="S5", mode="strict", decision_ms=decision, contract=sup.CONTRACT)
    prior = dict(session=s.day, phase="OPEN", checked_ist=at(621),
                 symbols={s.symbol: dict(flow_shadow=dict(signals=[row]), receipts=[dict(row, side="CE")])})
    saved = tmp_path / "prior.json"
    saved.write_text(json.dumps(prior))
    monkeypatch.setattr(sup.live_view, "snapshot", Mock(return_value=dict(events=[signal], expiry=term["expiry"])))
    event = sup.live_view._s5_events(s, journal, decision)[0][0]
    event["plan"] = sup.chart_levels.price_plan(s, event, [term], master["known_ms"])
    spec = sup.tick_levels.scope(s, event)
    track = sup.tick_levels.Track(spec, decision)
    for ms, bid in [(500, 10100), (1000, 14300), (1500, 9900)]:
        track.apply(dict(bid_paise=bid, quote_ms=decision+ms-2, received_ms=decision+ms), decision+ms)
    ledger = dict(_id=track.key, version=sup.tick_levels.VERSION, spec=spec, state=track.state,
                  changes=track.changes, revision=1, checksum=digest([spec, track.state, track.changes, 1]))
    db = MagicMock()
    collections = {}
    for name, doc in ((sup.COLLECTION, journal), (sup.market.BOOKS, master),
                      (sup.latency.COLLECTION, routed), (sup.tick_levels.COLLECTION, ledger)):
        table = collections[name] = Mock()
        table.find_one.return_value = doc
    db.__getitem__.side_effect = collections.__getitem__
    cursor = db.options_1m.find.return_value
    cursor.hint.return_value = []
    gate = Mock(return_value=dict(state="NO_NEXT_BOOK"))
    monkeypatch.setattr(sup.history, "recorded_gate", gate)
    rows = [[at(619), 98, 102, 96, 100, 50, None],
            [at(620), 70, 75, 60, 65, 50, None],
            [at(621), 101, 150, 95, 145, 50, None],
            [at(622), 143, 145, 99, 110, 50, None],
            [at(623), 103, 107, 95, 101, 50, None]]
    reader = Mock(return_value=dict(status="success", data=dict(candles=rows)))
    run = lambda: sup.check(db, tmp_path, now, reader)
    return SimpleNamespace(**locals())


def test_observed_bid_trail_separate_from_next_open_model(monkeypatch, tmp_path):
    f = fixture(tmp_path, monkeypatch)
    report = f.run()
    f.reader.assert_called_once_with("NSE_FO|63920")
    f.gate.assert_called_once_with(f.db, f.s, f.signal, 65)
    bids = report["passive_bids_rupees"]
    assert report["closed_premium_paise"] == 10000 and report["chart_floor_paise"] == 6500
    assert bids["samples"] == 3 and bids["first_bid"] == 101 and bids["mfe"] == 43 and bids["mae"] == 1
    assert bids["status"] == "STOP_TOUCHED" and bids["last_transition"]["price"] == 100
    assert bids["trail_updates"] == 1 and bids["gaps"] == 0
    assert report["offer_check_paise"]["state"] == "NO_NEXT_BOOK"
    paper = report["paper_1m"]
    assert paper["warehouse_paise"]["base"]["state"] == "ENTRY_UNPRICED"
    row = paper["intraday_paise"]["base"]
    assert (row["entry_minute"], row["exit_minute"], row["reason"]) == (621, 623, "STOP")
    assert (row["entry_paise"], row["exit_paise"]) == (10105, 10295)
    assert row["net_paise"] == 190*65 - row["fees_paise"]
    assert paper["intraday_paise"]["stress"]["net_paise"] < row["net_paise"]
    assert "candles" not in json.dumps(report)


@pytest.mark.parametrize("fault", ["clock", "journal", "wrong_call", "missing_vote", "master", "lot", "tick", "prior"])
def test_verified_signal_required_before_read(monkeypatch, tmp_path, fault):
    f = fixture(tmp_path, monkeypatch)
    now = f.now
    if fault == "clock":
        now = f.s.at(945)-1
    elif fault == "journal":
        sup.live_view.snapshot.side_effect = ValueError("Diverged")
    elif fault == "wrong_call":
        f.signal["instrument_key"] = "NSE_FO|63821"
    elif fault == "missing_vote":
        f.routed["event_id"] = "wrong"
    elif fault == "master":
        f.master["known_ms"] = f.decision+1
    elif fault == "lot":
        f.term["lot_size"] += 1
    elif fault == "tick":
        f.term["tick_paise"] = 10
    elif fault == "prior":
        f.row["decision_ms"] += 1
        f.saved.write_text(json.dumps(f.prior))
    with pytest.raises(ValueError):
        sup.check(f.db, tmp_path, now, f.reader)
    f.reader.assert_not_called()


def test_changed_bid_evidence_does_not_produce_an_observed_exit(monkeypatch, tmp_path):
    f = fixture(tmp_path, monkeypatch)
    f.ledger["state"]["high"] = 99900
    f.reader.side_effect = RuntimeError("private response")
    result = f.run()
    assert result["passive_bids_rupees"]["state"] == "UNAVAILABLE"
    assert result["paper_1m"]["source"] == "UNPRICED"
    assert "private response" not in json.dumps(result)


def test_warehouse_complete_no_broker_read(monkeypatch, tmp_path):
    f = fixture(tmp_path, monkeypatch)
    f.cursor.hint.return_value = [
        dict(instrument_key=f.term["instrument_key"], contract_key=f.key, expiry_date=f.term["expiry"],
             underlying=f.s.symbol, strike=25300, side="CE", ts=f.s.at(m), bar_end_ts=f.s.at(m+1),
             open=100, high=104, low=60, close=100, volume=10) for m in (619, 621, 622)]
    assert f.run()["paper_1m"]["warehouse_paise"]["base"]["reason"] == "STOP"
    f.reader.assert_not_called()


def test_path_gap_does_not_use_later_open(monkeypatch, tmp_path):
    f = fixture(tmp_path, monkeypatch)
    f.rows[3][5] = 0
    assert f.run()["paper_1m"]["intraday_paise"]["base"]["state"] == "EXIT_PATH_GAP"


def test_exclusive_summary(monkeypatch, tmp_path):
    root = tmp_path / "AlphaForge" / "astra-checkpoints" / sup.S.day
    root.mkdir(parents=True)
    now = datetime(2026, 12, 28, 15, 52, tzinfo=IST)
    monkeypatch.setattr(sup, "datetime", SimpleNamespace(now=lambda tz: now))
    monkeypatch.setattr(sup.os, "environ", {"LOCALAPPDATA": str(tmp_path)})
    monkeypatch.setattr(sup.sys, "argv", ["s5", "--session", sup.S.day, "--save"])
    monkeypatch.setattr(sup, "MongoClient", lambda *a, **kw: nullcontext(SimpleNamespace(alphaforge=None)))
    monkeypatch.setattr(sup, "check", Mock(return_value={"state": "UNPRICED"}))
    report = sup.main()
    path, = (root / "s5-supplement").glob("*.json")
    with pytest.raises(FileExistsError):
        sup.main()
    assert json.loads(path.read_text()) == report
