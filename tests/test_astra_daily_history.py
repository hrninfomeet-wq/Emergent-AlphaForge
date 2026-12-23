"""Isolated S2 archive acquisition with raw V3 payloads and warehouse-shaped documents."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from bson import BSON

from app.option_engine import daily_history, preopen_study
from app.option_engine.config import IST, MINUTE, OPEN, Session
from app.option_engine.terms import MissingEvidence

pytestmark = pytest.mark.asyncio
S = Session("SENSEX", "2026-12-24")
DAYS = ["2026-12-22", "2026-12-23", S.day]
PREV = Session(S.symbol, DAYS[-2])


def _term(n, side):
    token = f"BSE_FO|{n}"
    return dict(symbol=S.symbol, side=side, instrument_key=token, contract_key=token + "|" + S.day,
                strike=83000.0, strike_paise=8300000, expiry=S.day)


def _rows(term, day):
    prior = Session(S.symbol, day)
    rows = []
    for minute in range(OPEN, 945):
        ts = prior.at(minute)
        rows.append(dict(
            instrument_key=term["instrument_key"], contract_key=term["contract_key"],
            underlying=S.symbol, expiry_date=S.day, side=term["side"], strike=term["strike"],
            ts=ts, bar_end_ts=ts + MINUTE, open=101.05, high=102, low=100, close=101.25, volume=25.0,
            last_retrieved_at=datetime.fromtimestamp((ts + MINUTE + 123) / 1000, timezone.utc),
        ))
    return rows


def _payload(rows):
    candles = [[datetime.fromtimestamp(r["ts"] / 1000, IST).isoformat(),
                r["open"], r["high"], r["low"], r["close"], r["volume"], 890] for r in reversed(rows)]
    return dict(status="success", data=dict(candles=candles))


@pytest.fixture
def case():
    term = _term(123, "CE")
    terms = [term]
    book = dict(symbol=S.symbol, session=S.day, expiry=S.day, terms=terms)
    rows = _rows(term, PREV.day)
    db = SimpleNamespace(options_1m=Mock())
    db.options_1m.find.return_value.to_list = AsyncMock(return_value=[])
    return SimpleNamespace(
        db=db, book=book, terms=terms, days=DAYS[1:], rows=rows, now=S.at(530),
        reader=SimpleNamespace(history=AsyncMock(return_value=_payload(rows))),
    )


async def _run(case, rows=()):
    case.db.options_1m.find.return_value.to_list.return_value = list(rows)
    return await daily_history.history(
        case.db, S, case.book, case.days, case.terms, case.reader, lambda: case.now
    )


def _freeze(case, contracts):
    keys = [term["contract_key"] for term in case.terms]
    cycle = dict(previous_expiry="2026-12-17", keys=keys, published_ms=case.now)
    payload = dict(schema=preopen_study.CYCLE, symbol=S.symbol, session=S.day, expiry=S.day,
                   previous_expiry=cycle["previous_expiry"], contracts=contracts)
    return preopen_study.freeze(S, case.book, cycle, case.days, json.loads(json.dumps(payload)))


async def test_complete_warehouse_uses_real_bson_clocks_without_provider(case):
    docs = [BSON.encode(row).decode() for row in reversed(case.rows)]
    contracts, info = await _run(case, docs)
    key = case.terms[0]["contract_key"]
    case.reader.history.assert_not_awaited()
    assert case.db.options_1m.find.call_args.args[0] == {
        "contract_key": {"$in": [key]}, "ts": {"$gte": PREV.at(OPEN), "$lt": PREV.at(945)}
    }
    case.db.options_1m.find.return_value.to_list.assert_awaited_once_with(length=391)
    assert info["warehouse_days"] == 1 and info["provider_days"] == info["provider_calls"] == 0
    assert contracts[key]["days"][PREV.day]["minutes"][0] == [PREV.at(OPEN), 10105, 10200, 10000, 10125, 25]
    frozen = _freeze(case, contracts)[PREV.day][key]
    assert frozen["downloaded_ms"] == PREV.at(945) + 123 and frozen["traded_minutes"] == 390


@pytest.mark.parametrize("prior,session,close", [
    ("2026-07-27", "2026-07-28", 930), ("2026-09-21", "2026-09-22", 940),
    ("2026-12-21", "2026-12-22", 945),
])
async def test_nifty_history_respects_the_dated_session_close(case, prior, session, close):
    s, prev = Session("NIFTY", session), Session("NIFTY", prior)
    key = "NSE_FO|200|" + session
    terms = [dict(symbol=s.symbol, side="PE", instrument_key="NSE_FO|200", contract_key=key,
                  strike=25000, expiry=s.day)]
    book = dict(symbol=s.symbol, session=s.day, expiry=s.day, terms=terms)
    candles = [[datetime.fromtimestamp(prev.at(m) / 1000, IST).isoformat(), 100, 110, 95, 105, 1234, 555]
               for m in range(OPEN, close)]
    case.reader.history.return_value = dict(status="success", data=dict(candles=candles))
    now = s.at(OPEN) - 5000
    contracts, info = await daily_history.history(
        case.db, s, book, [prior, session], terms, case.reader, lambda: now
    )
    case.reader.history.assert_awaited_once_with("NSE_FO|200", prior, prior)
    assert info["provider_days"] == 1 and info["archived_ms"] == now
    minutes = contracts[key]["days"][prior]["minutes"]
    assert len(minutes) == close - OPEN and minutes[-1][0] == prev.at(close - 1)


async def test_one_range_call_per_incomplete_term_and_whole_day_provenance(case):
    case.days = ["2026-12-18", "2026-12-21", *DAYS]
    ce, pe = case.terms[0], _term(124, "PE")
    case.terms.append(pe)
    calls = [r for day in case.days[:-1] for r in _rows(ce, day)]
    puts = [r for day in case.days[:-1] for r in _rows(pe, day)]
    local = calls[:390] + calls[-1:] + puts
    for row in calls[390:395]:
        row["volume"] = 0

    async def download(token, first, last):
        assert (token, first, last) == (ce["instrument_key"], case.days[0], PREV.day)
        case.now += 500
        return _payload(calls)

    case.reader.history.side_effect = download
    contracts, info = await _run(case, local)
    case.reader.history.assert_awaited_once()
    assert info == dict(warehouse_days=5, provider_days=3, provider_calls=1,
                        matched_minutes=391, zero_volume_minutes=5, archived_ms=case.now)
    frozen = _freeze(case, contracts)
    assert frozen[case.days[0]][ce["contract_key"]]["downloaded_ms"] < case.now
    first_missing = frozen[case.days[1]][ce["contract_key"]]
    assert first_missing["downloaded_ms"] == case.now and first_missing["groups"][0] is None
    assert first_missing["traded_minutes"] == 385
    assert all(len(legs) == 2 for legs in frozen.values())


async def test_warehouse_zero_needs_provider_confirmation(case):
    case.rows[0]["volume"] = 0
    case.reader.history.return_value = _payload(case.rows)
    contracts, info = await _run(case, case.rows)
    assert info["matched_minutes"] == 390 and info["zero_volume_minutes"] == 1
    assert info["provider_days"] == 1 and not info["warehouse_days"]
    assert _freeze(case, contracts)[PREV.day][case.terms[0]["contract_key"]]["traded_minutes"] == 389


@pytest.mark.parametrize("column,value", [(1, 101.15), (5, 0)])
async def test_every_overlapping_minute_must_match(case, column, value):
    case.reader.history.return_value["data"]["candles"][-1][column] = value
    with pytest.raises(MissingEvidence, match="CONFLICTING_PRIOR_BAR"):
        await _run(case, case.rows[:1])


@pytest.mark.parametrize("bad", [
    "missing", "duplicate", "naive", "subsecond", "nanosecond", "other_day", "postclose", "other_token",
    "other_expiry", "bad_status", "missing_volume", "no_trades", "bad_ohlc", "precision",
])
async def test_bad_provider_history_is_gated(case, bad):
    obj = case.reader.history.return_value
    rows = obj["data"]["candles"]
    if bad == "missing":
        rows.pop()
    elif bad == "duplicate":
        rows[-1] = rows[0]
    elif bad == "naive":
        rows[0][0] = "2026-12-23T15:44:00"
    elif bad == "subsecond":
        rows[0][0] = "2026-12-23T15:44:00.000001+05:30"
    elif bad == "nanosecond":
        rows[0][0] = "2026-12-23T15:44:00.0000001+05:30"
    elif bad == "other_day":
        rows[0][0] = "2026-12-24T09:15:00+05:30"
    elif bad == "postclose":
        rows[0][0] = "2026-12-23T15:45:00+05:30"
    elif bad == "other_token":
        obj["data"]["instrument_key"] = "BSE_FO|124"
    elif bad == "other_expiry":
        obj["expiry_date"] = "2026-12-31"
    elif bad == "bad_status":
        obj["status"] = "failed"
    elif bad == "missing_volume":
        rows[0][5] = None
    elif bad == "no_trades":
        for row in rows:
            row[5] = 0
    elif bad == "bad_ohlc":
        rows[0][2] = 101
    else:
        rows[0][1] = 101.001
    with pytest.raises(MissingEvidence):
        await _run(case)
    case.reader.history.assert_awaited_once()


@pytest.mark.parametrize("patch", [
    {"instrument_key": "BSE_FO|124"}, {"contract_key": "BSE_FO|123|2026-12-31"}, {"underlying": "NIFTY"},
    {"side": "PE"}, {"strike": 83100}, {"expiry_date": "2026-12-31"}, {"bar_end_ts": PREV.at(OPEN)},
    {"last_retrieved_at": PREV.at(OPEN)}, {"last_retrieved_at": S.at(OPEN) + 1},
    {"volume": False}, {"volume": -1}, {"volume": 1.5}, {"open": None}, {"close": float("nan")},
])
async def test_warehouse_corruption_does_not_silently_replace_identity_or_values(case, patch):
    with pytest.raises(MissingEvidence):
        await _run(case, [{**case.rows[0], **patch}])
    case.reader.history.assert_not_awaited()


async def test_bad_scope_duplicate_and_gap_in_dates(case):
    with pytest.raises(MissingEvidence, match="WRONG_PRIOR_MINUTE"):
        await _run(case, [case.rows[0]] * 2)
    case.days = [DAYS[0], S.day]
    with pytest.raises(MissingEvidence, match="WRONG_PRIOR_SCOPE"):
        await _run(case)
    case.days = DAYS
    case.terms = [dict(case.terms[0], strike=82000)]
    with pytest.raises(MissingEvidence, match="WRONG_PRIOR_CONTRACT"):
        await _run(case)
    case.reader.history.assert_not_awaited()


async def test_no_late_or_backdated_delivery(case):
    async def slow(*args):
        case.now = S.at(OPEN) + 1
        return _payload(case.rows)

    case.reader.history.side_effect = slow
    with pytest.raises(MissingEvidence, match="INVALID_HISTORY_CLOCK"):
        await _run(case)
    with pytest.raises(MissingEvidence, match="INVALID_HISTORY_CLOCK"):
        await _run(case, case.rows)
    case.reader.history.assert_awaited_once()


@pytest.mark.parametrize("error", [TimeoutError(), RuntimeError("private provider response")])
async def test_provider_error_suppresses_history(case, error):
    case.reader.history.side_effect = error
    with pytest.raises(MissingEvidence, match="HISTORY_READ_UNAVAILABLE"):
        await _run(case)
    case.reader.history.assert_awaited_once()


async def test_no_query_after_open_or_on_excess_terms(case):
    case.now = S.at(OPEN) + 1
    with pytest.raises(MissingEvidence, match="INVALID_HISTORY_CLOCK"):
        await _run(case)
    case.now = S.at(OPEN) - MINUTE
    case.terms *= 11
    with pytest.raises(MissingEvidence, match="WRONG_PRIOR_SCOPE"):
        await _run(case)
    case.db.options_1m.find.assert_not_called()
    case.reader.history.assert_not_awaited()
