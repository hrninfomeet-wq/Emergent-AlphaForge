"""Offline S6 admission and replay. No database, broker or public feeds."""

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest

from app.option_engine import daily_cash as cash
from app.option_engine.config import OPEN, Session
from app.option_engine.strategies.directional import _s6
from app.option_engine.terms import MissingEvidence
from app.shadow_market import NIFTY_ARCHIVE, NIFTY_LIST, SENSEX_CHECK, SENSEX_LIST

pytestmark = pytest.mark.asyncio
DAY = "2026-12-24"
ISINS = ["INE040A01034", "INE002A01018", "INE090A01021", "INE009A01021", "INE397D01024"]
SYMBOLS = ["HDFCBANK", "RELIANCE", "ICICIBANK", "INFY", "BHARTIARTL"]


def _inputs(symbol="SENSEX"):
    s = Session(symbol, DAY)
    sensex = symbol == "SENSEX"
    venue = "BSE" if sensex else "NSE"
    others = [f"INE{i:09d}" for i in range(25 if sensex else 45)]
    members = dict(keys=[f"{venue}_EQ|{k}" for k in ISINS + others], sources=[NIFTY_LIST])
    if sensex:
        members.update(sources=[SENSEX_LIST, SENSEX_CHECK], provider_date="2026-11-30")
    db = SimpleNamespace(shadow_index_membership=SimpleNamespace(find_one=AsyncMock(return_value=None)))
    reader = SimpleNamespace(
        membership=AsyncMock(return_value=members),
        equities=AsyncMock(return_value=dict(zip(ISINS, SYMBOLS))),
        actions=AsyncMock(return_value=dict(status="success", data=[dict(
            name="Dividend", expiry_date="14 Aug 2025",
            event_details=[dict(name="Ex dividend date", value="14 Aug 2025")],
        )])),
    )
    return db, s, reader, lambda: s.at(535)


def _cached(s, reader):
    return dict(reader.membership.return_value, _id=f"{s.day}:{s.symbol}", observed_ms=s.at(530),
                symbol=s.symbol, session_date=s.day)


@pytest.mark.parametrize("symbol", ["SENSEX", "NIFTY"])
@pytest.mark.parametrize("cached", [True, False])
async def test_daily_cash_validates_and_replays_fixed_nse_members(symbol, cached):
    db, s, reader, clock = _inputs(symbol)
    if cached:
        db.shadow_index_membership.find_one.return_value = _cached(s, reader)
    part = await cash.build(db, s, reader, clock)
    db.shadow_index_membership.find_one.assert_awaited_once_with({"_id": f"{DAY}:{symbol}"})
    assert reader.membership.await_args_list == ([] if cached else [call(s)])
    venues = ["NSE", "BSE"] if symbol == "SENSEX" else ["NSE"]
    assert reader.equities.await_args_list == [call(v) for v in venues]
    assert reader.actions.await_args_list == [call(i) for i in ISINS]
    assert part["keys"] == ["NSE_EQ|" + isin for isin in ISINS]
    assert part["symbols"] == SYMBOLS and part["variant"] == "daily_cash_v1"
    assert not {"weights_bps", "adjusted", "known_ms", "received_ms", "expiry", "session"} & part.keys()
    assert part["membership"]["keys"] == sorted(reader.membership.return_value["keys"])
    assert part["membership"]["sources"] == reader.membership.return_value["sources"]
    assert part["membership_observed_ms"] == (s.at(530) if cached else clock())
    assert part["actions_checked_ms"] == part["published_ms"] == clock()
    assert part["action_counts"] == dict.fromkeys(ISINS, 1)

    basket = dict(part, symbol=s.symbol, session=s.day, received_ms=clock(), known_ms=s.at(OPEN))
    bars = [dict(high=101, low=99, close=100, vwap=100)] * 7
    cut = SimpleNamespace(s=s, local=True, frame=dict(basket=basket), spot=bars, series=lambda key: bars)
    assert _s6(cut, {}, {})["reason"] == "NO_DIVERGENCE"
    cut.local = False
    with pytest.raises(MissingEvidence, match="INVALID_BASKET"):
        _s6(cut, {}, {})


