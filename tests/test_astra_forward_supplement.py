"""Manual-only supplement. Synthetic, in-memory market records and no provider calls."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.option_engine.config import IST, Session
from app.option_engine.observation_store import digest
from tools import astra_forward_supplement as sup


def fixture(monkeypatch, tmp_path, symbol="NIFTY"):
    s = Session(symbol, sup.DAY)
    at = lambda m: datetime.fromtimestamp(s.at(m) / 1000, IST).isoformat()
    m = 610
    rule = sup.checkpoint.RULE[symbol]
    token = s.study.segment + "|63821"
    expiry = "2026-12-29" if symbol == "NIFTY" else "2026-12-31"
    key = token + "|" + expiry
    e = dict(symbol=symbol, session=s.day, expiry=expiry, instrument_key=token, contract_key=key,
             side="CE", strike=25200, spot=25204.75, entry=10, premium=10, target=14, stop=8,
             rule_id=rule, id=sup.forward_setups.identity(s)+":"+rule, interval_minutes=5,
             evidence_cutoff_ms=s.at(m)+10000, decision_ms=s.at(m)+11000, valid_until_ms=s.at(m+1)+11000,
             recovered_warmup=False, observation_only=True)
    row = dict(observed_ms=e["decision_ms"], minute=m, events=[e], reason="OBSERVED",
               evidence_cutoff_ms=e["evidence_cutoff_ms"], inputs_hash="a"*64, recovered_minutes=[])
    row["digest"] = digest(row)
    journal = dict(cuts=[row])
    term = dict(symbol=symbol, expiry=expiry, instrument_key=token, contract_key=key, lot_size=65,
                strike=25200, strike_paise=2520000, tick_paise=5, side="CE")
    book = dict(symbol=symbol, session=s.day, known_ms=s.at(537), expiry=expiry, future=None, terms=[
        term, dict(term, instrument_key=token+"1", contract_key=token+"1|"+expiry, side="PE")])
    catalog = dict(instrument_key=token, contract_key=key, expiry_date=expiry, underlying=symbol,
                   underlying_key=s.index_key, strike=25200, side="CE", lot_size=65)
    db = Mock()
    db.astra_forward_setups.find_one.return_value = journal
    db.candles_1m.find_one.return_value = dict(
        instrument=symbol, instrument_key=s.index_key, ts=s.at(m - 1), bar_end_ms=s.at(m),
        available_ms=s.at(m) + 500, bar_status="final", open=25200, high=25210, low=25190, close=e["spot"])
    db.option_contracts.find.return_value = [catalog]
    db.options_1m.find.return_value = []
    book_db = Mock()
    book_db.find_one.return_value = book
    db.__getitem__ = Mock(return_value=book_db)
    api = dict(session=s.day, symbol=symbol, observation_only=True, as_of_ms=s.at(952),
               rules=[dict(id=rule, symbols=[symbol], interval_minutes=5)],
               status="ENABLED", events=[deepcopy(e)])
    monkeypatch.setattr(sup.checkpoint, "get", Mock(return_value=api))
    prior = dict(session=s.day, phase="OPEN", checked_ist=at(625),
                 symbols={symbol: dict(api_matches_journal=True, invalid=0, state="OBSERVED", events=[e])})
    folder = tmp_path / "forward"
    folder.mkdir()
    path = folder / "prior.json"
    path.write_text(json.dumps(prior))
    candles = [[at(m+3), 9, 10, 8, 9, 5, None], [at(m+2), 10, 15, 7, 10, 5, None],
               [at(m+1), 10, 15, 7, 10, 5, None], [at(m-1), 10, 11, 9, 10, 5, None]]
    reader = Mock(return_value=dict(status="success", data=dict(candles=candles)))
    run = lambda: sup.check(db, tmp_path, s, s.at(952), reader)
    return SimpleNamespace(**locals())


@pytest.mark.parametrize("symbol", ["NIFTY", "SENSEX"])
def test_separate_price_from_next_full_open_stop_first(monkeypatch, tmp_path, symbol):
    f = fixture(monkeypatch, tmp_path, symbol)
    result = f.run()
    f.reader.assert_called_once_with(f.token)
    assert result["warehouse_paise"]["state"] == "ENTRY_GAP"
    row = result["intraday_paise"]
    assert (row["first"], row["last"], row["buy"], row["sale"], row["exit_reason"]) == (611, 612, 1005, 995, "STOP")
    assert row["delayed"]["first"] == 612 and row["stress"] < row["net"]
    assert "candles" not in json.dumps(result)


@pytest.mark.parametrize("bad", ["api", "digest", "prior", "expiry", "lot", "tick", "spot", "late", "plan", "close"])
def test_guard_before_broker_read(monkeypatch, tmp_path, bad):
    f = fixture(monkeypatch, tmp_path)
    if bad == "api":
        f.api["events"][0]["entry"] = 12
    elif bad == "digest":
        f.row["digest"] = "0"*64
    elif bad == "prior":
        prior = deepcopy(f.prior)
        prior["symbols"]["NIFTY"]["events"][0]["side"] = "PE"
        f.path.write_text(json.dumps(prior))
    elif bad == "expiry":
        f.book["expiry"] = "2026-12-31"
    elif bad == "lot":
        f.catalog["lot_size"] = 1
    elif bad == "tick":
        f.term["tick_paise"] = 1
    elif bad == "late":
        f.book["known_ms"] = f.s.at(f.m)
    elif bad == "close":
        f.db.candles_1m.find_one.return_value["close"] = 25205
    else:
        f.e.update({"spot": 29000} if bad == "spot" else {"target": 8})
        f.row["digest"] = digest({k: v for k, v in f.row.items() if k != "digest"})
        f.api["events"] = [f.e]
    with pytest.raises(ValueError):
        f.run()
    f.reader.assert_not_called()


@pytest.mark.parametrize("fault", ["expiry", "date", "duplicate", "volume", "tick", "reference", "secret", "overlap"])
def test_no_guesses_or_provider_error_leak(monkeypatch, tmp_path, fault):
    f = fixture(monkeypatch, tmp_path)
    if fault == "expiry":
        f.reader.return_value["data"]["expiry"] = "2026-12-30"
    elif fault == "date":
        f.candles[0][0] = "2026-12-27T10:10:00+05:30"
    elif fault == "duplicate":
        f.candles.append([f.candles[0][0], 12, 12, 12, 12, 12, None])
    elif fault == "volume":
        f.candles[0][5] = 0.5
    elif fault == "tick":
        f.candles[0][1] = 9.01
    elif fault == "reference":
        f.candles[-1][4] = 9
    elif fault == "secret":
        f.reader.side_effect = RuntimeError("secret from broker")
    else:
        f.db.options_1m.find.return_value = [dict(ts=f.s.at(612), open=12, high=12, low=12, close=12, volume=5)]
    result = f.run()
    assert result["supplement"] == "UNPRICED" and "intraday_paise" not in result
    assert "secret" not in json.dumps(result)


def test_clock_and_warehouse_short_circuit(monkeypatch, tmp_path):
    f = fixture(monkeypatch, tmp_path)
    for now in (f.s.at(945)-1, f.s.at(1440)):
        with pytest.raises(ValueError):
            sup.check(f.db, tmp_path, f.s, now, f.reader)
    assert sup._after_close(f.s, f.s.at(945))
    f.db.options_1m.find.return_value = [
        dict(ts=f.s.at(i), open=10, high=15, low=7, close=10, volume=100) for i in (611, 612, 613)]
    result = f.run()
    assert result["warehouse_paise"]["state"] == "PRICED"
    assert "intraday_paise" not in result
    f.reader.assert_not_called()


def test_zero_volume_never_bridges_exit(monkeypatch, tmp_path):
    f = fixture(monkeypatch, tmp_path)
    f.candles[1][5] = 0
    assert f.run()["intraday_paise"]["state"] == "PATH_GAP"


def test_read_is_bound_to_plain_token_and_redacts_transport(monkeypatch):
    run = Mock(return_value=SimpleNamespace(stdout=b'{"status":"success"}'))
    monkeypatch.setattr(sup.subprocess, "run", run)
    with pytest.raises(ValueError):
        sup._read("NSE_FO|63821|2026-12-29")
    run.assert_not_called()
    assert sup._read("NSE_FO|63821") == {"status": "success"}
    assert run.call_count == 1 and run.call_args.args[0][-1] == "NSE_FO|63821"
    assert run.call_args.kwargs["stderr"] == sup.subprocess.DEVNULL


def test_saved_summary_is_separate_and_exclusive(monkeypatch, tmp_path):
    now = datetime(2026, 12, 28, 15, 52, tzinfo=IST)
    day = tmp_path / "AlphaForge" / "astra-checkpoints" / sup.DAY
    day.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sup.sys, "argv", ["supplement", "--session", sup.DAY, "--save"])
    monkeypatch.setattr(sup, "datetime", SimpleNamespace(now=lambda tz: now))
    monkeypatch.setattr(sup, "MongoClient", lambda *a, **kw: nullcontext(SimpleNamespace(alphaforge=None)))
    monkeypatch.setattr(sup, "check", Mock(return_value={"state": "NO_SETUP"}))
    report = sup.main()
    file, = (day / "forward-supplement").glob("*.json")
    assert json.loads(file.read_text()) == report
    with pytest.raises(FileExistsError):
        sup.main()
    assert json.loads(file.read_text()) == report