@pytest.mark.parametrize("invalid", ["stale", "future", "wrong_symbol", "wrong_date", "untrusted", "partial"])
async def test_bad_cache_uses_fresh_read_without_writing_back(invalid):
    db, s, reader, clock = _inputs("NIFTY")
    row = _cached(s, reader)
    row.update({
        "stale": dict(observed_ms=s.at(0)-1), "future": dict(observed_ms=clock()+1),
        "wrong_symbol": dict(symbol="SENSEX"), "wrong_date": dict(session_date="2026-12-23"),
        "untrusted": dict(sources=["unknown"]), "partial": dict(keys=row["keys"][:-1]),
    }[invalid])
    db.shadow_index_membership.find_one.return_value = row
    reader.membership.return_value["sources"] = [NIFTY_ARCHIVE]
    part = await cash.build(db, s, reader, clock)
    reader.membership.assert_awaited_once_with(s)
    assert part["membership_observed_ms"] == clock()
    assert "membership_id" not in part["membership"]


@pytest.mark.parametrize("symbol", ["SENSEX", "NIFTY"])
@pytest.mark.parametrize("fault,reason", [
    ("short", "INVALID_CASH_MEMBERSHIP"), ("duplicate", "INVALID_CASH_MEMBERSHIP"),
    ("wrong_venue", "INVALID_CASH_MEMBERSHIP"), ("malformed", "INVALID_CASH_MEMBERSHIP"),
    ("missing", "CASH_NOT_INDEX_MEMBER"), ("untrusted", "UNVERIFIED_MEMBERSHIP_SOURCE"),
    ("future", "STALE_MEMBERSHIP_DATE"), ("old", "STALE_MEMBERSHIP_DATE"),
])
async def test_membership_failures_stop_before_actions(symbol, fault, reason):
    db, s, reader, clock = _inputs(symbol)
    row = reader.membership.return_value
    keys = row["keys"]
    if fault == "short":
        keys.pop()
    elif fault == "duplicate":
        keys[-1] = keys[-2]
    elif fault == "wrong_venue":
        keys[-1] = ("NSE" if symbol == "SENSEX" else "BSE") + keys[-1][3:]
    elif fault == "malformed":
        keys[-1] = None
    elif fault == "missing":
        keys[0] = keys[0][:7] + "INE111A01999"
    elif fault == "untrusted":
        row["sources"] = ["untrusted"]
    else:
        offset = 1 if fault == "future" else -46
        row["provider_date"] = (date.fromisoformat(s.day) + timedelta(days=offset)).isoformat()
    with pytest.raises(MissingEvidence, match=reason):
        await cash.build(db, s, reader, clock)
    reader.actions.assert_not_awaited()


async def test_sensex_requires_dated_official_list_and_second_source():
    db, s, reader, clock = _inputs()
    row = reader.membership.return_value
    row.pop("provider_date")
    with pytest.raises(MissingEvidence, match="INVALID_MEMBERSHIP_DATE"):
        await cash.build(db, s, reader, clock)
    row["provider_date"] = (date.fromisoformat(DAY) - timedelta(days=45)).isoformat()
    assert (await cash.build(db, s, reader, clock))["membership"]["provider_date"] == row["provider_date"]
    row["sources"] = [SENSEX_LIST]
    with pytest.raises(MissingEvidence, match="UNVERIFIED_MEMBERSHIP_SOURCE"):
        await cash.build(db, s, reader, clock)


@pytest.mark.parametrize("exchange", ["NSE", "BSE"])
@pytest.mark.parametrize("error", ["MISSING_CASH_LISTING", "AMBIGUOUS_CASH_LISTING", "WRONG_CASH_ISIN"])
async def test_missing_or_ambiguous_cross_listing(exchange, error):
    db, s, reader, clock = _inputs()
    clean = reader.equities.return_value
    broken = clean.copy()
    if error == "MISSING_CASH_LISTING":
        broken.pop(ISINS[-1])
    elif error == "AMBIGUOUS_CASH_LISTING":
        broken["INE111A01999"] = SYMBOLS[0]
    else:
        broken[ISINS[0]] = "UNKNOWN"
    reader.equities.side_effect = lambda venue: broken if venue == exchange else clean
    with pytest.raises(MissingEvidence, match=error):
        await cash.build(db, s, reader, clock)
    reader.actions.assert_not_awaited()


@pytest.mark.parametrize("bad,reason", [
    (None, "CASH_ACTIONS_UNAVAILABLE"),
    ({"status": "success"}, "CASH_ACTIONS_UNAVAILABLE"),
    ({"status": "error", "data": [{}]}, "CASH_ACTIONS_UNAVAILABLE"),
    ({"status": "success", "data": []}, "CASH_ACTIONS_UNAVAILABLE"),
    ({"status": "success", "data": [None]}, "INVALID_CASH_ACTION"),
    ({"status": "success", "data": [{}]}, "INVALID_ACTION_DATE"),
    ({"status": "success", "data": [{"expiry_date": "31 Feb 2026"}]}, "INVALID_ACTION_DATE"),
    ({"status": "success", "data": [{"expiry_date": "2026-1-3"}]}, "INVALID_ACTION_DATE"),
    ({"status": "success", "data": [{"expiry_date": DAY}]}, "CASH_ACTION_ON_SESSION"),
    ({"status": "success", "data": [{"expiry_date": "01 Nov 2024"},
                                     {"expiry_date": "24 Dec 2026"}]}, "CASH_ACTION_ON_SESSION"),
    ({"status": "success", "data": [{"expiry_date": "14 Aug 2025",
          "event_details": [{"name": "Ex-date", "value": DAY}]}]}, "CONFLICTING_ACTION_DATES"),
    ({"status": "success", "data": [{"expiry_date": "14 Aug 2025", "isin": ISINS[0]}]}, "INVALID_CASH_ACTION"),
])
async def test_each_member_requires_unambiguous_action_history(bad, reason):
    db, s, reader, clock = _inputs()
    reader.actions.side_effect = [reader.actions.return_value] * 4 + [bad]
    with pytest.raises(MissingEvidence, match=reason):
        await cash.build(db, s, reader, clock)
    assert reader.actions.await_count == 5


async def test_announcement_and_record_dates_do_not_replace_effective_date():
    db, s, reader, clock = _inputs()
    reader.actions.return_value["data"].append(dict(
        expiry_date="28 Dec 2026",
        event_details=[dict(name="Announcement date", value="18 Dec 2026"), dict(name="Record date", value=DAY)],
    ))
    part = await cash.build(db, s, reader, clock)
    assert set(part["action_counts"].values()) == {2}


async def test_late_cache_miss_cannot_start_provider_requests():
    db, s, reader, _ = _inputs()
    with pytest.raises(MissingEvidence, match="INVALID_CASH_CLOCK"):
        await cash.build(db, s, reader, lambda: s.at(OPEN) + db.shadow_index_membership.find_one.await_count)
    reader.membership.assert_not_awaited()


@pytest.mark.parametrize("method,reason", [
    ("membership", "CASH_MEMBERSHIP_UNAVAILABLE"), ("equities", "CASH_MASTER_UNAVAILABLE"),
    ("actions", "CASH_ACTIONS_UNAVAILABLE"),
])
async def test_provider_failure_is_reason_coded(method, reason):
    db, s, reader, clock = _inputs()
    getattr(reader, method).side_effect = TimeoutError("provider unavailable")
    with pytest.raises(MissingEvidence, match=f"^{reason}$"):
        await cash.build(db, s, reader, clock)


async def test_preopen_limits_include_last_action_and_reject_clock_regression():
    db, s, reader, _ = _inputs()
    with pytest.raises(MissingEvidence, match="INVALID_CASH_CLOCK"):
        await cash.build(db, s, reader, lambda: s.at(0)-1)
    reader.membership.assert_not_awaited()
    for end in (s.at(OPEN)+1, s.at(OPEN)-1):
        reader.actions.reset_mock()
        with pytest.raises(MissingEvidence, match="INVALID_CASH_CLOCK"):
            await cash.build(db, s, reader, lambda: end if reader.actions.await_count == 5 else s.at(OPEN))
    assert (await cash.build(db, s, reader, lambda: s.at(OPEN)))["published_ms"] == s.at(OPEN)
